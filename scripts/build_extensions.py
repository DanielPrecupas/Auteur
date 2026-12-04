"""Build every extension in extensions/ into an installable zip in dist/.

    python scripts/build_extensions.py [path/to/blender]

Blender path defaults to $BLENDER, then the usual install location per OS.
Install a zip in Blender: Edit > Preferences > Get Extensions > (v menu) > Install from Disk.
"""
import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
DEFAULTS = {
    "win32": r"D:\Blender 5.2\blender.exe",
    "darwin": "/Applications/Blender.app/Contents/MacOS/Blender",
    "linux": "blender",
}


def blender_path():
    if len(sys.argv) > 1:
        return sys.argv[1]
    return os.environ.get("BLENDER") or DEFAULTS.get(sys.platform, "blender")


def main():
    blender = blender_path()
    DIST.mkdir(exist_ok=True)
    for old in DIST.glob("*.zip"):
        old.unlink()
    for src in sorted((ROOT / "extensions").iterdir()):
        if not (src / "blender_manifest.toml").exists():
            continue
        shutil.rmtree(src / "__pycache__", ignore_errors=True)
        subprocess.run(
            [blender, "--background", "--factory-startup", "--command", "extension", "build",
             "--source-dir", str(src), "--output-dir", str(DIST)],
            check=True,
        )
    print("\n".join(str(p.relative_to(ROOT)) for p in sorted(DIST.glob("*.zip"))))


if __name__ == "__main__":
    main()
