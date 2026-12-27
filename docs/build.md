# Build and verify

Use Python 3.12 or later. The tested Windows x64 environment used CPython 3.13.14. Put environments, caches, work directories and distribution trees outside the source checkout. Start from the root of a freshly extracted source package.

## Source use

Install the base project for headless conversion or include the GUI and MCP extras. Use a dedicated environment. The example uses PowerShell and uv. A Python virtual environment with pip works too.

~~~powershell
$work = Join-Path $env:LOCALAPPDATA 'PrismBuild'
uv venv --python 3.13 "$work\env"
$python = "$work\env\Scripts\python.exe"
uv pip install --python $python -r windows-requirements.txt
$env:PYTHONPATH = (Get-Location).Path
$env:PYTHONDONTWRITEBYTECODE = '1'
& $python -m prism profiles
& $python -m prism gui
~~~

For a minimal cross-platform source install, use `python -m pip install .` in a separate build copy, or `python -m pip install ".[gui,mcp,dev]"` for development. The console scripts are `prism`, `prism-mcp` and `coda-prism`. On a displayless Linux test host set `QT_QPA_PLATFORM=offscreen` for widget tests. Headless conversion does not need Qt.

## Verification and packaging

~~~powershell
& $python -m ruff check --no-cache prism bridges tools tests
& $python -m ruff format --no-cache --check prism bridges tools tests
& $python -m pytest -q
# Use the 40-character revision of the clean source tree.
& $python -B tools/build_release.py "$work\artifact" $commit windows-x64
~~~

Build on the native target. Use a fresh directory outside the source tree each time. The supported targets are `windows-x64`, `windows-arm64`, `linux-x64`, `linux-arm64`, `macos-x64` and `macos-arm64`. The historical filenames `windows-requirements.txt` and `windows.spec` now cover all six. See [the native workflow](https://github.com/CodaLilitari/Coda-Prism/blob/main/.github/workflows/portable.yml) for Linux system libraries and the Intel Mac build of cryptography using Rust and Homebrew OpenSSL 3 with static linking. All other native environments install wheels. Choose `windows-linux` for both architectures on Windows and Linux in a single run. The workflow accepts a standard Apple silicon runner image for the ARM64 job. If no runner is assigned before a scheduling cancellation, dispatch just that target on the other supported image at the same commit. Check every receipt against the release SHA.

The build script runs the source tests and PyInstaller, collects [dependency notices](dependencies.md), archives the application, re-extracts it, checks the file tree and launches the extracted GUI, CLI and MCP. It verifies a studio capture, a 1555 conversion and a MAT readback. The real MCP client enumerates 55 tools and exercises image content, DroidWorks paint and archive patching, JK upload masks, cel ordering, a detached mip, a rejected overwrite, CMP color and light edits, numbered BMP sets, library exchange, pack coverage and Zone output. The expected refusal can produce an error on stderr. The final tree is checked again before writing the archive receipt to `out/`. On Mac the bundle also passes through `codesign --verify --deep --strict`. Receipts identify a build by commit, target, archive SHA-256 and installed tree hash. Signing the stable [update manifest](updates.md) is a separate publisher step.

The packaged windowed launcher accepts `--studio-proof NEW.png` for an independent screenshot of its original study. Keep both launchers, shared libraries, Qt plugins and notices together.

For external validation see [file verification](verification.md), [editor interchange](interop.md) and the [controlled engine test](runtime.md). These use separate tools and user-owned resources. Keep reports, captures, paths and editing workspaces outside the checkout and distribution.

## Release evidence for 0.3.1

[Prism 0.3.1](https://github.com/CodaLilitari/Coda-Prism/releases/tag/v0.3.1) uses commit `323100dca0d08aaaf2028fc9e8fa5cdb6632aeba`. All four [native jobs](https://github.com/CodaLilitari/Coda-Prism/actions/runs/52110430921) passed on Windows and Linux, each on x64 and ARM64. A second read of every portable archive reproduced its tree digest. Anonymous downloads of all nine attachments matched the local files. The live signed feed verified for all four targets. See [build receipts](https://github.com/CodaLilitari/Coda-Prism/releases/download/v0.3.1/build-receipts.json) and [checksums](https://github.com/CodaLilitari/Coda-Prism/releases/download/v0.3.1/SHA256SUMS.txt).

On Windows x64 and Linux x64 under WSL, the portable 0.3.0 CLI verified the archive offline, installed 0.3.1 from the public feed in an isolated profile and launched it from the original executable. A fresh check reported no newer version. Rollback returned both launchers to 0.3.0 with checks off. The installed Windows x64 build also passed the MCP client test and the [RED review checks](interop.md#check-with-red).

## Release evidence for 0.3.0

[Prism 0.3.0](https://github.com/CodaLilitari/Coda-Prism/releases/tag/v0.3.0) uses source `9bc71eace2fff2f9ee1785c66285e4170ea466c2`. The [native jobs](https://github.com/CodaLilitari/Coda-Prism/actions/runs/52098262581) passed on Windows x64 and ARM64, Linux x64 and ARM64, and Intel Mac. The Apple silicon job was cancelled while waiting for a runner. Its previous portable release remains available separately. Every published archive passed a second extraction and tree check. See [per-target receipts](https://github.com/CodaLilitari/Coda-Prism/releases/download/v0.3.0/build-receipts.json) and [checksums](https://github.com/CodaLilitari/Coda-Prism/releases/download/v0.3.0/SHA256SUMS.txt).

Anonymous downloads of all ten attached files matched their local originals. The public feed verified for all five targets. On Windows x64, the installed 0.2.0 GUI staged 0.3.0 automatically in a temporary profile. The original CLI then launched 0.3.0. On Linux x64 under WSL the 0.2.0 CLI installed the update and selected 0.3.0. Both returned to 0.2.0 with checks off after rollback. Both current CLIs verified the live feed and their archive offline.

The publisher normally requires all target receipts. To reproduce the five-platform selection with the post-release publisher, pass `--omit macos-arm64` to `tools/sign_updates.py sign`. This is an explicit release choice. Missing or mismatched receipts on included platforms still fail publication, and each client verifies its own target. The publisher requires the original local signing identity.

## Release evidence for 0.2.0

[Release 0.2.0](https://github.com/CodaLilitari/Coda-Prism/releases/tag/v0.2.0) uses commit `31c03b234b270b4effe9021f0689c53d954335cb`. [One native run](https://github.com/CodaLilitari/Coda-Prism/actions/runs/52090067660) built and tested Windows x64 and ARM64, Linux x64 and ARM64, and macOS Intel and Apple silicon. [Build receipts](https://github.com/CodaLilitari/Coda-Prism/releases/download/v0.2.0/build-receipts.json) include hashes for the archives, extracted trees and studio proofs. The [checksums](https://github.com/CodaLilitari/Coda-Prism/releases/download/v0.2.0/SHA256SUMS.txt) include a separate tagged source ZIP and the optional Python wheel.

Before publication, all six archives passed a second extraction and tree check. The checks used Windows for the Windows packages and Linux for the POSIX archives, including Mac symlinks. The native runners launched the programs on each matching system. After publication, all 11 attached files were downloaded without a GitHub login. Byte counts and SHA-256 matched the local originals, and the stable feed's signature verified for every target.

The Windows x64 and Linux x64 programs verified both the online catalog and their local archives. In an isolated Windows test a simulated older version ran the 0.2 updater. Notify mode reported the release, the daily check skipped a duplicate request, and automatic mode downloaded and staged the published ZIP. The launcher redirected to the verified 0.2.0 executable. Rollback restored the original selection and disabled scheduled checks. Version 0.1 itself has no updater. Its first upgrade is manual.
