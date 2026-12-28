from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


def test_brain_import_is_quiet_under_pi_safe_import_env():
    code = "\n".join([
        "import os",
        "import sys",
        "from pathlib import Path",
        "root = Path.cwd()",
        "sys.path.insert(0, str(root))",
        "os.environ[\"SENTRYBOT_DISABLE_AUTOSTART\"] = \"true\"",
        "os.environ[\"SENTRYBOT_PI_RUNTIME_AUDIT\"] = \"1\"",
        "os.environ[\"SENTRYBOT_RUNTIME_TARGET\"] = \"pi\"",
        "import modules.autonomy.services.brain",
    ])

    env = dict(os.environ)
    env["SENTRYBOT_DISABLE_AUTOSTART"] = "true"
    env["SENTRYBOT_PI_RUNTIME_AUDIT"] = "1"
    env["SENTRYBOT_RUNTIME_TARGET"] = "pi"

    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
    )

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == ""
