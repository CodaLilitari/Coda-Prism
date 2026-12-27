# Installing and updating Prism

Download the [stable release](https://github.com/CodaLilitari/Coda-Prism/releases/latest) for your OS and CPU. Extract it into a **new directory**, retaining the whole `CodaPrism` folder. Your artwork and workspaces belong outside that folder. Version 0.1 users install the current release manually to get the updater.

| Platform | Portable build | How to start |
| --- | --- | --- |
| Windows | x64 on Windows Server 2025 runner, ARM64 on Windows 11 | Extract the ZIP and run `Coda Prism.exe` or `.\prism.exe profiles` |
| Linux | Ubuntu 24.04 x64 and ARM64 | Use `tar -xzf` to preserve executable bits and links. From `CodaPrism` run `"./Coda Prism"` or `./prism profiles` |
| macOS | Intel [0.3.0](https://github.com/CodaLilitari/Coda-Prism/releases/tag/v0.3.0), Apple silicon [0.2.0](https://github.com/CodaLilitari/Coda-Prism/releases/tag/v0.2.0), macOS 14+ bundle target | Preserve links during extraction. Open `Coda Prism.app` or run `./prism profiles` |

Version 0.3.1 includes portable builds for Windows and Linux. On either Mac architecture the previous portable updater reports a malformed release manifest when the current feed omits that target. The installed version stays in place. Keep the previous bundle or use the Python package.

Windows executables have no Authenticode signature. The Mac bundle uses an ad hoc signature and has no Apple notarization. System policy may block opening downloaded apps. Use [the source build](build.md) if a packaged build is unsuitable. Native runners test the packaged GUI in a controlled environment. Display servers, older operating systems and individual graphics drivers can differ.

On a minimal Ubuntu installation the Qt desktop requires system libraries. These are the packages used on the build runners.

~~~sh
sudo apt-get install libegl1 libgl1 libdbus-1-3 libfontconfig1 libopengl0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 libx11-xcb1 fonts-dejavu-core
~~~

## Choose a policy

Open the version badge in the studio. The setting is local to the user and platform. Studio startup checks happen in the background, at most once per day while enabled. The CLI and MCP never initiate background network checks. A manual check uses the [stable feed](https://github.com/CodaLilitari/Coda-Prism/releases/latest/download/updates.json) on GitHub. Requests include the application version and normal network metadata. No artwork, project paths or diagnostic reports are sent.

| Setting | Effect |
| --- | --- |
| **Off** (default) | No scheduled checks. Use **Check now** if desired. |
| **Notify** | Show availability on a future studio launch. Choose **Stage update** to install. |
| **Automatic** | When a newer verified release is available, stage it in a separate per-user directory for the next launch. The open session stays running. |

~~~sh
prism update status
prism update check
prism update policy notify
prism update policy automatic
prism update install
prism update policy off
prism update rollback
~~~

These are independent commands. `install` stages a newer release on demand from a portable build. Keep using the original launcher or shortcut. It rechecks the selected newer build before starting it. Turning checks off keeps the selected version. Rollback selects the previous verified version, or the original package, and disables automatic checks. Relaunch to apply. Earlier staged files stay on disk. If startup fails, set `PRISM_NO_UPDATE=1` in the launching environment to bypass redirection and network checks and start the original launcher. Use `update status` to examine state.

Per-platform folders are under `%LOCALAPPDATA%\Coda\Prism\updates` on Windows, `~/Library/Application Support/Coda/Prism/updates` on macOS and `$XDG_DATA_HOME/coda-prism/updates` on Linux (normally `~/.local/share/coda-prism/updates`). `PRISM_UPDATE_HOME` selects a different parent, useful for isolated testing.

## Check an archive

From a trusted build for the same platform, download to a fresh folder or use an archive and its matching `updates.json`. For example, on Windows x64 use these commands separately.

~~~powershell
.\prism.exe update download received
.\prism.exe update verify received\updates.json received\Coda-Prism-0.3.1-windows-x64.zip
~~~

The second command works offline. It checks the Ed25519 signature of the manifest payload, then the exact filename, byte count and SHA-256 for the running platform. The public key in 0.2 is `dd5a23239b3fc87c92a3be7bebbdcfc3e447f81a66edf3369f9b77ce8c7a6ec3`. The signed payload binds every published portable archive to one release version and source revision. The installer also checks the unpacked tree and distribution identity. The wheel and source archives are outside this update channel. A Python install can use the `updates` extra for checks and downloads. Update the environment with its own package manager.
