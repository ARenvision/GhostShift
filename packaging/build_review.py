"""Build a self-contained native review executable without changing app code."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def run(args: list[str], cwd: Path = ROOT, capture: bool = False):
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(args, cwd=cwd, check=True, text=True, encoding="utf-8", capture_output=capture, env=env)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-frontend", action="store_true", help="reuse a frontend built from this checkout")
    args = parser.parse_args()
    if not args.skip_frontend:
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if not npm:
            raise RuntimeError("npm is missing.")
        run([npm, "ci"], ROOT / "frontend")
        run([npm, "run", "build"], ROOT / "frontend")
    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("The frontend build is missing.")
    output = ROOT / "build/review"
    output.mkdir(parents=True, exist_ok=True)
    git_sha = run(["git", "rev-parse", "HEAD"], capture=True).stdout.strip()
    libraries = json.loads(run([sys.executable, "-m", "piplicenses", "--format=json", "--with-license-file", "--no-license-path", "--with-notice-file"], capture=True).stdout)
    notices = ["GhostShift bundles third-party software under its respective licenses.\n"]
    for package in libraries:
        notices.append(json.dumps(package, ensure_ascii=False, indent=2))
    for license_file in sorted((ROOT / "frontend/node_modules").glob("**/LICENSE*")):
        if license_file.is_file():
            notices.append(str(license_file.relative_to(ROOT / "frontend/node_modules")))
            notices.append(license_file.read_text(encoding="utf-8", errors="replace"))
    (output / "THIRD_PARTY_LICENSES.txt").write_text("\n\n".join(notices), encoding="utf-8")
    import importlib.metadata

    info = {"commit": git_sha, "python": platform.python_version(), "platform": platform.platform(), "machine": platform.machine(), "packages": {name: importlib.metadata.version(name) for name in ["numpy", "scipy", "scikit-learn", "fastapi", "uvicorn", "pydantic", "pyinstaller"]}}
    (output / "review-build.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", str(output), "--workpath", str(ROOT / "build/pyinstaller"), str(ROOT / "packaging/GhostShift.spec")])
    executable = output / ("GhostShift.exe" if os.name == "nt" else "GhostShift")
    sha = hashlib.file_digest(executable.open("rb"), "sha256").hexdigest()
    (output / "SHA256SUMS.txt").write_text(sha + "  " + executable.name + "\n", encoding="utf-8")
    shutil.copy2(ROOT / "packaging/REVIEW_GUIDE.md", output)
    print("NATIVE REVIEW BUILD COMPLETE: " + str(executable))
    print("SHA256 " + sha)


if __name__ == "__main__":
    main()
