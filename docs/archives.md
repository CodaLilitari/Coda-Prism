# Working with material libraries

Use `path::member` anywhere Prism takes a material or palette. Letters in member names are case-insensitive. Both slash styles work. Keep quotes around Windows paths and nested references.

| Library | Read | Write |
| --- | --- | --- |
| ISO 9660 | Supported resource files and nested libraries on a 2048-byte data image | Read only. Save a selected library to a new loose file. |
| Sith GOB and GOO v20 | Directory at the stored offset, including front and end directories | New archive with a front directory. CLI `pack` validates and reads back every MAT and CMP. `patch-library` preserves the original directory layout. |
| Jones3D CND v3 | Loose level or level embedded in a GOB. Material pixels, every cel and every mip | Pixel edits by default. Optional relayout of existing slots in a new CND or enclosing GOB. |
| Original Grim Fandango LABN | Plain name table, original MAT and CMP members | Patch existing members in a new LAB copy |
| Dark Forces GOB | BM images and animations, PAL and paired CMP | Read only. Import art into a new Sith MAT. |

A Jones NDY is a text document. Use `references` for its dependencies. The DroidWorks CD archive includes two duplicated images. The GOB reader groups identical aliases after comparing their bytes and rejects conflicting duplicates.

See [disc images and copy-only patching](patching.md) for ISO paths, direct archive edits, workspace rebuilds and CND relayout. See [DroidWorks paint](droidworks.md) for part discovery across several libraries.

## Browse and extract

In the studio, **Tools → Browsing → Back up replaced MATs and images** is optional. When Save MAT or Export image would change an existing file, it keeps the previous bytes next to it, for example `wall.mat.0123456789ab.bak`. The middle part is the first twelve hex digits of the old SHA-256. An identical backup is reused. A different file at that name blocks the save. To restore, copy the desired backup under a new MAT or image name. The CLI, MCP and library editors still require unused destinations.

In PowerShell 7.3 or later, run these commands from the folder containing your own archives. Choose names from the browse results.

```powershell
prism browse Res2.gob --search .cmp
prism browse Res2.gob --search 00cab
prism inspect 'Res2.gob::3do/mat/00cab01.mat'
prism extract 'Res2.gob::3do/mat/00cab01.mat' work/cab.mat
prism audit Res2.gob --profile jk
```

The default listing includes MATs, CMPs, nested CND textures and Dark Forces BM and PAL files. Use `--all-files` to include other stored members. Use `--offset` and `--limit` to page through results. Extraction needs an explicit destination file. Member names never supply the destination. Select the CMP used by the scene for an indexed preview.

## Create an override

```powershell
prism pack work/override.gob '{"3do/mat/cab.mat":"work/cab.mat"}'
prism audit work/override.gob --profile jk
```

Choose `mat/` for level surfaces and `3do/mat/` for models when those are the paths the consumer resolves. A new archive does not change load priority. Verify the active game path separately. The writer uses ASCII member names up to 127 bytes, refuses duplicate paths and keeps the caller's order. It limits output to the signed 32-bit file seek range. The reader caps individual reads at 512 MiB and directories at 100,000 entries. Use `with prism.archives.open_archive(path) as library` and call `library.names()` and `library.read(member)` to process many assets with a single open file.

## Edit Jones3D materials inside CND

These are illustrative level and material names. Browse your own GOB first.

```powershell
prism browse CD1.gob --search .cnd
prism inspect 'CD1.gob::ndy/level.cnd::wall.mat' --profile indy
prism unpack 'CD1.gob::ndy/level.cnd::wall.mat' work/wall
# Edit the exported PNG planes in work/wall, keeping their dimensions.
prism rebuild work/wall work/wall.mat
prism patch-cnd 'CD1.gob::ndy/level.cnd' work/patched.cnd '{"wall.mat":"work/wall.mat"}'
prism audit work/patched.cnd --profile indy
```

CND stores a table of material descriptions and a combined pixel buffer after its sound bank. Extraction creates a standalone MAT v50 with one texture per cel and preserves the packed pixel bytes and 14-word color descriptor. The enclosing MAT header is synthesized. Its hash describes that export. By default a CND replacement matches the existing dimensions, color descriptor, sequential cels and mip count. Only the packed pixels are stored back into the copied CND. With `--relayout` the new descriptor and buffer sizes are written as needed. No resources are inserted or removed. Materials without stored pixels are skipped. The reader checks material bounds and exact pixel accounting, without validating the unrelated world sections.

## Repair missing mip tails

```powershell
prism repair damaged.goo corrected.goo --dry-run
prism repair damaged.goo corrected.goo
prism audit corrected.goo --profile mots
```

A single loose MAT or `archive.goo::3do/mat/item.mat` can instead be repaired to a new `.mat`. The archive operation scans direct MAT members and writes only corrected entries at their original internal paths. Inspect `written` in the returned JSON. An already valid input yields no output. Any unresolved malformed input blocks the entire write. The report records each changed file's original and corrected SHA-256, the count field offset, the declared level count and the count actually present.

The repair applies only to v50 type 2 materials with one stored texture, a valid declared mip count and a file ending exactly at an earlier complete plane boundary. It changes the count word, preserves all stored pixels and requires strict decode and byte-exact reserialization. It cannot recover missing image detail. It leaves partial planes, files with several stored textures and palette-bearing documents for manual review. After writing, it compares the output against the planned bytes.

### Validation

Local checks decoded the first cel and round-tripped 1,983 MATs from Jedi Knight's Res2.gob, 241 MATs from a community MotS level and 51 MATs apiece from the indexed and RGB565 Light Sith Coda packages. The 22 accompanying CMP files also reserialized exactly. Across four DroidWorks GOBs read from a local disc image, Prism's archive library and codec round-tripped 1,140 MAT and 10 CMP records byte for byte. The CND and LAB tests use independently constructed binary fixtures. These checks establish file handling only.

In a separate test, an SBX MotS v3 GOO had 1,052 materials. Of these, 1,024 loaded unchanged and 28 advertised four mip levels despite ending at a complete earlier level. Ten contained three levels, nine contained two and nine contained only a base level. The dry run and actual operation agreed on the changed hashes. Every corrected material differed only at zero-based byte 136. All 28 passed the MotS file checks on readback. The temporary test overlay and the source game assets are excluded from this project.

| Test file | SHA-256 |
| --- | --- |
| Original GOO before and after | `49c2d136cffb6b6108ea29165d1245262713a7ff9ace472654768ee0e3e0c449` |
| Temporary 28-member GOO | `b6b14557172b95c21fb99f698748070fe6416b25deef9491873df2a6bb203e6d` |

## Reference material

- [Massassi GOB layout](https://www.massassi.net/jkspecs/gob.htm) and [resource lookup](https://www.massassi.net/jkspecs/resmanage.htm).
- [Jones3D resource overview](https://jones3d-the-infernal-engine.github.io/Jones3D-Docs/) and [NDY specification](https://github.com/Jones3D-The-Infernal-Engine/Documentation/blob/main/ndy.md).
- [Urgon CND layout](https://github.com/smlu/Urgon/tree/35b98178787c33957886d701f31e3a86ee0a8fd3/libraries/libim/content/asset/world/impl/serialization/cnd), [serialized sound bank](https://github.com/smlu/Urgon/blob/35b98178787c33957886d701f31e3a86ee0a8fd3/libraries/libim/content/audio/impl/serialization/soundbank_serializer.h) and [OpenJones3D material loading](https://github.com/smlu/OpenJones3D/blob/a675b395a5d5cff238332d091368483b849e8b5b/Libs/sith/World/sithMaterial.c).
- [ScummVM Grim LAB directory reader](https://github.com/scummvm/scummvm/blob/master/engines/grim/lab.cpp).

## Search and rebuild a set

~~~powershell
prism find Res2.gob --search 01w --min-width 64 --min-mips 2 --output matches.json
prism export-library Res2.gob edit-folder --style png --palette 'Res2.gob::misc/cmp/01narsh.cmp' --members mat/01wblkhd.mat
prism rebuild-library edit-folder changed.gob --profile jk --changed-only --dry-run
prism rebuild-library edit-folder changed.gob --profile jk --changed-only
~~~

`find` accepts a directory or archive. Filter by name, pixel format, cel count, size, transparency, emission, mip count and a palette index range. Choose a JSON or text listing. Use the studio Library for thumbnail review. `export-library` preserves the original member names in a manifest and puts each edit in a numbered directory to avoid basename collisions. Use `--style png` for a native workspace, `--style mat16s` for a Mat16 script and bitmaps, or `--style mtm` for MatMaster projects. Check the report for skipped entries. Use the same CMP when editing indexed art.

After editing, `--changed-only` skips members whose serialized bytes match the originals. A selection with zero changes writes no archive. Omit the switch to make a material-only library. The result lacks the other models, scripts and levels from the original game archive. Keep it separate from that archive.

### Smaller mips after an edit

Every stored mip is a file of its own. Repaint only the largest one, and the smaller ones still show the old picture from a distance. `rebuild-library`, `rebuild` and `compile-recipe` name them in `outdated_mips` and `warnings`. The library report also lists every changed material under `edited`.

~~~powershell
prism rebuild-library edit-folder changed.gob --profile jk --changed-only --redraw --palette 'Res2.gob::misc/cmp/01narsh.cmp'
~~~

`--redraw` reduces each repainted mip into the smaller ones you left alone. A mip that you painted yourself stays, and copies that [repeat the picture](codec.md#pictures-over-256-px) keep repeating it. Pass the level's CMP for indexed art, so a redrawn pixel does not land on a color that stays bright in the dark. In the studio tick **Redraw smaller mips of repainted materials**. **Rebuild edited folder** asks.

For Infernal Machine use one level at a time. Keep its original material layout and pixel sizes.

~~~powershell
$level = 'Preview.GOB::ndy/demo.cnd'
prism export-library $level rooms
prism rebuild-library rooms edited.cnd --profile indy --level $level --changed-only --dry-run
~~~

Prism checks that the chosen source level still contains the reviewed MAT bytes. The writer preserves unrelated sections and verifies each supplied material in the copied level. See [verification](verification.md) for the two real level checks.

## Move a single project between editors

~~~powershell
prism recipe wall.mat wall-edit --palette scene.cmp --style mat16s
prism compile-recipe wall-edit/wall.mat16s wall-new.mat --palette scene.cmp --dry-run
prism recipe wall.mat classic-edit --palette scene.cmp --style mtm
prism compile-recipe classic-edit/wall.mtm wall-classic.mat --palette scene.cmp
~~~

Preserve the adjacent BMPs, `.original` and `.json` companions. They retain headers, shared bindings and unedited bytes that an external script cannot represent. The script's `FILENAME` is descriptive. The command chooses the output. Use `--no-preserve` to rebuild from the script and bitmaps alone. Keep referenced bitmaps next to the script. MTM accepts indexed material and up to four stored planes per texture. Use `unpack` for mixed solid and textured cels, nonstandard bit layouts or a mixture of glow and opacity.

## Import Dark Forces

Browse `TEXTURES.GOB` for BM names, then use `prism bm-import 'TEXTURES.GOB::NAME.BM' new.mat --dry-run` with a real member name. Inspect the profile report before writing. The reader decodes raw, RLE and RLE0 columns, switches and animated frames. Indices are carried across unchanged. Use the source PAL to preview and a deliberate remap for the destination scene. BM playback speed is external to MAT.

A Dark Forces CMP contains 32 shade rows. Prism looks for the same-stem PAL beside the CMP or in an adjacent `DARK.GOB`. Preview duplicates each shade row for the 64-position control. The final 128 bytes are outside that simulation. See the [BM specification](https://darkforces.reviews/database/specs/bm-files/) and [The Force Engine reader](https://github.com/TheForceEngine/TheForceEngine/blob/master/TheForceEngine/TFE_Asset/textureAsset.cpp).

## Exchange numbered JKPaint bitmaps

Choose **Tools → Libraries and projects → Export JKPaint bitmaps…** and select the current cel or every cel, in 8-bit or 24-bit color. The CLI accepts a zero-based cel. Omit `--cel` to write the full sequence.

~~~powershell
prism unpack wall.mat edit --palette level.cmp --cel 0 --style jkpaint8
prism rebuild edit new-wall.mat
prism export-library level.gob sheets --palette level.cmp --style jkpaint24
prism rebuild-library sheets patch.gob --changed-only
~~~

`wall1A.bmp` holds the first cel at full size, `wall1B.bmp` its first smaller mip. Keep the companions beside the edited files and leave dimensions unchanged. Indexed BMPs can retain raw index values. A truecolor export of an indexed material needs the correct CMP, as does a conversion from packed pixels to eight bits. The 24-bit format carries color only. Prism restores original opacity or glow information from the companion data. Use the [native mip editor](codec.md) when changing opacity. Inspect the result for disagreements between copies of a shared texture.
