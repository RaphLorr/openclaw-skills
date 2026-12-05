"""Compatibility entry for existing scheduled exports."""
from pathlib import Path
import runpy


if __name__ == "__main__":
    script = Path(__file__).resolve().parents[2] / "wecom-operations/scripts/export_groups.py"
    runpy.run_path(str(script), run_name="__main__")
