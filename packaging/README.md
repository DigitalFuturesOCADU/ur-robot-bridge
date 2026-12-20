# Building the app

`packaging/build.py` builds the packaged app with PyInstaller, smoke tests it, and for a release signs it and writes the files to upload. It follows the PrimusV3 V5 `PACKAGING.md` flow and uses the same signing identity and notary profile.

| Platform | Output in `dist/` |
|---|---|
| macOS arm64 | `UR Robot Bridge.app`, and for a release `ur-robot-bridge-<version>-macos-arm64.dmg` with its `.sha256` |
| Windows x64 | `UR Robot Bridge\` folder, and for a release `ur-robot-bridge-<version>-windows-x64.zip` and `-setup.exe`, each with its `.sha256` |

Build on the platform you are building for. There is no cross-building.

## Build environment

Build with uv's own Python, in its own environment, so the app runs on older systems. A Homebrew Python only runs on the macOS it was built for, and the build stops if anything in the app needs a newer macOS than 12.

```bash
export UV_PROJECT_ENVIRONMENT=.venv-build
```

On Windows, `$env:UV_PROJECT_ENVIRONMENT = ".venv-build"`.

## Unsigned build and smoke test

```bash
uv run --managed-python --group build python packaging/build.py
```

The smoke test opens the built app twice, once without a window and once with it, always with `--fake` and the example config bundled in the app. Each time it checks `/status` says the fake robot, checks the window's page is served, and asks the app to quit. It never drives a robot, even on a laptop that has an arm config. Quit any running bridge first, since the test uses port 8765.

`--smoke-only` tests the last build again. `--no-smoke` skips the test.

## macOS release

On a Mac with the Developer ID certificate in the keychain and the notary profile set up (the PrimusV3 one, `PrimusCentral Notary`):

```bash
uv run --managed-python --group build python packaging/build.py --release
```

This builds, signs with the hardened runtime and the network entitlements in `macos/entitlements.plist`, smoke tests the signed app, notarizes and staples it, then makes a DMG with the app and an Applications link, signs, notarizes and staples that, verifies it, and writes the `.sha256` last (stapling changes the file).

Notarizing sends the app to Apple's notary service and can take several minutes. If it fails partway, `--skip-build --release` starts again from signing.

Other machines can override `URBRIDGE_CODESIGN_IDENTITY`, `URBRIDGE_NOTARY_PROFILE` and `URBRIDGE_NOTARY_TIMEOUT`.

## Windows release

Not yet run. Needs Inno Setup 6, the Windows SDK's SignTool, and Azure Artifact Signing set up as in PrimusV3's PACKAGING.md.

```powershell
$env:URBRIDGE_WINDOWS_SIGN_METADATA = "C:\path\to\metadata.json"
$env:URBRIDGE_ARTIFACT_SIGNING_DLIB = "C:\path\to\Azure.CodeSigning.Dlib.dll"
uv run --managed-python --group build python packaging/build.py --release
```

This builds, signs `UR Robot Bridge.exe`, smoke tests it, zips the folder, builds a per-user installer (no admin rights, installs to `%LOCALAPPDATA%\Programs`), signs the installer, and writes checksums. The window needs the WebView2 runtime, which Windows 10 and 11 include. Windows may ask to allow the app through the firewall the first time it talks to the arm.

## Icon

`packaging/make_icon.py` draws the icon from the arm model, the way the window's 3D view draws it. The arm reaches down into the workspace box, with the tool point in the window's blue. It writes `icon/icon.png`, `icon.icns` and `icon.ico`, which are committed. Run it again only to change the icon:

```bash
uv run --managed-python --group build python packaging/make_icon.py
```

## Where the packaged app looks for its config

Opened from Finder or the Start menu, the app gets no `--config`. It reads `arm.toml` from its settings folder:

- macOS: `~/Library/Application Support/ur-robot-bridge/arm.toml`
- Windows: `%APPDATA%\ur-robot-bridge\arm.toml`

An instructor copies the arm's config there on each lab laptop. Without it, the app starts the fake robot with the bundled example config and says so in the window, so students can practise on their own laptops. The app also writes `bridge.log` in that folder, since it has no terminal.

## Before publishing

- Open the DMG on another Mac and check Gatekeeper opens the app without a warning.
- On a lab laptop with an arm config, check macOS asks for local network access the first time, and that the bridge connects. This is the hardware step, done by a person.

## Publishing

1. Set the version in `src/ur_robot_bridge/__init__.py` and `pyproject.toml`, run `uv lock`, commit and push.
2. Build the release from that commit.
3. Publish the DMG and its `.sha256` as a GitHub release tagged `v<version>`. The website's Install page links to the latest release, which skips drafts and pre-releases.

```bash
gh release create v<version> dist/macos/ur-robot-bridge-<version>-macos-arm64.dmg dist/macos/ur-robot-bridge-<version>-macos-arm64.dmg.sha256 --target <commit>
```
