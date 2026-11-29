"""Per-invocation session: resolve profile, connect, build reports, emit output."""
import logging
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
from rich.console import Console

from pgagent.cli.options import OutputFormat
from pgagent.config.loader import load_settings, resolve_profile
from pgagent.config.models import Profile, Settings
from pgagent.database.connection import TargetInfo, connect
from pgagent.logging_config import setup_logging
from pgagent.reporting.csv_report import render_csv
from pgagent.reporting.json_report import render_json
from pgagent.reporting.models import Report
from pgagent.reporting.terminal import render_terminal

log = logging.getLogger("pgagent.cli")

console = Console()
ui = Console(stderr=True)  # prompts, warnings and progress never pollute JSON/CSV on stdout


@dataclass
class Session:
    settings: Settings
    profile_name: str
    profile: Profile
    conn: psycopg.Connection
    target: TargetInfo
    started: float = field(default_factory=time.monotonic)

    def build(self, operation: str, columns: list[str], rows: list[dict], **kw) -> Report:
        return Report(
            operation=operation,
            profile=self.profile_name,
            target=self.target.as_dict(),
            columns=columns,
            rows=rows,
            duration_ms=int((time.monotonic() - self.started) * 1000),
            **kw,
        )


@contextmanager
def session(config: Path | None, profile: str | None) -> Iterator[Session]:
    settings = load_settings(config)
    setup_logging(settings.logging)
    name, prof = resolve_profile(settings, profile)
    with connect(name, prof, settings) as (conn, target):
        yield Session(settings, name, prof, conn, target)


def emit(report: Report, fmt: OutputFormat, file: Path | None) -> None:
    if fmt == OutputFormat.json:
        text = render_json(report) + "\n"
    elif fmt == OutputFormat.csv:
        text = render_csv(report)
    else:
        text = None
    if file is None:
        if text is None:
            render_terminal(report, console)
        else:
            print(text, end="")
        return
    fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        if text is None:
            render_terminal(report, Console(file=fh, width=200, force_terminal=False))
        else:
            fh.write(text)
    ui.print(f"Report written to {file}")
