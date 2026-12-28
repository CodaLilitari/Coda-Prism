# Edit a library without replacing the original

Use **Tools → Libraries and projects → Patch an archive…** when you have one or more finished MATs or CMPs. To change many exported images, use [the workspace route](#rebuild-an-exported-set). Both produce a new file. To distribute a small JK or MotS override, prefer a [sparse GOB or GOO](archives.md#create-an-override).

![Queued replacement of the original Iris study with a green and pink variant. The before and after panels show the same cel.](archive-preview.png)

## Open a resource on a disc

Drop a plain ISO image into the studio, filter by the texture name or its container, and select a result. An installation or a mounted drive is unnecessary. These commands use a local copy of Infernal Machine disc 2 renamed to `Indy2.iso` for the example.

~~~sh
prism browse Indy2.iso --search sky_night_large
prism audit Indy2.iso --profile indy
prism inspect 'Indy2.iso::RESOURCE/CD2.GOB::ndy/10_sea.cnd::sea_sky_night_large.mat' --profile indy
prism preview 'Indy2.iso::RESOURCE/CD2.GOB::ndy/10_sea.cnd::sea_sky_night_large.mat' sky.png
~~~

Each `::` enters a container. Browse returns the available `containers` for an ISO. Enter `Indy2.iso::RESOURCE/CD2.GOB` as the source to work on a copy of the GOB, or append `::ndy/10_sea.cnd` for just that level. A single `extract` can save either resource or an individual MAT to an explicit unused path.

The reader follows the primary ISO 9660 tree with 2048-byte sectors. Plain game resources, supported archives and their contents are visible. `--all-files` includes other members within those archives. Installers, movie tracks and unrelated disc files are outside the ISO view. Raw track dumps, UDF-only images, split extents and interleaved resources are unsupported. Keep discs and the original game archives private.

## Queue finished files

1. Open the archive tool from the studio, or select **Source…**. A disc selection prompts for a particular library. When launched from a selected MAT the tool starts with its enclosing archive and highlights the member.
2. Choose a member. **Use studio MAT** or **Use studio CMP** captures the current document. **Choose file…** reads a replacement from disk. A queued edit retains those exact bytes even if the file changes later. The preview compares cel zero, base mip. Indexed images use the open palette when available.
3. Choose a profile. **Check edits** creates a dry run. Open **Report** for the member hashes and CND details, including repeated slots. Remove an edit or replace its snapshot as needed.
4. **Build copy…** needs an unused destination with the same extension. A changed source member requires a reload. Prism reads back the temporary copy and checks the replaced assets before publishing the result. Confirm the game's actual load path separately.

For a single JK level texture and a colormap, run these commands in PowerShell 7.3+ or a POSIX shell with your own replacement files.

~~~sh
prism patch-library Res2.gob trial.gob '{"mat/01wblkhd.mat":"wall.mat","misc/cmp/01narsh.cmp":"lights.cmp"}' --profile jk --dry-run
prism patch-library Res2.gob trial.gob '{"mat/01wblkhd.mat":"wall.mat","misc/cmp/01narsh.cmp":"lights.cmp"}' --profile jk
~~~

The dry run streams the proposed bytes into a hash without creating a file. `planned_sha256` is the SHA-256 of the exact file Prism expects to produce. `plan_sha256` also covers the reviewed original and replacement member hashes, profile, layout option and member details. Pass the latter back as `--expected-plan` to refuse changed inputs or a different result. **Check edits** in the archive tool remembers this value until the queue or settings change. Choose a new output name freely. It is outside the hash.

Only existing members can be replaced. The writer keeps directory order, name bytes, unedited payloads, gaps and trailing data. It updates affected lengths, offsets and a moved GOB directory. It can patch an original Grim LABN. It cannot create a new LAB or modify a Dark Forces GOB. Match the source CMP family and retain the light rows if present. Review any tint and blend changes separately.

## Rebuild an exported set

Use **Search and export…** to choose materials from one archive. Choose **Rebuild a library… → Patch a copy of the original**, set that archive as the source and start with **Check edits**. The original hash for every selected material must still match its workspace, even if you apply only changes. Unselected resources may have changed independently. Prism retains the full level path when two CNDs contain the same texture name.

~~~sh
prism export-library 'Indy2.iso::RESOURCE/CD2.GOB' tiles --search 'ndy/10_sea.cnd::sea_sky_night_large.mat'
# Edit tiles/00000-sea_sky_night_large/texture-000-mip-00.png at its original size.
prism rebuild-library tiles my-cd2.gob --archive 'Indy2.iso::RESOURCE/CD2.GOB' --profile indy --changed-only --dry-run
prism rebuild-library tiles my-cd2.gob --archive 'Indy2.iso::RESOURCE/CD2.GOB' --profile indy --changed-only
~~~

With `--changed-only` and no changed textures, the result reports zero selected and no output is written. Omit `--archive` for a new, independent JK-style overlay or use `--level` to apply matching layouts to a single CND. A workspace spanning separate disc archives needs one selection per library. PNG workspace edits keep the dimensions of each stored plane. Encode a replacement MAT separately to change dimensions.

## Resize a material in a Jones3D level

By default Prism requires the same dimensions, packed descriptor, mip count and number of sequential textures. To explicitly change dimensions, mip count or 16-bit format, enable the CND layout option. For example, after preparing `new-sky.png` at 256 × 256, use

~~~sh
prism convert new-sky.png sky.mat --profile indy --format rgb565 --mips 1
prism patch-library 'Indy2.iso::RESOURCE/CD2.GOB' trial.gob '{"ndy/10_sea.cnd::sea_sky_night_large.mat":"sky.mat"}' --profile indy --relayout --dry-run
prism patch-cnd 'Indy2.iso::RESOURCE/CD2.GOB::ndy/10_sea.cnd' trial.cnd '{"sea_sky_night_large.mat":"sky.mat"}' --relayout
prism audit trial.cnd --profile indy
~~~

- Keep the cel count and order. Every cel needs its own texture with matching dimensions and mip count. Avoid keyed RGB565. The retail files include RGB565, RGBA4444 with low alpha and RGBA5551 with low alpha.
- Each `before` and `after` array holds width, height, cel count and mip count. The report includes `color_info` for the 14 descriptor words, `pixel_sha256` for the replacement payload and `cnd_slots` for all affected zero-based material slots. Repeated names are grouped only when descriptors and bytes agree. Conflicting duplicates are rejected.
- CND stores a descriptor and packed pixels. Standalone MAT metadata such as distant fill, opaque extensions and trailing data has no equivalent there. Check `mat_headers_omitted`. The readback compares the stored descriptor, slots and pixels. A standalone MAT with extra header data can have a different `output_sha256`.
- Prism updates the level's material buffer and file lengths, then the enclosing archive where applicable. It leaves surfaces, UVs, animation timing, scripts, related resources and device settings untouched. Check seams, scale and rendering in context. The [retail data and loader tests](verification.md#infernal-machine-retail-discs) do not establish how every renderer handles altered dimensions or extended mip chains.

## Test a Canyonlands material in OpenJedaii

The current branch can prepare the arguments for an
[OpenJedaii MCP 1.6.0 test](https://github.com/CodaLilitari/OpenJedaii/blob/main/docs/OPENJKDF2_MCP.md#test-a-rebuilt-canyonlands-level).
In 0.3.1 use `sha256` from a `patch-library` write as `level_sha256` in a manual call.

1. Start with your own compiled Canyonlands level. To change a surface assignment or UVs, edit the NDY in [RED](https://github.com/CodaLilitari/RED/blob/red/main/docs/indy.md) and rebuild the CND with Urgon first. For a texture replacement alone, Prism can patch a copy of the CND directly.
2. Choose the level itself as the source, even inside a GOB. Check the material slots, cel counts and mip levels. Save a new standalone CND outside the installed game and session trees.
3. After a successful write, choose **Report → Copy Indy test arguments** in the archive or library tool. This copies one JSON field, `level_sha256`. CLI and MCP users can take the same object from `openjedaii.arguments` in the write result. Dry runs, whole archives and other levels omit it.
4. Set `indy_test_level` in a private OpenJedaii configuration to the absolute Linux path of the saved CND. Confirm the size and SHA-256 in `engine_doctor` under `gameRoots.indy.testLevel`. Keep the configured runner and game files separate from the material workspace.
5. Run `indy_run` without the digest for the installed control. Pass the copied arguments for the edited level. Verify `testLevel.readObserved`, the digest and the final level. To compare movement, use identical `keys` in both calls. [See the six headless runs](runtime.md#canyonlands-materials).

Prism checks the internal name `00_cyn.cnd`, version 3 and declared file size up to 128 MiB. Renaming another level cannot enable the action. The button never launches software or changes the engine configuration. OpenJedaii uses a separate Jones3D EX null renderer, so a successful test can confirm file access and simulation behavior. Check appearance with a graphical renderer.

To run the same test from a shell, keep the write result in `receipt.json` and use the OpenJedaii checkout or extracted kit.

~~~sh
server=tools/openjkdf2-mcp/server.py
config=/absolute/path/to/private.json
args=$(python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin)["openjedaii"]["arguments"]))' < receipt.json) &&
  python3 -B "$server" --config "$config" --call indy_run --args "$args"
~~~
