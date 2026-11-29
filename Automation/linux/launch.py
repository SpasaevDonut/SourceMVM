#!/usr/bin/env python3
"""Launch CS2 under Proton with the SOURCE:MVM hook, then wait for netcon.

This is the Linux counterpart of Automation/launch/launch-cs2-netcon.ps1. It
starts the same Windows host (suspended CreateProcess + injector + ResumeThread)
inside the CS2 Proton prefix, so the hook is resident before the engine runs.

  Automation/linux/launch.py
  Automation/linux/launch.py --demo "replays/match.dem"
  Automation/linux/launch.py --command "mirv_filmmaker health"

The hook requires -insecure: it refuses to work on VAC-protected servers.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mvm_proton
import netcon

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNTIME = REPO_ROOT / "build" / "source2-release" / "bin"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Launch CS2 under Proton with the SOURCE:MVM hook.")
    parser.add_argument("--runtime", type=Path, default=DEFAULT_RUNTIME,
                        help="staged runtime root that holds x64/AfxHookSource2.dll (default: %(default)s)")
    parser.add_argument("--host", type=Path, default=None, help="SourceMovieMakerHost.exe")
    parser.add_argument("--port", type=int, default=netcon.DEFAULT_PORT)
    parser.add_argument("--width", type=int, default=854)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--demo", default=None, help="demo path passed to playdemo after the hook answers")
    parser.add_argument("--command", action="append", default=[],
                        help="extra netcon command to run once the hook answers (repeatable)")
    parser.add_argument("--proton", default=mvm_proton.DEFAULT_PROTON)
    parser.add_argument("--ready-timeout", type=float, default=90.0)
    parser.add_argument("--no-wait", action="store_true", help="return without waiting for the hook")
    parser.add_argument("--fx-assets", type=Path, default=None, help="directory for USRLOCALCSGO")
    parser.add_argument("--debug", action="store_true", help="enable PROTON_LOG")
    return parser.parse_args(argv)


def require(path: Path, label: str) -> Path:
    if not path.is_file():
        raise SystemExit(f"{label} was not found: {path}")
    return path


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    steam = mvm_proton.steam_root()
    game, library = mvm_proton.game_dir(steam)
    compat = mvm_proton.compat_data_path(steam, library)
    proton = mvm_proton.proton_install(steam, args.proton)
    exe = mvm_proton.cs2_exe(game)

    runtime = args.runtime.resolve()
    hook = require(runtime / "x64" / "AfxHookSource2.dll", "the hook DLL")
    injector = require(runtime / "x64" / "injector.exe", "injector.exe")
    require(runtime / "x64" / "AfxHook.dat", "AfxHook.dat (must sit beside injector.exe)")
    host = args.host or (REPO_ROOT / "SourceMovieMakerLauncher" / "host" / "bin" / "Release"
                         / "net462" / "SourceMovieMakerHost.exe")
    require(host, "SourceMovieMakerHost.exe (build it with: dotnet build -c Release in SourceMovieMakerLauncher/host)")

    command_line = (
        f"-steam -insecure -windowed -sw -w {args.width} -h {args.height} "
        f"-console +sv_lan 1 -netconport {args.port} -afxFixNetCon"
    )
    pid_file = runtime / "session-pid.txt"

    host_args = [
        str(proton / "proton"), "run", mvm_proton.z_path(host),
        "--proton",
        "--cs2", mvm_proton.z_path(exe),
        "--hook", mvm_proton.z_path(hook),
        "--injector", mvm_proton.z_path(injector),
        "--steam-path", mvm_proton.STEAM_WINDOWS_PATH,
        "--pid-file", mvm_proton.z_path(pid_file),
        "--cmd-line", command_line,
    ]

    extra = {}
    if args.fx_assets:
        extra["USRLOCALCSGO"] = str(args.fx_assets.resolve())
    if args.debug:
        extra["PROTON_LOG"] = "1"
    env = mvm_proton.proton_env(steam, compat, extra)

    print(mvm_proton.describe(steam, game, library, compat, proton))
    print(f"hook    : {hook}")
    print(f"injector: {injector}")
    print(f"host    : {host}")
    print(f"cmdline : {command_line}", flush=True)

    mvm_proton.ensure_mono(steam, compat, proton)
    if mvm_proton.ensure_library_folders(compat, mvm_proton.library_folders(steam)):
        print("Updated the prefix's steamapps/libraryfolders.vdf with Z: library paths.")

    process = subprocess.Popen(host_args, env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, bufsize=1)
    started = time.monotonic()
    try:
        for line in process.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            if "Hook injected; CS2 resumed." in line:
                break
        if args.no_wait:
            return 0

        print(f"Waiting for netcon on 127.0.0.1:{args.port} ...", flush=True)
        try:
            reply = netcon.wait_ready(args.port, args.ready_timeout)
        except TimeoutError as error:
            print(f"CS2 did not become ready within {args.ready_timeout:.0f}s.", file=sys.stderr)
            print(f"Last netcon answer: {error}", file=sys.stderr)
            return 1
        elapsed = time.monotonic() - started
        print(f"Hook answered after {elapsed:.1f}s.")
        sys.stdout.write(reply)

        if args.demo:
            session = {
                "state": "ready",
                "demoPath": args.demo,
                "hookHealthy": True,
                "netcon": {"host": "127.0.0.1", "port": args.port},
            }
            netcon.send(args.port, [f'playdemo "{args.demo}"'], read_seconds=1.0)
        else:
            session = {
                "state": "ready",
                "hookHealthy": True,
                "netcon": {"host": "127.0.0.1", "port": args.port},
            }
        for command in args.command:
            sys.stdout.write(netcon.send(args.port, [command], read_seconds=1.0))

        session_path = runtime / "session.json"
        session_path.write_text(json.dumps(session, indent=2) + "\n", encoding="utf-8")
        print(f"Session written to {session_path}")

        process.wait()
        return process.returncode or 0
    except KeyboardInterrupt:
        print("Closing CS2 with quit ...")
        try:
            netcon.send(args.port, ["quit"], read_seconds=0.3)
        except OSError:
            pass
        process.wait(timeout=30)
        return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
