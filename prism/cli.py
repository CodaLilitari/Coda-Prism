"""A single registry supplies the CLI, JSON Lines and MCP signatures."""

import argparse
import inspect
import json
import sys
from typing import get_args, get_origin, get_type_hints

from . import __version__, updates
from .operations import COMMANDS


def emit(obj):
    print(json.dumps(obj, ensure_ascii=True, allow_nan=False), flush=True)


def respond(request):
    result = {"id": request.get("id") if isinstance(request, dict) else None}
    try:
        if not isinstance(request, dict) or request.get("op") not in COMMANDS:
            raise ValueError(f"Use op from {', '.join(COMMANDS)}")
        fn = COMMANDS[request["op"]]
        result["result"] = fn(**request.get("args", {}))
        result["ok"] = True
    except Exception as exc:
        result.update(ok=False, error=str(exc), kind=type(exc).__name__)
    return result


def control():
    for line in sys.stdin:
        try:
            emit(respond(json.loads(line)))
        except (ValueError, TypeError) as exc:
            emit({"id": None, "ok": False, "error": str(exc)})
    return 0


def parser():
    p = argparse.ArgumentParser(
        prog="prism", description="Coda Prism • Sith material studio"
    )
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument(
        "--json-control",
        action="store_true",
        help="Serve newline-delimited JSON on standard input/output",
    )
    sub = p.add_subparsers(dest="command")
    updates.setup_parser(sub)
    sub.add_parser("mcp", help="Start the MCP server on stdio")
    gui = sub.add_parser("gui", help="Launch the desktop studio")
    gui.add_argument("source", nargs="?")
    for name, fn in COMMANDS.items():
        c = sub.add_parser(
            name.replace("_", "-"), help=fn.__doc__, description=fn.__doc__
        )
        hints = get_type_hints(fn)
        for k, param in inspect.signature(fn).parameters.items():
            t = hints[k]
            required = param.default is inspect.Parameter.empty
            if type(None) in get_args(t):
                t = get_args(t)[0]
            args = {}
            if t is bool:
                args["action"] = argparse.BooleanOptionalAction
            elif get_origin(t) == list:
                args.update(nargs="+", type=get_args(t)[0])
            elif t is dict or get_origin(t) == dict:
                args.update(type=json.loads, metavar="JSON")
            else:
                args.update(type=t)
            if not required:
                args.update(default=param.default, help=f"Default: {param.default}")
            if k == "profile":
                args["help"] = (
                    f"Target profile (default {param.default}). See prism profiles "
                    "for aliases including jkdf2, ijim, droidworks and openjedaii."
                )
            elif k == "target" and param.default in ("fork", "jkgfxmod"):
                args["help"] = (
                    f"JKGM loader (default {param.default}). Choose openjedaii "
                    "(fork), openjk, jkzone or jkgfxmod."
                )
            c.add_argument(k if required else "--" + k.replace("_", "-"), **args)
    return p


def main(argv=None):
    a = vars(parser().parse_args(argv))
    control_mode = a.pop("json_control")
    cmd = a.pop("command")
    if control_mode:
        return control()
    try:
        if cmd == "update":
            emit(updates.operate(**a))
            return 0
        if cmd == "mcp":
            from .server import main as serve

            serve()
            return 0
        if cmd in ("gui", None):
            from .gui import main as launch

            return launch(a.get("source"))
        result = COMMANDS[cmd.replace("-", "_")](**a)
        emit(result)
        return (
            1
            if not result.get("ok", True) or not result.get("check", {}).get("ok", True)
            else 0
        )
    except Exception as exc:
        emit({"ok": False, "kind": type(exc).__name__, "error": str(exc)})
        return 2
