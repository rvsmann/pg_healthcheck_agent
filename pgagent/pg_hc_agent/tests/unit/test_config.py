import pytest

from pgagent.config.loader import load_settings, resolve_profile
from pgagent.exceptions import ConfigError

YAML = """
default_profile: a
profiles:
  a: {host: /var/run/postgresql, username: u}
  b: {host: db.example, username: u, password_env: PW_B, sslmode: verify-full}
"""


def write(tmp_path, text=YAML):
    p = tmp_path / "p.yaml"
    p.write_text(text)
    return p


def test_default_profile(tmp_path, monkeypatch):
    monkeypatch.delenv("PGAGENT_PROFILE", raising=False)
    s = load_settings(write(tmp_path))
    assert resolve_profile(s, None)[0] == "a"
    assert resolve_profile(s, "b")[0] == "b"


def test_env_profile_and_cli_precedence(tmp_path, monkeypatch):
    s = load_settings(write(tmp_path))
    monkeypatch.setenv("PGAGENT_PROFILE", "b")
    assert resolve_profile(s, None)[0] == "b"
    assert resolve_profile(s, "a")[0] == "a"  # CLI wins


def test_unknown_profile(tmp_path):
    s = load_settings(write(tmp_path))
    with pytest.raises(ConfigError):
        resolve_profile(s, "zzz")


def test_no_default_is_error(tmp_path, monkeypatch):
    monkeypatch.delenv("PGAGENT_PROFILE", raising=False)
    s = load_settings(write(tmp_path, YAML.replace("default_profile: a\n", "")))
    with pytest.raises(ConfigError):
        resolve_profile(s, None)


def test_bad_default_and_bad_values(tmp_path):
    with pytest.raises(ConfigError):
        load_settings(write(tmp_path, YAML.replace("default_profile: a", "default_profile: nope")))
    with pytest.raises(ConfigError):
        load_settings(write(tmp_path, YAML.replace("verify-full", "bogus")))
    with pytest.raises(ConfigError):
        load_settings(write(tmp_path, YAML + "\nunknown_key: 1\n"))


def test_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("PGAGENT_OLLAMA_URL", "http://x:1")
    assert load_settings(write(tmp_path)).ollama.base_url == "http://x:1"


def test_missing_password_env(tmp_path, monkeypatch):
    from pgagent.config.secrets import get_password
    monkeypatch.delenv("PW_B", raising=False)
    s = load_settings(write(tmp_path))
    with pytest.raises(ConfigError):
        get_password("b", s.profiles["b"])
    assert get_password("a", s.profiles["a"]) is None
