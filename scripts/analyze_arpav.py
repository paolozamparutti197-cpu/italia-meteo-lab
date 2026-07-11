from __future__ import annotations

import logging

from italiameteolab.config import ensure_directories, load_settings
from italiameteolab.database import Database
from italiameteolab.quality_control import validate_observations
from italiameteolab.statistics import build_summaries


def main() -> None:
    settings = load_settings()
    ensure_directories(settings)
    database = Database(settings.path("database"))
    database.initialize()
    logger = logging.getLogger("italiameteolab.arpav")
    quality = validate_observations(
        settings, database, logger, source_id="arpav_veneto"
    )
    summaries = build_summaries(database, logger)
    print(f"Qualità ARPAV: {quality}")
    print(f"Aggregazioni complessive: {summaries}")


if __name__ == "__main__":
    main()
