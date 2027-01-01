"""Shared test setup."""

import pytest


@pytest.fixture(autouse=True)
def log_dir(tmp_path_factory, monkeypatch):
    """Keep test entries out of the real activity log."""
    folder = tmp_path_factory.mktemp("logs")
    monkeypatch.setenv("LOG_DIR", str(folder))
    return folder
