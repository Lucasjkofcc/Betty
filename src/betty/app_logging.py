"""Local rotating logs for Betty's operational events."""

import json
import logging
import os
import warnings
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


_NOISY_LOGGERS = (
    "nemo_logger", "nemo", "huggingface_hub", "transformers", "lightning", "lightning.pytorch",
    "lightning_fabric", "pytorch_lightning", "torch", "urllib3", "httpx", "phonemizer", "kokoro",
    "misaki", "numba", "matplotlib", "selenium", "WDM", "py.warnings", "lhotse", "nv_one_logger",
    "nv_one_logger.api.config", "nv_one_logger.training_telemetry.api.training_telemetry_provider",
)


def quiet_third_party() -> bool:
    """Tira do terminal principal o falatório das bibliotecas (download de
    modelos, barras de progresso, avisos do NeMo/PyTorch). Os erros continuam
    aparecendo; o resto vai para ``betty.log``. ``BETTY_VERBOSE=1`` desliga.
    Chamar antes de importar as bibliotecas pesadas.
    """
    if os.environ.get("BETTY_VERBOSE", "").strip().lower() in {"1", "true", "sim", "on"}:
        return False
    for name, value in (("HF_HUB_DISABLE_PROGRESS_BARS", "1"), ("HF_HUB_VERBOSITY", "error"),
                        ("TRANSFORMERS_VERBOSITY", "error"), ("TOKENIZERS_PARALLELISM", "false"),
                        ("TQDM_DISABLE", "1"), ("PYTHONWARNINGS", "ignore")):
        os.environ.setdefault(name, value)
    warnings.filterwarnings("ignore")
    configure_logging()
    file_handlers = [h for h in LOGGER.handlers if getattr(h, "_betty_file_handler", False)]
    for name in _NOISY_LOGGERS:
        logger = logging.getLogger(name)
        logger.setLevel(logging.ERROR)
        for handler in file_handlers:
            if handler not in logger.handlers:
                logger.addHandler(handler)
    return True


def quiet_nemo() -> None:
    """O NeMo volta o próprio log para INFO ao ser importado: baixa de novo."""
    if os.environ.get("BETTY_VERBOSE", "").strip().lower() in {"1", "true", "sim", "on"}:
        return
    try:
        from nemo.utils import logging as nemo_logging

        nemo_logging.setLevel(logging.ERROR)
    except Exception:
        pass
