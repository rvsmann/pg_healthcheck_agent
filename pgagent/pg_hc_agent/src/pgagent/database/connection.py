"""Connection factory (TDD section 6). One new connection per invocation/profile."""
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

from pgagent.config.models import Profile, Settings
from pgagent.config.secrets import get_password
from pgagent.exceptions import ConnectionFailure

log = logging.getLogger("pgagent.connection")

APPLICATION_NAME = "pgagent"

IDENTITY_SQL = """
SELECT
    current_database() AS current_database,
    current_user AS current_user,
    inet_server_addr()::text AS server_addr,
    inet_server_port() AS server_port,
    version() AS version,
    current_setting('server_version') AS server_version,
    current_setting('server_version_num')::int AS server_version_num
"""


@dataclass(frozen=True)
class TargetInfo:
    profile: str
    database: str
    user: str
    server_addr: str | None
    server_port: int | None
    server_version: str
    server_version_num: int
    full_version: str

    def as_dict(self) -> dict:
        server = (
            f"{self.server_addr}:{self.server_port}"
            if self.server_addr
            else "unix-socket"
        )
        return {
            "profile": self.profile,
            "database": self.database,
            "user": self.user,
            "server": server,
            "server_version": self.server_version,
        }


def build_conninfo(profile: Profile, settings: Settings, password: str | None) -> str:
    q = settings.query
    options = (
        "-c default_transaction_read_only=on "
        f"-c statement_timeout={q.statement_timeout_ms} "
        f"-c idle_in_transaction_session_timeout={q.idle_in_transaction_timeout_ms}"
    )
    params: dict = dict(
        host=profile.host,
        port=profile.port,
        dbname=profile.database,
        user=profile.username,
        connect_timeout=profile.connect_timeout,
        application_name=APPLICATION_NAME,
        sslmode=profile.sslmode,
        options=options,
    )
    if password:
        params["password"] = password
    if profile.sslrootcert:
        params["sslrootcert"] = profile.sslrootcert
    return make_conninfo(**params)


def _first_line(exc: Exception) -> str:
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


@contextmanager
def connect(
    profile_name: str, profile: Profile, settings: Settings
) -> Iterator[tuple[psycopg.Connection, TargetInfo]]:
    password = get_password(profile_name, profile)
    conninfo = build_conninfo(profile, settings, password)
    try:
        conn = psycopg.connect(conninfo, autocommit=True, row_factory=dict_row)
    except psycopg.Error as exc:
        reason = _first_line(exc)
        log.error("connection failed profile=%s reason=%s", profile_name, reason)
        raise ConnectionFailure(
            f"Cannot connect using profile '{profile_name}': {reason}"
        ) from exc
    try:
        row = conn.execute(IDENTITY_SQL).fetchone()
        if row["current_database"] != profile.database:
            raise ConnectionFailure(
                f"Connected to database '{row['current_database']}' but profile "
                f"'{profile_name}' expects '{profile.database}'."
            )
        target = TargetInfo(
            profile=profile_name,
            database=row["current_database"],
            user=row["current_user"],
            server_addr=row["server_addr"],
            server_port=row["server_port"],
            server_version=row["server_version"],
            server_version_num=row["server_version_num"],
            full_version=row["version"],
        )
        log.info(
            "connected profile=%s database=%s user=%s version=%s",
            profile_name, target.database, target.user, target.server_version,
        )
        yield conn, target
    finally:
        conn.close()
