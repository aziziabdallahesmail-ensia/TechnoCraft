import sys

import pytest

from technocraft_backend.cli import main
from technocraft_backend.config import Settings, UserError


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
