# OpenJKDF2 engine check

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

A visible extended material establishes that this build could load the longer file. It does not show the engine sampling all ten levels. Changing the base resolution affected the apparent scale on the wall. Check UVs when changing MAT dimensions, or use a renderer replacement for a higher-resolution treatment of an existing surface. These observations do not cover the original retail executables, the old indexed software rasterizer, JKGM activation, browser rendering or network transfer.
