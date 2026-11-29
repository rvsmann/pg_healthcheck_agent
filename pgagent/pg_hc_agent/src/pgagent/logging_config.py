"""Logging setup. Credentials are redacted defensively; results are never logged."""
import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from pgagent.config.models import LoggingConfig

_REDACT = re.compile(r"(?i)(password|token|secret)(\s*[=:]\s*)\S+")


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _REDACT.sub(r"\1\2***", str(record.getMessage()))
        record.args = ()
        return True


def setup_logging(cfg: LoggingConfig) -> None:
    root = logging.getLogger("pgagent")
    if root.handlers:
        return
    root.setLevel(cfg.level)
    root.propagate = False
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    handler: logging.Handler
    try:
        directory = Path(cfg.directory)
        directory.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            directory / "pgagent.log", maxBytes=10_000_000, backupCount=5
        )
    except OSError as exc:
        print(
            f"warning: cannot write logs to {cfg.directory} ({exc.strerror}); "
            "logging to stderr at WARNING level",
            file=sys.stderr,
        )
        handler = logging.StreamHandler(sys.stderr)
        handler.setLevel(logging.WARNING)
    handler.setFormatter(fmt)
    handler.addFilter(RedactFilter())
    root.addHandler(handler)
