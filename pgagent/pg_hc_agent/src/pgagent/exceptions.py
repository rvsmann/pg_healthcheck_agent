"""Application exceptions mapped to the exit codes defined in TDD section 13.3."""
from enum import IntEnum


class ExitCode(IntEnum):
    OK = 0
    GENERAL = 1
    CONFIG = 2
    CONNECTION = 3
    VALIDATION = 4
    EXECUTION = 5
    AI = 6
    CRITICAL_FINDINGS = 7


class PgAgentError(Exception):
    exit_code: ExitCode = ExitCode.GENERAL


class ConfigError(PgAgentError):
    exit_code = ExitCode.CONFIG


class ConnectionFailure(PgAgentError):
    exit_code = ExitCode.CONNECTION


class SQLValidationError(PgAgentError):
    exit_code = ExitCode.VALIDATION


class ApprovalError(SQLValidationError):
    """SQL was not approved, or changed after approval."""


class QueryExecutionError(PgAgentError):
    exit_code = ExitCode.EXECUTION


class AIServiceError(PgAgentError):
    exit_code = ExitCode.AI
