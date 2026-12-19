"""
[DEPRECATED] Backward-compatibility shim for legacy references to scripts/ue_import_assets.py.
Delegates directly to adapters/ue5/ue_import_assets.py.
"""

from pathlib import Path
import runpy

_TARGET = Path(__file__).resolve().parent.parent / "adapters" / "ue5" / "ue_import_assets.py"
runpy.run_path(str(_TARGET), run_name="__main__")
