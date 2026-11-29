"""Explicit user approval for AI-generated SQL (TDD 11.3)."""
import hashlib
from dataclasses import dataclass

import typer
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax

from pgagent.query.validator import ValidatedSQL


def sql_digest(sql: str) -> str:
    return hashlib.sha256(sql.encode()).hexdigest()


@dataclass(frozen=True)
class Approval:
    """Bound to the exact SQL text; any modification invalidates it."""

    sql_sha256: str
    profile: str
    database: str

    def covers(self, validated: ValidatedSQL) -> bool:
        return self.sql_sha256 == sql_digest(validated.sql)


def request_approval(
    console: Console,
    validated: ValidatedSQL,
    *,
    profile: str,
    database: str,
    timeout_ms: int,
    max_rows: int,
    explanation: str = "",
) -> Approval | None:
    body = (
        f"[bold]Profile:[/bold] {profile}\n[bold]Database:[/bold] {database}\n"
        f"[bold]Statement timeout:[/bold] {timeout_ms} ms\n"
        f"[bold]Max rows returned:[/bold] {max_rows}"
    )
    console.print(Panel(body, title="AI-generated SQL: approval required", border_style="yellow"))
    console.print(Syntax(validated.sql, "sql", word_wrap=True))
    if explanation:
        console.print(f"\n[dim]Model explanation:[/dim] {explanation}")
    try:
        ok = typer.confirm("\nExecute this statement?", default=False, err=True)
    except (typer.Abort, EOFError):
        return None
    if not ok:
        return None
    return Approval(sql_digest(validated.sql), profile, database)
