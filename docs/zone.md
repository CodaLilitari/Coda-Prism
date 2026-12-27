# Stage a JKZone mod locally

Use the `zone` command to build a new mod directory from individual material files. The only item inside the new directory is the verified GOB or GOO. Prism returns the receipt separately on standard output. It never starts a game, connects to a host or transfers the files.

```powershell
prism zone wall.mat floor.mat PrismPack --game jk --folder mat --pack-name surfaces
prism zone 'skins.goo::3do/mat/arm.mat' MotSPack --game mots --folder 3do/mat
```

The last positional argument is an unused output directory. Use `--folder mat` for world surfaces and `--folder 3do/mat` for model materials. Each selected file retains its basename. Duplicate names, unreadable MATs, unexpected trailing bytes and failures of the `jkzone` profile check block staging. Source files stay untouched. Only include materials you intend to make available to other players if you later host a session.

For a local test, place the folder under the game's working directory and use `-path PrismPack` with the matching build. Keep that path short and free of spaces. Existing loose files may take precedence. In the checked JKWeb build the Mods picker also recognizes a folder with a single top-level archive of the appropriate extension. Check the active mod in that client before relying on its appearance.

## What the receipt proves

- Each listed MAT has a format, byte count, cel count and SHA-256. Prism reopens the archive and compares the exact stored names and bytes against all selected inputs.
- `sha256` covers the inner GOB or GOO. `mod_fingerprint` covers the deterministic one-file outer package that JKZone derives from the staged folder. Changing the archive filename or adding files to the directory can change this second value. Keep receipts outside the folder.
- The package is capped at 512 MiB, including its inner archive header and directory. The measured native limit is the stricter one across the two checked revisions. Prism bounds the selection to 50,000 materials and uses printable ASCII for short internal paths. JKZone sees one file at the mod root. The texture limits in the `jkzone` profile are authoring presets.
- The fingerprint is a local prediction for that exact directory. It cannot establish transfer, host acceptance, correct load priority or rendering.

## Interoperability check

The native implementation reviewed was OpenJKDF2-MotS-Fixes `09813a941623ae73ec92409c42131b658932d504`, particularly `docs/JKZONE.md`, `src/Main/Main.c`, `src/Main/jkRes.c` and the mod packer in `src/Platform/Networking/JKZone/jkzone_xfer.cpp`. The JKWeb comparison used `packaging/wasm/maps.js` and `mods.js` at `d7480e0fae874d4bb4bad542f358e5f7d44d1d2d`.

Both CLI runs used the synthetic 8 × 8 indexed `wall.mat` fixture in `tests/test_zone.py` with the default `mat` directory and pack name. In Node, the checked JKWeb scripts accepted each output archive name through `validRel` and `packable`. SHA-256 of `Module.jkMods.lib.packFiles(...).bytes` matched Prism's reported mod fingerprint in both cases. The regression test retains these two reference values.

| File | Expected JKWeb mod fingerprint |
| --- | --- |
| `prism.gob` | `5489d3eb75c678822ffaf6fe8c81355ff52fed1c2f46f6708a173eef70135dcb` |
| `prism.goo` | `0751a5491e32af61b63a6c398e3ae6640fa406810f449fef0579ae5f6206b25f` |

## Bake JKGM for an ordinary mod

The [Tristamus web-mp game importer](https://github.com/tristamus/OpenJKDF2/blob/5e3aa80b3c0ddf425959f892df35450f3ec8e617/packaging/wasm/index.html#L9270-L9348) keeps a specific loose MotS `jkgm/materials/saber19` set. Its metadata filter admits the four `3rdflsh_` colors (red, yellow, green and blue), `bry_e11`, `bry_flsh`, `repeat_flsh`, `bow_flsh`, `conc_flsh` and `radicon`. The PNGs must be directly inside the pack directory. This is a game resource import path. Putting a general JKGM pack in a GOO does not make it load through this filter.

For ordinary textures, map each intended engine path to its base MAT. PowerShell 7.3+ preserves these JSON argument quotes.

~~~powershell
$members = '{"mat/01wblkhd.mat":"Res2.gob::mat/01wblkhd.mat"}'
$cmp = 'Res2.gob::misc/cmp/01narsh.cmp'
prism zone-bake work/Relay $members ModFolder --target fork --game jk --palette $cmp --dry-run
prism zone-bake work/Relay $members ModFolder --target fork --game jk --palette $cmp
~~~

`--target` identifies the **source** JKGM dialect. `--game mots` selects GOO output. Review the lost channels per MAT and retain the [editable maps](jkgm.md). Automatic format selection uses RGB565 or high-bit ARGB1555 for cutouts. This workflow builds an ordinary archive and leaves the original pack intact.

In a Node check of the pinned web scripts, a generated `3do/mat/bry_e11.mat` flash replacement survived the restricted importer as one metadata entry and two PNGs. For the ordinary wall marker, the same revision's JS packer returned `c3a80600c7de5c5bf1177451b6adb0d439bad03426934d6cf069651b8fbf358b` for the mod folder. The GOB was byte-identical to the direct RGB565 package and produced the same image in the [native fork](runtime.md). These checks cover script behavior, archive contents and a native renderer. They leave browser rendering and live transfers untested.

## Replay the mod transfer offline

The optional [offline check](../tools/verify_zone.mjs) in this source tree runs the actual [web-mp map](https://github.com/tristamus/OpenJKDF2/blob/5e3aa80b3c0ddf425959f892df35450f3ec8e617/packaging/wasm/maps.js) and [mod](https://github.com/tristamus/OpenJKDF2/blob/5e3aa80b3c0ddf425959f892df35450f3ec8e617/packaging/wasm/mods.js) scripts with the engine's [in-memory filesystem and database](https://github.com/tristamus/OpenJKDF2/blob/5e3aa80b3c0ddf425959f892df35450f3ec8e617/packaging/wasm/test/helpers.mjs). It needs Node.js 22 or newer, a trusted local copy of those three files in their original layout at that revision, the archive and the `mod_fingerprint` from the Prism receipt. The script checks the upstream file hashes after normalizing Windows line endings. It uses no network service or original installation.

From the current Prism source directory, use a new destination. This PowerShell example takes `wall.mat` from your own work.

~~~powershell
$wasm = 'C:\Projects\OpenJKDF2\packaging\wasm'
$receipt = prism zone wall.mat IrisZone --game jk | ConvertFrom-Json
$archive = Join-Path $receipt.output $receipt.archive
node tools/verify_zone.mjs $wasm $archive $receipt.mod_fingerprint
~~~

A passing run returns JSON on stdout. The engine's progress goes to stderr. Two separate simulated clients exchange the mod through in-memory direct and relay paths. The check compares the host's fingerprint with Prism's, delivers the archive to a client without the mod, checks the requested restart directory and every received byte, then rejoins. Rejoining must send no additional frames. Relay frames must respect the 64 KiB limit. The script reads only the chosen archive from the mod, so test the single-file directory produced by Prism without adding other mod files.

The Windows x64 0.2.0 package produced these results. The independent replay agreed with a second run using [the project's own tab and connection fixtures](https://github.com/tristamus/OpenJKDF2/blob/5e3aa80b3c0ddf425959f892df35450f3ec8e617/packaging/wasm/test/mods-test.mjs). Frame counts include both directions, per simulated connection.

| Case | Archive bytes | Direct frames | Relay frames | Rejoin frames |
| --- | ---: | ---: | ---: | ---: |
| JK indexed GOB | 356 | 4 | 4 | 0 |
| MotS indexed GOO | 356 | 4 | 4 | 0 |
| JK indexed and 1555 GOB | 174,712 | 14 | 14 | 0 |
| MotS indexed and 1555 GOO | 174,712 | 14 | 14 | 0 |
| JK baked JKGM wall GOB | 43,812 | 4 | 4 | 0 |

All ten archive comparisons were exact. A deliberately mismatched fingerprint failed. A modified script also failed the revision check. The replay does not run WebAssembly, render a map or exercise a live lobby.
