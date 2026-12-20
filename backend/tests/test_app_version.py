# Copyright (c) 2026 Hadi Jannatabadi <h.jannatabadi@iat.rwth-aachen.de>
# SPDX-License-Identifier: MPL-2.0
"""The running service reports the version in the repository's VERSION file."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app import __version__

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_runtime_version_matches_version_file():
    assert __version__ == (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()


def test_health_and_openapi_report_the_runtime_version():
    client = TestClient(app)
    assert client.get("/health").json()["version"] == __version__
    assert app.version == __version__
