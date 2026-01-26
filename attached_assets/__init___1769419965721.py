# zeus/__init__.py
"""
ZEUS CORE PACKAGE
Auto-detected import-safe package initializer.
"""
from pathlib import Path
import sys, os

# Guarantee import consistency
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
