# Local automation

The CLI and JSON Lines paths use NumPy and Pillow without loading Qt. The optional MCP server can return material and DroidWorks previews directly as PNGs. A desktop window opens when you start the desktop program, run `prism gui` or invoke `prism` without an operation.

## Command convention

Run `prism --help` and `prism convert --help` for current signatures. CLI positional arguments are listed in order. Image sources go before the output. Use hyphens in CLI names, underscores in JSON and `prism_` plus the JSON name in MCP. For example, `light-audit` becomes `light_audit` and `prism_light_audit`. File-writing operations require a new destination. The desktop Save dialog can explicitly replace a file.

The 53 shared operations use the same argument definitions in all three interfaces. MCP adds `prism_view` and `prism_droid_view` for 55 tools.

| Task | Operations |
| --- | --- |
| Inspect inputs | `profiles`, `inspect`, `browse`, `find`, `audit`, `references` |
| Produce visual evidence | `preview`, `proof`, `palette`, plus MCP-only `prism_view` |
| Author and revise | `convert`, `solid`, `arrange`, `batch`, `unpack`, `rebuild`, `repair`, `normalize_alpha`, `bm_import` |
| Paint DroidWorks parts | `droid_parts`, `droid_paint`, plus MCP-only `prism_droid_view` |
| Work with physical mips and glow | `export_mip`, `replace_mip`, `emissive`, `split_glow` |
| Work with CMP data | `make_palette`, `edit_palette`, `average_fill`, `tint`, `ramp`, `light_audit`, `remap`, `fill`, `fit_palettes`, `suggest_palette` |
| Edit libraries and projects | `extract`, `pack`, `patch_cnd`, `patch_library`, `export_library`, `rebuild_library`, `recipe`, `compile_recipe` |
| Target replacement loaders | `overrides`, `jkgm_signatures`, `jkgm_compile`, `jkgm_coverage`, `jkgm_audit`, `jkgm_preview`, `jkgm_fallback` |
| Prepare an exchange | `handoff`, `zone`, `zone_bake` |
| Read local updater state | `update_status` |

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

`prism_droid_view` returns the selected painted cel as an indexed PNG. Try `{"source":"sample:iris","edits":{"246":253},"cel":1}`. Use the same edit table with `prism_droid_paint`, a new `output` directory and `dry_run: true` to inspect the input and output hashes, changed mask area and merged regions. See [the workshop guide](droidworks.md).

For [library patches](patching.md), inspect `members` in the dry run. Review `original_sha256`, `input_sha256` and, for CND, `cnd_slots` and `layout_changed`. Set `expected_plan` to the dry run's `plan_sha256` on the next call. A changed plan fails before the destination is published. The write result reports readback and the final archive digest, which should equal `planned_sha256`. This guard is available with `patch_library`, `patch_cnd` and archive-mode `rebuild_library`. After an edit, read `warnings` and `edited`. They name [smaller mips that still show the old picture](archives.md#smaller-mips-after-an-edit). Repeat the dry run with `redraw: true` to include new ones in the plan. Supply `archive` to `prism_rebuild_library` to apply an exported project to a verified copy of its source.

For a [Canyonlands test](patching.md#test-a-canyonlands-material-in-openjedaii), look for `openjedaii` after a successful standalone write. Its `tool` is `indy_run`. Its `arguments.level_sha256` matches the verified CND. Compare that digest with `engine_doctor` in the separately configured OpenJedaii MCP 1.6.0 server. Pass only the arguments to that server. Omit the field for an installed control. A plan hash, a MAT digest and a whole GOB digest each identify something else.

## Verify a replacement

~~~powershell
prism jkgm-signatures 'characters.gob::3do/mat/mask.mat' --palette scene.cmp --target fork
prism overrides 'characters.gob::3do/mat/mask.mat' work/MaskHD --path 3do/mat/mask.mat --palette scene.cmp --name MaskHD --albedo high.png --emissive lamps.png --displacement height.png --strength 0.03
prism jkgm-coverage work/MaskHD 'characters.gob::3do/mat/mask.mat' --path 3do/mat/mask.mat --palettes scene.cmp night.cmp
~~~

Compare the path, cel and signature matches per scene. Check [JKGM](jkgm.md) before staging a pack and [JK Zone](zone.md) before sharing a mod. The [update](updates.md) subcommands for downloads, installation, preferences and rollback stay outside the MCP and JSON Lines registry. `prism_update_status` only reads local state.
