import logging
import sys
from datetime import datetime


class TimestampFormatter(logging.Formatter):
    def format(self, record):
        timestamp = datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="seconds")
        message = super().format(record).rstrip("\n")
        return "\n".join(f"{timestamp} {line}" for line in message.split("\n"))


def configure_logging():
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(TimestampFormatter())
    logging.basicConfig(level=logging.WARNING, handlers=[handler])
    logging.captureWarnings(True)
    logger = logging.getLogger("vinyl_listener")
    logger.setLevel(logging.INFO)
    return logger.info
