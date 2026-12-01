import json
from pathlib import Path

from app.config import Settings


def test_settings_accepts_comma_separated_cors_origins(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:8080, http://127.0.0.1:5173")

    settings = Settings()

    assert settings.cors_origins == ["http://localhost:8080", "http://127.0.0.1:5173"]


def test_settings_accepts_json_list_cors_origins(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:8080", "http://127.0.0.1:5173"]')

    settings = Settings()

    assert settings.cors_origins == ["http://localhost:8080", "http://127.0.0.1:5173"]



def test_default_api_version_matches_webhdp_release():
    release = json.loads((Path(__file__).resolve().parents[2] / "version.json").read_text())
    assert Settings.model_fields["api_version"].default == release["version"]
