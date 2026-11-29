# Running SOURCE:MVM on Linux with Proton

The CS2 hook is a Windows x64 DLL that is injected into `cs2.exe`, so Linux support means running
the Windows build of CS2 through Steam Proton and injecting the same DLL. This is offline demo and
movie work only, like the rest of the toolkit. CS2 must be launched with `-insecure`; the hook
refuses to run without it.

This covers CS2. Deadlock is not ported.

## Prerequisites

1. **Steam and CS2**, with CS2 forced to **Proton 11**:

   Steam > Library > Counter-Strike 2 > Properties > Compatibility > Force the use of a specific
   Steam Play compatibility tool > Proton 11.

   This makes Steam download the Windows depot. The Linux binary lives at
   `game/bin/linuxsteamrt64/cs2`, the Windows one at `game/bin/win64/cs2.exe`. Only the Windows
   depot is used here.

2. **A Proton prefix for app 730**, created by running the game once through Steam.

3. **The Windows runtime**, built on a Windows runner. The build itself runs Windows tools that
   compile shader assets (`ShaderBuilder`, `EnvironmentShaderBuilder`), which cannot run on the
   Linux host, so the DLL is not cross-compiled.

## Build the runtime

The artifact workflow is `.github/workflows/linux-runtime.yml`. It runs on `windows-2022`, builds
`AfxHookSource2` and the injector with the `x64-source2-release` preset, installs both runtime
components into `build/source2-release`, adds a Windows FFmpeg build, and uploads the staged tree.

It runs on every push to `linux-runtime`, `feat/linux-*`, or on manual dispatch. A cold run also
compiles the environment shader bundle and takes about an hour; the bundle is cached afterwards.

Download the latest successful artifact:

```bash
gh run list --repo SpasaevDonut/SourceMVM --workflow linux-runtime.yml --limit 1
Automation/linux/fetch_runtime.py --repo SpasaevDonut/SourceMVM
```

`fetch_runtime.py` stages the tree at `build/source2-release/bin`, which is the same layout the
Windows launcher installs:

```text
build/source2-release/bin/
  x64/AfxHookSource2.dll
  x64/injector.exe
  x64/AfxHook.dat
  x64/environment-shaders/
  resources/...
  ffmpeg/bin/ffmpeg.exe
```

The hook derives its own root by stripping `x64\` from the DLL path, and derives the game root by
stripping `bin\win64\` from `cs2.exe`, so this layout is load-bearing.

## Launch

Build the launcher host once. It targets .NET Framework 4.6.2 and builds on Linux with the SDK:

```bash
cd SourceMovieMakerLauncher/host && dotnet build -c Release && cd -
```

Then:

```bash
Automation/linux/launch.py
Automation/linux/launch.py --demo "replays/match.dem"
Automation/linux/launch.py --command "mirv_filmmaker health"
```

The script starts `SourceMovieMakerHost.exe` with `proton runinprefix` (not `proton run`, which
always launches the prefix's `steam.exe`). The host creates `cs2.exe` suspended, injects the hook
through `injector.exe`, and resumes it. The script then waits for the netcon port and requires a
real `mirv_filmmaker health` reply, because the port is opened by the engine before the hook is
ready.

Steam paths handed to Windows code are `Z:\` paths inside the prefix. `Automation/linux/mvm_proton.py`
does that conversion and finds Steam, the game library, the Proton install and the app 730 prefix.

## Netcon

CS2's netcon server is engine-side and portable:

```bash
Automation/linux/netcon.py -Port 29010 "mirv_filmmaker health"
Automation/linux/netcon.py -CommandBatch "demo_pause;;mirv_filmmaker health"
```

The protocol is ASCII commands terminated by newline; there is no handshake. A reply only shows
what happened at that moment; for per-frame evidence use `mvm_debug`.

## Known limits

- **In-game encoding uses CPU x264.** Proton ships an NVAPI shim and CUDA, but no
  `nvEncodeAPI64.dll`, and a Windows driver DLL cannot reach the Linux kernel driver. FFmpeg still
  runs (as a Windows process in the same prefix), just without NVIDIA hardware encoding.
- **Host-side capture can use NVENC.** A Linux `ffmpeg` capture does not go through the hook and is
  unaffected by the limit above.
- **Map, workshop and demo discovery may not find the Steam library.** Several hook modules read
  `HKCU\Software\Valve\Steam` and then `steamapps\libraryfolders.vdf`, which inside the prefix either
  does not exist or holds POSIX paths. If map data or workshop maps are missing, seed the prefix's
  `C:\Program Files (x86)\Steam\steamapps\libraryfolders.vdf` with `Z:\` paths to the real libraries.
- **The host runs under Wine Mono.** Both it and `injector.exe` are .NET Framework 4.x binaries.

## Verification status

A successful build does not prove the hook works in the game. The port is verified only when CS2
boots under Proton with the hook injected, `mirv_filmmaker health` answers, and the in-game
Panorama UI opens and responds.
