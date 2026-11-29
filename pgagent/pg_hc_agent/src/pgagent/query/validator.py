"""SQL validation (TDD 10.2 / 10.4). AST based, never string matching alone.

Policy: exactly one SELECT-type statement (CTEs and set operations allowed); no
DML/DDL/admin/session/transaction nodes anywhere in the tree; functions must be on
the allow-list (sqlglot-typed standard functions are accepted, unknown/anonymous
functions must be explicitly allowed); a deny-list always wins; sensitive catalog
relations are blocked.

Defence in depth: this runs in addition to a read-only transaction and a
least-privilege database role. It is not a substitute for either.
"""
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from pgagent.config.models import QueryConfig
from pgagent.exceptions import SQLValidationError

DEFAULT_ALLOWED_FUNCTIONS = {
    # identity / session info
    "current_database", "current_schema", "current_schemas", "current_setting",
    "current_user", "session_user", "version", "inet_server_addr", "inet_server_port",
    "pg_backend_pid", "pg_postmaster_start_time", "pg_conf_load_time", "pg_typeof",
    # sizes
    "pg_database_size", "pg_table_size", "pg_relation_size", "pg_total_relation_size",
    "pg_indexes_size", "pg_size_pretty", "pg_size_bytes", "pg_partition_tree",
    # activity / replication
    "pg_blocking_pids", "pg_is_in_recovery", "pg_is_wal_replay_paused",
    "pg_last_xact_replay_timestamp", "pg_last_wal_receive_lsn", "pg_last_wal_replay_lsn",
    "pg_current_wal_lsn", "pg_wal_lsn_diff",
    # catalog helpers
    "pg_get_userbyid", "pg_encoding_to_char", "pg_get_indexdef", "pg_get_constraintdef",
    "pg_table_is_visible", "has_database_privilege", "has_table_privilege",
    "has_schema_privilege", "format_type", "obj_description", "col_description",
    "to_regclass", "quote_ident",
    # general purpose
    "now", "clock_timestamp", "statement_timestamp", "transaction_timestamp",
    "make_interval", "age", "date_part", "date_trunc", "generate_series", "unnest",
    "to_char", "to_date", "to_timestamp", "concat", "concat_ws", "split_part",
    "regexp_replace", "regexp_match", "left", "right", "lower", "upper", "length",
    "substr", "substring", "position", "round", "trunc", "ceil", "ceiling", "floor",
    "abs", "greatest", "least", "nullif", "coalesce", "count", "sum", "avg", "min",
    "max", "string_agg", "array_agg", "bool_and", "bool_or", "row_number", "rank",
    "dense_rank", "lag", "lead", "array_length", "cardinality", "jsonb_build_object",
    "jsonb_agg", "to_jsonb", "row_to_json", "percentile_cont", "percentile_disc",
}

# Matched by prefix against the lower-cased function name; always wins over allow-lists.
BLOCKED_FUNCTION_PREFIXES = (
    "pg_sleep", "pg_terminate", "pg_cancel", "pg_reload", "pg_rotate", "pg_switch",
    "pg_create_", "pg_drop_", "pg_promote", "pg_advisory", "pg_read_", "pg_ls_",
    "pg_stat_file", "pg_stat_reset", "pg_logical_", "pg_replication_", "pg_file_",
    "pg_wal_replay_", "pg_backup_", "pg_import_", "pg_log_", "pg_ident_", "pg_hba_",
    "lo_", "dblink", "set_config", "nextval", "setval", "currval", "query_to_xml",
    "table_to_xml", "cursor_to_xml", "schema_to_xml", "database_to_xml", "copy",
    "binary_upgrade", "pg_notify", "txid_", "pg_current_xact", "pg_export_snapshot",
)


def _node_types(*names: str) -> tuple[type, ...]:
    return tuple(getattr(exp, n) for n in names if hasattr(exp, n))


FORBIDDEN_NODES = _node_types(
    "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterTable",
    "AlterColumn", "Command", "Set", "SetItem", "Into", "Lock", "Copy", "Transaction",
    "Commit", "Rollback", "Use", "Pragma", "Grant", "Revoke", "TruncateTable", "Analyze",
    "Kill", "Refresh", "Comment", "LoadData", "Declare", "Fetch", "Cache", "Uncache",
    "Attach", "Detach", "Describe", "Show", "Execute",
)

ALLOWED_ROOTS = _node_types("Select", "Union", "Except", "Intersect", "SetOperation")


@dataclass(frozen=True)
class SQLPolicy:
    allowed_functions: frozenset[str]
    blocked_relations: frozenset[str]

    @classmethod
    def from_config(cls, q: QueryConfig) -> "SQLPolicy":
        return cls(
            allowed_functions=frozenset(
                DEFAULT_ALLOWED_FUNCTIONS | {f.lower() for f in q.extra_allowed_functions}
            ),
            blocked_relations=frozenset(r.lower() for r in q.blocked_relations),
        )


@dataclass(frozen=True)
class ValidatedSQL:
    sql: str  # the exact text that will be executed (stripped of surrounding whitespace/semicolon)


def _function_name(node: exp.Func) -> tuple[str, bool]:
    """Return (lower-case name, is_anonymous)."""
    if isinstance(node, exp.Anonymous):
        return str(node.name).lower(), True
    return node.sql_name().lower(), False


def validate_sql(sql_text: str, policy: SQLPolicy) -> ValidatedSQL:
    text = (sql_text or "").strip()
    if not text:
        raise SQLValidationError("Empty SQL statement.")
    try:
        statements = [s for s in sqlglot.parse(text, read="postgres") if s is not None]
    except SqlglotError as exc:
        raise SQLValidationError(f"SQL could not be parsed: {str(exc).splitlines()[0]}") from exc
    if len(statements) != 1:
        raise SQLValidationError(
            f"Exactly one SQL statement is allowed (found {len(statements)})."
        )
    tree = statements[0]
    if not isinstance(tree, ALLOWED_ROOTS):
        raise SQLValidationError(
            f"Only read-only SELECT statements are allowed (got {type(tree).__name__})."
        )
    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise SQLValidationError(
                f"Prohibited SQL construct: {type(node).__name__.upper()}."
            )
    for node in tree.find_all(exp.Func):
        name, anonymous = _function_name(node)
        if name.startswith(BLOCKED_FUNCTION_PREFIXES):
            raise SQLValidationError(f"Function '{name}' is blocked by policy.")
        if anonymous and name not in policy.allowed_functions:
            raise SQLValidationError(
                f"Function '{name}' is not on the allowed function list "
                "(query.extra_allowed_functions can extend it)."
            )
    for table in tree.find_all(exp.Table):
        if table.name and table.name.lower() in policy.blocked_relations:
            raise SQLValidationError(f"Access to relation '{table.name}' is blocked by policy.")
    return ValidatedSQL(sql=text.rstrip(";").rstrip())
