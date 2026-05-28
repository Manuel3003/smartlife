import logging
import logging.handlers
import os
import sys

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from app.tray import TuyaTray

LOG_FILE = ".tuya.log"


def _configure_logging() -> None:
    level = (
        logging.DEBUG
        if os.environ.get("TUYATRAY_DEBUG")
        else logging.INFO
    )
    fmt = logging.Formatter(
        "%(asctime)s %(name)s %(levelname)s %(message)s"
    )

    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)

    # pre-create the log file with 0o600 so RotatingFileHandler attaches
    # to an already-restrictive inode rather than briefly leaving it
    # world-readable at the default umask.
    if not os.path.exists(LOG_FILE):
        fd = os.open(
            LOG_FILE,
            os.O_WRONLY | os.O_CREAT | os.O_APPEND,
            0o600,
        )
        os.close(fd)
    try:
        os.chmod(LOG_FILE, 0o600)
    except OSError:
        pass

    file_handler = logging.handlers.RotatingFileHandler(
        LOG_FILE, maxBytes=1_000_000, backupCount=3,
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(fmt)
    root.addHandler(stream_handler)

    # silence third-party libraries that may include tokens or credentials
    # at DEBUG level (URLs with query-string secrets, request bodies, etc.)
    for noisy in ("tuyapy", "urllib3", "requests"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


_configure_logging()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(QIcon("app/img/icon-rounded.png"))

    tuya_tray = TuyaTray(parent=app)
    tuya_tray.show()

    app.exec()
