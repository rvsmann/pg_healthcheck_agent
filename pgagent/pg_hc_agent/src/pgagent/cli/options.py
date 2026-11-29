from enum import Enum
from pathlib import Path
from typing import Annotated, Optional

import typer


class OutputFormat(str, Enum):
    table = "table"
    json = "json"
    csv = "csv"


ConfigOpt = Annotated[
    Optional[Path],
    typer.Option("--config", "-c", help="Profiles YAML file (default search path or $PGAGENT_CONFIG)."),
]
ProfileOpt = Annotated[
    Optional[str],
    typer.Option("--profile", "-p", help="Connection profile to use (or $PGAGENT_PROFILE, else default_profile)."),
]
OutputOpt = Annotated[
    OutputFormat,
    typer.Option("--output", "-o", case_sensitive=False, help="Output format."),
]
FileOpt = Annotated[
    Optional[Path],
    typer.Option("--file", "-f", help="Write the report to this file (mode 0600) instead of stdout."),
]
