---
name: sith-prism
description: Use Coda Prism for Sith MAT and CMP work, animated Dark Forces BM imports, palette lighting, JKGM packs and game archives, including JKDF2, MotS, DroidWorks, Infernal Machine, Grim, OpenJKDF2, JK Zone, Blender-Sith and RED.
---

# Coda Prism

Use the local `prism_*` MCP tools when present, or the bundled `prism` CLI. In a versioned Windows installation try `$p = "$env:LOCALAPPDATA\Coda\Prism\v0.2.0\prism.exe"`. A source install also supports `python -m prism`. Verify the selected build with `--version` and `profiles`. CLI names use hyphens, MCP and `--json-control` use underscores. Run `prism <operation> -h` for the installed argument order.

## Resolve the material

- Establish the game, active resource roots and override order. `references MODEL --material-dir ROOT` reports slots and ambiguous or missing names. For a RED review open the selected GOB and check `misc/cmp/preview.cmp`. Verify the original in-game path before creating an override.
- Use `browse PACK --all-files --search .3do` for models and `find PACK --search glass --min-mips 2` for surfaces. Quote references such as `'mod.goo::3do/mat/glass.mat'` or `'level.gob::ndy/map.cnd::wall.mat'`. Pass absolute paths to MCP. `inspect SOURCE --profile mots` includes byte identity and structure. An inspection may report an outside-profile file. CLI exit 1 indicates a reported issue and exit 2 an operation or usage error. Check inner validation reports even when a JSON request succeeded.
- Use `prism_view` in MCP or `preview SOURCE PROOF.png --palette LEVEL.cmp --cel 0 --mip 0 --light 63`. Gray without a palette represents indices. A suggested palette is a hypothesis. Verify the level's actual scene and master CMP. For seams use `--tile 3`. Compare rows 0 and 63 and check the alpha channel.

## Edit copies

- To change one plane, `export-mip SOURCE EDIT.png --cel 0 --mip 1 --palette LEVEL.cmp` then `replace-mip SOURCE EDIT.png NEW.mat --cel 0 --mip 1 --palette LEVEL.cmp --dry-run`. Review `affected_cels` because a physical texture may be shared. Use `--indices` only for intentional raw palette numbers. For many edits use `unpack` and `rebuild` or `export-library` and `rebuild-library`. Preserve the companion files of MTM and MAT16S recipes. Use `--changed-only` for sparse overlays. CND updates need the original level and matching layouts.
- For a fresh bake use `convert OFF.png ON.png NEW.mat --profile jk --format indexed --palette LEVEL.cmp --dry-run`. Multiple sources become ordered cels. Use `batch` for distinct outputs. Set `--source-palette` when the original CMP differs. Opt into ordered `--dither` or indexed `--diffusion` individually. Use a new destination and compare the actual receipt with the plan. A dry run cannot lock source bytes.
- Choose the intended retail profile by default. Original software JK and MotS need indexed art. Prefer zero for keyed cutouts, one level for skies, up to four including base for ordinary JK art, one indexed level for DroidWorks. `indy` uses the Jones3D descriptor. For tested GL paths prefer RGB565 and ARGB1555. In `openjk`, `fork` and `jkzone` the 5551 alias selects high-bit alpha. `indy` and `custom` preserve explicit low-bit RGBA5551. `normalize-alpha` is for OpenJK-style cutouts. Keep glow flags distinct from opacity.
- Use `repair SOURCE NEW.goo --dry-run` for overstated mip counts. Check rejected entries and surviving planes before writing. The tool never synthesizes missing pixel data.

## Lighting and enhanced replacements

- `ramp SECTOR.cmp 134 --master LEVEL.cmp --background 32` traces the tables. `light-audit SOURCE LEVEL.cmp` separates fills from texels. For a single destination try `remap SOURCE OLD.cmp NEW.cmp COPY.mat --dry-run`. For several scenes use `fit-palettes SOURCE OLD.cmp NEW_FOLDER A.cmp B.cmp --dry-run`. Check the per-scene errors before accepting an index change. Use `--fullbright exclude` on a new indexed bake to avoid constant-light specks.
- Build `overrides` against the original MAT, exact path, cel and CMP. Pick `fork` for PBR extensions, `openjk` for upstream or `jkgfxmod` for the original compiler. Use `jkgm-coverage PACK BASE --path mat/wall.mat --palettes A.cmp B.cmp` to compare scene bindings. A path fallback can conceal a wrong signature. Check `jkgm-audit` before attributing a failed match to the renderer.
- Tristamus's MotS game importer retains a restricted `saber19` flash set. For a normal Zone mod use `zone` for existing MATs or `zone-bake` to flatten a pack. Review lost channels and keep reports outside the mod. A package fingerprint alone cannot prove transfer or rendering.
- Use `handoff SOURCE NEW_FOLDER --palette LEVEL.cmp` for RED or Blender-Sith. Check `adaptation` and `original/`. The exchange script travels with the kit. Distinguish byte checks, consumer readback, and observed gameplay. Keep user game assets, private paths and captures local unless sharing them is requested.
