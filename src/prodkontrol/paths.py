from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_DIR_NAME


def app_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if base:
        path = Path(base) / APP_DIR_NAME
    else:
        path = Path.home() / f".{APP_DIR_NAME.lower()}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path() -> Path:
    return app_data_dir() / "settings.json"


def database_path() -> Path:
    return app_data_dir() / "prodkontrol.db"


def logs_dir() -> Path:
    path = app_data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def resources_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "resources"
    return Path(__file__).resolve().parent / "resources"


def legal_resources_dir() -> Path:
    return resources_dir() / "legal"


def default_save_folder() -> str:
    docs = Path.home() / "Documents"
    if not docs.exists():
        docs = Path.home()
    return str(docs / "Производственный контроль")


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))
