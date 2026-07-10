from __future__ import annotations

import logging
from logging.handlers import TimedRotatingFileHandler

from .config import Settings


def configure_logging(settings: Settings) -> logging.Logger:
    level_name = str(settings.section("logging").get("level", "INFO")).upper()
    level = getattr(logging, level_name, logging.INFO)
    logger = logging.getLogger("italiameteolab")
    logger.setLevel(level)
    logger.handlers.clear()
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s", "%Y-%m-%d %H:%M:%S"
    )
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)
    file_handler = TimedRotatingFileHandler(
        settings.path("logs") / "italia_meteo_lab.log",
        when="midnight",
        backupCount=int(settings.section("logging").get("retention_days", 30)),
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    return logger

