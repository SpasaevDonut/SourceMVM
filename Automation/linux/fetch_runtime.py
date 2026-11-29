#!/usr/bin/env python3
"""Download the Windows runtime artifact and stage it for the Proton launcher.

The hook is built on a Windows runner (.github/workflows/linux-runtime.yml) because
the build itself runs Windows tools to generate shader assets. This fetches the
latest successful artifact into build/source2-release/bin, the layout launch.py
expects:

  build/source2-release/bin/x64/AfxHookSource2.dll
  build/source2-release/bin/x64/injector.exe
  build/source2-release/bin/x64/AfxHook.dat
  build/source2-release/bin/resources/...
  build/source2-release/bin/ffmpeg/bin/ffmpeg.exe

Requires the GitHub CLI, signed in to an account that can read the repository.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPO = "SpasaevDonut/SourceMVM"
WORKFLOW = "linux-runtime.yml"
ARTIFACT = "sourcemvm-runtime"
STAGE = REPO_ROOT / "build" / "source2-release" / "bin"


def gh(*args: str) -> str:
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(result.stderr.strip() or f"gh {' '.join(args)} failed")
    return result.stdout


def latest_run(repo: str) -> dict:
    output = gh("run", "list", "--repo", repo, "--workflow", WORKFLOW,
                "--status", "success", "--limit", "1",
                "--json", "databaseId,displayTitle,createdAt,headBranch")
    runs = json.loads(output or "[]")
    if not runs:
        raise SystemExit(f"No successful {WORKFLOW} run in {repo} yet.")
    return runs[0]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Fetch and stage the Windows runtime artifact.")
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--run", default=None, help="run id (default: latest successful)")
    parser.add_argument("--stage", type=Path, default=STAGE)
    parser.add_argument("--keep", action="store_true", help="keep the downloaded zip")
    args = parser.parse_args(argv)

    if shutil.which("gh") is None:
        raise SystemExit("The GitHub CLI (gh) is required.")

    run = {"databaseId": args.run} if args.run else latest_run(args.repo)
    run_id = str(run["databaseId"])
    if "createdAt" in run:
        print(f"Using run {run_id}: {run.get('displayTitle', '')} ({run.get('createdAt', '')})")

    with tempfile.TemporaryDirectory(prefix="mvm-runtime-") as temp:
        temp_path = Path(temp)
        gh("run", "download", run_id, "--repo", args.repo, "--name", ARTIFACT, "--dir", str(temp_path))
        archives = list(temp_path.rglob("*.zip"))
        if not archives:
            raise SystemExit("The artifact did not contain a zip.")
        archive = archives[0]
        if args.stage.exists():
            shutil.rmtree(args.stage)
        args.stage.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(args.stage)
        if args.keep:
            shutil.copy2(archive, REPO_ROOT / "build" / archive.name)

    required = [
        args.stage / "x64" / "AfxHookSource2.dll",
        args.stage / "x64" / "injector.exe",
        args.stage / "x64" / "AfxHook.dat",
    ]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise SystemExit("The artifact is incomplete, missing: " + ", ".join(missing))

    size = sum(path.stat().st_size for path in args.stage.rglob("*") if path.is_file())
    print(f"Staged {size / 1024 / 1024:.1f} MiB into {args.stage}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
