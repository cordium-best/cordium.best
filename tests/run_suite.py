"""Run regression suites with private test credentials and temporary databases."""

import os
import secrets
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
environment = dict(os.environ)
environment.update(
    ADMIN_USERNAME=secrets.token_hex(8),
    ADMIN_PASSWORD=secrets.token_hex(24),
    SECRET_KEY=secrets.token_hex(32),
    PUBLIC_URL="http://localhost:14320",
    PYTHONPATH=str(root),
)
results = []
for name in (
    "smoke",
    "security",
    "settings",
    "configurable_limits",
    "decimal_units",
    "publishing_availability",
    "mcp",
    "platform",
    "errors",
    "status_page",
    "usage_totals",
    "upload_limits",
    "queue_regression",
):
    # Preload the standard module before adding the legacy tests/platform.py path.
    program = (
        "import platform,runpy,sys;"
        "sys.path.insert(0," + repr(str(root / "tests")) + ");"
        "runpy.run_path("
        + repr(str(root / "tests" / (name + ".py")))
        + ',run_name="__main__")'
    )
    result = subprocess.run(
        [sys.executable, "-P", "-c", program], cwd=root, env=environment
    )
    results.append((name, result.returncode))
print("Suite results:", results)
sys.exit(any(code for _, code in results))
