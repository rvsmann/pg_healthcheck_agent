"""Pydantic configuration models (TDD sections 5 and 12)."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_BLOCKED_RELATIONS = [
    "pg_authid",
    "pg_shadow",
    "pg_user_mappings",
    "pg_largeobject",
    "pg_largeobject_metadata",
    "pg_file_settings",
    "pg_hba_file_rules",
    "pg_ident_file_mappings",
    "pg_config",
    "pg_subscription",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Profile(_Strict):
    host: str
    port: int = Field(5432, ge=1, le=65535)
    database: str = "postgres"
    username: str
    password_env: str | None = None
    sslmode: Literal[
        "disable", "allow", "prefer", "require", "verify-ca", "verify-full"
    ] = "prefer"
    sslrootcert: str | None = None
    connect_timeout: int = Field(5, ge=1, le=300)


class OllamaConfig(_Strict):
    base_url: str = "http://localhost:11434"
    model: str = "llama3.1"
    connect_timeout: float = Field(5, gt=0)
    read_timeout: float = Field(120, gt=0)
    token_env: str | None = None


class QueryConfig(_Strict):
    statement_timeout_ms: int = Field(10_000, ge=100)
    max_rows: int = Field(1000, ge=1, le=1_000_000)
    max_exact_count_timeout_ms: int = Field(30_000, ge=100)
    idle_in_transaction_timeout_ms: int = Field(30_000, ge=1000)
    large_table_warning_rows: int = Field(10_000_000, ge=0)
    extra_allowed_functions: list[str] = []
    blocked_relations: list[str] = DEFAULT_BLOCKED_RELATIONS


class HealthConfig(_Strict):
    connection_warning_pct: float = 80
    connection_critical_pct: float = 90
    long_query_warning_s: float = 300
    long_query_critical_s: float = 1800
    blocked_warning_s: float = 30
    blocked_critical_s: float = 300
    idle_in_tx_warning_s: float = 300
    idle_in_tx_critical_s: float = 1800
    dead_tuple_min_count: int = 10_000
    dead_tuple_warning_pct: float = 20
    dead_tuple_critical_pct: float = 50
    stale_stats_min_modifications: int = 1000
    stale_stats_ratio: float = 0.2
    replication_lag_warning_s: float = 60
    replication_lag_critical_s: float = 300
    database_size_warning_gb: float = 500
    database_size_critical_gb: float = 1000
    supported_major_versions: list[int] = [15, 16, 17, 18]


class LoggingConfig(_Strict):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    directory: str = "/var/log/pgagent"


class Settings(_Strict):
    default_profile: str | None = None
    profiles: dict[str, Profile] = {}
    ollama: OllamaConfig = OllamaConfig()
    query: QueryConfig = QueryConfig()
    health: HealthConfig = HealthConfig()
    logging: LoggingConfig = LoggingConfig()

    @model_validator(mode="after")
    def _check_default(self) -> "Settings":
        if self.default_profile and self.default_profile not in self.profiles:
            raise ValueError(
                f"default_profile '{self.default_profile}' is not defined in profiles"
            )
        return self
