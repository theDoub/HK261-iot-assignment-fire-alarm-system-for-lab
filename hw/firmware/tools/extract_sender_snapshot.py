"""Native-only PlatformIO hook: compile the same serializer that the Tasmota patch adds."""

import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

Import("env")  # provided by SCons

patch = Path(env.subst("$PROJECT_DIR")).parent / "tasmota" / "patches" / "firealarm-node.patch"
source = "tasmota/tasmota_xx2c_global/fire-snapshot.h"
include_dir = Path(env.subst("$BUILD_DIR")) / "sender"
include_dir.mkdir(parents=True, exist_ok=True)
with TemporaryDirectory() as scratch:
    subprocess.run(["git", "apply", f"--include={source}", str(patch)], cwd=scratch, check=True)
    shutil.copyfile(Path(scratch) / source, include_dir / "fire-snapshot.h")
env.Append(CPPPATH=[str(include_dir)])
