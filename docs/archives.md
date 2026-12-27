# Working with material libraries

Use `path::member` anywhere Prism takes a material or palette. Letters in member names are case-insensitive. Both slash styles work. Keep quotes around Windows paths and nested references.

| Library | Read | Write |
| --- | --- | --- |
| Sith GOB and GOO v20 | Directory at the stored offset, including front and end directories | New archive with a front directory. CLI `pack` validates and reads back every MAT and CMP. |
| Jones3D CND v3 | Loose level or level embedded in a GOB. Material pixels, every cel and every mip | New CND with same-layout pixel replacements. Other sections retain their original bytes. |
| Original Grim Fandango LABN | Plain name table, original MAT and CMP members | Read only |

The original Dark Forces archive format is outside this reader. A Jones NDY is a text document. Use `references` for its dependencies. The DroidWorks CD archive includes two duplicated images. The GOB reader groups identical aliases after comparing their bytes and rejects conflicting duplicates.

## Browse and extract

In PowerShell 7.3 or later, run these commands from the folder containing your own archives. Choose names from the browse results.

```powershell
prism browse Res2.gob --search .cmp
prism browse Res2.gob --search 00cab
prism inspect 'Res2.gob::3do/mat/00cab01.mat'
prism extract 'Res2.gob::3do/mat/00cab01.mat' work/cab.mat
prism audit Res2.gob --profile jk
```

The default listing includes MAT and CMP assets. Use `--all-files` to include other stored members. Use `--offset` and `--limit` to page through results. Extraction needs an explicit destination file. Member names never supply the destination. Select the CMP used by the scene for an indexed preview.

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

CND stores a table of material descriptions and a combined pixel buffer after its sound bank. Extraction creates a standalone MAT v50 with one texture per cel and preserves the packed pixel bytes and 14-word color descriptor. The enclosing MAT header is synthesized. Its hash describes that export. A CND replacement matches the existing dimensions, color descriptor, sequential cels and mip count. Only the packed pixels are stored back into the copied CND. No resources are inserted or removed. Materials without stored pixels are skipped. The reader checks material bounds and exact pixel accounting, without validating the unrelated world sections.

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
