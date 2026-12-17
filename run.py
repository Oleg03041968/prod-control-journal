"""Точка входа для запуска из исходников и автозапуска Windows."""

from __future__ import annotations

import os
import sys

# Запуск из корня проекта без установки пакета
ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from prodkontrol.app import run  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(run())
