"""Local rotating logs for Betty's operational events."""

import json
import logging
from logging.handlers import RotatingFileHandler

from .platform import betty_data_dir


LOGGER = logging.getLogger("betty")
_MAX_BYTES = 2 * 1024 * 1024
_BACKUP_COUNT = 4


def configure_logging() -> None:
    if any(getattr(handler, "_betty_file_handler", False) for handler in LOGGER.handlers):
        return
    try:
        path = betty_data_dir() / "betty.log"
        handler = RotatingFileHandler(
            path,
            maxBytes=_MAX_BYTES,
            backupCount=_BACKUP_COUNT,
            encoding="utf-8",
        )
        handler._betty_file_handler = True
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        ))
        LOGGER.addHandler(handler)
        LOGGER.setLevel(logging.INFO)
        LOGGER.propagate = False
    except OSError as error:
        logging.getLogger(__name__).warning("Não foi possível iniciar o arquivo de log: %s", error)


def log_event(event: str, *, level: int = logging.INFO, **fields) -> None:
    configure_logging()
    try:
        details = json.dumps(fields, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        details = "{}"
    LOGGER.log(level, "%s %s", event, details)
