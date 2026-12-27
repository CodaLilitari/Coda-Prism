---
name: sith-prism
description: Use Coda Prism to inspect, author, compare, repair and stage Sith MAT textures, CMP palettes and game material archives for JKDF2, MotS, DroidWorks or Infernal Machine, including Blender-Sith, RED, JK Zone and OpenJKDF2 exchanges.
---

# Coda Prism

Use the local Prism MCP tools if present. Otherwise use the equivalent CLI. In Windows PowerShell, locate the installed portable CLI through `$p = "$env:LOCALAPPDATA\Coda\Prism\v0.1.0\prism.exe"` or use a known project build. Check `& $p --version` and `& $p profiles`. A source install exposes `prism` or `python -m prism`. Tool names are `prism_<operation>` using underscores. CLI names use hyphens. Run `prism <operation> -h` for signatures. Work headlessly unless the request needs the studio.

## Locate the source

- For a model or level use `references SOURCE --material-dir MODROOT`. Inspect missing and ambiguous basenames. Resolve the actual game, mod, search order, scene CMP, cel and mip before diagnosing a visual problem.
- `browse PACK --search glass` lists members. Quote paths like `'mod.goo::3do/mat/glass.mat'` or `'level.gob::ndy/map.cnd::wall.mat'`. Use `browse PACK --all-files --search .3do` for model discovery and `references 'mod.gob::3do/character.3do' --material-dir mod.gob` to resolve its slots. Pass absolute paths to MCP.
- Use `inspect SOURCE --profile mots` for byte identity and structure. Profile warnings describe the tool's authoring choices. CLI exit 1 can mean a readable file outside a preset. Exit 2 means an operation failed. Use `audit` for an archive or a single folder without recursion.

## Make the smallest useful proof

1. Use `prism_view` to see a cel directly. CLI equivalent is `preview SOURCE proof.png --palette LEVEL.cmp --cel 0 --mip 0 --light 63`. Grayscale without a CMP represents indices. Row 0 and row 63 expose fixed-light artifacts. For tiled seams use `--tile 3`.
2. Use `unpack SOURCE NEW_FOLDER --palette LEVEL.cmp` then `rebuild NEW_FOLDER NEW.mat` for selected mip edits. An unchanged workspace should reproduce the input hash. Preserve indexed PNG tables, or intentionally convert edited levels to RGBA for requantization. Rebuild leaves untouched mips alone. A shared physical texture affects every cel bound to it.
3. For a new bake use `convert frame1.png frame2.png NEW.mat --profile jk --format indexed --palette LEVEL.cmp --dry-run`. Review resize, alpha, palette and mip choices, then omit `--dry-run` to write. Use `--source-palette` when converting between CMPs or moving an indexed source to RGB565. If an archive lacks its own CMP, explicitly identify the diagnostic palette and avoid treating it as scene evidence. Multiple inputs to convert are ordered cels. Use `batch` for separate outputs. Author in fresh destinations and verify the returned hashes and a decoded preview.
4. Default to retail JK or MotS for their game. JK uses up to four levels counting the base. Prefer one level for skies, one indexed level for DroidWorks. Software JK/MotS needs indexed output. For true-color acceleration use RGB565 or test ARGB1555 cutouts. Use `--fullbright exclude` for unwanted glowing texels with a complete CMP. Choose `indy` for Jones3D. Only choose `openjk`, `fork`, `jkzone` or `custom` for an intended enhanced target.
5. For overstated mip counts, run `repair SOURCE NEW.goo --dry-run` first. Only complete surviving levels qualify. The overlay contains just the changed members. A partial last plane needs review.

## Check software lighting

- Inspect the CMP itself. Compare constant indices (`fullbright`) with `identity`, `constant_nonblack` and `row63_changed`. Use `ramp SECTOR.cmp 134 --master LEVEL.cmp --background 32` to trace a sector through a master. A masked zero texel can be skipped before the blend lookup.
- Use `light-audit SOURCE LEVEL.cmp` for actual stored texels and the separate fill colors. `fill SOURCE NEW.mat 2 5` changes the two fill indices in a two-cel MAT. A light baker may sample the final fill independently of the image.
- Prefer `remap SOURCE OLD.cmp NEW.cmp NEW.mat --dry-run` for an indexed art transfer that keeps the native mip planes and texture bindings. Use `convert` for a fresh bake. For a sector effect, use `tint MASTER.cmp NEW.cmp 1 0.8 0.6` on a neutral master. Do not rebake every texture just to preview a tint.

## Exchange

- Use `handoff SOURCE NEW_FOLDER --palette LEVEL.cmp` for RED/Blender-Sith. Check `adaptation` and `original/`. The generated kit includes the standalone exchange script. Read the distribution's `docs/interop.md` for real consumer checks. Keep scripts and receipts outside game packages.
- Use `zone a.mat b.mat NEW_MOD --game mots --folder 3do/mat` for a clean mod directory. Keep the returned fingerprint separate. Use `overrides` for a desktop JKGM pack, with the precise game path, scene CMP and source MAT. The browser route has separate packaging behavior.
- State which bytes, pixels, consumers and game scenarios were actually tested. A predicted fingerprint does not establish transfer. A studio proof does not establish in-game appearance.

