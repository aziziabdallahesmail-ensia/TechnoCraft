import re
import sys

import pytest

from technocraft_backend.cli import main
from technocraft_backend.config import Settings, UserError
from technocraft_backend.connector import configuration
from technocraft_backend.preprocessing import RAW_FIELDS


def test_missing_configuration_has_safe_actionable_error(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(UserError, match="DATABASE_URL is required"):
        Settings.from_env()


def test_cli_does_not_echo_third_party_error_details(monkeypatch, capsys):
    def bad_config():
        raise ValueError("secret-database-password-in-third-party-error")

    monkeypatch.setattr(Settings, "from_env", bad_config)
    monkeypatch.setattr(sys, "argv", ["technocraft", "preflight"])
    assert main() == 1
    output = capsys.readouterr().err
    assert "ValueError" in output
    assert "secret-database-password" not in output


def test_optional_connection_strings_default_to_local_runtime(monkeypatch):
    dsn = "postgresql://postgres:local-test@127.0.0.1:55432/technocraft?sslmode=disable"
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setenv("API_TOKEN", "private-local-test-token")
    for name in ("SETUP_DATABASE_URL", "CDC_DATABASE_URL", "API_DATABASE_URL"):
        monkeypatch.setenv(name, "")
    settings = Settings.from_env()
    assert settings.database_url == settings.setup_database_url == settings.cdc_database_url == dsn
    assert settings.api_database_url == dsn


@pytest.mark.parametrize("value", ["0", "29", "3601", "invalid"])
def test_profiling_interval_has_safe_bounds(monkeypatch, value):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/technocraft_test")
    monkeypatch.setenv("API_TOKEN", "private-local-test-token")
    monkeypatch.setenv("PROFILING_INTERVAL_SECONDS", value)
    with pytest.raises(UserError, match="PROFILING_INTERVAL_SECONDS"):
        Settings.from_env()


def test_snapshot_projection_excludes_generated_day_but_preserves_pipeline_inputs():
    settings = Settings(
        database_url="postgresql://localhost/technocraft_test",
        api_token="private-local-test-token",
    )
    excluded = configuration(settings)["column.exclude.list"]
    prefix = "public.training_transactions."
    assert re.fullmatch(excluded, prefix + "transaction_day")
    for field in (*RAW_FIELDS, "id", "source_split", "ingested_at"):
        assert not re.fullmatch(excluded, prefix + field)
