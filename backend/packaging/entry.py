"""Startskript für das gebündelte Backend (PyInstaller); entspricht ``fmo-backend``."""

import multiprocessing
import sys

from fmo.main import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
