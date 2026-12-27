# Local automation

The CLI and JSON Lines paths use NumPy and Pillow without loading Qt. The optional MCP server adds a direct PNG view. A desktop window opens when you start the desktop program, run `prism gui` or invoke `prism` without an operation.

## Command convention

Run `prism --help` and `prism convert --help` for current signatures. CLI positional arguments are listed in order. Image sources go before the output. Use hyphens in CLI names, underscores in JSON and `prism_` plus the JSON name in MCP. For example, `light-audit` becomes `light_audit` and `prism_light_audit`. File-writing operations require a new destination. The desktop Save dialog can explicitly replace a file.

| Task | Operations |
| --- | --- |
| Inspect inputs | `profiles`, `inspect`, `browse`, `audit`, `references` |
| Produce visual evidence | `preview`, `proof`, `palette`, MCP-only `prism_view` |
| Author and revise | `convert`, `solid`, `batch`, `unpack`, `rebuild`, `repair` |
| Work with CMP data | `make_palette`, `tint`, `ramp`, `light_audit`, `remap`, `fill` |
| Work with archives | `extract`, `pack`, `patch_cnd` |
| Prepare an exchange | `handoff`, `overrides`, `zone` |

The one-shot CLI writes the operation's JSON object to stdout. Exit 0 means success, 1 a reported validation or audit issue, 2 a command error. Argument syntax errors also exit 2 with a usage message on stderr. In PowerShell 7, read JSON with `ConvertFrom-Json` and check `$LASTEXITCODE`. With a portable install substitute `& 'C:\Tools\CodaPrism\prism.exe'` for `prism`.

## Persistent agent hook

Start `prism --json-control` as a child process. Write one JSON object per line and flush. Keep paths absolute when a client has a different working directory. The examples assume your own files in the child's current directory.

~~~jsonl
{"id":"scan","op":"inspect","args":{"source":"panel.mat","profile":"mots"}}
{"id":"plan","op":"convert","args":{"sources":["panel.png"],"output":"work/panel.mat","profile":"mots","format":"indexed","palette":"level.cmp","dry_run":true}}
{"id":"apply","op":"convert","args":{"sources":["panel.png"],"output":"work/panel.mat","profile":"mots","format":"indexed","palette":"level.cmp"}}
{"id":"review","op":"light_audit","args":{"source":"work/panel.mat","palette":"level.cmp"}}
~~~

Every response contains `id` and `ok`. Success carries `result`. An execution error carries `error` and usually `kind`. Check nested `result.ok` and `result.check.ok` when present. A successful inspection can report a profile problem. Review the dry-run settings and SHA-256 before continuing, then compare the written hash and inspect the output. Plans do not lock inputs. The server does not run shell commands. Closing stdin ends the process.

## MCP over stdio

Use the portable CLI as the command and `mcp` as its sole argument. An installed Python package also provides `prism-mcp` with no arguments. The server accepts local paths with the user's process permissions. Use trusted clients, give them an explicit workspace and keep original game archives separate from outputs. No listening port or permanent background service is required.

~~~json
{
  "mcpServers": {
    "sith-prism": {
      "command": "C:\\Tools\\CodaPrism\\prism.exe",
      "args": ["mcp"]
    }
  }
}
~~~

For a TOML client see [the opt-in example](../mcp-example.toml). Replace the sample path. The example starts disabled. Enable it for sessions where it is useful. The [agent skill](../skills/sith-prism/SKILL.md) also works with the CLI alone.

`prism_view` returns a PNG up to 768 pixels on its longest side. For original dimensions use `preview` with an unused output path. For an indexed PNG use `--channel indices` and one tile. Missing external palettes display index numbers as shades of gray.

## Enhanced renderer replacements

~~~powershell
prism overrides 'characters.gob::3do/mat/mask.mat' work/MaskHD --path 3do/mat/mask.mat --palette scene.cmp --name MaskHD --albedo high.png --emissive lamps.png --displacement height.png --strength 0.03
~~~

Stage the pack against the **original** engine lookup path and original MAT. The new folder contains `jkgm/materials/MaskHD/metadata.json` and per-cel PNG maps. A single still can serve all cels. Animated inputs need one frame per cel. Supply maps at a common resolution. Without a replacement albedo, Prism decodes the original base image. Repeated signatures select path-only matching for the pack to avoid ambiguity.

The implementation follows the [desktop replacement loader](https://github.com/CodaLilitari/OpenJKDF2-MotS-Fixes/blob/09813a941623ae73ec92409c42131b658932d504/src/Platform/GL/jkgm.cpp). Indexed signatures depend on the palette, transparency flag and original pixels. A byte-level test is distinct from observing a particular build load the pack. For browser and network mod staging, see [JK Zone](zone.md).
