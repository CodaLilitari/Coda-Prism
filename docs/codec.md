# Inside a material

Prism keeps each cel's binding, each texture's stored mip levels, the color
descriptor and unknown fields. Opening and serializing a document preserves
the original bytes. Building a material from images creates a new v50 file.
That distinction matters for indexed art, custom mip chains and animation
that references the same texture more than once.

## Working with documents

```python
from prism.codec import build_mat, read_cmp, read_mat

doc = read_mat("switch.mat")
colors = read_cmp("level.cmp")
details = doc.info()
preview = doc.image(cel=0, mip=0, palette=colors, light=20)
raw_indices = doc.indexed_image(cel=0, palette=colors, light=None)
copy = doc.to_bytes()

# Encoding is deliberate. Choose the number of levels including the base.
converted = build_mat([preview], "rgba1555", mips=1)
```

The low-level codec accepts paths or bytes. Use `prism.archives.read_bytes`
for an archive reference. The higher-level profile checks apply in the
shared application pipeline. Direct Python callers should check their
target with `prism.core.check(doc, "jk")` or the relevant profile.

- **Animation.** Read `doc.cels[i].texture` to find pixel storage. A value of
  `None` means a palette color. A solid cel displays on a 32×32 swatch,
  a preview convention with no on-disk dimensions. A texture can be shared.
  Editing its bytes affects every cel bound to it.
- **Mipmaps.** `doc.textures[n].levels` contains packed rows, top to bottom.
  Each dimension halves independently down to one. Level zero is the base.
  `build_mat(..., mips=0)` generates the full chain. The application applies
  shorter limits for specific targets and [large pictures](#pictures-over-256-px). Downsampling uses a box filter on
  premultiplied RGBA to avoid dark transparent edges.
- **Palettes.** Pass the correct CMP for the level. With no external or
  embedded palette, the codec displays index numbers as shades of gray.
  `light=None` uses the original RGB triples. Integers 0–63 apply the
  corresponding row of a JK-style light table. Without a table only raw
  colors and the default full-light preview are available. An entry is
  classified as fullbright if all 64 rows map it to the same index. The
  JK default CMP in the sample below has 33 such entries, 0–31 and 63.
  Prism preserves CMP headers, light rows and trailing data. It does not
  invent missing lighting or blend tables.
- **Indexed output.** The nearest eligible RGB triple wins, with the lowest
  index breaking ties. Fullbright exclusion or isolation requires actual
  light rows. Ordered dithering can mix two colors in the same lighting
  class. A keyed texture reserves its transparent index even if that entry
  exactly matches an opaque pixel. `transparent=None` determines whether a
  key is needed per cel. For indexed and RGB textures, `True` always
  reserves the key and `False` discards input opacity.
- **Packed output.** `rgb565`, `rgb555`, `rgb24`, `rgba1555`, `rgba4444`,
  `abgr1555`, `abgr4444`, `rgba5551`, `rgba4444low`, `rgba32low` and `rgba32` use little-endian words. For example,
  an opaque red pixel becomes `FC00` in `rgba1555` and `801F` in
  `abgr1555`. In `rgba5551`, alpha occupies the least significant bit.
  The RGBA and ABGR formats use their own alpha channel. For both keyed and
  1-bit output, alpha below the threshold is transparent. For cutouts prefer alpha-bearing formats or
  indexed color with key zero. RGB key support varies by renderer.
- **Bitmap interchange.** `bmp_bytes(image)` emits a 32-bit V4 BMP with
  explicit alpha mask. Loading a legacy 40-byte BI_RGB DIB normally ignores
  the high byte. Use `bmp_image(data, use_reserved=True)` only if the
  producing program actually wrote alpha there. An all-zero unused byte
  will otherwise make the image invisible. PNG preserves alpha by default.

## Format boundaries

Prism reads v50 as a 76-byte header, 24-byte cel records plus a 16-byte
extension when flag 8 is set, then 24-byte texture headers interleaved with
their pixels. Indexed headers may contain nonzero unused words. Treating
those words as packed-channel widths would reject real retail assets.
Types 0 and 2 cover ordinary solid and textured files. Type 1 can carry
solid indices with a trailing palette. Type 3 covers indexed textures with
an embedded 768-byte palette and the related Grim layout, including a
compact first record. Grim writers use a single base level and an external
CMP. The guardrails are 512 MiB per MAT, 64 megapixels per texture,
65,536 records per table, and 65,536 pixels per axis. Target presets impose
smaller limits.

The one observed **legacy v10** file is `mat/01narsky.mat` from MotS.
Prism interprets only the matching type-3 layout with one cel, one texture,
and one opaque plane. The original 132-byte prefix is retained. Width
and height at offsets 116 and 120 are 256 and 512. The following 131,072
bytes fit a single indexed image exactly. The last 768 bytes have 225 of
256 RGB triples in common with `01narsh.cmp` at the same indices, compared
with 53 if red and blue are reversed. This is evidence for that layout
from one specimen. The displayed v10 color descriptor is inferred. Use
the image pipeline for structural edits and v50 output. Neither the v10
interpretation nor the presence of a file in a game archive establishes
that a retail renderer loads it.

## Verification on local source material

For each nonempty MAT, the check read the document, compared
`doc.to_bytes()` directly to the input, and decoded every cel and stored
level, including the swatch for a solid cel. It also compared every CMP
to its serialized bytes. The counts below are archive members or loose
files, with no deduplication. This measures parsing, byte preservation
and successful image decoding. It does not test appearance in the games.

| Input | MATs passed | CMPs passed | Cels | Decoded images |
| --- | ---: | ---: | ---: | ---: |
| Jedi Knight `Res2.gob` | 1,983 | 21 | 2,269 | 4,051 |
| Mysteries of the Sith `JKMRES.GOO` | 3,559 | 11 | 3,969 | 6,365 |
| DroidWorks `dwCD.gob` | 601 | 10 | 762 | 762 |
| DroidWorks `dwHD.gob` | 509 | 0 | 512 | 512 |
| DroidWorks `dwMin.gob` | 30 | 0 | 30 | 30 |
| DroidWorks `dwStream.gob` | 0 | 0 | 0 | 0 |
| Light Sith Coda, indexed and RGB565 editions | 102 | 0 | 102 | 408 |
| Starweird, indexed and RGB565 materials | 14 | 0 | 14 | 56 |
| **Total** | **6,798** | **42** | **7,658** | **12,184** |

- The sole empty MAT, MotS `mat/00skyline.mat`, was rejected and excluded
  from pass totals. Two ordinary MotS textures, `mat/01whuge1.mat` and
  `mat/03s01.mat`, measure 256×512. A 256-pixel authoring preset is a
  conservative choice. These two specimens exceed it.
- All retail MATs above were indexed. Jedi Knight included 49 solid files,
  MotS 44 and DroidWorks two. The DroidWorks textures all had one stored
  level, power-of-two axes from 4 to 256 and at most 13 cels. All 21
  transparent texture records used key zero. The four GOBs were read
  from complete ISO 9660 extents in memory. A disc-level end-of-archive
  warning from 7-Zip made it important to check every extent and GOB
  member range separately. No claim is made about the rest of that disc.
- Preview checks used the game default CMP where available for JK and
  MotS, the embedded v10 palette, and a sample disc CMP for DroidWorks.
  Choosing a diagnostic palette does not identify the intended palette
  for every scene.
- The separate [demo and plane checks](verification.md) extend this sample with
  747 Infernal Machine materials and 103 Grim Fandango materials.

### Input SHA-256

The two Starweird hashes cover concatenated MAT contents in ascending
filename order within each edition. The others cover complete files.
No game assets accompany these identifiers.

| Input | SHA-256 |
| --- | --- |
| `Res2.gob` | `c75f7d5211bdd2e07a3af6a987c718037e8f0fd6909018ddb4327137bf3a7ebf` |
| `JKMRES.GOO` | `fa615eafa30114afd5e38369d790e721df56ce9a4ef62b66f34fc41b7c048a12` |
| MotS `mat/01narsky.mat` | `a305b0d62ec27d7cf9fb1954d2663024edf35284a126d0066bdacabb168d46fd` |
| `dwCD.gob` | `ace5e9430cec2a1e8559d8dfb7a837b725e8ccdbe04686808a823a219ea1c7bc` |
| `dwHD.gob` | `f4fce48e74cb5664c5fc5d0563fa61acb86140feee021a40daf05b5d5798aeb1` |
| `dwMin.gob` | `99870240fe5acc2398e84ae5dd0c92264ec59fc2025ea720664c9f8cbdd04c34` |
| `dwStream.gob` | `a0f2c4be09151990d3760b6785ff8ecb105acb95d9e0138b1e28d4cd6cf8c197` |
| Light Sith Coda indexed `lscoda.gob` | `64b44030eebc61eb5bff6b0786a4f5fa3c1a7bcc135f66bf08cf697edfc35ca8` |
| Light Sith Coda RGB565 `lscoda.gob` | `35adb6cb7398536288016d0e3ee7aae43be82e5af0d4162533a3181cd5e5a519` |
| Starweird indexed | `eeb4cc12e5274fc32811f658d2a0c3c76455f79fc99cc9425e4092fccd51e12e` |
| Starweird RGB565 | `a927fd0a01d43ad2c83f92eeae3fdc37a4b35c0aec5da822d220aceddb2baf4c` |

## Cross-checks

- [OpenJKDF2 material reader](https://github.com/shinyquagsire23/OpenJKDF2/blob/master/src/Engine/rdMaterial.c)
  covers cel flags, texture references, packed rows, mip tails and embedded palettes.
- [Jones material reader and writer](https://github.com/smlu/OpenJones3D/blob/main/Libs/rdroid/Engine/rdMaterial.c)
  require equal counts and use sequential textures. The
  [color conversion code](https://github.com/smlu/OpenJones3D/blob/main/Libs/std/General/stdColor.c#L252-L275)
  takes channel positions from the descriptor.
- [Urgon color descriptors](https://github.com/smlu/Urgon/blob/develop/libraries/libim/content/asset/material/colorformat.h#L35-L56)
  show how bit positions correspond to several channel orders. In this
  notation Prism's ABGR1555 corresponds to RGBA5551be.
- [ScummVM Grim material loader](https://github.com/scummvm/scummvm/blob/master/engines/grim/material.cpp#L99-L142)
  distinguishes compact and ordinary first records.
- [Microsoft's V4 bitmap header](https://learn.microsoft.com/en-us/windows/win32/api/wingdi/ns-wingdi-bitmapv4header)
  distinguishes unused BI_RGB bytes from explicit masks.

## Pictures over 256 px

OpenJKDF2, OpenJedaii and JKWeb let a picture cover 256 units at most. A 512 px MAT fills the same part of a wall as a 256 px one, with twice the detail. JKWeb, upstream OpenJKDF2 and OpenJedaii through 2026.12.27.1 measure each smaller level by itself, and those escape the cap. As the player steps back, a 512 px picture is drawn twice as large, a 1024 px one up to four times and a 2048 px one up to eight times.

Automatic therefore stores one level over 256 px with `openjk`, `fork` and `jkzone`. A level count you choose yourself is kept. Preflight then shows **Grows with distance** and the report lists the textures in `grows_with_distance`. Check a whole archive with `prism audit maps.gob --profile fork`.

Smaller levels can also hold their size by repeating the picture. For 512 px store 2 × 2 copies in every smaller level. For 1024 px store 2 × 2 in level 1 and 4 × 4 below it. Prism recognizes copies that match to the byte and does not warn about them. It does not add them to a new MAT.

The software renderer of the original game has no cap. There a 512 px picture covers 512 units. Check the UV scale when a level should work in both.

## Replace only one stored plane

~~~powershell
prism export-mip door.mat detail.png --cel 1 --mip 2 --palette scene.cmp
prism replace-mip door.mat detail.png revised.mat --cel 1 --mip 2 --palette scene.cmp --dry-run
prism replace-mip door.mat detail.png revised.mat --cel 1 --mip 2 --palette scene.cmp
~~~

This uses unlit values. Cel and mip numbers are zero based. The edit must match the stored dimensions. Read `affected_cels` first. One physical texture may supply more than one cel. The other mip levels stay untouched. To regenerate a chain from a new base use `convert`, or [rebuild an edited folder with `--redraw`](archives.md#smaller-mips-after-an-edit).

Indexed exports preserve numbers. PNG carries the transparency key. Indexed BMP retains the indices while the original MAT supplies the key. On return Prism checks the palette and transparency of the used entries. Use `--indices` only for a deliberate transfer of raw palette numbers. A truecolor edit of an indexed plane requires its CMP. RGB565 and ARGB1555 BMPs use explicit 16-bit masks. Keyed RGB uses a 32-bit V4 BMP so the cutout survives. Use `--bmp-alpha` to interpret the otherwise reserved byte of older 32-bit BMPs as opacity.

For a new encode, `--magenta` treats exactly RGB (255, 0, 255) as transparent. Use `--black` for pure black (0, 0, 0). Both switches are optional, may be combined and act before resizing. A keyed RGB565 output moves opaque key collisions by one blue step. Indexed output offers 8 × 8 ordered `--dither` within a lighting class or `--diffusion` for Pillow Floyd–Steinberg error diffusion. Use one method at a time. A different CMP can change fullbright behavior even if the brightest colors look identical.

## Alpha and glow

Use `prism normalize-alpha old.mat flagged.mat --dry-run` for a JK or MotS cutout, including the OpenJKDF2 family. It can restore a missing flag, rotate literal RGBA5551 words into high-bit ARGB1555 or convert a keyed RGB565 material. The last option maps every keyed texel to transparent black, keeps opaque textures opaque, and rounds green from six bits to five. It processes every stored level and reports visibility counts before and after. The red channel of a flagged 565 texture can determine opacity on these paths. Choose the engine before changing anything. Infernal Machine can use literal low-bit alpha with a mode-2 descriptor and a clear texture flag. See [measured rendering](runtime.md).

Mat16 flag 2 uses the alpha field for a glow mask. Treating it as opacity will erase unlit details. `prism emissive art.png lit.mat --mask lamps.png` writes that extension and downsamples color and mask independently. `prism split-glow lit.mat separated --all-mips` produces albedo, mask, emission and a lighting study. For indexed art supply `--palette scene.cmp`. In that case emission comes from constant, nonblack CMP entries, excluding transparent pixels. For OpenJKDF2 use [JKGM](jkgm.md) to carry separate emissive artwork.

## Inspect a JK upload

**JK upload** in the studio reads the actual 16-bit words according to the texture flag. **JK wipe** keeps the declared color layout on the left and shows this simulation on the right. The **Alpha** channel isolates the mask. **Visibility** shows lost texels in orange, newly opaque ones in cyan and unchanged coverage in dark violet. **Export proof** saves the selected simulation or mask. Open **Tools → Libraries and projects → Repair mip counts or alpha flags…** for a checked copy.

~~~powershell
prism inspect glass.mat --profile mots
prism preview glass.mat upload.png --channel jk16
prism preview glass.mat coverage.png --channel jk16-alpha
prism preview glass.mat changed.png --channel jk16-changes
prism normalize-alpha glass.mat fixed.mat --dry-run
~~~

Read `jk16_upload` in the inspection report. It counts each physical mip once, including unbound textures. Alpha values of 128 or greater count as visible. A declared key is honored when the file uses a key instead of alpha bits. Upload interprets flagged words as ARGB1555, others as opaque RGB565. This models channel choice before blending, surface flags, filtering, light, glow and driver behavior. It does not predict the exact pixels in a gameplay capture. The `jk`, `mots`, `openjk`, `fork` and `jkzone` authoring profiles resolve `rgb5551` and `rgba5551` to the flagged high-bit format. The low-level codec reads each original descriptor literally.

## Rearrange cels without encoding

![A six-cel sequence sharing four textures and retaining three stored levels](sequence.png)

Open **Tools → Arrange native cels…** on a version 50 external-palette or packed material. Type an order starting at zero, or use the arrows, Repeat, Reverse and Remove. Review the resulting binding and mip count before saving a copy. For a two-frame source with at least two levels per cel, try the following.

~~~powershell
prism arrange switch.mat pulse.mat --order 0 1 0 --textures compact --levels 2 --dry-run
prism arrange switch.mat pulse.mat --order 0 1 0 --textures compact --levels 2
prism replace-mip pulse.mat detail.png unique.mat --cel 2 --append --detach --profile jk --dry-run
~~~

`keep` retains the original texture table, including any records left unused. `compact` keeps referenced records in first-use order. `merge` shares identical texture records, including flags, reserved fields and all retained mip bytes. `independent` gives each textured cel its own copy. Solid cels keep their color indices. The optional `--levels` cap counts the base. Omitting it keeps all levels. Output still has to satisfy the selected profile.

`--append` chooses the next smaller level. Supply an image at exactly those dimensions. The desktop reference in this mode is a downscaled view of the last stored plane. `--detach` copies a shared record before editing just one cel. Inspect `original_cels` and `affected_cels`. Without detaching, all cels bound to that record see the change. In either case, the other levels retain their stored bytes.
