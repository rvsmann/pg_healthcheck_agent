from datetime import datetime

from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from pgagent.reporting.models import Report

STATUS_STYLE = {"PASS": "green", "WARNING": "yellow", "CRITICAL": "bold red", "UNKNOWN": "cyan"}


def _cell(report: Report, col: str, value) -> Text:
    fmt = report.formatters.get(col)
    if fmt is not None:
        text = fmt(value)
    elif value is None:
        text = "-"
    elif isinstance(value, bool):
        text = "yes" if value else "no"
    elif isinstance(value, datetime):
        text = value.strftime("%Y-%m-%d %H:%M:%S")
    elif isinstance(value, float):
        text = f"{value:,.2f}".rstrip("0").rstrip(".")
    else:
        text = str(value)
    style = STATUS_STYLE.get(text) if col == "status" else None
    return Text(text, style=style or "")  # Text() => no markup interpretation of data


def render_terminal(report: Report, console: Console) -> None:
    t = report.target
    if t:
        console.print(
            f"[bold]Profile:[/bold] {t.get('profile')}  [bold]Database:[/bold] {t.get('database')}  "
            f"[bold]User:[/bold] {t.get('user')}  [bold]Server:[/bold] {t.get('server')}  "
            f"[bold]PostgreSQL:[/bold] {t.get('server_version')}"
        )
    console.print(f"[bold]Operation:[/bold] {report.operation}")
    columns = report.terminal_columns or report.columns
    if report.rows and columns:
        table = Table(title=report.title, box=box.SIMPLE_HEAVY, header_style="bold", title_justify="left")
        for col in columns:
            right = isinstance(report.rows[0].get(col), (int, float)) and not isinstance(report.rows[0].get(col), bool)
            table.add_column(col, justify="right" if right else "left", overflow="fold")
        for row in report.rows:
            table.add_row(*[_cell(report, c, row.get(c)) for c in columns])
        console.print(table)
    elif report.title:
        console.print(report.title)
    if report.summary:
        console.print(
            "[bold]Summary:[/bold] "
            + ", ".join(f"{k}={v}" for k, v in report.summary.items() if not isinstance(v, (dict, list)) and k != "ai_explanation")
        )
    for n in report.notes:
        console.print(Text(n))
    for w in report.warnings:
        console.print(Text(f"warning: {w}", style="yellow"))
    for e in report.errors:
        console.print(Text(f"error: {e}", style="red"))
    console.print(f"[dim]Completed in {report.duration_ms} ms[/dim]")
