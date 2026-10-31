from __future__ import annotations

import sys
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from fmo.core import config as config_module
from fmo.core.config import Environment, Settings, default_data_dir


def test_defaults_are_secure(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    assert settings.host == "127.0.0.1"
    assert settings.port == 0
    assert settings.environment is Environment.PRODUCTION
    assert settings.api_token is None
    assert "testserver" not in settings.allowed_hosts


def test_derived_paths(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    assert settings.log_dir == tmp_path / "logs"
    assert settings.reports_dir == tmp_path / "reports"
    assert settings.database_path == tmp_path / "data" / "fmo.sqlite3"
    assert (
        settings.effective_database_url
        == f"sqlite:///{(tmp_path / 'data' / 'fmo.sqlite3').as_posix()}"
    )


def test_explicit_database_url_wins(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, database_url="sqlite://")
    assert settings.effective_database_url == "sqlite://"


def test_ensure_directories(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "x")
    settings.ensure_directories()
    assert settings.log_dir.is_dir()
    assert settings.reports_dir.is_dir()
    assert settings.database_path.parent.is_dir()


def test_environment_variables(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FMO_LOG_LEVEL", "debug")
    monkeypatch.setenv("FMO_PORT", "8765")
    monkeypatch.setenv("FMO_ALLOWED_HOSTS", "a.local, b.local")
    monkeypatch.setenv("FMO_DATA_DIR", str(tmp_path))
    settings = Settings()
    assert settings.log_level == "DEBUG"
    assert settings.port == 8765
    assert settings.allowed_hosts == ["a.local", "b.local"]
    assert settings.data_dir == tmp_path


def test_short_token_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="mindestens 32 Zeichen"):
        Settings(data_dir=tmp_path, api_token=SecretStr("short"))


def test_invalid_port_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        Settings(data_dir=tmp_path, port=70000)


def test_console_json_default_depends_on_environment(tmp_path: Path) -> None:
    assert Settings(data_dir=tmp_path).console_logs_as_json is True
    assert (
        Settings(data_dir=tmp_path, environment=Environment.DEVELOPMENT).console_logs_as_json
        is False
    )
    assert Settings(data_dir=tmp_path, log_json_console=False).console_logs_as_json is False


def test_settings_are_immutable(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    with pytest.raises(ValidationError):
        settings.port = 1  # type: ignore[misc]


@pytest.mark.parametrize(
    ("platform", "env", "expected_suffix"),
    [
        ("win32", {"LOCALAPPDATA": "C:/Users/x/AppData/Local"}, "FritzMeshOptimizer"),
        ("linux", {"XDG_DATA_HOME": "/xdg"}, "fritz-mesh-optimizer"),
        ("darwin", {}, "fritz-mesh-optimizer"),
    ],
)
def test_default_data_dir_per_platform(
    monkeypatch: pytest.MonkeyPatch, platform: str, env: dict[str, str], expected_suffix: str
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    for key in ("LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    path = default_data_dir()
    assert path.name == expected_suffix
    if "LOCALAPPDATA" in env:
        assert path.parent == Path(env["LOCALAPPDATA"])
    if "XDG_DATA_HOME" in env:
        assert path.parent == Path("/xdg")
    if platform == "darwin":
        assert "Application Support" in path.parts


def test_get_settings_is_cached() -> None:
    config_module.get_settings.cache_clear()
    try:
        assert config_module.get_settings() is config_module.get_settings()
    finally:
        config_module.get_settings.cache_clear()
