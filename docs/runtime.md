# Runtime checks

[Retail JK and MotS controls](#retail-jk-and-mots) · [Complementary cutouts](#complementary-cutouts) · [Reproduction](#reproduce-the-cutouts)

## OpenJKDF2 engine check

The portable Windows CLI built a checker pattern with asymmetric gold markers, replacing one named wall MAT at a time. A local OpenJKDF2-MotS-Fixes process rendered the marked wall and its stock control from the same camera. Both maps displayed the pattern with the expected palette-dependent change in color. The stock controls did not. No game data or captures are bundled.

| Scene | Jedi Knight | Mysteries of the Sith |
| --- | --- | --- |
| Episode and map | `jk1`, `01narshadda.jkl` | `JKM`, `s1l1_rebelbase.jkl` |
| Sector and surface | 65, 676 | 112, 956 |
| Camera XYZ | −1.5, 10.88, 6.6 | 4.65071, 13.95506, 2.74193 |
| Path | `mat/01wblkhd.mat` | `mat/06wcon1b.mat` |
| Scene palette | `01narsh.cmp` | `06Baron.cmp` |
| 128 × 128 RGB565 | Visible | Visible |
| 128 × 128 indexed | Visible | Visible |
| 512 × 512 RGB565 with 10 stored levels | Visible at changed texture scale | Untested |

## Method

Use `python tools/engine_fixture.py NEW_DIRECTORY` from a source installation with `--jk` pointing to Res2.gob and `--mots` pointing to JKMRES.GOO. This writes only new fixture art and one-archive mod directories. All source art is procedural. The 128-pixel versions use four levels. The extended case uses a 512-pixel version of the same pattern. The two game palettes happened to quantize these particular colors to the same indices.

For each map, run a stock `capture_view` control followed by the appropriate `startup` mod directory. Use a private offscreen session with the selected episode and camera, pitch/yaw/roll all zero, 80° horizontal field of view, 480 × 320 pixels, frame 4 and no HUD. Inspect the pattern and compare RGB values with the control. In each of the five replacement views, all 153,600 pixels differed from the corresponding stock frame by more than 20 in at least one channel. At JK pixel (160,110), stock RGB was (26,26,26), RGB565 was (11,111,117) and indexed was (97,126,183). At MotS pixel (118,120) the same comparison gave (57,46,29), (15,124,128) and (118,136,194).

The engine kit reported source commit `09813a941623ae73ec92409c42131b658932d504` and executable SHA-256 `e9cb51c55f6f78061197a29fa7048869823cbf2f103388ace156ba75b37ff308`. All seven captures exited successfully and reported staging cleanup. Rendering used Linux SDL offscreen, classic GL and Mesa llvmpipe. The sidecars did not independently hash the loaded resources. The evidence is the matching marker, controlled startup change, camera and saved package hashes.

| Generated file | SHA-256 |
| --- | --- |
| 128 RGB565 MAT | `aaeb226c5a0de3e52c69e1193c3ddbe9c03a2fd2cc19c9ac6d1be5ff6e8bc004` |
| 128 indexed MAT | `8c0130a98f200edea348b89830251bb652c75a232efd3e4734bb5285547e6271` |
| 512 RGB565 MAT | `e2b4aace118951a5287038cbee68c360b52e7dabcf622eba9633229a777bc8f2` |
| JK `prism.gob` RGB565 | `9a683020a0dfc278681e03ec1b22207edf3a2ff9530a446b4d1f958e8f4bbd08` |
| JK `prism.gob` indexed | `9d9305a0711d4e5e861b4b7b810213fae4e31955e15b619f465958b5a8749e4a` |
| MotS `prism.goo` RGB565 | `ec1bd1539aaf470db88f4448f2b271272d7a7689b9acbd3fee751eba1fb51ec1` |
| MotS `prism.goo` indexed | `697b3f19b4016ff63cb2fd4c7a4e72df92eab70076fdf9b52b1fc00772d326cc` |
| JK `long.gob` RGB565 | `ad82edaa43f9ab8a663f67f5b6ce9fe6dc625b4e6a7f1841823339fd3d6df089` |

A visible extended material establishes that this build could load the longer file. It does not show the engine sampling all ten levels. Changing the base resolution affected the apparent scale on the wall. Check UVs when changing MAT dimensions, or use a renderer replacement for a higher-resolution treatment of an existing surface. These particular captures used the classic GL renderer. The retail tests below cover different executables and display modes.

## Which 5551 layout reaches the screen?

Use the same Jedi Knight camera, procedural marker, classic GL build and RGB565 control. The colors below are measured at pixel (160, 110). Mean absolute error is measured across RGB channels of the whole frame on a 0–255 scale.

| Upload input | Pixel RGB | Mean absolute error vs RGB565 |
| --- | --- | ---: |
| RGB565 | 11, 111, 117 | 0 |
| High-bit 1555 with texture bit 0 clear | 66, 117, 117 | 11.8913 |
| Same words, only bit 0 set | 11, 113, 117 | 0.3263 |
| Literal low-bit RGBA5551, bit 0 set | 0, 0, 0 | 47.6156 |

The active [upstream GL upload](https://github.com/shinyquagsire23/OpenJKDF2/blob/c2bacb4fd4ec8df390c3080ba879764a53c0d403/src/Platform/GL/std3D.c) and [fork upload](https://github.com/CodaLilitari/OpenJedaii/blob/d6aa6b392117690fda995cad65ae301303366bb5/src/Platform/GL/std3D.c) use `GL_UNSIGNED_SHORT_1_5_5_5_REV` in the alpha branch. The literal 5-5-5-1 upload is disabled there. The [JKWeb 16-bit conversion](https://github.com/tristamus/OpenJKDF2/blob/5e3aa80b3c0ddf425959f892df35450f3ec8e617/src/Platform/GL/std3D.c) also reads bit 15. This is why Prism resolves both 5551 aliases to flagged ARGB1555 for the OpenJK targets. The test emphasizes channel selection. It does not establish every surface's blending behavior.

The 0.2 fixture `jk_1555` uses mode 1, flag 1. MAT SHA-256 is `51be4eab3eb40d2906514af351a915c31940e219d2742adfa8d2e4c95dacd129`. GOB SHA-256 is `bb70ba26160bd807a391a8677ed29fea8b3343501b9adf3abf37b358ec09c554`.

## Prove a JKGM match

The fixture generator builds `jkgm_positive` and `jkgm_negative` from `mat/01wblkhd.mat` and `01narsh.cmp`. Neither has a path fallback. Use each as the startup directory with JKGM enabled. Both runs use the same replacement image. The only metadata change is the final digit of the texture identifier, from `fd1e4741749b3e839d49b09cd12ed7bc` to `fd1e4741749b3e839d49b09cd12ed7bd`.

- The matching run showed the marker, RGB (12,112,116) at the sample pixel. Its mean absolute error was 0.9525 against the RGB565 marker and 68.3289 against stock. Captured PNG SHA-256 was `816c1a1e276e7fd57d31ec331bbe684f602330275f5ec436bb42e5ffe2a43142`.
- The altered ID returned a byte-identical stock PNG, SHA-256 `01dcc1903fa3718276bda914db9321aa25b18f45a3aac1ba45af918d1db45573`.
- `zone_fallback` rebaked the matching pack. Its GOB matched the direct RGB565 GOB above. The captured PNG matched the directly encoded RGB565 run, SHA-256 `4872aee02129406d0d5b3235feee18d520edf32a1de5ccb935be107f9c27b576`.

These runs establish selection of the base signature on the named fork build. They do not establish independent shader output for each PBR channel. Reproduce the inputs with [the fixture generator](https://github.com/CodaLilitari/Coda-Prism/blob/main/tools/engine_fixture.py), using your own game archives.

## Retail JK and MotS

**Use indexed textures for the software renderer. Use RGB565 for opaque surfaces and flagged ARGB1555 for accelerated cutouts.** A transparency flag on a 565 file can make otherwise visible art disappear. The two experiments here separate visible color from actual cutout behavior.

These runs used original executables in isolated 32-bit Wine environments under Xvfb, with a 1280 × 960 display. The accelerated runs used the in-game 3D acceleration setting at 16 bits with software graphics translation. Neither experiment used an OpenJKDF2 binary. They sample particular display modes and surfaces. They do not establish results on period GPUs or a multiplayer connection.

| Game | Executable SHA-256 | Control map | Replaced opaque surfaces |
| --- | --- | --- | ---: |
| Jedi Knight | `4509cd690634ba20e132bd16e713f91e144b17e2beaaad5e678f1ddb189b51d9` | `JK1MP.GOB::jkl/m2.jkl` | 887 |
| Mysteries of the Sith | `23cd064217f904d36d896f52d3cdd17635bb85441a12e0415c0637504191d974` | `JKM_MP.GOO::jkl/mdm02_freezer.jkl` | 1,388 |

In each game, the original starting view was compared with two private copies of the same map. Each copy used one test MAT on textured surfaces without adjoins. One showed the gold and magenta checker from the OpenJKDF2 experiment. The other showed a red arrow with a cyan center. Each was 128 × 128 with four stored levels. Both markers were visible in both games. Indexed versions were quantized against `01narsh.cmp`, with the level's own palette used in play.

These are mean absolute differences over RGB channels, on a 0–255 scale, for the rectangle from (140,110) up to but excluding (1140,850). The final row compares matching markers, so small values there mean agreement with the opaque control.

| Test and reference | JK checker | JK arrow | MotS checker | MotS arrow |
| --- | ---: | ---: | ---: | ---: |
| Indexed software vs stock | 60.0024 | 47.2742 | 108.5462 | 74.8246 |
| Accelerated RGB565 vs stock | 45.4932 | 38.3820 | 48.2841 | 43.1216 |
| Accelerated ARGB1555, all opaque vs RGB565 | 0.3486 | 0.3438 | 0.2020 | 0.4008 |

## Complementary cutouts

A second experiment put cyan panels across open doorways in the initial view. The selected surfaces were 747 and 756–759 in JK sector 61, and 1933, 1942 and 1948 in MotS sector 222. An unmodified doorway and a fully opaque panel established the two endpoints.

Each test image was 128 × 128 with one mip. The two flagged ARGB1555 files have **identical first 140 bytes**. Every subsequent little-endian word differs by exactly `0x8000`, alternating `0x8ffc` with `0x0ffc` in 32-pixel squares. The visible squares should trade places. A separate indexed pair swaps zero and index 20, with its own opaque control. Two deliberately unsuitable encodings use the same cyan source and mask.

For each opaque control, count pixels differing from the empty scene by more than 40 in at least one RGB channel. A reversal means one checker capture matched the empty control and the complementary capture matched the solid control, or vice versa. A match requires a difference of at most 5 in every channel. No edge pixels are discarded after this selection.

| Accelerated result | JK | MotS |
| --- | ---: | ---: |
| High-bit panel, reversed | 13,319 / 13,895 | 246,242 / 260,994 |
| Indexed panel, reversed | 13,197 / 13,779 | 246,353 / 261,010 |
| Keyed RGB565 `0x0000 / 0x1ffc`, matched empty | 13,886 / 13,895 | 260,994 / 260,994 |
| Low-bit RGBA5551 `0x1ff8 / 0x1ff9`, matched empty | 13,846 / 13,895 | 260,989 / 260,994 |

The negative controls both leave bit 15 clear. The [JK upload preview](codec.md#inspect-a-jk-upload) predicts 8,192 lost texels out of 16,384 in each. After `normalize-alpha` the mask and every visible word matched the positive control in both games. The low-bit repair also matched the entire file. The keyed repair zeroes hidden RGB and thus has different bytes. These last comparisons are on disk. Counts in the table are from the original, unrepaired game captures.

## Reproduce the cutouts

The [study script](../tools/cutout_fixture.py) checks the stock map hash and generates a local episode plus a mod directory. Use your own game archives. Write outside any installed game, repository or shared directory. The generated levels contain original game data and should stay private.

~~~powershell
python tools/cutout_fixture.py build jk JK1MP.GOB Res2.gob new-jk
python tools/cutout_fixture.py build mots JKM_MP.GOO JKMRES.GOO new-mots
python tools/cutout_fixture.py compare private-captures
~~~

In an isolated test install put the generated episode in `episode` and the `retailprobe` folder next to the executable. Launch with `-windowgui -devmode -debug log -verbose 2 -path retailprobe` and select the levels through **Single Player → Debug**. Start each from the same unmoved view with the same display settings. Save lossless 1280 × 960 client-area PNGs named `pcbase`, `full`, `slit`, `other`, `ikey`, `ialt`, `isolid`, `bkey` and `blow` in one folder per game. Run `compare` on that folder. Each `tests` pair counts matches against the empty and full cyan controls respectively. The `indexed` pair gives the indexed sample size followed by its reversal count.

The generator was rerun independently against both archives. All nine loose level files, eight MATs and the episode in each case matched the files used for capture byte for byte. Running `compare` reproduced both saved reports. Reference SHA-256 values follow.

| Fixture | SHA-256 |
| --- | --- |
| `slit.mat` | `eeffc1b14fa08d3e1d19fdda78f4ba785bb4554cdadda783f373a2b3fe8ef5f7` |
| `other.mat` | `5a1812157e6abb3447a6328b964aa5eb1f66234c7a957e1cefa178fddcdd3638` |
| JK test episode | `a35e16ca682077e223b1842481467875150d835db89a8359cefd1e6fc2cc216c` |
| MotS test episode | `eee5221fbac7c99bd603dc17cf7b240a337b028bc68f5e0f5f29e43dc140266d` |

## DroidWorks mission

A separate test linked Prism, RED and [OpenJedaii's Linux mission hooks](https://github.com/CodaLilitari/OpenJedaii/tree/bdd2aadb6ca16cf60242494a34399b0cdb9feee8/tools/openjkdf2-mcp) with MCP 1.5.0 and SDL offscreen rendering. See [the reproduction steps](droidworks.md#droidworks-mission-textures).

RED opened Incline, registered a new `prismcal.mat` and assigned it to sector 10 surfaces 5, 6, 8 and 9. The plan also shifted U by eight texels on each face. The saved native project exported a new JKL. Reopening it confirmed the changed faces and all six unaffected faces in that sector. A file trace confirmed the game opened the loose MAT from the isolated session.

Prism encoded two solid 256 × 256 images with `mission.cmp` as single-mip indexed textures. Three fresh launches used red, green and red, in that order. Each launch used the same exported JKL and four game archives. After settling in sector 10, the droid reported identical coordinates, gravity 4 and charge 10,000. The 640 × 480 captures differed at exactly **216,399 pixels** between red and green. Both red PNGs had the same SHA-256. Each session then accepted movement and exited cleanly.

| Before movement | PNG SHA-256 |
| --- | --- |
| Red, both launches | `121c99a345bef581b500b97055289cacfde68e4020ddcaa70152f71c115a9a21` |
| Green | `8bed167a7d124d0d6cbbb5410cf23f4fe7d5d9c391178a30cdfbe87b3c1697bd` |

This isolates a visible material change on one mission. The solid colors cannot measure UV accuracy. A separate checkerboard run also changed the image, with variation between repeated frames. These records describe the tested build and scene. They do not certify the original DroidWorks executable or a full campaign.

## Canyonlands materials

With [OpenJedaii MCP 1.7](https://github.com/CodaLilitari/OpenJedaii/tree/e707f8d9bfac6299cd8147f930e89af0b7493c1b),
the [campaign handoff](patching.md#test-a-canyonlands-material-in-openjedaii)
supports live material probes and gameplay captures. On the Windows
player, both the original and the red test copy reached camera 1 and
player sector 72 at frame 935. Surface 626 changed from rock in slot 58
to the cliff material in slot 111. The engine confirmed reading the
selected file. At the same camera pose, 223,023 of 307,200 pixels changed.
The cliff material occurs on many surfaces. This image comparison
establishes a visible replacement, without isolating the contribution of
any one face. The opening completed without script warnings. Both CD
archive hashes were unrecognized.

### Matching an edited save

With [OpenJedaii MCP 1.9](https://github.com/CodaLilitari/OpenJedaii/tree/773fb601ba67501962e37e2d55e83ca5ed0ff946),
we stepped on the ledge in Canyonlands. At 33 ms per step, we held Down
on frames 900–902 and pressed F5 at 955. Windows and Linux produced
identical save bytes for each of three level choices. Each file had
130,812 bytes. The three choices had different SHA-256 values.

We tried each save with stock Canyonlands, the RED export and the Prism
replacement on the other system. On both Windows and Linux the game
accepted the three matching pairs and refused all six mismatches before
opening the level. In particular, using material 111 on surface 626
could not by itself identify which copy to load.

For the [visual check](patching.md#return-to-an-edited-mission), we opened
each matching save in a fresh process. Insert at frame 35 turned the
camera. At frame 90 the player was in sector 72 and camera 1 was in
sector 75. The pose and world clock matched across all six captures.

| Difference at 640 × 480 | Windows | Linux |
| --- | ---: | ---: |
| Stock to RED, changed RGB pixels | 99,771 | 101,684 |
| RED to Prism, changed RGB pixels | 203,710 | 203,142 |

Each count compares two images on the same renderer. The RED edit
changes one slope. The Prism test pattern shows where other walls use
the same material. The numbers describe the tested builds and data.

### Earlier state-only check

The [OpenJedaii MCP 1.6.0 test](https://github.com/CodaLilitari/OpenJedaii/tree/7c5060a4b0b0fbb4e0ccf15abc7681fe65efbcc3)
used a separate [Jones3D EX headless runner](https://github.com/seelenkuchen/Jones3DEX/tree/989d5546cf05f5151c3e00855424035fc039ca18).
These checks used a private copy of the opening level compiled by Urgon 0.11.0
after a [RED surface edit](https://github.com/CodaLilitari/RED/blob/f1d64208c5a970ea1db79a886a8ce3d4eb48ce0b/docs/indy.md#evidence-and-limits).
In sector 72, surface 1 used material slot 111. We kept the visibility data,
player start and original scripts.

| Copy | Texture in slot 111 | Stored pixels in bytes | CND size in bytes |
| --- | --- | ---: | ---: |
| RED export | 256 × 256 RGB565, four levels | 174,080 | 16,019,834 |
| Prism 0.3.1 Windows CLI | 256 × 256 RGB565, four levels | 174,080 | 16,019,834 |
| Prism development MCP | 128 × 128 RGBA5551, three levels | 43,008 | 15,888,762 |

Both edits started from the same RED build. A separate byte comparison
located the material table after the sound bank. The first edit replaced
each texel in all four mips with cyan (`0x07ff`). The remaining 15,845,754
bytes matched the source. The second used opaque red (`0xf801`, bit zero
holds alpha). An independent reconstruction changed the two length fields,
that slot’s descriptor and its pixels. Both predicted files matched the
outputs in full, including the untouched bytes after the material buffer.

We passed each file’s SHA-256 to the [packaged OpenJedaii server](https://github.com/CodaLilitari/OpenJedaii/tree/7c5060a4b0b0fbb4e0ccf15abc7681fe65efbcc3).
The second used the Prism MCP receipt’s `openjedaii.arguments.level_sha256`.
All six runs observed a read of the selected level. At frame 935, the
no-input runs ended in sector 72. Holding Up at frames 900–919 ended in
sector 70 twice for each file. State hashes matched the installed opening
under the same inputs. The two CD hash warnings and ten opening script
warnings persisted. This checks file access, input and simulation state.
The null renderer cannot verify displayed color, transparency or UVs.

## DroidWorks workshop

A [painted part](droidworks.md) was checked in the actual DroidWorks workshop of [OpenJKDF2-MotS-Fixes 1.3.0](https://github.com/CodaLilitari/OpenJedaii/tree/09813a941623ae73ec92409c42131b658932d504) on Linux with a virtual display and software rendering. The run used `-droidworks` with `DW_AUTO_WORKSHOP=1`, the EG Power Generation Unit and an isolated resource tree. The test targeted `parts/mat/1pwrtso1color.mat`. The part model spells its own name differently, `1pwrts01.3do`.

The comparison used a stock view, a reference label pattern, a second independently prepared mask with the intended swap, and the same swap generated by Prism. Starting with the reference labels, `{"1":3,"3":1,"2":4}` changed the original regions simultaneously. The emitted COLOR MAT matched the independent mask byte for byte, SHA-256 `558298fe0c60bfdeb5680323cab41fe4dacf2c89aff6a4adf9bc0d5689069ce6`.

In a fixed 92 × 97 crop at (397, 107), the new render differed from the unswapped reference in exactly 4,768 pixels. Of those, 2,278 changed from red to green, 2,175 from green to red and 315 from yellow to blue. Every RGB byte in the crop matched the independently rendered target. The crop limits the claim to the selected surface. This test covers the fork's workshop path. The original retail executable and other game views require separate runs.

The source comparison covered [upstream](https://github.com/shinyquagsire23/OpenJKDF2/blob/c2bacb4fd4ec8df390c3080ba879764a53c0d403/src/Dw/dwMain.cpp#L141-L198), [the desktop fork](https://github.com/CodaLilitari/OpenJedaii/blob/d6aa6b392117690fda995cad65ae301303366bb5/src/Dw/dwMain.cpp#L141-L198) and [the web-mp branch](https://github.com/tristamus/OpenJKDF2/blob/5e3aa80b3c0ddf425959f892df35450f3ec8e617/src/Dw/dwMain.cpp#L141-L198). The paint lookup agreed across those source revisions. Only the specified desktop build was used for the workshop render.
