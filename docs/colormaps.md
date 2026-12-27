# Colormaps in practice

A MAT index has three different values worth looking at. A bare palette gives the art's base RGB. A sector light table yields a second index for a given level. That index can then select a color in the master palette or enter a translucent blend with the destination. A cutout can be masked before any of these lookups.

In the studio, load a CMP or choose one from a GOB or GOO. The Light slider uses the selected map. Open **Tools → Colormaps → Inspect light and blend tables** to scrub a single source index, including a background index for maps with a blend table. To supply a separate master palette, use `ramp`.

~~~powershell
$day = 'Res2.gob::misc/cmp/dflt.cmp'
$red = 'Res2.gob::misc/cmp/01redmap.cmp'
prism inspect $red
prism ramp $red 134 --master $day --background 32
prism light-audit 'Res2.gob::3do/mat/00cab01.mat' $day
prism tint $day dusk.cmp 0.8 0.55 1.0
prism remap panel.mat $day dusk.cmp panel-dusk.mat --dry-run
prism fill switch.mat switch-fixed.mat 12 14
~~~

## Three questions to ask about glow

1. **Does the lighting index ever vary?** `fullbright` lists columns that are constant over all 64 rows. This includes black and can include indices that always translate to a different number. `constant_nonblack` drops constant columns whose resulting RGB is black.
2. **Is the input index unchanged?** `identity` is the stricter test. `row63_changed` counts changes even at the highest light setting. A fully lit picture can differ from the unlit palette. The editor and the exporter have useful, distinct definitions.
3. **Which field does a tool sample?** `light-audit` reports nonblack constant texels per physical mip, excluding a declared transparent key. It separately reports every cel's fill at row zero. The last cel's fill matters to a legacy JED light-baking workflow. A bright fill can coexist with an entirely shaded image. Use `fill` with one index per cel to change those fields and preserve the actual texture planes.

| Retail input | Flags | Constant indices | Identity indices | Changed at 63 | Bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| JK `dflt.cmp` | 1 | 33 | 33 | 0 | 82,752 |
| JK `01redmap.cmp` | 0 | 38 | 7 | 238 | 17,216 |
| MotS `dflt.cmp` | 5 | 33 | 33 | 3 | 213,824 |

These measurements use the archives identified in [the codec checks](codec.md). Measure your own level's CMP before applying the results. An index that lights a saber in one scene can shade normally in another.

## Transfer, authoring and preservation

- `remap` minimizes the sum of squared RGB differences over all 64 lighting levels. It compares each map using its own RGB table. A tie favors the original index, then the lowest eligible index. Constant and shaded entries stay in their own classes unless you pass `--no-preserve-glow`. Empty classes can prevent a match. For a keyed plane both its declared key and zero are fixed and reserved. Every stored mip is translated directly. Shared texture references, unknown fields and extra data stay intact. The method does not reconstruct scene lighting or ensure perceptual equivalence. To adapt the art for a different level, use its neutral master as the target. To see a sector tint on the original art, simply switch the preview CMP.
- `tint` takes a complete, neutral v30 master. It writes the three float32 factors and remaps the already-lit colors to their nearest original palette entries. Identity gains preserve all bytes. Other ties take the first index. The master RGB table and all trailing data remain intact. Use the map as a sector variant and keep its master alongside it. The gains alone are insufficient to reconstruct a retail map.
- `make-palette art.png map.cmp --glow 8` creates an independent v30 palette and 64 shade rows with black at zero and eight high-luminance entries held constant. It omits translucency and auxiliary tables. Use `palette map.cmp colors.pal` or `palette map.cmp grid.png --light 10` for other editors.
- `ramp` samples every row of the sector CMP. With `--master` it displays the translated index in the master's RGB table. With `--background` it uses the sector blend table if available, falling back to the supplied master. It reports missing tables rather than inventing translucent colors. The operation analyzes a palette entry in isolation, including index zero.

## Layout and evidence

In CMP v30 the 64-byte header contains flags at offset 8 and tint floats at 12. RGB triples start at 64. The 16,384 light bytes start at 832. Flag bit 0 indicates a 65,536-byte table indexed by `lit * 256 + background`. In the engine reader, bit 2 within this branch signals two further 65,536-byte tables. Prism counts and preserves these. It does not regenerate the auxiliary tables. Short tables receive diagnostics. CMP v20 has a different tail and receives no inferred JK light rows.

Cross-checks included the [RED colormap reader and tint writer](https://github.com/CodaLilitari/RED/blob/red/main/src/core/src/assets/cmp.cpp) (blob `a6659bfbe4755034bd3c253618f8779eaa12809e`), [Blender-Sith material writer](https://github.com/CodaLilitari/blender-sith/blob/v1.4.1-coda.1/sith/material/matWriter.py), the [engine reader](https://github.com/CodaLilitari/OpenJKDF2-MotS-Fixes/blob/09813a941623ae73ec92409c42131b658932d504/src/Engine/rdColormap.c) and the indexed software raster path in `rdZRaster_ngon.h`. The differences in terminology are intentional.

