"""Shared entrypoint for both frozen Windows executables."""

import sys
from pathlib import Path
from multiprocessing import freeze_support

if __name__ == "__main__":
    freeze_support()
    if Path(sys.executable).stem == "Coda Prism":
        from prism.gui import main
    else:
        from prism.cli import main
    raise SystemExit(main())
