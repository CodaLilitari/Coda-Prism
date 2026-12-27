# Measured compatibility

The file checks below used owner-supplied installations, private project assets and public demos. No source art, game files or screen captures are needed for Prism's automated tests or bundled with the application. A game profile is an authoring recommendation. A positive file check by itself cannot establish rendering in a particular executable.

## Physical mip planes

From a source setup, run `python -B tools/verify_planes.py Res2.gob JKMRES.GOO gfdemo01.lab Preview.GOB`. Choose one or more of your own files. The report includes archive hashes, format counts and errors. Every nonempty MAT and every CMP is serialized back to the source bytes. Each version 50 physical plane is exported unlit and re-imported through both image codecs. The check compares the **packed pixel bytes** of the original level and each return, including the actual palette indices. It counts shared levels once. A solid cel has no stored texture.

| Input | Nonempty MAT | CMP | Physical levels | PNG exact | BMP exact |
| --- | ---: | ---: | ---: | ---: | ---: |
| Jedi Knight `Res2.gob` | 1,983 | 21 | 3,937 | 3,937 | 3,937 |
| Mysteries of the Sith `JKMRES.GOO` | 3,559 | 11 | 6,263 | 6,263 | 6,263 |
| Grim Fandango demo `gfdemo01.lab` | 103 | 12 | 172 | 172 | 172 |
| Infernal Machine demo `Preview.GOB` | 747 | 0 | 1,220 | 1,220 | 1,220 |
| DroidWorks `dwCD.gob` | 601 | 10 | 752 | 752 | 752 |
| DroidWorks `dwHD.gob` | 509 | 0 | 512 | 512 | 512 |
| DroidWorks `dwMin.gob` | 30 | 0 | 30 | 30 | 30 |
| Light Sith Coda, both editions | 102 | 0 | 408 | 408 | 408 |
| Starweird, both editions | 14 | 0 | 56 | 56 | 56 |
| **Total** | **7,648** | **54** | **13,350** | **13,350** | **13,350** |

MotS contains one zero-length placeholder rejected by the reader. Its separate, nonempty v10 sky was checked for original-byte readback and excluded from the v50 plane edits. The [source inventory](codec.md) gives the original archive identities. The additional DroidWorks archive `dwStream.gob` contained no MAT or CMP entries. For indexed plane tests we used `misc/deploy.cmp` from `dwCD.gob` across the DroidWorks set and `01narsh.cmp` across the two modeling projects. These are diagnostic palettes. Loose Starweird files were packed into temporary GOBs. The two editions per model are indexed and RGB565. Counts are per entry and may include repeated art.

The tests ran against [the 0.2.0 source](https://github.com/CodaLilitari/Coda-Prism/tree/31c03b234b270b4effe9021f0689c53d954335cb). Separately, the extracted Windows x64 program ran `audit` through JSON Lines on the same MAT sets. All 7,648 nonempty cases were byte-exact. The MotS placeholder `00skyline.mat` failed as expected. The legacy `01narsky.mat` was preserved and failed the v50 and material-type profile checks.

Three whole-library passes exported all 1,983 JK materials as native PNG workspaces, Mat16S projects and MTM projects, retaining Prism companions. After each rebuild, all 1,983 names and payloads matched the inputs. The three material-only GOBs had the same SHA-256, `fedf82a5874c70d33e6e6a0fe1c8de81d25b7e1fef0581cdd288d59bc66686a0`. This is a Prism round trip. A vintage editor can discard fields a script does not express.

### Numbered bitmaps and CMP edits

Two additional JKPaint-style exports of the same JK library produced **4,051 bitmaps apiece** in 8-bit and 24-bit mode. With the companion data present, all 1,983 input MATs in each pass survived an unchanged rebuild byte for byte. The numbered format includes per-cel records and color swatches, so its file count differs from the physical plane count. This verifies Prism's two ends of the workflow.

All 21 JK and 11 MotS native v30 CMPs produced the same SHA-256 in an unchanged edit plan. Replacing index 175 with its RGB complement changed exactly those three bytes in each output. All tables remained intact, including the 27 palettes with blend data. For `01wblkhd.mat` under `01narsh.cmp`, the [average fill](colormaps.md) plan changed the first cel's fill from 57 to 90. The texture data did not change.

## Other material families

- **Infernal Machine**. The [1999 demo](https://archive.org/details/IndianaJonesandtheInfernalMachine_1020) supplied 19 standalone MATs and 728 CND materials. Counts were 542 RGB565, 181 low-alpha RGBA4444 and 24 literal low-alpha RGBA5551. These alpha descriptors use mode 2 with a clear texture flag. See [Jones3D's writer](https://github.com/smlu/OpenJones3D/blob/a675b395a5d5cff238332d091368483b849e8b5b/Libs/rdroid/Engine/rdMaterial.c). Replacing all 424 materials in `ndy/jones3dstatic.cnd` and all 304 in `ndy/demo.cnd` with their unchanged exports preserved both entire files. A controlled single-pixel edit changed exactly two bytes in each separate copy.
- **Grim Fandango**. The [English demo](https://downloads.scummvm.org/frs/demos/grim/grim-win-demo1-en.zip) supplied 99 type-2 and four type-3 indexed materials and 12 colormaps. The [related loader](https://github.com/scummvm/scummvm/blob/master/engines/grim/material.cpp#L104-L152) reads base images. Prism keeps additional stored planes on inspection. Use one level for new Grim art. The original LAB reader does not write a LAB.
- **Dark Forces**. The separate BM importer decoded 893 textures, 928 total frames, including 14 switches and four animations. There were 111 transparent frames. The data check also read 15 PALs and 14 CMPs with their matching palettes. BM conversion preserves indices. Playback timing and Dark Forces-specific palette effects require separate handling.

| Data file | SHA-256 |
| --- | --- |
| `Preview.GOB` | `6824df1c6da49fb8e2ee93447853a6ba2854d49986ae40aeb29696cc8f58826e` |
| `ndy/jones3dstatic.cnd` | `bbedbf2662fe9b7117efca116dbcf60afa10c1fea599d2e080b13c0fe03e51da` |
| `ndy/demo.cnd` | `fe17fc2a0043ba617475b23ac49485a70ddbd3bdade088343e9146ee3e3fb616` |
| `gfdemo01.lab` | `3abe7ea4607ea4b8e01d5320bd4cd7ba4e5dd7a44f4b6bb9c87940789de46109` |

## A repair that matters to two loaders

[The Old Mill](https://www.massassi.net/levels/files/1495.shtml) provides a reproducible difference among the three OpenJKDF2 lines. Of 33 MATs in the GOB, 28 needed no change. Five declared four levels and ended cleanly after fewer complete planes. `beam3`, `beam4` and `border` had three each. `beam5` and `border2` had two each. [Repair](archives.md) changed only byte 136 in each recovered MAT. The sparse overlay contains exactly those five files.

| `rdMaterial_LoadEntry` source | Original accepted | Corrected accepted |
| --- | ---: | ---: |
| [Upstream](https://github.com/shinyquagsire23/OpenJKDF2/blob/c2bacb4fd4ec8df390c3080ba879764a53c0d403/src/Engine/rdMaterial.c) | 0/5 | 5/5 |
| [MotS Fixes](https://github.com/CodaLilitari/OpenJKDF2-MotS-Fixes/blob/d6aa6b392117690fda995cad65ae301303366bb5/src/Engine/rdMaterial.c) | 0/5 | 5/5 |
| [Tristamus web-mp](https://github.com/tristamus/OpenJKDF2/blob/5e3aa80b3c0ddf425959f892df35450f3ec8e617/src/Engine/rdMaterial.c) | 5/5 | 5/5 |

This was a focused reader test, 30 calls on Linux x64. Each unchanged reader translation unit was compiled with Clang against the same kit headers at `09813a9`, with SDL2 rendering, JKGM support, padded buffers and stand-ins for logging and JKGM. The web branch recovered the shorter chain itself. No complete game was launched for this comparison.

The input GOB was `c92de979b8fe4d4ff2c64a79eba65139b4730dd0c59da73834b3d0d1d145541e`. The overlay was `5e725b5aafac19085c5d656cc25a40d5b049feccc0fd1591ff0c4416a5379b16`.

## What was run

For editor-level checks, see [RED and Blender-Sith](interop.md). For actual rendered images, [the controlled engine study](runtime.md) covers retail JK and MotS executables under Wine, complementary alpha masks, a specific OpenJKDF2-MotS-Fixes build, stock controls, new indexed and packed files, a 5551 layout comparison and JKGM selection. The [Zone study](zone.md) checks JavaScript import, packing and offline transfer between simulated clients. Native period hardware, DroidWorks, Infernal Machine and Grim Fandango gameplay, browser gameplay and a live multiplayer transfer remain outside these results.
