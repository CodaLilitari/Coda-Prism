# Coda Prism

**A material studio for Sith engine games.** Inspect the actual bytes, see how a palette reacts to light, build animated or solid MATs and test what the next tool will read. Prism has a native desktop application, a command line, a persistent JSON interface and a local MCP server. Version 0.1.0.

![The native Coda Prism studio showing the original four-cel Iris relay material and its encoded RGB565 preview](docs/studio.png)

## Start here

**Windows x64** — Extract the whole portable folder. Open **Coda Prism.exe** for the studio. Use **prism.exe** from PowerShell for automation. Both use the adjacent `_internal` folder. The app needs no system Python, network connection or game install to explore its built-in studies. This build is unsigned.

1. Press **Space** to play Iris relay. Try Wipe and Difference, switch mip levels, then press **T** to check the seams. Use the wheel to zoom, drag to pan and **F** to fit. The output preview is decoded from the serialized material. Difference amplifies the absolute error eightfold.
2. Drop a MAT, image, folder or supported archive into the studio. Choose the level's CMP for indexed colors. Gray without a palette shows the index numbers. Check both ends of the Light slider. **Tools → Colormaps** opens the light and blend inspector, tint writer, lighting audit, fill editor and palette transfer.
3. Choose the game, format and mip policy. **Save MAT** writes the displayed material. Keep your originals. Opening a MAT preserves its bytes until an edit. Changing encode settings or rebuilding cels can regenerate all planes and bindings. To revise just one stored mip, use **Tools → Export editable mip folder**, edit its PNG, then **Rebuild edited folder**.
4. Use **Tools** to stage a RED and Blender-Sith exchange, a JKGM replacement or a JK Zone archive. Verify the intended path and palette before installing anything. Prism never installs a game mod automatically.

The CLI examples assume `prism` is on the path. Inside the portable directory, use `.\prism.exe` instead. All file and folder destinations below are new.

~~~powershell
prism profiles
prism browse Res2.gob --search .cmp
prism inspect 'Res2.gob::3do/mat/00cab01.mat'
prism preview 'Res2.gob::3do/mat/00cab01.mat' wall.png --palette 'Res2.gob::misc/cmp/01narsh.cmp' --light 24
prism convert off.png on.png switch.mat --profile jk --format indexed --palette level.cmp --dry-run
prism convert off.png on.png switch.mat --profile jk --format indexed --palette level.cmp
prism proof switch.mat switch.webp --palette level.cmp --fps 4
prism solid 12 14 16 spark.mat
prism handoff switch.mat switch-edit --palette level.cmp
~~~

## Choose a target

The bounds below are **authoring presets**. An outside-profile report can accompany a readable file. The default profile is retail Jedi Knight. The initial RGB565 choice targets an accelerated renderer. For original software rendering, select indexed and the right CMP. For cutouts prefer index zero or a tested ARGB1555 target. Use one level for skies. Four levels include the base.

| Profile | Material choices | Verification in this build |
| --- | --- | --- |
| `jk` • Jedi Knight | Indexed, RGB565, ARGB1555. Up to 256 px, four levels | 1,983 retail MATs, 21 CMPs. Marked wall rendered on the fork. |
| `mots` • Mysteries of the Sith | Same formats. Four levels, warn above 256 px, allow 512 | 3,559 nonempty retail MATs, 11 CMPs. Legacy v10 readback. Marked wall rendered on the fork. |
| `droid` • DroidWorks | Indexed, 256 px, single level | 1,140 retail MATs and 10 CMPs across four archives. File tests. |
| `indy` • Indiana Jones and the Infernal Machine | 16-bit 565, 1555 and 4444 variants. One texture per cel. CND read and same-layout replacement | Source review and synthetic fixtures. Retail files and game playback still need validation. |
| `openjk` and `fork` • OpenJKDF2 and MotS Fixes | Up to 4096 px and 13 stored levels. Desktop JKGM replacements | A 512 px, ten-level material loaded on the fork. This does not imply ten resident levels or the same support in every upstream build. |
| `jkzone` • JK Zone and JKWeb | Up to 1024 px, four levels. Build a clean one-archive mod | JKWeb's offline packer reproduced both reference fingerprints. No hosting or transfer. |
| `grim` • related GrimE format | External CMP, type 3, single level. LAB read | Source and synthetic tests only. Separate engine family. |
| `custom` | All ten formats including RGB24 and RGBA32, embedded indexed palette option | Interchange and custom readers. Verify your consumer. |

[Format and corpus results](docs/codec.md) cover **6,798 MATs and 42 CMPs** including Light Sith Coda and Starweird materials. Every nonempty sample in that set round-tripped byte-for-byte. The empty MotS `mat/00skyline.mat` is excluded. `mat/01narsky.mat` matches the observed legacy layout and receives a modern-profile warning. [Runtime results](docs/runtime.md) document the two games tested in a specific build of OpenJKDF2-MotS-Fixes and the exact five packages. Original retail executables were not run.

## Workflows and evidence

- [Colormaps](docs/colormaps.md) — Follow a source index through all 64 rows, inspect the blend table, distinguish constant lighting from unchanged indices and transfer art by matching whole light ramps.
- [Material libraries and repair](docs/archives.md) — Browse GOB, GOO, CND and LAB, extract members, edit a CND copy or verify a sparse repair overlay. The SBX check recovered 28 overstated mip counts without inventing pixels.
- [RED and Blender-Sith](docs/interop.md) — Resolve model and level dependencies, stage native copies or editor adaptations, verify pixel values and return edited materials from Blender.
- [CLI, JSON Lines, MCP and JKGM](docs/automation.md) — Use 26 operations, plus a direct image tool in MCP. Run `prism mcp` on demand. The [skill](skills/sith-prism/SKILL.md) supports CLI-only sessions too.
- [JK Zone staging](docs/zone.md) — Predict the fingerprint of the exact staged content. Keep reports and helper scripts outside the mod.
- [Comparison](docs/comparison.md) — Compare specific workflows with Matt, Mat16 and MatMaster.
- [Developer build and tests](docs/build.md) — Install a headless environment or build the Windows studio from source.

## Project

Prism is an independent Python 3.12+ implementation. NumPy and Pillow handle pixel operations. PySide6 provides the studio. CLI automation, MCP and the editor bridges share the same material and palette code. The Blender exchange script runs with the consumer's own Python environment.

The project uses the [Apache License 2.0](LICENSE) with the [AI Attribution Addendum](LICENSE-ADDENDUM.md) and [NOTICE](NOTICE) following OpenOutwars. Keep all three together. Dependencies retain their [own license terms](docs/dependencies.md). This is an unofficial tool. Game data and editor applications are not distributed with it.
