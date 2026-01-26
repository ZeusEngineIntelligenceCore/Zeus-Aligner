#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ZEUS TREE ALIGNER
Moves category and core files into the correct package tree for Overmind / Sentinel.
Creates missing folders and __init__.py automatically.
"""

import os
import shutil
from pathlib import Path

# --- Configuration: adjust if needed ---
SOURCE_DIR = Path.cwd()  # where your loose category files currently are
TARGET_ROOT = SOURCE_DIR / "zeus"  # expected package root
CATEGORIES_DIR = TARGET_ROOT / "categories"
ML_DIR = TARGET_ROOT / "ml"
TRADER_DIR = TARGET_ROOT / "trader"
CORE_DIR = TARGET_ROOT / "core"
DATA_DIR = TARGET_ROOT / "data"

# --- Helper to create folder with __init__.py ---
def ensure_pkg(path: Path):
    path.mkdir(parents=True, exist_ok=True)
    init_file = path / "__init__.py"
    if not init_file.exists():
        init_file.write_text("# auto-generated package\n")

# --- Setup folders ---
ensure_pkg(TARGET_ROOT)
ensure_pkg(CATEGORIES_DIR)
ensure_pkg(ML_DIR)
ensure_pkg(TRADER_DIR)
ensure_pkg(CORE_DIR)
ensure_pkg(DATA_DIR)

# --- Move category files ---
for i in range(1, 10):
    src_name = f"zeus_ultra_category{i}.py"
    src_file = SOURCE_DIR / src_name
    if src_file.exists():
        dest_file = CATEGORIES_DIR / src_name
        shutil.move(str(src_file), str(dest_file))
        print(f"[OK] Moved {src_file} → {dest_file}")
    else:
        print(f"[SKIP] {src_name} not found in {SOURCE_DIR}")

# --- Move other important scripts (core, trader, ml, etc.) ---
for folder_name, target_dir in [("core", CORE_DIR), ("ml", ML_DIR), ("trader", TRADER_DIR)]:
    src_folder = SOURCE_DIR / folder_name
    if src_folder.exists() and src_folder.is_dir():
        for file in src_folder.glob("*.py"):
            if file.name == "__init__.py":
                continue
            shutil.move(str(file), target_dir / file.name)
            print(f"[OK] Moved {file} → {target_dir / file.name}")
    else:
        print(f"[SKIP] {folder_name} folder not found in {SOURCE_DIR}")

# --- Optional: move category_base.py ---
base_file = SOURCE_DIR / "category_base.py"
if base_file.exists():
    shutil.move(str(base_file), CATEGORIES_DIR / "category_base.py")
    print(f"[OK] Moved category_base.py → {CATEGORIES_DIR / 'category_base.py'}")
else:
    print("[SKIP] category_base.py not found")

print("\n✅ Zeus tree alignment complete.")
print(f"Categories are now in: {CATEGORIES_DIR.resolve()}")
print(f"ML in: {ML_DIR.resolve()}, Trader in: {TRADER_DIR.resolve()}, Core in: {CORE_DIR.resolve()}")
