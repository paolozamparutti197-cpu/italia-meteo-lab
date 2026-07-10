from __future__ import annotations

import argparse
import json

from .climatology import calculate_climatologies
from .config import ensure_directories, load_settings
from .dashboard import build_dashboard
from .database import Database
from .detection import detect_events
from .export import export_all
from .github_sync import sync_github
from .ingestion import update_sources
from .logging_config import configure_logging
from .quality_control import validate_observations
from .statistics import build_summaries
from .visualization import export_charts


COMMANDS = ("update", "analyze", "dashboard", "detect-events", "export", "github-sync", "full-run", "status")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="italia-meteo-lab", description="Pipeline dati meteorologici italiani")
    parser.add_argument("command", nargs="?", choices=COMMANDS, default="full-run")
    parser.add_argument("--config", default=None, help="Percorso del file YAML")
    parser.add_argument("--no-charts", action="store_true", help="Non creare i grafici separati")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--dry-run", action="store_true", help="Mostra il piano GitHub senza scrivere")
    action.add_argument("--publish", action="store_true", help="Autorizza commit e push GitHub configurati")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    settings = load_settings(args.config)
    ensure_directories(settings)
    logger = configure_logging(settings)
    database = Database(settings.path("database"))
    database.initialize()
    try:
        result = execute(
            args.command, settings, database, logger, no_charts=args.no_charts,
            dry_run=args.dry_run, publish=args.publish,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    except Exception as exc:
        logger.exception("Comando %s fallito: %s", args.command, exc)
        raise SystemExit(1) from exc


def execute(command: str, settings: object, database: Database, logger: object,
            no_charts: bool = False, dry_run: bool = False,
            publish: bool = False) -> dict[str, object]:
    if command == "update": return {"update": update_sources(settings, database, logger)}
    if command == "analyze":
        return {"quality": validate_observations(settings, database, logger), "summaries": build_summaries(database, logger), "climatology": calculate_climatologies(settings, database, logger)}
    if command == "detect-events": return {"detection": detect_events(settings, database, logger)}
    if command == "dashboard": return {"dashboard": build_dashboard(settings, database, logger)}
    if command == "export": return {"export": export_all(settings, database, logger), "charts": {} if no_charts else export_charts(settings, database, logger)}
    if command == "github-sync":
        return {"github_sync": sync_github(
            settings, database, dry_run=dry_run, publish=publish
        )}
    if command == "status": return system_status(database, settings)
    result: dict[str, object] = {}
    result["update"] = update_sources(settings, database, logger)
    result["quality"] = validate_observations(settings, database, logger)
    result["summaries"] = build_summaries(database, logger)
    result["climatology"] = calculate_climatologies(settings, database, logger)
    result["detection"] = detect_events(settings, database, logger)
    result["dashboard"] = build_dashboard(settings, database, logger)
    result["export"] = export_all(settings, database, logger)
    if not no_charts: result["charts"] = export_charts(settings, database, logger)
    result["github_sync"] = sync_github(
        settings, database, dry_run=dry_run, publish=publish
    )
    result["status"] = system_status(database, settings)
    return result


def system_status(database: Database, settings: object) -> dict[str, object]:
    with database.connect(read_only=True) as connection:
        return {
            "database": str(settings.path("database")),
            "stations": connection.execute("SELECT count(*) FROM stations").fetchone()[0],
            "raw_observations": connection.execute("SELECT count(*) FROM observations_raw").fetchone()[0],
            "validated_observations": connection.execute("SELECT count(*) FROM observations_validated").fetchone()[0],
            "events": connection.execute("SELECT count(*) FROM detected_events").fetchone()[0],
            "last_update": connection.execute("SELECT max(finished_at) FROM update_log").fetchone()[0],
            "exports": str(settings.path("exports")),
        }


if __name__ == "__main__":
    main()
