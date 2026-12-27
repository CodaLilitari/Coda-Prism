"""Shared entrypoint for both frozen portable executables."""

import sys
from multiprocessing import freeze_support
from pathlib import Path

if __name__ == "__main__":
    freeze_support()
    from prism.updates import launch_if_updated

    launch_if_updated()
    if Path(sys.executable).stem == "Coda Prism":
        from prism.gui import main
    else:
        from prism.cli import main
    raise SystemExit(main())
