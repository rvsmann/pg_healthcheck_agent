"""Inventory and record counts (TDD sections 7 and 8). Catalog/statistics views only."""
import logging
import re
from dataclasses import dataclass

import psycopg
from psycopg import sql
from psycopg.errors import QueryCanceled

from pgagent.exceptions import PgAgentError, QueryExecutionError

log = logging.getLogger("pgagent.inventory")


@dataclass(frozen=True)
class VersionInfo:
    server_version: str
    version_num: int
    major: int          # integer major used for policy comparison (e.g. 16)
    major_label: str    # display major ("16", or "9.6" for legacy numbering)
    minor: int


def parse_version(version_num: int, server_version: str) -> VersionInfo:
    """PostgreSQL 10+ is MMmmmm (e.g. 170002 -> 17.2); 9.x is MMmmpp (90624 -> 9.6.24)."""
    if version_num >= 100000:
        major = version_num // 10000
        return VersionInfo(server_version, version_num, major, str(major), version_num % 10000)
    major = version_num // 10000
    label = f"{major}.{(version_num // 100) % 100}"
    return VersionInfo(server_version, version_num, major, label, version_num % 100)


def get_version(conn: psycopg.Connection) -> VersionInfo:
    row = conn.execute(
        """
        SELECT current_setting('server_version') AS server_version,
               current_setting('server_version_num') AS server_version_num
        """
    ).fetchone()
    return parse_version(int(row["server_version_num"]), row["server_version"])


DATABASES_SQL = """
SELECT
    datname AS database_name,
    pg_get_userbyid(datdba) AS owner,
    pg_encoding_to_char(encoding) AS encoding,
    datcollate AS collation,
    datctype AS character_classification,
    datistemplate AS is_template,
    datallowconn AS allow_connections,
    CASE WHEN has_database_privilege(datname, 'CONNECT')
         THEN pg_database_size(datname) END AS database_size_bytes
FROM pg_database
ORDER BY datname
"""


def list_databases(conn: psycopg.Connection) -> list[dict]:
    return conn.execute(DATABASES_SQL).fetchall()


SCHEMAS_SQL = """
SELECT n.nspname AS schema_name,
       pg_get_userbyid(n.nspowner) AS owner,
       (SELECT count(*) FROM pg_class c
         WHERE c.relnamespace = n.oid
           AND c.relkind IN ('r','p','m','v','f')) AS relation_count
FROM pg_namespace n
WHERE %(include_system)s
   OR (n.nspname !~ '^pg_' AND n.nspname <> 'information_schema')
ORDER BY n.nspname
"""


def list_schemas(conn: psycopg.Connection, include_system: bool = False) -> list[dict]:
    return conn.execute(SCHEMAS_SQL, {"include_system": include_system}).fetchall()


# Partitioned parents aggregate their leaf partitions; child partitions are hidden
# by default so rows/sizes are never counted twice.
TABLES_SQL = """
SELECT
    n.nspname AS schema_name,
    c.relname AS table_name,
    CASE c.relkind WHEN 'r' THEN 'table'
                   WHEN 'p' THEN 'partitioned table'
                   WHEN 'm' THEN 'materialized view' END AS relation_type,
    CASE WHEN c.relkind = 'p' THEN
           (SELECT NULLIF(SUM(GREATEST(pc.reltuples, 0)), 0)::bigint
              FROM pg_partition_tree(c.oid) pt
              JOIN pg_class pc ON pc.oid = pt.relid WHERE pt.isleaf)
         WHEN c.reltuples < 0 THEN NULL
         ELSE c.reltuples::bigint END AS estimated_rows,
    CASE WHEN c.relkind = 'p' THEN
           (SELECT COALESCE(SUM(pg_total_relation_size(pt.relid)), 0)::bigint
              FROM pg_partition_tree(c.oid) pt WHERE pt.isleaf)
         ELSE pg_total_relation_size(c.oid) END AS total_bytes,
    CASE WHEN c.relkind = 'p' THEN
           (SELECT COALESCE(SUM(pg_indexes_size(pt.relid)), 0)::bigint
              FROM pg_partition_tree(c.oid) pt WHERE pt.isleaf)
         ELSE pg_indexes_size(c.oid) END AS index_bytes,
    c.relispartition AS is_partition,
    s.last_analyze, s.last_autoanalyze, s.last_vacuum, s.last_autovacuum
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_stat_all_tables s ON s.relid = c.oid
WHERE c.relkind IN ('r','p','m')
  AND (%(include_system)s OR (n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'))
  AND (%(include_partitions)s OR NOT c.relispartition)
  AND (%(schema)s::text IS NULL OR n.nspname = %(schema)s::text)
  AND (%(table)s::text IS NULL OR c.relname = %(table)s::text)
ORDER BY n.nspname, c.relname
"""


def list_tables(
    conn: psycopg.Connection,
    schema: str | None = None,
    table: str | None = None,
    include_system: bool = False,
    include_partitions: bool = False,
) -> list[dict]:
    return conn.execute(
        TABLES_SQL,
        {
            "schema": schema,
            "table": table,
            "include_system": include_system,
            "include_partitions": include_partitions,
        },
    ).fetchall()


def latest(*values):
    present = [v for v in values if v is not None]
    return max(present) if present else None


_IDENT = re.compile(r'^(?:"[^"]+"|[A-Za-z_][A-Za-z0-9_$]*)$')


def split_table_name(value: str) -> tuple[str, str]:
    """'orders' -> ('public','orders'); 'sales.orders' -> ('sales','orders')."""
    parts = value.split(".")
    if len(parts) == 1:
        parts = ["public", parts[0]]
    if len(parts) != 2 or not all(_IDENT.match(p) for p in parts):
        raise QueryExecutionError(
            f"Invalid table name '{value}'. Use schema.table with plain identifiers."
        )
    return tuple(p.strip('"') for p in parts)  # type: ignore[return-value]


def find_table(conn: psycopg.Connection, schema: str, table: str) -> dict | None:
    rows = list_tables(
        conn, schema=schema, table=table, include_system=True, include_partitions=True
    )
    return rows[0] if rows else None


def exact_count(conn: psycopg.Connection, schema: str, table: str, timeout_ms: int) -> int:
    """Exact COUNT(*) on one explicitly selected relation, read-only, with timeout."""
    query = sql.SQL("SELECT COUNT(*) AS n FROM {}.{}").format(
        sql.Identifier(schema), sql.Identifier(table)
    )
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SELECT set_config('statement_timeout', %s, true)", (str(timeout_ms),))
            return conn.execute(query).fetchone()["n"]
    except QueryCanceled as exc:
        raise QueryExecutionError(
            f"Exact count on {schema}.{table} exceeded the {timeout_ms} ms timeout."
        ) from exc
    except psycopg.Error as exc:
        raise QueryExecutionError(
            f"Exact count on {schema}.{table} failed: {str(exc).splitlines()[0]}"
        ) from exc


COLUMNS_SQL = """
SELECT n.nspname AS schema_name, c.relname AS table_name,
       a.attname AS column_name, format_type(a.atttypid, a.atttypmod) AS data_type
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
WHERE c.relkind IN ('r','p','v','m')
  AND NOT c.relispartition
  AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
  AND (%(schemas)s::text[] IS NULL OR n.nspname = ANY(%(schemas)s::text[]))
ORDER BY n.nspname, c.relname, a.attnum
LIMIT %(limit)s
"""


def columns_overview(
    conn: psycopg.Connection, schemas: list[str] | None, limit: int = 3000
) -> tuple[dict[str, list[tuple[str, str]]], bool]:
    """Return {'schema.table': [(column, type), ...]} and whether the result was truncated."""
    rows = conn.execute(COLUMNS_SQL, {"schemas": schemas or None, "limit": limit}).fetchall()
    out: dict[str, list[tuple[str, str]]] = {}
    for r in rows:
        out.setdefault(f"{r['schema_name']}.{r['table_name']}", []).append(
            (r["column_name"], r["data_type"])
        )
    return out, len(rows) >= limit


__all__ = [
    "PgAgentError", "VersionInfo", "parse_version", "get_version", "list_databases",
    "list_schemas", "list_tables", "find_table", "exact_count", "split_table_name",
    "columns_overview", "latest",
]
