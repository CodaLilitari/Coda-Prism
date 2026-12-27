# Material utility comparison

The table describes the workflows found in the reviewed versions. A dash means the evidence reviewed did not establish the feature. It is not a claim that no version, plug-in or companion tool can provide it.

| Workflow | MatMaster 2.0 | Matt | Mat16 through 1.4.5 | Coda Prism 0.2 |
| --- | --- | --- | --- | --- |
| Image interchange | Indexed BMP | Common image formats | Bitmap and MAT conversions | PNG, BMP, JPEG, TGA, TIFF, WebP, animated inputs and native indexed planes |
| Color and alpha | Indexed, color indices | Indexed, 565, 1555, 4444, 24 and 32 bit | Indexed, packed and custom 24/32 | Indexed and 11 packed layouts, high and low alpha, key diagnostics, fuchsia handling |
| Quantization and CMP selection | Palette choice | Palette selection, source colors, Floyd–Steinberg | Palette selection and color conversion | Source lock, candidate comparison, class-aware ordered dithering, Floyd–Steinberg and 64-row remapping |
| Locate assets | GOB | GOB and CMP selection | GOB/GOO and palette selection | GOB, GOO, nested CND, LAB, folders, filtered contact sheets and direct member references |
| Cels and mips | Cel manager, up to four levels | Single plane in reviewed conversion path | Animated cels, custom mips | Cel strip, playback, reorder, shared bindings, individual plane edits, full-chain projects |
| Solid and distant color | Color projects | Solid and color index controls | Distant fill and transparency | Animated solids, per-cel fill edits and dark-response audit |
| Edit sets | MTM and BMP | Batch conversion | Batch processing and Mat16S | MTM, Mat16S and PNG workspaces, per-source receipts and changed-only archive builds |
| Light and glow | — | Transparency preview | Light slider, index zero and emissive masks | 64 shade rows, sector/master blending, tint, class preservation, split glow, one MAT fitted to many CMPs |
| Dark Forces | — | — | BM import | Raw, RLE, RLE0, switches, animated BM, PAL and paired CMP |
| Damaged mip tails | — | — | — | Complete-plane check, dry run and sparse overlay |
| Model and level checks | — | — | — | 3DO, JKL and NDY references, RED capture, Blender-Sith import and packed-file reopen |
| Renderer packs | — | — | — | JKGM compiler, channels, loader-by-scene lookup, signature controls, fallback MATs and JK Zone fingerprints |
| Automation | — | — | — | Cross-platform CLI, JSON Lines, MCP image endpoint, agent skill and signed optional updates |

## Scope and tradeoffs

Prism preserves its own companion data when exporting to older script formats. It does not promise every historical script dialect or that another editor will retain opaque fields. Individual legacy UI shortcuts and exact quantizer output can differ. Choose the dedicated [mip workspace](codec.md) for a mixed solid and textured MAT. Original Grim LAB and Dark Forces GOB are read-only containers. CND editing preserves the material layout. Use [the verification record](verification.md) to distinguish on-disk support from renderer tests.

## Review basis

- The [Massassi utilities catalog](https://www.massassi.net/programs/) and the distributed MatMaster 2.0 help describe bitmap conversion, cels, color projects and mip handling.
- Matt was reviewed at README blob `af10cd32902ed6d1b5ea87c3f9ad5e53e62473ee` and desktop source blob `045987b5442bc0b42792676e59deb6b46b2e3ae0`. The source includes solid and batch controls beyond the overview. No code or artwork was carried over.
- [Mat16 source](https://github.com/JKBoBoFett/MAT16/tree/6f59a9f94c18e1d8a65108627ab47276f859a4b3) and [release history](https://github.com/JKBoBoFett/MAT16/releases) cover the conversion, lighting, BMP, script and BM workflows.
- The OpenJKDF2 family also includes a [DroidWorks conversion script](https://github.com/shinyquagsire23/OpenJKDF2/blob/c2bacb4fd4ec8df390c3080ba879764a53c0d403/scripts/assets/mat_to_mat.py). The corresponding script in [AAOpenJKDF2](https://github.com/smsithlord/AAOpenJKDF2) and [openjkdf2-libretro](https://github.com/smsithlord/openjkdf2-libretro) shared the reviewed blob `a539be57b1b48c3d0abe164c6965b36a116a6109`. This specialized converter is outside the desktop editor comparison.
- Prism evidence includes [lighting measurements](colormaps.md), [library workflows](archives.md), [consumer checks](interop.md), [in-engine controls](runtime.md), [JKGM coverage](jkgm.md) and [Zone packaging](zone.md).
