# Paint a DroidWorks part

For level surfaces, skip to [DroidWorks mission textures](#droidworks-mission-textures).
A part has two jobs for its texels. The base MAT supplies shading. A second MAT with the suffix `color` assigns a paint index to each region. Changing the mask lets the same panel wear new colors while keeping the shading, scuffs and moving details in the base.

![Iris relay in the paint tool with the original on the left and a pink highlight on the right](workshop-iris.png)

## Try it without a disc

1. Open **Tools → DroidWorks paint…**. Choose **Examples** and select `iris.mat`. The five examples are original studies.
2. Click the cyan ring or select mask **246**. Click the pink swatch at index **253**, or type the number. This changes 7,884 mask pixels. **Region** highlights the original selection. **Wipe** reveals the new paint as you drag the divider. Try another cel.
3. **Undo** steps back one edit. **Reset** restores the loaded mask. Mapping two IDs to one paint index combines them on export. **Report** lists the merges. Keep the original if the regions should remain independently editable.
4. Tick **Include standalone MAT** to also save a pre-painted variant. Choose **Export part…** and a new directory.

The same operation in PowerShell 7.3+ or a POSIX shell is

~~~sh
prism droid-parts sample:all
prism droid-paint sample:iris iris-kit --edits '{"246":253}' --flatten --dry-run
prism droid-paint sample:iris iris-kit --edits '{"246":253}' --flatten
prism inspect iris-kit/standalone/iris.mat --profile droid
~~~

## DroidWorks mission textures

For a mission surface, use the CMP named by the JKL. A part's paint mask has a different purpose. In a fresh directory, keep a copy of your mission and give the new texture a unique, short name. These commands use the palette for Incline and assume a 256 × 256 input image.

~~~powershell
prism convert grid.png prismcal.mat --profile droid --format indexed --palette 'dwCD.gob::misc/mission.cmp' --dry-run
prism convert grid.png prismcal.mat --profile droid --format indexed --palette 'dwCD.gob::misc/mission.cmp'
prism inspect prismcal.mat --profile droid
~~~

In [RED](https://github.com/CodaLilitari/RED/blob/red/main/docs/droidworks.md), register `prismcal.mat`, assign it to a visible mission surface and export the edited JKL under its mission name. Reopen it and confirm the texture name and UVs. To test with [OpenJedaii's mission hooks](https://github.com/CodaLilitari/OpenJedaii/blob/main/docs/OPENJKDF2_MCP.md#droidworks), put just `Incline.jkl` and `prismcal.mat` at the top level of a fresh override folder. Use the folder's absolute path as `startup` in the engine's `session_start` request with `game` set to `droidworks` and `map` set to `Incline.jkl`. Keep the original four archives together in the engine's data root.

Inspect the staged digest, active mission and player state. Capture a frame, repeat with a visibly different texture, then restore the original test texture for a control. Stop each session cleanly. See [the measured result](runtime.md#droidworks-mission) for one comparison.

## Review a part from RED

In RED's Material Picker select a base or its COLOR mask, then **Prism…**. Save a new GOB. Open it in Prism and choose **Tools → DroidWorks paint…**. Check **Inputs…**. The paint calculation reads `misc/textures.cmp`. The scene uses `misc/cmp/preview.cmp` when supplied. The studio keeps those roles separate even with automatic CMP suggestions enabled.

A compact GOB with just a part or matching pair under `parts/mat/` and one or both review palettes stays isolated. Opening that GOB ignores adjacent archives and loose files, including similarly named masks. If a palette or mask is missing, supply it explicitly. Selecting a game directory instead uses the full overlay rules. A single mission or model MAT in `mission/mat/` or `mission/3do/mat/` with its preview palette also selects the DroidWorks profile unless you pinned output settings.

~~~sh
prism droid-parts review.gob
prism droid-paint review.gob next-part --dry-run
~~~

For a paired review the painter also accepts either MAT member directly. Inspect `inputs` and `regions` in the plan before choosing `--edits`. In MCP use `prism_droid_view` to see the result in memory. Save a new kit when the colors and source hashes agree.

## Work with your game

Select the ISO, the folder containing the game GOBs, a specific GOB, a base MAT or a part model. You can also paste a reference such as `DroidWorks.iso::dwHD.gob::parts/mat/1pwrtso1.mat` into the source field. **Find parts** resolves the pairs. **Inputs…** lets you specify the base, mask, labels and palettes independently.

~~~sh
prism droid-parts DroidWorks.iso --query 1pwrt
prism droid-parts DroidWorks.iso --model 'DroidWorks.iso::dwHD.gob::parts/3do/1pwrts01.3do' --include-plain
prism droid-paint 'DroidWorks.iso::dwHD.gob::parts/mat/1pwrtso1.mat' torso --scene workshop
~~~

Read the `regions` array before choosing an ID. An absent ID is an error. Substitutions use the original indices simultaneously, so `{"1":3,"3":1}` swaps two present values. Region numbers are raw bytes. Index zero is a valid label. To draw new regions, supply `--labels labels.png` with one 8-bit grayscale or indexed plane matching the base dimensions. Preserve its numerical values when editing. An image editor that optimizes the palette may renumber the regions. The label map can replace or create the mask.

- An explicit base takes precedence. Normal lookup checks loose files, a selected custom GOB, then `dwCD.gob`, `dwHD.gob` and `dwMin.gob`. Check `ambiguous`, `shadowed`, `orphans` and any model's `missing` names. Supply explicit paths for ambiguous matches. The catalog checks the folder, `mat`, `parts/mat` and `misc` for loose files.
- A part needs opaque, single-level indexed textures with matching dimensions and a single-cel, single-texture mask. Part stems may use up to 22 portable ASCII characters. One mask covers all base textures. `--scene workshop` resolves `workshop2.cmp`. You can also supply a scene CMP path and a light row from 0 to 63. Both affect the preview only.
- The export retains the base bytes in `parts/mat/` alongside the revised COLOR MAT. `mask.png` contains the new IDs. `painted/` holds one indexed PNG per cel. `paint.json` records source paths, hashes, region counts and the edit result. Review it before sharing. The built-in studies include a sample `misc/textures.cmp`.
- Keep `standalone/` separate from the paired mask so a workshop loader does not paint the baked result again. For a new copy of the game library, use [archive patching](patching.md) on the COLOR member alone. Verify load order on the target installation.

## How the color is calculated

For each pixel, take the green component of the base index in `textures.cmp`. Compute `row = green * 63 // 255`. The output index is the light table entry at that row and the new mask index. The selected scene palette displays the resulting indices. The integer calculation is covered by a scalar comparison over [all 269 pairs](verification.md#droidworks-part-corpus).

See the [upstream paint loop](https://github.com/shinyquagsire23/OpenJKDF2/blob/c2bacb4fd4ec8df390c3080ba879764a53c0d403/src/Dw/dwMain.cpp#L141-L198), [part loading](https://github.com/shinyquagsire23/OpenJKDF2/blob/c2bacb4fd4ec8df390c3080ba879764a53c0d403/src/Dw/dwMain.cpp#L424-L465) and [the workshop control](runtime.md#droidworks-workshop). The [MCP endpoint](automation.md) can return the painted preview without writing a kit.
