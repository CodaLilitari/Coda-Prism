# Stage a JKZone mod locally

Use the `zone` command to build a new mod directory from individual material files. The only item inside the new directory is the verified GOB or GOO. Prism returns the receipt separately on standard output. It never starts a game, connects to a host or transfers the files.

```powershell
prism zone wall.mat floor.mat PrismPack --game jk --folder mat --pack-name surfaces
prism zone 'skins.goo::3do/mat/arm.mat' MotSPack --game mots --folder 3do/mat
```

The last positional argument is an unused output directory. Use `--folder mat` for world surfaces and `--folder 3do/mat` for model materials. Each selected file retains its basename. Duplicate names, unreadable MATs, unexpected trailing bytes and failures of the `jkzone` profile check block staging. Source files stay untouched. Only include materials you intend to make available to other players if you later host a session.

For a local test, place the folder under the game's working directory and use `-path PrismPack` with the matching build. Keep that path short and free of spaces. Existing loose files may take precedence. In the checked JKWeb build the Mods picker also recognizes a folder with a single top-level archive of the appropriate extension. Check the active mod in that client before relying on its appearance.

## What the receipt proves

- Each listed MAT has a format, byte count, cel count and SHA-256. Prism reopens the archive and compares the exact stored names and bytes against all selected inputs.
- `sha256` covers the inner GOB or GOO. `mod_fingerprint` covers the deterministic one-file outer package that JKZone derives from the staged folder. Changing the archive filename or adding files to the directory can change this second value. Keep receipts outside the folder.
- The package is capped at 512 MiB, including its inner archive header and directory. The measured native limit is the stricter one across the two checked revisions. Prism bounds the selection to 50,000 materials and uses printable ASCII for short internal paths. JKZone sees one file at the mod root. The texture limits in the `jkzone` profile are authoring presets.
- The fingerprint is a local prediction for that exact directory. It cannot establish transfer, host acceptance, correct load priority or rendering.

## Interoperability check

The native implementation reviewed was OpenJKDF2-MotS-Fixes `09813a941623ae73ec92409c42131b658932d504`, particularly `docs/JKZONE.md`, `src/Main/Main.c`, `src/Main/jkRes.c` and the mod packer in `src/Platform/Networking/JKZone/jkzone_xfer.cpp`. The JKWeb comparison used `packaging/wasm/maps.js` and `mods.js` at `d7480e0fae874d4bb4bad542f358e5f7d44d1d2d`.

Both CLI runs used the synthetic 8 × 8 indexed `wall.mat` fixture in `tests/test_zone.py` with the default `mat` directory and pack name. In Node, the checked JKWeb scripts accepted each output archive name through `validRel` and `packable`. SHA-256 of `Module.jkMods.lib.packFiles(...).bytes` matched Prism's reported mod fingerprint in both cases. The regression test retains these two reference values.

| File | Expected JKWeb mod fingerprint |
| --- | --- |
| `prism.gob` | `5489d3eb75c678822ffaf6fe8c81355ff52fed1c2f46f6708a173eef70135dcb` |
| `prism.goo` | `0751a5491e32af61b63a6c398e3ae6640fa406810f449fef0579ae5f6206b25f` |
