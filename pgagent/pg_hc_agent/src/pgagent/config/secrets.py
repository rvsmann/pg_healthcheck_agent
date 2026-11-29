"""Secrets come from environment variables only (TDD 12.2)."""
import os

from pgagent.config.models import Profile
from pgagent.exceptions import ConfigError


def get_password(profile_name: str, profile: Profile) -> str | None:
    if not profile.password_env:
        return None  # e.g. peer / trust authentication over a Unix socket
    value = os.environ.get(profile.password_env)
    if not value:
        raise ConfigError(
            f"Profile '{profile_name}' needs environment variable "
            f"{profile.password_env}, but it is not set."
        )
    return value


def get_ollama_token(token_env: str | None) -> str | None:
    if not token_env:
        return None
    value = os.environ.get(token_env)
    if not value:
        raise ConfigError(f"Ollama token environment variable {token_env} is not set.")
    return value
