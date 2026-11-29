"""CLI controller (TDD 4.1). No SQL or prompt logic lives here."""
import functools
import logging
import os
import time
from typing import Annotated, Optional

import typer
from rich import box
from rich.table import Table

from pgagent import __version__
from pgagent.ai.ollama_client import OllamaClient
from pgagent.ai.orchestrator import AIOrchestrator
from pgagent.cli.options import ConfigOpt, FileOpt, OutputFormat, OutputOpt, ProfileOpt
from pgagent.cli.session import console, emit, session, ui
from pgagent.config.loader import load_settings
from pgagent.database import inventory as inv
from pgagent.exceptions import (
    AIServiceError, ConfigError, ExitCode, PgAgentError, QueryExecutionError,
)
from pgagent.health.checks import CHECKS, HealthContext
from pgagent.health.engine import run_checks, summarize
from pgagent.query.approval import request_approval
from pgagent.query.executor import execute
from pgagent.query.validator import SQLPolicy, validate_sql
from pgagent.reporting.formatting import human_bytes, human_int
from pgagent.reporting.models import Report

log = logging.getLogger("pgagent.cli")

app = typer.Typer(
    name="pgagent",
    help="PostgreSQL health check CLI agent with AI-assisted diagnostics. "
    "Each invocation targets exactly one connection profile.",
    no_args_is_help=True,
    add_completion=False,
)


def guarded(fn):
    """Map application errors to the documented exit codes."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except typer.Exit:
            raise
        except PgAgentError as exc:
            log.error("%s: %s", type(exc).__name__, exc)
            ui.print(f"[red]Error:[/red] {exc}", markup=True, highlight=False)
            raise typer.Exit(int(exc.exit_code))
        except KeyboardInterrupt:
            ui.print("Cancelled.")
            raise typer.Exit(130)
        except Exception as exc:  # noqa: BLE001
            log.exception("unexpected error")
            ui.print(f"[red]Unexpected error:[/red] {type(exc).__name__}. See the log for details.")
            raise typer.Exit(int(ExitCode.GENERAL))

    return wrapper


# --------------------------------------------------------------------------- profiles
@app.command()
@guarded
def profiles(config: ConfigOpt = None, output: OutputOpt = OutputFormat.table, file: FileOpt = None):
    """List configured connection profiles (no secrets are shown)."""
    t0 = time.monotonic()
    settings = load_settings(config)
    rows = [
        {
            "profile": n,
            "default": n == settings.default_profile,
            "host": p.host,
            "port": p.port,
            "database": p.database,
            "username": p.username,
            "sslmode": p.sslmode,
            "password_env_set": (None if not p.password_env else p.password_env in os.environ),
        }
        for n, p in settings.profiles.items()
    ]
    cols = list(rows[0]) if rows else ["profile"]
    emit(Report("profiles", "-", {}, cols, rows, title="Connection profiles",
                duration_ms=int((time.monotonic() - t0) * 1000)), output, file)


# --------------------------------------------------------------------------- version
@app.command()
@guarded
def version(config: ConfigOpt = None, profile: ProfileOpt = None,
            output: OutputOpt = OutputFormat.table, file: FileOpt = None):
    """Show the PostgreSQL server version of the selected target."""
    with session(config, profile) as s:
        v = inv.get_version(s.conn)
        row = {
            "server_version": v.server_version, "major": v.major_label, "minor": v.minor,
            "version_num": v.version_num, "agent_version": __version__,
        }
        report = s.build("version", list(row), [row], title="PostgreSQL version",
                         notes=[s.target.full_version])
    emit(report, output, file)


# --------------------------------------------------------------------------- databases
@app.command()
@guarded
def databases(config: ConfigOpt = None, profile: ProfileOpt = None,
              output: OutputOpt = OutputFormat.table, file: FileOpt = None):
    """List databases visible to the connected role."""
    with session(config, profile) as s:
        rows = inv.list_databases(s.conn)
        cols = ["database_name", "owner", "encoding", "collation", "is_template",
                "allow_connections", "database_size_bytes"]
        report = s.build(
            "databases", cols, rows, title="Databases",
            summary={
                "total": len(rows),
                "connectable": sum(1 for r in rows if r["allow_connections"] and not r["is_template"]),
                "templates": sum(1 for r in rows if r["is_template"]),
            },
            formatters={"database_size_bytes": human_bytes},
        )
    emit(report, output, file)


# --------------------------------------------------------------------------- schemas
@app.command()
@guarded
def schemas(include_system: Annotated[bool, typer.Option("--include-system", help="Include system schemas.")] = False,
            config: ConfigOpt = None, profile: ProfileOpt = None,
            output: OutputOpt = OutputFormat.table, file: FileOpt = None):
    """List schemas in the target database."""
    with session(config, profile) as s:
        rows = inv.list_schemas(s.conn, include_system)
        report = s.build("schemas", ["schema_name", "owner", "relation_count"], rows,
                         title="Schemas", summary={"total": len(rows)})
    emit(report, output, file)


# --------------------------------------------------------------------------- tables
@app.command()
@guarded
def tables(schema: Annotated[Optional[str], typer.Option("--schema", "-s", help="Only this schema.")] = None,
           include_system: Annotated[bool, typer.Option("--include-system")] = False,
           include_partitions: Annotated[bool, typer.Option("--include-partitions", help="Also list child partitions (sizes then overlap with their parent).")] = False,
           config: ConfigOpt = None, profile: ProfileOpt = None,
           output: OutputOpt = OutputFormat.table, file: FileOpt = None):
    """List tables with ESTIMATED row counts, sizes and maintenance timestamps."""
    with session(config, profile) as s:
        raw = inv.list_tables(s.conn, schema=schema, include_system=include_system,
                              include_partitions=include_partitions)
        rows = [
            {
                "schema": r["schema_name"], "table": r["table_name"], "type": r["relation_type"],
                "estimated_rows": r["estimated_rows"], "total_bytes": r["total_bytes"],
                "index_bytes": r["index_bytes"],
                "last_analyze": inv.latest(r["last_analyze"], r["last_autoanalyze"]),
                "last_vacuum": inv.latest(r["last_vacuum"], r["last_autovacuum"]),
            }
            for r in raw
        ]
        cols = ["schema", "table", "type", "estimated_rows", "total_bytes", "index_bytes",
                "last_analyze", "last_vacuum"]
        report = s.build(
            "tables", cols, rows, title="Tables (row counts are estimates, not exact)",
            summary={"tables": len(rows), "total_bytes": sum(r["total_bytes"] or 0 for r in rows)},
            formatters={"estimated_rows": human_int, "total_bytes": human_bytes, "index_bytes": human_bytes},
        )
    emit(report, output, file)


# --------------------------------------------------------------------------- count
@app.command()
@guarded
def count(tables: Annotated[list[str], typer.Argument(help="One or more tables as schema.table (schema defaults to public).")],
          yes: Annotated[bool, typer.Option("--yes", "-y", help="Skip the large-table confirmation.")] = False,
          config: ConfigOpt = None, profile: ProfileOpt = None,
          output: OutputOpt = OutputFormat.table, file: FileOpt = None):
    """Exact COUNT(*) for explicitly selected tables (read-only, with timeout)."""
    with session(config, profile) as s:
        q = s.settings.query
        rows, errors = [], []
        for t in tables:
            schema, name = inv.split_table_name(t)
            qualified = f"{schema}.{name}"
            info = inv.find_table(s.conn, schema, name)
            if info is None:
                rows.append({"table": qualified, "exact_rows": None, "estimated_rows": None, "status": "not found"})
                errors.append(f"{qualified}: table not found")
                continue
            est = info["estimated_rows"]
            if est and est >= q.large_table_warning_rows and not yes:
                ui.print(f"[yellow]{qualified} has an estimated {est:,} rows. "
                         f"Exact count timeout: {q.max_exact_count_timeout_ms} ms.[/yellow]")
                if not typer.confirm("Run the exact count?", default=False, err=True):
                    rows.append({"table": qualified, "exact_rows": None, "estimated_rows": est, "status": "skipped"})
                    continue
            try:
                n = inv.exact_count(s.conn, schema, name, q.max_exact_count_timeout_ms)
                rows.append({"table": qualified, "exact_rows": n, "estimated_rows": est, "status": "ok"})
            except QueryExecutionError as exc:
                rows.append({"table": qualified, "exact_rows": None, "estimated_rows": est, "status": "error"})
                errors.append(str(exc))
        report = s.build("count", ["table", "exact_rows", "estimated_rows", "status"], rows,
                         title="Exact record counts", errors=errors,
                         formatters={"exact_rows": human_int, "estimated_rows": human_int})
    emit(report, output, file)
    if errors:
        raise typer.Exit(int(ExitCode.EXECUTION))


# --------------------------------------------------------------------------- health
@app.command()
@guarded
def health(check: Annotated[Optional[list[str]], typer.Option("--check", help=f"Run only this check (repeatable). Choices: {', '.join(CHECKS)}")] = None,
           explain: Annotated[bool, typer.Option("--explain", help="Ask the Ollama model for a diagnostic summary (optional; failure never affects the health result).")] = False,
           config: ConfigOpt = None, profile: ProfileOpt = None,
           output: OutputOpt = OutputFormat.table, file: FileOpt = None):
    """Run DBA health checks. Exit code 7 if any check is CRITICAL."""
    if check:
        unknown = [c for c in check if c not in CHECKS]
        if unknown:
            raise ConfigError(f"Unknown check(s): {', '.join(unknown)}. Choices: {', '.join(CHECKS)}")
    with session(config, profile) as s:
        v = inv.get_version(s.conn)
        ctx = HealthContext(v.version_num, v.major, v.server_version)
        results = run_checks(s.conn, s.settings.health, ctx, check)
        counts = summarize(results)
        rows = [r.model_dump(mode="json") for r in results]
        notes = [f"[{r.check_name}] {r.recommended_action}" for r in results if r.recommended_action]
        warnings: list[str] = []
        summary: dict = dict(counts)
        if explain:
            orch = AIOrchestrator(s.settings, s.conn, s.target)
            try:
                text = orch.explain_health(results)
                summary["ai_explanation"] = text
                notes.append("\nAI diagnostic summary:\n" + text)
            except AIServiceError as exc:
                warnings.append(f"AI explanation unavailable: {exc}")
            finally:
                orch.close()
        cols = ["check_name", "status", "severity", "observed_value", "threshold",
                "critical_threshold", "unit", "message"]
        report = s.build("health", cols, rows, title="Health checks", summary=summary,
                         notes=notes, warnings=warnings,
                         terminal_columns=["check_name", "status", "observed_value", "unit", "message"])
    emit(report, output, file)
    if counts["CRITICAL"]:
        raise typer.Exit(int(ExitCode.CRITICAL_FINDINGS))


# --------------------------------------------------------------------------- query
@app.command()
@guarded
def query(sql: Annotated[str, typer.Argument(help="A single read-only SELECT statement.")],
          max_rows: Annotated[Optional[int], typer.Option("--max-rows", min=1, help="Override query.max_rows.")] = None,
          timeout_ms: Annotated[Optional[int], typer.Option("--timeout-ms", min=100, help="Override query.statement_timeout_ms.")] = None,
          config: ConfigOpt = None, profile: ProfileOpt = None,
          output: OutputOpt = OutputFormat.table, file: FileOpt = None):
    """Validate and run a manual read-only SQL statement."""
    with session(config, profile) as s:
        q = s.settings.query
        validated = validate_sql(sql, SQLPolicy.from_config(q))
        result = execute(s.conn, validated, timeout_ms=timeout_ms or q.statement_timeout_ms,
                         max_rows=max_rows or q.max_rows)
        report = s.build(
            "query", result.columns, result.rows, title="Query result", notes=result.notes,
            summary={"sql": validated.sql, "row_count": result.row_count,
                     "truncated": result.truncated, "timeout_ms": result.timeout_ms,
                     "max_rows": result.max_rows, "query_duration_ms": result.duration_ms},
        )
    emit(report, output, file)


# --------------------------------------------------------------------------- ask (AI)
@app.command()
@guarded
def ask(question: Annotated[str, typer.Argument(help="Natural-language request, e.g. 'largest 10 tables'.")],
        schema: Annotated[Optional[list[str]], typer.Option("--schema", "-s", help="Limit schema metadata sent to the model (repeatable).")] = None,
        config: ConfigOpt = None, profile: ProfileOpt = None,
        output: OutputOpt = OutputFormat.table, file: FileOpt = None):
    """Generate SQL with Ollama, show it, and run it ONLY after you approve."""
    with session(config, profile) as s:
        q = s.settings.query
        orch = AIOrchestrator(s.settings, s.conn, s.target)
        try:
            proposal, validated, warnings = orch.propose_sql(question, schema)
        finally:
            orch.close()
        approval = request_approval(
            ui, validated, profile=s.profile_name, database=s.target.database,
            timeout_ms=q.statement_timeout_ms, max_rows=q.max_rows,
            explanation=proposal.explanation,
        )
        if approval is None:
            ui.print("[yellow]Rejected. Nothing was executed.[/yellow]")
            raise typer.Exit(int(ExitCode.OK))
        result = execute(s.conn, validated, timeout_ms=q.statement_timeout_ms,
                         max_rows=q.max_rows, approval=approval, require_approval=True)
        report = s.build(
            "ask", result.columns, result.rows, title="Query result (AI-generated, approved)",
            notes=result.notes, warnings=warnings,
            summary={"question": question, "sql": validated.sql, "row_count": result.row_count,
                     "truncated": result.truncated, "model": s.settings.ollama.model,
                     "assumptions": proposal.assumptions},
        )
    emit(report, output, file)


# --------------------------------------------------------------------------- ai-check
@app.command("ai-check")
@guarded
def ai_check(config: ConfigOpt = None):
    """Check connectivity to the Ollama server and that the model is available."""
    settings = load_settings(config)
    client = OllamaClient(settings.ollama)
    try:
        models = client.list_models()
    finally:
        client.close()
    wanted = settings.ollama.model
    present = any(m == wanted or m.split(":")[0] == wanted for m in models)
    table = Table(box=box.SIMPLE_HEAVY)
    for c in ("base_url", "model", "reachable", "model_available"):
        table.add_column(c)
    table.add_row(settings.ollama.base_url, wanted, "yes", "yes" if present else "NO")
    console.print(table)
    if not present:
        raise AIServiceError(f"Model '{wanted}' is not available on the server (try: ollama pull {wanted}).")


@app.callback()
def _root(show_version: Annotated[bool, typer.Option("--version", help="Show agent version and exit.", is_eager=True)] = False):
    if show_version:
        console.print(f"pgagent {__version__}")
        raise typer.Exit()
