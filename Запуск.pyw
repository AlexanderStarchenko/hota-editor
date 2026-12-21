"""Тихий запуск редактора героев без окна консоли."""

import datetime
import os
import sys
import traceback

APP_DIR = os.path.dirname(os.path.abspath(__file__))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

_app_logger = None
try:
    from app import logger as _app_logger, main  # noqa: E402

    if __name__ == "__main__":
        main()
except Exception:
    if _app_logger is not None:
        _app_logger.critical("[LAUNCHER] Fatal error:\n%s", traceback.format_exc())
        for handler in _app_logger.handlers:
            try:
                handler.flush()
            except OSError:
                pass
    else:
        log_path = os.path.join(APP_DIR, "app.log")
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                f.write(f"{ts} [CRITICAL] [LAUNCHER] Fatal startup error:\n")
                f.write(traceback.format_exc())
        except OSError:
            pass
    sys.exit(1)
