# Application log: a rotating file in the data folder, plus stdout.

import logging
import os
from logging.handlers import RotatingFileHandler

from backend.config.settings import data_dir


class Logger:
    """Thin wrapper around stdlib logging with rotating file and stream output."""

    def __init__(self, log_file="omnisort.log"):
        self._logger = logging.getLogger("omnisort")
        path = os.path.join(data_dir(), "logs", log_file)
        # Configure once per target file, however many components create a Logger.
        if getattr(self._logger, "_omnisort_path", None) == path:
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        for handler in list(self._logger.handlers):
            self._logger.removeHandler(handler)
            handler.close()
        formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        for handler in (
            RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3, encoding="utf-8"),
            logging.StreamHandler(),
        ):
            handler.setFormatter(formatter)
            self._logger.addHandler(handler)
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False
        self._logger._omnisort_path = path

    def log(self, message):
        """Log an informational message (normal pipeline events)."""
        self._logger.info(message)

    def error(self, message):
        """Log an error (processing failures, DB write errors, OCR exceptions)."""
        self._logger.error(message)

    def warn(self, message):
        """Log a warning (soft failures and recoverable conditions)."""
        self._logger.warning(message)
