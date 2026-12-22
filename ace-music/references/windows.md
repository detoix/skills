# Native Windows

Run the bundled Python launcher directly on Windows. Use a 64-bit Python interpreter and a matching native C++17 toolchain. Downloads, source checkouts, Release builds, executables, DLLs, and installation metadata stay in the skill's ignored `.runtime/` directory.

## Prepare the host

Resolve the actual skill and project paths before running commands. In PowerShell, inspect `Get-Command py, git, cmake, curl.exe, ffmpeg, ffprobe` and `py -3 --version`. The Python helpers need only the standard library.

Install Visual Studio Build Tools 2022 or newer with **Desktop development with C++**, including an MSVC x64 toolset, MSVC OpenMP components, and a Windows SDK. Use CMake 3.20 or newer. Keep Git, CMake, Python, `curl.exe`, FFmpeg, and ffprobe available to the same process.

## Build and verify

Set `$AceBackend` to the backend selected for the host (`cpu`, `vulkan`, `cuda`, or `hip`). Run these commands from the repository root:

```powershell
$AceSkill = (Resolve-Path '.\ace-music').Path
py -3 "$AceSkill\scripts\ace.py" setup --backend $AceBackend --build-only --jobs 4
py -3 "$AceSkill\scripts\ace.py" check --binaries-only
py -3 "$AceSkill\scripts\ace.py" devices
```

These commands check out the pinned `0xShug0/audio.cpp` revision and compile `audiocpp_cli.exe` and `audiocpp_server.exe` with only the `ace_music` family linked, without downloading weights or running inference. The installer stages executables and accompanying `.dll` files and rolls back to the prior binary directory if verification fails.

To download and verify the default `ace-music-v1-flash-q8_0.gguf` package (or pass `--model` before `setup` to choose `q4_0` or `f16`):

```powershell
py -3 "$AceSkill\scripts\ace.py" setup --backend $AceBackend --jobs 4
py -3 "$AceSkill\scripts\ace.py" check --hash
```

The launcher uses a Windows file lock, puts `.runtime\bin` on the child `PATH`, and launches generation below normal priority. Pass paths as separate quoted arguments, including paths containing spaces.

## Optional GPU builds

- **Vulkan:** install a compatible GPU driver and Vulkan SDK with `glslc` and SPIR-V headers, confirm `vulkaninfo --summary`, then run `setup --backend vulkan --jobs 4`.
- **CUDA:** install an NVIDIA driver and CUDA Toolkit 12.0+ compatible with your MSVC toolset, then run `setup --backend cuda --jobs 4` (optionally `--cudnn-conv2d` if cuDNN dev libraries are installed).
- **HIP:** install the AMD HIP SDK and pass `--backend hip --gpu-targets gfxXXXX` as needed.

## Maintainer checks

Run `py -3 -m unittest discover -s ace-music/tests -v` from the repository root. On Windows, also run the `--build-only` and `--binaries-only` checks above and verify GPU inference on target hardware.
