"""Configuration loading. Precedence: CLI > environment > file > defaults (TDD 12.3)."""
import os
from pathlib import Path

import yaml
from pydantic import ValidationError

from pgagent.config.models import Profile, Settings
from pgagent.exceptions import ConfigError

SEARCH_PATHS = [
    Path("config/profiles.yaml"),
    Path.home() / ".config" / "pgagent" / "profiles.yaml",
    Path("/etc/pgagent/profiles.yaml"),
]


def find_config_path(explicit: Path | None = None) -> Path:
    candidate = explicit or (
        Path(os.environ["PGAGENT_CONFIG"]) if os.environ.get("PGAGENT_CONFIG") else None
    )
    if candidate:
        if not candidate.is_file():
            raise ConfigError(f"Configuration file not found: {candidate}")
        return candidate
    for path in SEARCH_PATHS:
        if path.is_file():
            return path
    searched = ", ".join(str(p) for p in SEARCH_PATHS)
    raise ConfigError(
        f"No configuration file found (searched: {searched}). "
        "Use --config or set PGAGENT_CONFIG."
    )


def _apply_env_overrides(raw: dict) -> dict:
    env = os.environ
    if env.get("PGAGENT_OLLAMA_URL"):
        raw.setdefault("ollama", {})["base_url"] = env["PGAGENT_OLLAMA_URL"]
    if env.get("PGAGENT_OLLAMA_MODEL"):
        raw.setdefault("ollama", {})["model"] = env["PGAGENT_OLLAMA_MODEL"]
    if env.get("PGAGENT_LOG_LEVEL"):
        raw.setdefault("logging", {})["level"] = env["PGAGENT_LOG_LEVEL"].upper()
    if env.get("PGAGENT_LOG_DIR"):
        raw.setdefault("logging", {})["directory"] = env["PGAGENT_LOG_DIR"]
    return raw


def load_settings(path: Path | None = None) -> Settings:
    cfg_path = find_config_path(path)
    try:
        raw = yaml.safe_load(cfg_path.read_text()) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"Cannot read {cfg_path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{cfg_path}: top level must be a mapping")
    try:
        return Settings.model_validate(_apply_env_overrides(raw))
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()
        )
        raise ConfigError(f"Invalid configuration in {cfg_path}: {details}") from exc


def resolve_profile(settings: Settings, requested: str | None) -> tuple[str, Profile]:
    name = requested or os.environ.get("PGAGENT_PROFILE") or settings.default_profile
    if not name:
        raise ConfigError(
            "No profile selected and no default_profile configured. Use --profile."
        )
    if name not in settings.profiles:
        available = ", ".join(sorted(settings.profiles)) or "(none)"
        raise ConfigError(f"Unknown profile '{name}'. Available profiles: {available}")
    return name, settings.profiles[name]
