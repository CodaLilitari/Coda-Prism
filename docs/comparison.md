# Material utility comparison

A dash means the reviewed evidence did not establish the feature. This comparison covers documented workflows and inspected code. It makes no claim about relative speed or capabilities beyond those sources.

| Workflow | MatMaster 2.0 | Matt | Mat16 through 1.4.5 | Coda Prism 0.1 |
| --- | --- | --- | --- | --- |
| Convert art to and from MAT | BMP | Common image formats | Bitmap and MAT conversions | PNG, BMP, JPG, TGA, TIFF, WebP and animated inputs |
| Indexed and packed color | — | Indexed, 565, 1555, 4444, 24 and 32 bit | Indexed, packed and custom 24/32 | Indexed and nine packed formats, per-game checks |
| Select palettes inside containers | — | GOB selection | GOB/GOO and palette selection | GOB/GOO and LAB, direct member references, lit swatches |
| Solid materials and fill index | — | Solid and color index controls in desktop source | Distant fill distinguished from transparency | Animated solids, per-cel fill edits and dark-response audit |
| Cels and custom mips | — | Single generated plane in reviewed conversion path | Multiple cels, custom mips and script export | Cel strip, play, reorder, shared bindings, lossless mip workspace, contact sheet and loop |
| Batch work | — | Multiple input conversion | Batch and `mat16s` workflows | Batch receipt, CLI, NDJSON and local MCP |
| Lighting and transparency | — | Transparency preview | Light slider, index-zero interpretation | 64 shade rows, sector/master blending, tint, glow filtering and shade-aware CMP transfer |
| Restore damaged mip counts | — | — | — | Exact surviving-plane check, dry run and sparse overlay |
| Verify model and level references | — | — | — | 3DO, JKL, NDY and additional asset references |
| Exchange with installed consumers | — | — | — | RED pixel comparison and Blender-Sith import, save, reopen and re-export |
| Package enhanced targets | — | — | — | JKGM replacements, JK Zone fingerprints and GOB/GOO readback |

Mat16 also documents Dark Forces BM support and its own script format. Prism focuses on Sith material workflows. It does not interpret MTM or MAT16S scripts or convert Dark Forces BM textures.

## Evidence

- The [Massassi utilities catalog](https://www.massassi.net/programs/) documents MatMaster 2.0's conversion workflow. The catalog is brief.
- Matt was reviewed at README blob `af10cd32902ed6d1b5ea87c3f9ad5e53e62473ee` and desktop source blob `045987b5442bc0b42792676e59deb6b46b2e3ae0`. The desktop source has solid and batch controls beyond the overview. The conversion path reviewed appends a single mip plane. No code or artwork was carried over.
- The [Mat16 release history](https://github.com/JKBoBoFett/MAT16/releases) describes custom mips, lighting, indexed materials, container browsing and scripts.
- Prism evidence includes the [format corpus](codec.md), [consumer checks](interop.md), [colormap measurements](colormaps.md), [archive checks](archives.md) and [Zone package checks](zone.md).
