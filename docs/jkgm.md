# JKGM material packs

![Coda Prism replacement editor showing source bindings and channel inputs](packs.png)

A replacement leaves the original MAT and its texture scale in the game. The renderer identifies that MAT, then uses a different image. Keep two sets of inputs separate. The **base** is the exact lower-resolution MAT that the loader will find, with its real path, cel and colormap. The **maps** are the new artwork. A different palette or a changed base image can change the lookup even when the filename is identical.

## Match the loader

Select `fork` for [OpenJedaii](https://github.com/CodaLilitari/OpenJedaii) in Prism 0.3.1. Current source also accepts `openjedaii` and `openjkdf2-mots-fixes` for JKGM commands. Reports use `fork` and coverage counts that loader once, even if you request several spellings. Use `openjk` for upstream. The DroidWorks and Indy profiles are separate game formats.

| `--target` | Lookup Prism models | Authoring choices |
| --- | --- | --- |
| [`openjk`](https://github.com/shinyquagsire23/OpenJKDF2/blob/c2bacb4fd4ec8df390c3080ba879764a53c0d403/src/Platform/GL/jkgm.cpp) | OpenJKDF2 GL base signature, then path and cel | Albedo PNG, emission and displacement. Test with replacements enabled in the intended build. |
| [`fork`](https://github.com/CodaLilitari/OpenJedaii/blob/d6aa6b392117690fda995cad65ae301303366bb5/src/Platform/GL/jkgm.cpp) | Same priority, with fork extensions | Adds normal, roughness and metallic inputs and factors. Definitions can supply constant albedo. |
| [`jkgfxmod`](https://github.com/jdmclark/jkgfxmod/blob/master/doc/compile.md) | Original compiler signatures, including each mip by default | Power-of-two maps. Albedo and emissive colors are premultiplied in linear light before writing PNG. |
| [`jkzone`](https://github.com/tristamus/OpenJKDF2/blob/5e3aa80b3c0ddf425959f892df35450f3ec8e617/src/Platform/GL/jkgm.cpp) | The reviewed web build uses path and cel. Its game importer has a separate restrictive filter. | Only the supported MotS flash set in `saber19`. For a regular mod use [a baked MAT archive](zone.md). |

Indexed lookup uses the scene CMP and the loader's own 16-bit conversion. OpenJKDF2 and JkGfxMod differ here. For 16-bit sources the ID uses the stored words. These are texture identifiers over the dimensions and pixels. Recreate them from the original bytes. A solid cel cannot supply a texture ID. OpenJKDF2 uses surface flags for cutouts. The JkGfxMod `alpha_mode` and `alpha_cutoff` fields do not force that behavior in OpenJKDF2.

## Make a pack

~~~powershell
$wall = 'Res2.gob::mat/01wblkhd.mat'
$scene = 'Res2.gob::misc/cmp/01narsh.cmp'
prism jkgm-signatures $wall --palette $scene --target fork --no-all-mips
prism overrides $wall work/Relay --name Relay --target fork --palette $scene --path mat/01wblkhd.mat --albedo relay.png --emissive lights.png --normal detail.png --roughness finish.png --metallic-factor 0.2
prism jkgm-audit work/Relay --target fork --base $wall --palette $scene
prism jkgm-preview work/Relay lit.png --material 0 --light 0.25
prism jkgm-coverage work/Relay $wall --palettes $scene 'Res2.gob::misc/cmp/03house.cmp' --targets fork openjk
~~~

The result is a fresh directory with `jkgm/materials/Relay/metadata.json` and PNG maps. Use one still per channel or an animation with one frame per cel. All channels for a cel must agree in size. Without `--albedo` the original colors are decoded. `--glow` derives emission from a Mat16 mask or nonblack constant CMP indices. Supply `--emissive` instead for painted lights. The preview is a 2D light study. It does not model the game shader, geometry or view-dependent displacement.

Choose `--matching signature` to prove an ID independently, `--matching path` to bind an OpenJKDF2 path and cel, or `--matching both` for both routes. By default a desktop OpenJKDF2 pack includes the base level. `--all-mips` adds smaller levels and `--palettes` includes more scenes. When separate entries would share an ID, Prism removes ambiguous IDs where paths can disambiguate them and reports a warning. Signature-only output that cannot distinguish cels fails. Group identical sources into one definition where appropriate.

Use `jkgm-coverage` to see signature, path-only, missing and ambiguous matches per scene and loader. Omit `--targets` to check all four. A failed target returns exit 1 with the full report. A fork-only pack can legitimately fail another loader. Check `valid` for metadata and map errors separately from the selected cel. The [engine experiment](runtime.md) changes a single digit in a signature-only pack and compares the resulting frame to stock.

## Compile a definition

Place a JSON file next to its still artwork. Each replacement accepts a MAT path, a `[path, cel]` pair or a compiled reference. For example, save this as `surfaces.json`.

~~~json
{
  "name": "Relay",
  "description": "Power station indicator",
  "materials": [
    {
      "name": "panel",
      "replaces": [["mat/01wblkhd.mat", 0]],
      "albedo_map": "relay.png",
      "emissive_map": "lights.png",
      "emissive_factor": [0.8, 0.7, 0.4]
    }
  ]
}
~~~

~~~powershell
prism jkgm-compile surfaces.json work/Compiled Res2.gob --target jkgfxmod --palettes $scene
prism jkgm-audit work/Compiled --target jkgfxmod --base $wall --palette $scene
prism jkgm-fallback work/Compiled $wall panel.mat --target jkgfxmod --profile jk --palette $scene
~~~

List resource roots from lowest to highest priority. Later folders or GOB/GOO files override earlier names. Without explicit palettes the compiler gathers distinct CMP colors from those roots. Map files resolve inside the definition directory. An audit accepts the output root, a materials directory, a pack directory or its metadata file. Check duplicates and missing assets before installing anything.

A fallback rebakes to the base dimensions. It resamples albedo, applies factors, keeps the visual content of unmatched cels and regenerates the mip chain. Over 256 px it stores [one level](codec.md#pictures-over-256-px) for the OpenJKDF2 family. The report lists lost channels. `--bake-glow` adds emission to the colors, which cannot reproduce independent emission in darkness. A MAT cannot carry a full material shader. Keep the source pack for enhanced builds.
