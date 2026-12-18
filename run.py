"""Reliable isolated-mode entry point: python -I path/to/run.py ..."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from concern_sim.runner import main

if __name__ == "__main__":
    main()
