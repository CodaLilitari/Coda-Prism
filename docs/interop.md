# Exchange materials with RED and Blender-Sith

Start with the material a model or level names. Keep the original MAT and the scene CMP together. Choose a new folder for each handoff.

## Find material references

~~~powershell
prism references mod/3do/armor.3do --material-dir mod
prism references 'level.gob::jkl/hall.jkl' --material-dir level.gob
prism references mod --material-dir mod
~~~

The report identifies material slots, source lines and the number of referencing face or surface rows across text 3DO, JKL and NDY documents. It also lists explicit MAT tokens in SPR, PAR, COG, TPL and AI files. A binary Grim 3DO with an LDOM header yields its material table and byte offsets. The scan does not validate geometry, evaluate scripts, infer dynamic paths or emulate game load order.

With a material folder, Prism compares basenames case-insensitively against loose files at its root, `mat/` and `3do/mat/`. An archive works as a lookup source too. Every matching path appears in `matches`. Review `missing`, `ambiguous` and `warnings` before replacing anything. Without a lookup source the report lists references only.

A folder scan covers the top level and the direct resource folders `3do`, `jkl`, `ndy`, `spr`, `par`, `cog`, `misc` and `ai`. One scan accepts up to 4,096 documents, 64 MiB per file and 256 MiB in total. For a large library, pass a single document or archive member.

## Prepare the editor files

~~~powershell
prism handoff mod/mat/panel.mat work/panel --palette mod/misc/day.cmp
prism handoff 'level.gob::mat/grate.mat' work/grate --target blender --palette 'level.gob::misc/day.cmp'
~~~

Choose `red`, `blender` or the default `both`. A native handoff copies the original bytes into `mat/`. `exchange.json` records the target, checksums, per-cel dimensions and every stored mip hash. Indexed and solid-color materials need a CMP unless they have an embedded palette. Use a portable filename up to 63 UTF-8 bytes. Kits accept up to 1,024 cels and 32 million top-level pixels.

Check `adaptation` and `format` in the result. An adapted kit keeps the untouched source in `original/` and writes an editor copy under `mat/`. Solid colors, embedded palettes, unusual channel layouts and keyed preview conversions can require RGBA32. Each authored mip is decoded separately.

### Send a blinking lamp to RED

In RED 0.12.0 the static ray bake accepts opaque animations with one texture per cel, in order. If you reordered frames or used the same texture twice, Prism 0.4.0 can put the packed records in that order for you. Use `red` or `both` with an opaque v50 type 2 RGB565 or indexed MAT, 2–16 textured cels and no extra texture flags. Supply the level CMP for indexed art. Each copy keeps every stored mip, including hand-painted detail. The original stays available with its shared bindings.

~~~text
prism arrange lamp.mat flash.mat --order 0 1 0 --profile openjedaii
prism handoff flash.mat lamp-review --target red
~~~

Check that `format` is still `rgb565` or `indexed` before baking. A material with a color key or an alpha channel still needs separate treatment. An RGBA32 preview can show the artwork, but the ray bake rejects its alpha channel. RED averages the cels in linear light with equal weight. The script chooses which cel to display and when to change the light it casts.

Prism writes a standalone `sith_exchange.py` into the kit. Generating a kit through the CLI or the `prism_handoff` MCP tool never starts another program. Run the Python script from a kit you generated yourself. Use the local paths of verified tools and a fresh background process. Keep exchange folders out of distributed game mods. They contain Python code, receipts and possibly original game files.

## Start with RED's Material Picker

Choose **Prism…** on the material and check the displayed source and hashes. **Save and open…** passes a copy to the studio. **Save GOB…** keeps it for later. Opening the GOB never modifies the level. Keep any exported overrides separate until you have checked them in the project.

For a [DroidWorks part](droidworks.md#review-a-part-from-red), RED can send a base, mask, paint palette and display palette together. Prism recognizes a small review GOB by the exact mission or parts layout and keeps its lookup separate from neighboring game files. In a full game library the usual loose override and archive precedence still applies.

A tagged RED review has a short `misc/prism/profile.txt` member. Prism reads exactly four possible values, each followed by LF. It reports `review_profile` through `browse` and selects the corresponding studio preset unless you pinned output settings. Use `--all-files` to include the identifier in the member list. Unknown or oversized identifiers have no effect. A format outside a preset can still require **Custom**. Older review GOBs can be opened manually.

CLI, JSON Lines and MCP accept the project names `jkdf2`, `ijim` and `droidworks`. Their canonical profiles are `jk`, `indy` and `droid`. `mots` is unchanged. Use `prism profiles` for formats, limits and aliases. The studio lists each game once.

For JK or MotS targeting [OpenJedaii](https://github.com/CodaLilitari/OpenJedaii), select `openjedaii` in Prism 0.4.0. RED's `openjkdf2-mots-fixes` ID and the older `fork` name select the same preset. A tagged game review still identifies the source game. Use `droid` for [DroidWorks missions](droidworks.md#droidworks-mission-textures) and `indy` for Infernal Machine materials.

## Check with RED

With [RED's game-aware bridge](https://github.com/CodaLilitari/RED/blob/627c6bb5ceed6a8a80a0c9907051ace56691c5d0/docs/prism.md), use **Prism…** on the selected material. A compiled RED check produced six sample reviews covering a part, a mask, a mission texture, a model texture, an Indy material and an Indy font atlas. Prism 0.3.1's offscreen studio and installed Windows x64 CLI picked the correct game and first material in all six. Painting the corresponding region from either half of the pair changed the same 528 mask pixels and gave the same output digest. These are file and UI checks.

For an exchange kit going the other way, run the checker in the kit.

~~~powershell
python -I work/panel/sith_exchange.py red --executable "$redAgent" --png-dir work/red-images
~~~

Set `$redAgent` to the full path of `red-agent.exe` or the equivalent executable on your platform. The bridge checks the files against their hashes and runs `mat-inspect`. It compares every cel dimension and mip count with the kit. The optional `--png-dir` calls `mat-export-png` once per cel and records PNG hashes. RED's Model Studio can open the kit MAT and matching CMP for a UV inspection on the actual model.

## Import, edit and return from Blender

Use `$sith` for the verified add-on folder ending in `sith` and `$blender` for the Blender executable. The bridge registers that add-on in the background process, compares every raw mip with the kit and calls Blender-Sith’s `importMat`. It saves a material datablock with its cel images packed into a new file. The shader displays cel zero. The other images remain bound to the material.

~~~powershell
& $blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python work/panel/sith_exchange.py -- blender --addon "$sith" --save-blend work/panel.blend
~~~

With a standalone `bpy` installation, use a matching Python and set `$bpySite` to its site-packages directory.

~~~powershell
& $python -I work/panel/sith_exchange.py blender --addon "$sith" --bpy-site "$bpySite" --save-blend work/panel.blend
~~~

Edit the bound images in Blender. Keep the material name, cel order and image dimensions. Pack the revised image data and save a new file. The `--edited` option reopens that file with scripts disabled. Blender-Sith exports the images as a fresh RGBA32 MAT with a single level per cel. Use Prism to select the final profile and regenerate the mip chain.

~~~powershell
& $python -I work/panel/sith_exchange.py blender --addon "$sith" --bpy-site "$bpySite" --edited work/revised.blend --return-mat work/revised.mat
prism inspect work/revised.mat --profile custom
prism convert work/revised.mat work/game.mat --profile jk --format indexed --palette mod/misc/day.cmp --dry-run
prism convert work/revised.mat work/game.mat --profile jk --format indexed --palette mod/misc/day.cmp
~~~

For automated workflows, read the JSON line beginning with `PRISM_EXCHANGE ` after a successful bridge process. The other output may include Blender messages. Save the receipt separately from the mod.

## Reproduce the consumer checks

Run this optional check from the source root. Each run requires a new JSON report path. Omit `--source` to use synthetic inputs only. For a full Blender installation use `--blender "$blender"` in place of `--python` and `--bpy-site`.

~~~powershell
python -B -m bridges.check_consumers --red "$redAgent" --addon "$sith" --python "$python" --bpy-site "$bpySite" --source mod/mat/panel.mat --report work/check.json
~~~

The check generates eight original test cases and optionally accepts an additional loose MAT and `--palette`. It checks native indexed transparency, a nonzero key, solid cels, RGB24, RGB565, RGBA1555, RGBA4444 and RGBA32. It compares every top-level RGBA pixel against RED's PNG, the direct Blender export, and another export after reopening the packed file in a separate process. The report includes absolute local paths. Test output files are temporary.

The Windows check with RED 0.11.0, Blender-Sith 1.4.1-coda.1 and `bpy` 5.1.2 included a local 256 × 256 Starweird material. All 15 cels across the nine cases matched at full resolution. Blender-Sith read all 54 stored mip payloads back with matching hashes. These checks cover editor interchange. In-game rendering and resource selection require separate verification.

The reopening check matters for alpha. On that Blender build, a newly allocated image could hold transparent pixels in memory yet pack as a 24-bit RGB PNG. The bridge pre-binds RGBA image buffers before import so the packed file retains cutouts.

The implementation follows the [RED material reader](https://github.com/CodaLilitari/RED/blob/89920ffbd162b5e93af9049d91e911071f7a249e/src/core/src/assets/mat.cpp), [RED resource lookup](https://github.com/CodaLilitari/RED/blob/89920ffbd162b5e93af9049d91e911071f7a249e/src/core/src/assets/resource_locator.cpp), [Blender-Sith importer](https://github.com/CodaLilitari/blender-sith/blob/v1.4.1-coda.1/sith/material/mat.py) and [Blender-Sith exporter](https://github.com/CodaLilitari/blender-sith/blob/v1.4.1-coda.1/sith/material/matExporter.py). Both tools stay in their own installations.

## Start in RED

[RED's optional Prism bridge](https://github.com/CodaLilitari/RED/blob/0beb220ebc201c80b8209e81b0393f8332d8da0a/docs/prism.md) is available in builds containing that change. In **Material Picker** select a material, or in **Model Studio → UVs** load the material for a selected slot. Choose **Prism…**. **Save GOB…** writes an independent review copy. **Save and open…** also opens the copy in Prism. Select a trusted `prism.exe` or `prism` CLI per session, or set `RED_PRISM` to its absolute path before starting RED.

The package captures the selected bytes and, where applicable, the project or loose preview CMP as `misc/cmp/preview.cmp`. A selected archive can differ from the project's effective override. Check the original path before building a replacement. Save a new MAT in Prism, then point **Loose MAT** at it and **Load material** to inspect the UVs in RED. Neither the loaded model nor the project is rewritten during review.

A compiled RED bridge check captured `Res2.gob::mat/01wblkhd.mat` and its `01narsh.cmp`. The resulting two-member GOB had SHA-256 `4b993baad0919a9d439a2b4fb6bcc320f189e15c1c4257b5c22c9faa2e8f1742`. Prism's studio opened the 128 × 128 wall and chose the enclosed preview CMP. This checks the generated package and its interpretation separately from interactive editor use.

A Windows offscreen test then exercised **Save and open…** in the compiled RED dialog. It used a fresh path with spaces, an ampersand and an apostrophe. A test launcher recorded the two arguments, then ran the 0.2.0 wheel and checked the studio's selected material and CMP. The installed Windows x64 CLI and its MCP `prism_view` decoded the same RGBA pixels. SHA-256 of the 128 × 128 RGBA buffer was `a1b3c62e8d7b30cf72c329893756fdd8c10ea8f9e023431729676ba188e2d89e`. A new `prism_handoff` kit retained the original MAT. This covered the review dialog with an automated file selection and the packaged converters separately.

A second pass used RED's [Windows x64 preview package](https://github.com/CodaLilitari/RED/actions/runs/52084208846) at `0beb220` and the installed Blender-Sith add-on. The [consumer check](#reproduce-the-consumer-checks) passed all nine inputs, including a project texture. The preview package is a separate build from the published RED 0.11.0 binaries.
