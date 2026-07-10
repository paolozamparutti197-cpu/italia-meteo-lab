from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    """Configurazione caricata da YAML con percorsi risolti rispetto al repository."""

    root: Path
    values: dict[str, Any]
    config_path: Path

    def section(self, name: str) -> dict[str, Any]:
        value = self.values.get(name, {})
        return value if isinstance(value, dict) else {}

    def path(self, key: str) -> Path:
        value = self.section("paths").get(key)
        if not value:
            raise KeyError(f"Percorso non configurato: paths.{key}")
        candidate = Path(str(value))
        return candidate if candidate.is_absolute() else (self.root / candidate).resolve()

    @property
    def timezone(self) -> str:
        return str(self.section("project").get("timezone", "Europe/Rome"))


def load_settings(config_path: str | Path | None = None) -> Settings:
    load_dotenv()
    raw_path = Path(config_path or os.getenv("IML_CONFIG", "config/default.yaml"))
    if not raw_path.is_absolute():
        cwd_candidate = (Path.cwd() / raw_path).resolve()
        package_root = Path(__file__).resolve().parents[2]
        raw_path = cwd_candidate if cwd_candidate.exists() else package_root / raw_path
    raw_path = raw_path.resolve()
    if not raw_path.exists():
        raise FileNotFoundError(f"Configurazione non trovata: {raw_path}")
    with raw_path.open("r", encoding="utf-8") as handle:
        values = yaml.safe_load(handle) or {}
    root = raw_path.parent.parent if raw_path.parent.name == "config" else raw_path.parent
    return Settings(root=root.resolve(), values=values, config_path=raw_path)


def ensure_directories(settings: Settings) -> None:
    for key in ("raw", "processed", "validated", "exports", "logs"):
        settings.path(key).mkdir(parents=True, exist_ok=True)
    settings.path("database").parent.mkdir(parents=True, exist_ok=True)

