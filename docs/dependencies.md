# Native dependency notices

Run the collector from the project root with the same dedicated Python environment used by PyInstaller. Choose an unused destination in the external staging directory.

```powershell
& $python -B tools/bundle_notices.py "$dist\THIRD-PARTY"
```

The collector copies the interpreter's `LICENSE.txt` where present, installed wheel license directories and other recorded notice files. If the interpreter text is absent, it requests the matching CPython release license from GitHub. It adds [GPL v3](https://github.com/qt/qtbase/blob/v6.12.1/LICENSES/GPL-3.0-only.txt) and [LGPL v3](https://github.com/qt/qtbase/blob/v6.12.1/LICENSES/LGPL-3.0-only.txt) from Qt's release to the Qt folder after checking pinned SHA-256 values. The unmodified Qt texts live in `tools/licenses/qtbase-6.12.1`. To substitute a local copy, append `--license-dir PATH` pointing to a previous verified `Qt` folder containing those two files. A new collection checks their hashes again.

Read `README.txt` and `manifest.json` in the destination. The manifest records package versions, license expressions where available, notice hashes and upstream references. It includes test and build tools even if PyInstaller leaves them out. Check the `missing` list and compare the final binaries, Qt plugins, bundled native libraries and runtime components with their own notices. The collector does not inspect compiled binaries or bundle source archives.

The checked build used Qt, PySide6 Essentials and Shiboken 6.12.1. See the [Qt source release](https://download.qt.io/archive/qt/6.12/6.12.1/single/), [PySide and Shiboken sources](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/), [Qt for Python licenses](https://doc.qt.io/qtforpython-6/licenses.html) and [Qt third-party notices](https://doc.qt.io/qt-6/licenses-used-in-qt.html). The manifest constructs version-specific references from the build environment. Recheck source availability after changing versions.
