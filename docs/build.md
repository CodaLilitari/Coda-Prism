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
& $python -m pytest -q
& $python -m ruff check --no-cache prism bridges tools tests
& $python -m PyInstaller --workpath "$work\build" --distpath "$work\dist" windows.spec
$dist = "$work\dist\CodaPrism"
& $python tools/bundle_notices.py "$dist\THIRD-PARTY"
Copy-Item -LiteralPath 'LICENSE','LICENSE-ADDENDUM.md','NOTICE','README.md','mcp-example.toml','docs','skills' -Destination $dist -Recurse
$env:PRISM_TEST_EXE = "$dist\prism.exe"
& $python -m pytest tests/test_mcp.py -q -s
~~~

Use fresh paths for each build. The spec emits a windowed launcher and a console launcher that share libraries. The executable names select their entry points. Retain both names, the Qt DLLs and plugins in `_internal`, and the notices. See [dependency notices](dependencies.md) for offline packaging.

The full local test run passed 63 tests and 206 subtests with both optional components installed. The MCP test launches an actual stdio process, lists all 27 tools and checks conversion, inspection, image content, CMP generation, light rows and refusal of an overwrite. The refusal produces an expected error on stderr. The GUI test runs the application's own widgets without taking over the desktop. The packaged studio also supports `--studio-proof OUTPUT.png` to save the built-in study view to a fresh path.

For external validation, follow [editor interchange](interop.md) and the [controlled engine test](runtime.md). These require separate tools and user-owned game resources. Keep local reports, paths and captures outside source and public packages. The retail corpus and any generated workspaces are not test dependencies.
