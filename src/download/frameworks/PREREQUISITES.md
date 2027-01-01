# Host prerequisites

`update_frameworks` reports host prerequisites by default and leaves them untouched. Add
`--update-prerequisites` to install missing rows and update behind ones. `--only` and `--category`
runs skip the report.

```text
scripts/windows/update_frameworks.bat --check-only
scripts/windows/update_frameworks.bat --update-prerequisites
scripts/linux/update_frameworks.sh --check-only
scripts/linux/update_frameworks.sh --update-prerequisites
python -m src.download.frameworks.prerequisites --update --yes
scripts/windows/update_all.bat --update-prerequisites
```

The table has four columns: prerequisite, current, latest and status. Status is `current`,
`available`, `missing` or `unknown`. Missing rows install the newest eligible release. Available
rows update to it. Unknown latest versions are reported and skipped. The standalone module supports
`--update` for an explicit prerequisite pass and asks for consent once.

## Automatic prerequisites

All automatic rows use the aged-adoption window in
[adoption.py](../../config/shared/adoption.py), default three days. Age comes from PyPI upload
times, LunarG artifact `Last-Modified`, apt candidates, TheRock index modification times and the
Visual Studio bootstrapper `Last-Modified` header. Missing stamps count as aged under the shared rule.

| Prerequisite | Target | Required for | Install location |
| --- | --- | --- | --- |
| CMake | Both | Native and framework source builds | Workspace tool binary directory |
| Ninja | Both | Native builds with the Ninja generator | Workspace tool binary directory |
| Vulkan SDK | Both | Vulkan builds for llama.cpp and Whisper, shader compilation | Platform data Vulkan SDK folder, newest version |
| ROCm SDK | Both | HIP builds and runtime for llama.cpp HIP, HRX, PolyStrata and Caldera | Linux Ubuntu ROCm packages under the platform ROCm prefix, Windows newest TheRock archive |
| Visual Studio Build Tools | Windows | C++ compiler, linker and Windows 11 SDK for native builds | System Build Tools install directory |

The Linux row unpacks Ubuntu ROCm packages into the platform ROCm prefix. Ubuntu
ships ROCm 7.1 (hipcc 7.1.1, runtime 7.1.52801). Windows extracts the stable TheRock archive with `hipcc`, clang, HIP runtime libraries, `hipcub` and `rocprim`. CMake and Ninja install from PyPI
platform wheels into the workspace tool binary directory, which native build paths prepend to
`PATH`. Visual Studio installs `Microsoft.VisualStudio.Workload.VCTools`,
`Microsoft.VisualStudio.Component.Windows11SDK.26100` and recommended components and needs
elevation.

Host SDKs live under `runs/state/platform`, keeping shared `data/` OS-agnostic. Bindings in
[windows/paths.py](../../shared/platform/windows/paths.py) and
[linux/paths.py](../../shared/platform/linux/paths.py) pick the newest installed version and keep
prior constants as fallback. Environment overrides remain.

## OS-managed prerequisites

These rows come from the operating system or an existing workspace toolchain. The report includes
package-manager rows and `--update-prerequisites` runs the package manager for them. Package
manager commands may ask for elevation.

| Requirement | Target | Required for | Install or update |
| --- | --- | --- | --- |
| Git | Both | Checkouts, source builds, updates and repository operations | Prerequisite row. Windows uses winget, Linux uses apt |
| Python 3.14 and venv | Both | Workspace scripts, tools, launchers and tests | Install the interpreter or deploy uv, then run `scripts/windows/models/sync_python_env.bat` |
| uv | Both | Python environment sync and uv tools | Toolchain row in `update_frameworks` |
| pip | Both | Python package updates inside the workspace venv | Toolchain row in `update_frameworks` |
| Node and npm | Both | Workbench frontend build and frontend checks | Toolchain row in `update_frameworks` |
| Bun | Both | Harness policy tests and Bun tooling | Toolchain row in `update_frameworks` |
| C++ compiler | Linux | Native and framework source builds | Prerequisite row using apt `build-essential` |
| eSpeak NG | Linux | AudioCpp speech synthesis runtime | Prerequisite row using apt `espeak-ng` |
| eSpeak NG addition | Windows | AudioCpp speech synthesis runtime | AudioCpp framework row for `audiocpp/additions/espeak-ng` |
| GPU driver and device access | Both | HIP runtime and Vulkan device execution | Windows Adrenalin driver. Linux `amdgpu` driver with access to the GPU device nodes |
| Disk space | Both | SDKs, model weights and build trees | Keep several gigabytes free |

The Linux apt rows compare installed versions with `apt-cache policy` candidates and run
`sudo apt-get install -y`. The Windows Git row compares `winget show` with `git --version` and runs
`winget install --upgrade`. Repository feeds have no release timestamp, so the shared missing-stamp
rule treats candidates as aged. Driver and disk requirements stay manual.
