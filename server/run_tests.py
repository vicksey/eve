"""Run server tests without touching real CSV data or loading local credentials."""

import os
from pathlib import Path
import tempfile
import unittest


def main():
    with tempfile.TemporaryDirectory(prefix="eve-tests-") as directory:
        os.environ["EVE_CSV_PATH"] = os.path.join(directory, "import-only.csv")
        os.environ["EVE_ENV_FILE"] = ""
        os.environ["EVE_TRANSPORT"] = "http"
        suite = unittest.defaultTestLoader.discover(str(Path(__file__).parent), pattern="test_*.py")
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
