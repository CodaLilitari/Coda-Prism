# Coda Prism

**A material studio for the Sith engine family.** Open a model texture straight from a game archive or disc image. See which palette entries stay bright in a dark room, repair an incomplete mip chain or try a high-resolution replacement. The native desktop app, CLI, JSON Lines interface and local MCP server use the same codecs.

![Coda Prism showing Iris relay, an original four-cel study, with a decoded RGB565 preview, light slider, cel strip and retail checks](docs/studio.png)

[GitHub](https://github.com/CodaLilitari/Coda-Prism) · [Public GitLab source mirror](https://gitlab.com/codalilitari/Coda-Prism) · [RED](https://github.com/CodaLilitari/RED) · [OpenJedaii](https://github.com/CodaLilitari/OpenJedaii)

## Get 0.4.0

Choose **OpenJedaii** for JK or MotS to [keep large textures the same size at a distance](docs/codec.md#pictures-over-256-px). Reorder or repeat frames in an opaque lamp and [send it to RED for a ray bake](docs/interop.md#send-a-blinking-lamp-to-red) without adding an alpha channel. The [RED review](docs/interop.md#check-with-red) still brings along the game, palette and any DroidWorks paint mask.

Download one portable archive and extract the entire `CodaPrism` directory. The studio includes original sample materials and works offline without a game installation or system Python.

| Platform | x64 | ARM64 | Studio and command line |
| --- | --- | --- | --- |
| Windows | [ZIP](https://github.com/CodaLilitari/Coda-Prism/releases/download/v0.4.0/Coda-Prism-0.4.0-windows-x64.zip) | [ZIP](https://github.com/CodaLilitari/Coda-Prism/releases/download/v0.4.0/Coda-Prism-0.4.0-windows-arm64.zip) | `Coda Prism.exe` and `prism.exe` |
| Linux | [tar.gz](https://github.com/CodaLilitari/Coda-Prism/releases/download/v0.4.0/Coda-Prism-0.4.0-linux-x64.tar.gz) | [tar.gz](https://github.com/CodaLilitari/Coda-Prism/releases/download/v0.4.0/Coda-Prism-0.4.0-linux-arm64.tar.gz) | `./Coda Prism` and `./prism` |
| macOS | [tar.gz](https://github.com/CodaLilitari/Coda-Prism/releases/download/v0.4.0/Coda-Prism-0.4.0-macos-x64.tar.gz) | [tar.gz](https://github.com/CodaLilitari/Coda-Prism/releases/download/v0.4.0/Coda-Prism-0.4.0-macos-arm64.tar.gz) | `Coda Prism.app` and `./prism` |

[Release notes and checksums](https://github.com/CodaLilitari/Coda-Prism/releases/tag/v0.4.0) · [System requirements, signed updates and rollback](docs/updates.md) · [Build from source](docs/build.md)

Windows binaries are unsigned. The Mac app has an ad hoc signature and has not been notarized. **Automatic updates are off by default.** Click the version badge to choose notifications or automatic staging on a future launch. Project data stays local.

## First session

1. Press **Space** to play Iris relay. Try **Wipe** and **Difference**. Inspect a smaller mip and press **T** to check seams. Scroll to zoom, drag to pan, and press **F** to fit. The output view decodes the actual serialized MAT. Difference amplifies the absolute error eightfold.
2. Drop an image, MAT, folder or archive into the studio. For indexed art choose the level CMP. Gray without a palette shows raw index numbers. A suggested scene CMP is an estimate. Choose a palette manually to pin it. **Lock source colors** holds the current colors while you choose a destination. Use **Tools → Colormaps** to edit RGB entries and individual light cells, build a blend table or remap a material to another scene.
3. Pick a target and save a new MAT. Opening a MAT preserves its bytes until an edit. A fresh encode can rebuild every mip. **Tools → Arrange native cels** repeats or reorders cels and keeps stored pixels intact. **Export or replace a stored mip** changes one physical level or appends a smaller one. Detach a cel to edit it independently. **Library** searches assets and exports editable sets, including numbered JKPaint bitmaps.
4. Use **JKGM** for high-resolution replacements. Check **Coverage** against several loaders. For ordinary Zone mods, **Inspect + bake** stages a GOB or GOO and reports any channels lost in conversion.
5. From RED, use **Prism…** in the Material Picker or Model Studio's UV inspector when available. From Prism choose **Tools → Stage for RED + Blender-Sith** to send a reviewed copy back. See [editor exchange](docs/interop.md).

## Two guided projects

- **[Paint a DroidWorks part](docs/droidworks.md)** with the original base shading. Try Iris without installing a game, then pick a region by clicking a pixel. Compare the result with the original and export a COLOR pair or a standalone MAT.
- **[Edit an Infernal Machine level](docs/patching.md)** straight from an ISO. Change a texture, check every affected slot, then save a new GOB or CND. Rebuilds keep unrelated content intact.

![The DroidWorks paint tool comparing two versions of an original Iris surface, with region IDs and a palette](docs/workshop-iris.png)

## Choose a target

From RED, [open a review GOB](docs/interop.md#start-with-reds-material-picker) to inspect the material and its palette. Use `jkdf2`, `ijim` or `droidworks` as aliases for `jk`, `indy` or `droid`. For a mission texture, follow the [DroidWorks test from RED to OpenJedaii](docs/droidworks.md#droidworks-mission-textures). [Test a saved CND](docs/patching.md#test-a-canyonlands-material-in-openjedaii) with [OpenJedaii](https://github.com/CodaLilitari/OpenJedaii/blob/main/docs/INDY.md). Prism prepares the level and digest for all 17 missions on MCP 1.7 or later. On MCP 1.9, [reopen a save with the same CND](docs/patching.md#return-to-an-edited-mission) to check the replacement in play. Canyonlands still works with MCP 1.6.

`openjedaii` and `openjkdf2-mots-fixes` both select `fork` for JK and MotS. CLI, JSON and MCP reports retain the `fork` identifier. Older scripts using `fork` still work.

These are authoring presets. Inspectors can read files outside them. A passing preflight covers file rules. See [measured compatibility](docs/verification.md) for the separate runtime and source-data checks.

| Profile | Intended use | Longest side | Stored levels including base |
| --- | --- | ---: | ---: |
| `jk` | Retail Jedi Knight, the default | 256 | 4 |
| `mots` | Retail Mysteries of the Sith | 512 | 4 |
| `droid` | DroidWorks indexed materials | 256 | 1 |
| `indy` | Infernal Machine, Jones3D packed color and CND | 512 | 10 |
| `openjk` | OpenJKDF2 desktop | 4096 | 13 |
| `fork` | OpenJedaii for JK and MotS, including extended JKGM channels | 4096 | 13 |
| `jkzone` | JK Zone and JKWeb portable mod budget | 1024 | 4 |
| `grim` | Related Grim Fandango MAT and CMP in original LAB files | 1024 | 1 |
| `custom` | Explicit layouts for tools and custom readers | 8192 | 14 |

Use indexed output and the right CMP for the original software renderer. For accelerated rendering start with RGB565 or use ARGB1555 for cutouts. Use one level for skies. Over 256 px, automatic stores one level for `openjk`, `fork` and `jkzone`, because smaller levels [grow with distance](docs/codec.md#pictures-over-256-px) in several of these builds. In `jk`, `mots`, `openjk`, `fork` and `jkzone`, `rgb5551` and `rgba5551` select ARGB1555 with alpha in bit 15. Try **JK wipe** on old cutouts. **Visibility** highlights pixels that could disappear in orange and unexpected opaque pixels in cyan. See the [retail and OpenJKDF2 experiments](docs/runtime.md). Literal low-bit RGBA5551 is available under `indy` and `custom`. Check UV scale before changing dimensions. The `indy` preset accommodates the retail 17-cel rapids and 512-pixel night sky. It warns about extensions beyond the usual dimensions or four levels. See [the disc study](docs/verification.md#infernal-machine-retail-discs).

## Work headlessly

On Windows use `.\prism.exe` in the extracted directory. On Linux or macOS use `./prism`. These examples assume `prism` is on your path and use new destinations.

~~~powershell
prism profiles
prism droid-paint sample:iris iris-kit --edits '{"246":253}' --flatten
prism find Res2.gob --search 01wblkhd
prism inspect 'Res2.gob::mat/01wblkhd.mat'
prism preview 'Res2.gob::mat/01wblkhd.mat' wall.png --palette 'Res2.gob::misc/cmp/01narsh.cmp' --light 24
prism convert off.png on.png switch.mat --profile jk --format indexed --palette level.cmp --dry-run
prism convert off.png on.png switch.mat --profile jk --format indexed --palette level.cmp
prism proof switch.mat switch.webp --palette level.cmp --fps 4
prism handoff switch.mat switch-edit --palette level.cmp
~~~

[Automation guide](docs/automation.md) · [Codex skill](skills/sith-prism/SKILL.md) · [Example MCP configuration](mcp-example.toml)

## Guides and evidence

- [Inside a MAT](docs/codec.md) and [colormap lighting](docs/colormaps.md) cover packed and indexed formats, glow, per-cel fills, blend tables and fitting one texture to multiple scenes.
- [Libraries and repair](docs/archives.md) covers GOB, GOO, CND, LAB, Dark Forces BM, MatMaster and Mat16 projects, selective rebuilds and repair of overstated mip counts.
- [JKGM packs](docs/jkgm.md), [JK Zone staging](docs/zone.md) and [controlled engine tests](docs/runtime.md) show how a replacement gets selected and what reaches the screen.
- [Feature comparison](docs/comparison.md) and [verification](docs/verification.md) distinguish implemented workflows from observed compatibility.

## Project

Prism is an independent Python 3.12+ implementation with NumPy, Pillow and PySide6. It uses the [Apache License 2.0](LICENSE) with the [AI Attribution Addendum](LICENSE-ADDENDUM.md) and [NOTICE](NOTICE) following OpenOutwars. Keep all three together. Dependencies retain their [own license terms](docs/dependencies.md). This unofficial tool distributes no game data or editor applications.
