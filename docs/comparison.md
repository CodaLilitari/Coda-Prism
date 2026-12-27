# Material utility comparison

The table describes the workflows found in the reviewed versions. A dash means the evidence reviewed did not establish the feature. It is not a claim that no version, plug-in or companion tool can provide it.

| Workflow | MatMaster 2.0 | JKPaint 0.8 beta | Matt | Mat16 through 1.4.5 | Coda Prism 0.3 |
| --- | --- | --- | --- | --- | --- |
| Image interchange | Indexed BMP | Current or all frames in numbered 8/24-bit BMP | Common image formats | Bitmap and MAT conversions | PNG, BMP, JPEG, TGA, TIFF, WebP, animated inputs and native indexed planes |
| Color and alpha | Indexed, color indices | 8/16-bit, black key | Indexed, 565, 1555, 4444, 24 and 32 bit | Indexed, packed and custom 24/32 | Indexed and 11 packed layouts, high and low alpha, black and magenta keys, 16-bit visibility map and repairs |
| Quantization and CMP selection | Palette choice | Palette import and selection | Palette selection, source colors, Floyd–Steinberg | Palette selection and color conversion | Source lock, candidate comparison, class-aware ordered dithering, Floyd–Steinberg and 64-row remapping |
| Locate assets | GOB | — | GOB and CMP selection | GOB/GOO and palette selection | ISO 9660, GOB, GOO, nested CND, LAB, folders, filtered contact sheets and direct member references |
| Cels and mips | Cel manager, up to four levels | Add, shift, delete, cycle, append, generate | Single plane in reviewed conversion path | Animated cels, custom mips | Cel strip, playback, native reorder, merge or detach shared records, replace, append and trim mips |
| Solid and distant color | Color projects | Color MAT and average fill | Solid and color index controls | Distant fill and transparency | Animated solids, manual and visible-average fills with fullbright control |
| Edit sets | MTM and BMP | Numbered bitmaps | Batch conversion | Batch processing and Mat16S | MTM, Mat16S, numbered BMP sets, PNG workspaces, changed-only archives |
| Light and glow | — | CMP color cells, blend generation | Transparency preview | Light slider, index zero and emissive masks | Edit RGB and light cells, generate blends, audit, tint, split glow, fit one MAT to multiple CMPs |
| Dark Forces | — | — | — | BM import | Raw, RLE, RLE0, switches, animated BM, PAL and paired CMP |
| DroidWorks parts | — | — | — | — | Resolve COLOR pairs across libraries, repaint indexed regions, preview the workshop and bake a standalone variant |
| Archive editing | — | — | — | — | Copy and verify selected changes in GOB, GOO, LABN and CND, including repeated slots, altered layouts and multi-level workspaces |
| Damaged mip tails | — | — | — | — | Complete-plane check, dry run and sparse overlay |
| Model and level checks | — | — | — | — | 3DO, JKL and NDY references, RED capture, Blender-Sith import and packed-file reopen |
| Renderer packs | — | — | — | — | JKGM compiler, channels, loader-by-scene lookup, signature controls, fallback MATs and JK Zone fingerprints |
| Automation | — | — | — | — | Cross-platform CLI, JSON Lines, MCP image endpoint, agent skill and signed optional updates |

## Scope and tradeoffs

Prism preserves its own companion data when exporting to older script formats. It does not promise every historical script dialect or that another editor will retain opaque fields. Individual legacy UI shortcuts and exact quantizer output can differ. Choose the dedicated [mip workspace](codec.md) for a mixed solid and textured MAT. Prism [patches existing members](patching.md) in original Grim LABN and preserves CND layouts by default. Disc images and Dark Forces GOBs are read-only. Use [the verification record](verification.md) to distinguish on-disk support from renderer tests.

## Review basis

- The [Massassi utilities catalog](https://www.massassi.net/programs/) and the distributed MatMaster 2.0 help describe bitmap conversion, cels, color projects and mip handling.
- JKPaint 0.8 beta was checked against the MAT, CMP and basics pages in the distributed help. Its one-based frame numbers and mip letters are the basis of the [numbered BMP interchange](archives.md#exchange-numbered-jkpaint-bitmaps). See the [downloaded tools study](https://richard-pemberton-research.darkahn.chatgpt.site/projects/jk-mots-model-workflow/references/downloaded-material-tools). This was a manual review without a running copy of the legacy editor.
- Matt was reviewed at README blob `af10cd32902ed6d1b5ea87c3f9ad5e53e62473ee` and desktop source blob `045987b5442bc0b42792676e59deb6b46b2e3ae0`. The source includes solid and batch controls beyond the overview. No code or artwork was carried over.
- [Mat16 source](https://github.com/JKBoBoFett/MAT16/tree/6f59a9f94c18e1d8a65108627ab47276f859a4b3) and [release history](https://github.com/JKBoBoFett/MAT16/releases) cover the conversion, lighting, BMP, script and BM workflows.
- The OpenJKDF2 family also includes a [DroidWorks conversion script](https://github.com/shinyquagsire23/OpenJKDF2/blob/c2bacb4fd4ec8df390c3080ba879764a53c0d403/scripts/assets/mat_to_mat.py). The corresponding script in [AAOpenJKDF2](https://github.com/smsithlord/AAOpenJKDF2) and [openjkdf2-libretro](https://github.com/smsithlord/openjkdf2-libretro) shared the reviewed blob `a539be57b1b48c3d0abe164c6965b36a116a6109`. This specialized converter is outside the desktop editor comparison.
- Prism evidence includes [lighting measurements](colormaps.md), [library workflows](archives.md), [consumer checks](interop.md), [in-engine controls](runtime.md), [JKGM coverage](jkgm.md) and [Zone packaging](zone.md).
