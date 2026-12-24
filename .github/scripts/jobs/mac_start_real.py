#!/usr/bin/env python3
"""Apple Silicon leg of start_real.py (staging runs only mac_* / mlx_* jobs on those runners)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from start_real import main  # noqa: E402

if __name__ == "__main__":
    main()
