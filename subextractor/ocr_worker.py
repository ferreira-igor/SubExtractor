from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from .extract import _ocr_with_pgsrip


def main() -> None:
    logging.basicConfig(level=os.getenv("SUBEXTRACTOR_LOG_LEVEL", "INFO").upper())
    result = _ocr_with_pgsrip(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
    (Path(sys.argv[2]) / "ocr-result-path.txt").write_text(str(result), encoding="utf-8")


if __name__ == "__main__":
    main()
