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

Prism on main prepares [arguments for OpenJedaii MCP 1.7 and later](https://github.com/CodaLilitari/OpenJedaii/blob/main/docs/OPENJKDF2_MCP.md#test-a-rebuilt-canyonlands-level)
for all 17 campaign levels. Canyonlands also works with the 1.6 opening
test. Prism 0.3.1 users can take `sha256` from a completed `patch-library`
write and supply it as `level_sha256` manually.

1. Use a trusted compiled CND. For a surface assignment or UV edit, change
   the NDY in [RED](https://github.com/CodaLilitari/RED/blob/red/main/docs/indy.md)
   and compile it with Urgon first. Prism can replace textures directly.
2. Select the level itself, even inside a GOB. Check material slots, cel
   counts and mip levels. Save a standalone CND outside the game and
   session trees.
3. To play the copy, use the [OpenJedaii game module](https://github.com/CodaLilitari/OpenJedaii/blob/main/docs/INDY.md#playtest-a-red-or-prism-edit).
   The player selects the mission by its internal name.

~~~sh
openjkdf2 -indy --data "$game" --file "$edit"
~~~

For an agent test choose **Report → Copy Indy test arguments**. CLI and MCP
users can read the same object from `openjedaii.arguments` in the write
result. The action only copies the whole-file SHA-256 and, for missions
after Canyonlands, a canonical `level` such as `16_jep.cnd`. It never
copies paths, starts the game or changes engine settings. The internal
name must identify a campaign CND with a matching version 3 header and
length up to 128 MiB. Dry runs, shared resources, custom levels and whole
archives omit the action.

Set `indy_test_level` to the saved file's absolute Linux path in a private
OpenJedaii configuration. Confirm `gameRoots.indy.testLevel` in
`engine_doctor` matches the level, byte size and digest. Use the same
level without the digest for an installed control. Pass the copied
arguments for the edit. Compare `indy_inspect` and `indy_run` at the same
`surface`, then check `testLevel.readObserved` and, for integrated play,
`testLevel.gameRead`. Add `capture_frame` to compare actual pictures.
See the [Canyonlands measurements](runtime.md#canyonlands-materials).

To run from a shell, save the write result in `receipt.json`. From the
OpenJedaii checkout or developer kit, run the following commands.

~~~sh
server=tools/openjkdf2-mcp/server.py
config=/absolute/path/to/private.json
args=$(python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin)["openjedaii"]["arguments"]))' < receipt.json) &&
  python3 -B "$server" --config "$config" --call indy_inspect --args "$args" &&
  python3 -B "$server" --config "$config" --call indy_run --args "$args"
~~~

## Return to an edited mission

A RED export and a Prism replacement can have the same mission name,
surface and material slot. Keep both files. Save with the selected CND
and use that exact copy again, even when the other export looks similar.

In the [native player](https://github.com/CodaLilitari/OpenJedaii/blob/main/docs/INDY.md#playtest-a-red-or-prism-edit),
set `profile` to a separate writable directory for this edit. Set `save`
to the absolute path of a trusted save created with it.

~~~sh
openjkdf2 -indy --data "$game" --user-dir "$profile" --file "$edit" --load "$save"
~~~

The default OpenJedaii game module records the selected CND's SHA-256
in new saves. A mismatch stops the load. Older saves can lack this
identifier. A renamed, byte-identical copy works. Replacing a material
changes the digest, so start the new export separately.

For [OpenJedaii MCP 1.9](https://github.com/CodaLilitari/OpenJedaii/blob/main/docs/OPENJKDF2_MCP.md#continue-an-indy-run),
keep the original session and `indy_test_level`. Run `indy_run` with the
Prism arguments and one F5 after the opening. For a fresh process, send
these values on the next `indy_run`.

| Argument | Source |
| --- | --- |
| `level` | The previous result's `level` |
| `level_sha256` | Prism's whole-file digest, also in `testLevel.sha256` |
| `resume` | The complete `quickSave.resume` object |
| `step_ms` | The previous result's `stepMs` |

Check `loadedSave.readObserved` and `loadedSave.restored`. Compare
`loadedSave.levelSource.sha256` to the CND digest and `loadedSave.sha256`
to the save's digest. For a visible example in Canyonlands, add these
fields to that second call. A new process counts its frames from 1.

~~~json
{
  "frames": 90, "capture_frame": 90, "surface": 626, "timeout_seconds": 300,
  "keys": [{"frame": 35, "key": "Insert", "duration": 2}]
}
~~~

This camera check assumes the player took a short backward step on
the starting ledge before saving. See the [matching views and input
timing](runtime.md#matching-an-edited-save).
