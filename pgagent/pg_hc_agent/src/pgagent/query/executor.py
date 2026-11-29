"""Read-only query execution (TDD 10.3, 10.5, 10.6)."""
import logging
import time
from dataclasses import dataclass, field

import psycopg
from psycopg.errors import QueryCanceled
from psycopg.rows import tuple_row

from pgagent.exceptions import ApprovalError, QueryExecutionError
from pgagent.query.approval import Approval
from pgagent.query.validator import ValidatedSQL

log = logging.getLogger("pgagent.executor")


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[dict]
    row_count: int
    truncated: bool
    duration_ms: int
    max_rows: int
    timeout_ms: int
    notes: list[str] = field(default_factory=list)


def _unique(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for n in names:
        seen[n] = seen.get(n, 0) + 1
        out.append(n if seen[n] == 1 else f"{n}_{seen[n]}")
    return out


def execute(
    conn: psycopg.Connection,
    validated: ValidatedSQL,
    *,
    timeout_ms: int,
    max_rows: int,
    approval: Approval | None = None,
    require_approval: bool = False,
) -> QueryResult:
    """Run validated SQL in a READ ONLY transaction.

    A server-side cursor is used so at most max_rows+1 rows are transferred to the
    client without rewriting the user's SQL (no silent LIMIT).
    """
    if require_approval and (approval is None or not approval.covers(validated)):
        raise ApprovalError("SQL was not approved, or was modified after approval; not executed.")
    start = time.monotonic()
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SELECT set_config('statement_timeout', %s, true)", (str(timeout_ms),))
            with conn.cursor(name="pgagent_q", row_factory=tuple_row) as cur:
                cur.execute(validated.sql)  # no params: '%' in SQL is passed through untouched
                names = _unique([d.name for d in (cur.description or [])])
                fetched = cur.fetchmany(max_rows + 1)
    except QueryCanceled as exc:
        raise QueryExecutionError(f"Statement exceeded the {timeout_ms} ms timeout.") from exc
    except psycopg.Error as exc:
        msg = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        raise QueryExecutionError(f"Query failed: {msg}") from exc
    truncated = len(fetched) > max_rows
    fetched = fetched[:max_rows]
    rows = [dict(zip(names, r)) for r in fetched]
    elapsed = int((time.monotonic() - start) * 1000)
    notes = []
    if truncated:
        notes.append(
            f"Output truncated to {max_rows} rows. The database may have done more work "
            "than the rows returned."
        )
    log.info("query executed rows=%d truncated=%s ms=%d", len(rows), truncated, elapsed)
    return QueryResult(names, rows, len(rows), truncated, elapsed, max_rows, timeout_ms, notes)
