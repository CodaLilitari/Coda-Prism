"""Local Model Context Protocol transport. No socket listener or shell commands."""

import base64
from functools import wraps

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ImageContent

from . import __version__
from .core import png
from .droid import load_part
from .operations import COMMANDS, render


def handle(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
            raise ToolError(str(exc)) from exc

    return run


def create_server():
    server = MCPServer(
        "Coda Prism",
        version=__version__,
        instructions=(
            "Local MAT tools. Use absolute paths. Archive members use path::member. "
            "Inspect first. For indexed textures select the matching CMP. Use convert with "
            "dry_run first. Writes require new destinations. Profile checks are not game tests. "
            "For a saved campaign CND, verify the internal level and whole-file SHA-256 "
            "against engine_doctor. Use openjedaii.arguments with OpenJedaii 1.7 "
            "indy_inspect and indy_run. Confirm testLevel.gameRead for live tests."
        ),
    )
    for name, fn in COMMANDS.items():
        server.tool(name="prism_" + name, structured_output=True)(handle(fn))

    @server.tool(name="prism_view", structured_output=False)
    @handle
    def view(
        source: str,
        palette: str | None = None,
        cel: int = 0,
        mip: int = 0,
        light: int = 63,
        channel: str = "rgba",
        tile: int = 1,
    ):
        """Return a PNG preview directly to the agent. Without a CMP, external indexed colors appear gray. Channels jk16, jk16-alpha and jk16-changes simulate classic 16-bit upload."""
        im = render(source, palette, cel, mip, light, channel, tile)
        im.thumbnail((768, 768))
        return ImageContent(
            type="image",
            mime_type="image/png",
            data=base64.b64encode(png(im)).decode("ascii"),
        )

    @server.tool(name="prism_droid_view", structured_output=False)
    @handle
    def droid_view(
        source: str,
        edits: dict[str, int] | None = None,
        mask: str | None = None,
        palette: str | None = None,
        labels: str | None = None,
        scene: str | None = None,
        cel: int = 0,
        light: int | None = None,
    ):
        """Preview a DroidWorks paint plan on one cel as an indexed PNG without writing files."""
        part = load_part(source, mask, palette, labels, scene)
        im = part.paint(edits).preview(cel, light)
        return ImageContent(
            type="image",
            mimeType="image/png",
            data=base64.b64encode(png(im)).decode("ascii"),
        )

    return server


def main():
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
