"""Verify the frozen app's actual HTTP and JavaScript engines."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support import website


executable = Path(sys.argv[1] if len(sys.argv) > 1 else "dist/scripy-v4.2.exe").resolve()
with website() as (base, routes, calls), tempfile.TemporaryDirectory() as folder:
    for name, path, mode, extra, expected in [
        ("standard", "/catalog/", "products", ["--pages", "2"], 2),
        ("automatic-browser", "/dynamic", "products", ["--auto-browser"], 1),
        ("virtualized-browser", "/virtualized", "products", ["--browser"], 3),
        ("all-data-advisory", "/private", "all-data", ["--robots", "advisory"], None),
    ]:
        output = Path(folder) / f"{name}.json"
        run = subprocess.run([str(executable), base + path, "--mode", mode, "--delay", "0", "--timeout", "15", "--scrolls", "8", "--scroll-wait", "0.2", "--output", str(output), *extra], capture_output=True, timeout=90)
        assert run.returncode == 0, (name, run.returncode, run.stderr)
        rows = json.loads(output.read_text(encoding="utf-8"))
        if expected is not None:
            assert len(rows) == expected, rows
            assert all(row["Price"] for row in rows)
        else:
            assert {"Product", "Image", "Page"} <= {row["Type"] for row in rows}
        print(f"Packaged {name} engine passed ({len(rows)} rows).", flush=True)
