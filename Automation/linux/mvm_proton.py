"""Steam / Proton discovery and environment for running CS2 on Linux.

The Windows automation finds Steam through the registry and hardcodes drive
letters. On Linux the same facts live in Steam's libraryfolders.vdf, and the
game is a Windows cs2.exe inside a Proton prefix, so every Windows path handed
to the hook or the host has to go through the Z: drive mapping.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

APP_ID = "730"
GAME_DIR_NAME = "Counter-Strike Global Offensive"
DEFAULT_PROTON = "Proton 11.0"
STEAM_WINDOWS_PATH = r"C:\Program Files (x86)\Steam"


def steam_root() -> Path:
    """The Steam client install, following the usual symlink chain."""
    candidates = [
        Path.home() / ".steam" / "steam",
        Path.home() / ".local" / "share" / "Steam",
        Path(os.environ.get("STEAM_ROOT", "")) if os.environ.get("STEAM_ROOT") else None,
    ]
    for candidate in candidates:
        if candidate and (candidate / "steamapps").is_dir():
            return candidate.resolve()
    raise SystemExit("Steam was not found. Pass STEAM_ROOT or install Steam.")


def library_folders(steam: Path) -> list[Path]:
    """Every library root from steamapps/libraryfolders.vdf, Steam's own first."""
    libraries = [steam]
    vdf = steam / "steamapps" / "libraryfolders.vdf"
    if vdf.is_file():
        text = vdf.read_text(encoding="utf-8", errors="replace")
        for match in re.finditer(r'"path"\s+"((?:[^"\\]|\\.)*)"', text):
            raw = match.group(1).replace("\\\\", "\\")
            path = Path(raw)
            if path.is_dir() and path.resolve() not in libraries:
                libraries.append(path.resolve())
    return libraries


def game_dir(steam: Path) -> tuple[Path, Path]:
    """(CS2 install root, the library that holds it)."""
    for library in library_folders(steam):
        candidate = library / "steamapps" / "common" / GAME_DIR_NAME
        if (candidate / "game" / "bin" / "win64").is_dir():
            return candidate.resolve(), library
    raise SystemExit(
        f"{GAME_DIR_NAME} was not found in any Steam library. "
        "Install it, or set the game to run with Proton so the Windows depot is downloaded."
    )


def cs2_exe(game: Path) -> Path:
    exe = game / "game" / "bin" / "win64" / "cs2.exe"
    if not exe.is_file():
        raise SystemExit(
            f"{exe} does not exist. Enable Proton for CS2 in Steam (Properties > "
            "Compatibility) so Steam downloads the Windows depot."
        )
    return exe


def compat_data_path(steam: Path, library: Path) -> Path:
    """The prefix for app 730, preferring the library that holds the game."""
    preferred = library / "steamapps" / "compatdata" / APP_ID
    fallback = steam / "steamapps" / "compatdata" / APP_ID
    if preferred.is_dir():
        return preferred
    if fallback.is_dir():
        return fallback
    raise SystemExit(
        f"No Proton prefix for app {APP_ID}. Run the game once through Steam with "
        "Proton enabled so the prefix is created."
    )


def proton_install(steam: Path, name: str = DEFAULT_PROTON) -> Path:
    """The Proton directory to run with, by folder name or a Proton* prefix."""
    common = steam / "steamapps" / "common"
    exact = common / name
    if (exact / "proton").is_file():
        return exact
    found = sorted(
        (p for p in common.glob(name + "*") if (p / "proton").is_file()),
        reverse=True,
    )
    if found:
        return found[0]
    raise SystemExit(f"{name} was not found in {common}.")


def z_path(path: Path) -> str:
    """A Linux path as the Wine Z: drive path the Windows host understands."""
    return "Z:" + str(Path(path).resolve()).replace("/", "\\")


def proton_env(steam: Path, compat: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    """The environment Steam would give Proton for app 730."""
    env = os.environ.copy()
    env.setdefault("STEAM_COMPAT_CLIENT_INSTALL_PATH", str(steam))
    env["STEAM_COMPAT_DATA_PATH"] = str(compat)
    env["SteamAppId"] = APP_ID
    env["SteamGameId"] = APP_ID
    env["SteamOverlayGameId"] = APP_ID
    env["SteamClientLaunch"] = "1"
    # The host resolves this inside the prefix; it must be a Windows path.
    env["SteamPath"] = STEAM_WINDOWS_PATH
    if extra:
        env.update(extra)
    return env


def describe(steam: Path, game: Path, library: Path, compat: Path, proton: Path) -> str:
    return (
        f"steam   : {steam}\n"
        f"library : {library}\n"
        f"game    : {game}\n"
        f"prefix  : {compat}\n"
        f"proton  : {proton}"
    )


WINE_MONO_VERSION = "11.3.0"


def ensure_mono(steam: Path, compat: Path, proton: Path) -> bool:
    """Install Wine Mono into the prefix when .NET Framework is missing.

    Both the launcher host and the HLAE injector are .NET Framework 4.x binaries.
    Proton ships Wine Mono in its distribution but does not install it into an
    existing prefix, so `proton runinprefix` alone leaves `mscoree` without a
    runtime and the host exits silently. Returns True when it installed it now.
    """
    if (compat / "pfx" / "drive_c" / "windows" / "mono").is_dir():
        return False

    tools = Path(__file__).resolve().parents[2] / "build" / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    msi = tools / f"wine-mono-{WINE_MONO_VERSION}-x86.msi"
    if not msi.is_file():
        import urllib.request
        url = f"https://dl.winehq.org/wine/wine-mono/{WINE_MONO_VERSION}/wine-mono-{WINE_MONO_VERSION}-x86.msi"
        print(f"Wine Mono is missing; downloading {url}")
        urllib.request.urlretrieve(url, msi)

    print(f"Installing Wine Mono {WINE_MONO_VERSION} into {compat}/pfx ...")
    env = proton_env(steam, compat)
    command = [str(proton / "proton"), "runinprefix", "msiexec", "/i", z_path(msi), "/qn"]
    import subprocess
    subprocess.run(command, env=env, check=True)
    return True


def ensure_library_folders(compat: Path, libraries: list[Path]) -> bool:
    """Write the Windows-side library list the hook reads.

    MapData, workshop and demo discovery read HKCU\\Software\\Valve\\Steam
    SteamPath, then steamapps\\libraryfolders.vdf. Inside the prefix that file
    exists but only lists the Steam root, and the hook cannot follow POSIX paths.
    Rewriting it with Z: paths keeps map data and workshop maps discoverable.
    Returns True when it changed the file.
    """
    steamapps = compat / "pfx" / "drive_c" / "Program Files (x86)" / "Steam" / "steamapps"
    if not steamapps.is_dir():
        return False
    entries = []
    for index, library in enumerate(libraries):
        windows = z_path(library).replace("\\", "\\\\")
        entries.append(f'\t"{index}"\n\t{{\n\t\t"path"\t\t"{windows}"\n\t}}\n')
    content = '"LibraryFolders"\n{\n' + "".join(entries) + "}\n"
    vdf = steamapps / "libraryfolders.vdf"
    if vdf.is_file() and vdf.read_text(encoding="utf-8", errors="replace") == content:
        return False
    vdf.write_text(content, encoding="utf-8")
    return True


if __name__ == "__main__":
    steam = steam_root()
    game, library = game_dir(steam)
    print(describe(steam, game, library, compat_data_path(steam, library), proton_install(steam)))
    print("cs2.exe :", cs2_exe(game))
