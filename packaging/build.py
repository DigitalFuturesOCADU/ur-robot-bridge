"""Build the packaged app: macOS arm64 .app and DMG, or Windows x64 folder, zip and installer.

    export UV_PROJECT_ENVIRONMENT=.venv-build
    uv run --managed-python --group build python packaging/build.py               # unsigned build and smoke test
    uv run --managed-python --group build python packaging/build.py --release     # sign, notarize, DMG, sha256
    uv run --managed-python --group build python packaging/build.py --smoke-only  # smoke test the last build

Build with uv's own Python (--managed-python), in its own environment. A
Homebrew Python only runs on the macOS it was built for, and the build
refuses anything that needs a newer macOS than MIN_MACOS.

Signing follows the PrimusV3 V5 PACKAGING.md flow. Credentials stay in the
keychain (macOS) or the environment (Windows), never in the repo. See
packaging/README.md.

The smoke test always runs the built app with --fake and the bundled
example config, so it never drives a robot.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PACKAGING = ROOT / "packaging"
BUILD = ROOT / "build"
DIST = ROOT / "dist"
ICON_DIR = PACKAGING / "icon"  # drawn by packaging/make_icon.py

sys.path.insert(0, str(SRC))
from ur_robot_bridge import __version__, instance  # noqa: E402
from ur_robot_bridge.paths import EXAMPLE_NAME  # noqa: E402

APP_NAME = "UR Robot Bridge"
FILE_NAME = "ur-robot-bridge"
BUNDLE_ID = "com.socialbodylab.URRobotBridge"
PUBLISHER = "Social Body Lab, OCAD University"
SMOKE_PORT = 8765  # the example config's HTTP port
MIN_MACOS = "12.0"  # oldest macOS the app runs on

# Shared with PrimusV3. Override with environment variables on other machines.
SIGN_IDENTITY = os.environ.get("URBRIDGE_CODESIGN_IDENTITY", "Developer ID Application: Nicholas Puckett (SAV2V7GXQ5)")
NOTARY_PROFILE = os.environ.get("URBRIDGE_NOTARY_PROFILE", "PrimusCentral Notary")
NOTARY_TIMEOUT = os.environ.get("URBRIDGE_NOTARY_TIMEOUT", "1h")
WINDOWS_TIMESTAMP_URL = "http://timestamp.acs.microsoft.com"
WINDOWS_APP_ID = "{6B1D6C64-4C1F-4E57-9F3A-2B7E5A0C9D21}"

NETWORK_RETRIES = 3
NETWORK_RETRY_DELAY = 15


# Running tools


def run(cmd: list, **kw) -> subprocess.CompletedProcess:
    print("$", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def run_with_retry(cmd: list) -> None:
    """codesign --timestamp and notarytool call Apple services, which fail now and then."""
    for attempt in range(1, NETWORK_RETRIES + 1):
        try:
            run(cmd)
            return
        except subprocess.CalledProcessError:
            if attempt == NETWORK_RETRIES:
                raise
            print(f"  attempt {attempt} of {NETWORK_RETRIES} failed, retrying in {NETWORK_RETRY_DELAY} s", flush=True)
            time.sleep(NETWORK_RETRY_DELAY)


def need(tool: str) -> None:
    if shutil.which(tool) is None:
        sys.exit(f"{tool} was not found")


def sha256_sidecar(path: Path) -> Path:
    """Write a GitHub-style .sha256 next to the file. Call after stapling, which changes the file."""
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    side = path.with_name(path.name + ".sha256")
    side.write_text(f"{digest}  {path.name}\n", encoding="ascii")
    print(f"{side.name}: {digest}")
    return side


# Versions


def bundle_version(version: str) -> str:
    """macOS and Windows want plain numbers: 0.1.0.dev0 becomes 0.1.0."""
    m = re.match(r"\d+(\.\d+){0,2}", version)
    return m.group(0) if m else "0.0.0"


# PyInstaller


def pyinstaller(target: str, version: str) -> Path:
    work = BUILD / target
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    # The example config ships inside the package under the name paths.py looks for.
    extra = work / "extra"
    extra.mkdir()
    shutil.copyfile(ROOT / "config" / "arm-a.example.toml", extra / EXAMPLE_NAME)

    sep = os.pathsep
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--name", APP_NAME,
        "--noconfirm", "--clean", "--windowed", "--onedir",
        "--distpath", DIST / target,
        "--workpath", work / "pyinstaller",
        "--specpath", work,
        "--paths", SRC,
        "--add-data", f"{SRC / 'ur_robot_bridge' / 'web'}{sep}ur_robot_bridge/web",
        "--add-data", f"{extra / EXAMPLE_NAME}{sep}ur_robot_bridge",
        # ur_rtde is imported only when a robot is driven, inside a function.
        "--hidden-import", "rtde_control",
        "--hidden-import", "rtde_receive",
        "--collect-submodules", "ur_robot_bridge",
    ]
    if target == "macos":
        cmd += ["--osx-bundle-identifier", BUNDLE_ID, "--target-architecture", "arm64", "--icon", ICON_DIR / "icon.icns"]
    else:
        cmd += ["--icon", ICON_DIR / "icon.ico"]
    cmd.append(PACKAGING / "launcher.py")
    run(cmd, cwd=ROOT)

    if target == "macos":
        app = DIST / "macos" / f"{APP_NAME}.app"
        check_min_macos(app)
        patch_plist(app, version)
        return app
    return DIST / "windows" / APP_NAME


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in text.split("."))


def check_min_macos(app: Path) -> None:
    """Every binary in the app must run on MIN_MACOS. A Homebrew Python fails this."""
    need("vtool")
    too_new = []
    for path in app.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as f:
            magic = f.read(4)
        if magic not in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):  # Mach-O 64, fat
            continue
        out = subprocess.run(["vtool", "-show-build", str(path)], capture_output=True, text=True).stdout
        for minos in re.findall(r"minos (\d+(?:\.\d+)*)", out):
            if _version_tuple(minos) > _version_tuple(MIN_MACOS):
                too_new.append(f"{path.relative_to(app)} needs macOS {minos}")
    if too_new:
        sys.exit(
            f"These need a newer macOS than {MIN_MACOS}:\n  " + "\n  ".join(too_new[:10])
            + "\nBuild with uv's own Python: uv run --managed-python. See packaging/README.md."
        )


def patch_plist(app: Path, version: str) -> None:
    """Before signing: editing Info.plist afterwards breaks the signature."""
    path = app / "Contents" / "Info.plist"
    with path.open("rb") as f:
        plist = plistlib.load(f)
    plist.update({
        "CFBundleDisplayName": APP_NAME,
        "CFBundleShortVersionString": bundle_version(version),
        "CFBundleVersion": bundle_version(version),
        "LSMinimumSystemVersion": MIN_MACOS,
        "NSHighResolutionCapable": True,
        "NSHumanReadableCopyright": PUBLISHER,
        # macOS asks before an app talks to the local network. The arm is on the lab network.
        "NSLocalNetworkUsageDescription": "UR Robot Bridge connects to the robot arm on the lab network.",
    })
    with path.open("wb") as f:
        plistlib.dump(plist, f)


# macOS signing and notarizing


def sign_app(app: Path) -> None:
    need("codesign")
    entitlements = PACKAGING / "macos" / "entitlements.plist"
    base = ["codesign", "--force", "--options", "runtime", "--timestamp", "--entitlements", entitlements, "--sign", SIGN_IDENTITY]
    for exe in sorted((app / "Contents" / "MacOS").iterdir()):
        if exe.is_file():
            run_with_retry([*base, exe])
    run_with_retry([*base[:1], "--deep", "--strict", *base[1:], app])
    run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", app])


def notarize(path: Path, submit: Path | None = None) -> None:
    need("xcrun")
    run_with_retry([
        "xcrun", "notarytool", "submit", submit or path,
        "--keychain-profile", NOTARY_PROFILE, "--wait", "--timeout", NOTARY_TIMEOUT,
    ])
    run(["xcrun", "stapler", "staple", path])
    run(["xcrun", "stapler", "validate", path])


def notarize_app(app: Path) -> None:
    need("ditto")
    zip_path = BUILD / "macos" / "notary" / f"{FILE_NAME}-notary.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    zip_path.unlink(missing_ok=True)
    run(["ditto", "-c", "-k", "--keepParent", app, zip_path])
    notarize(app, zip_path)
    run(["spctl", "-a", "-vvv", "--type", "exec", app])


def make_dmg(app: Path, version: str) -> Path:
    need("hdiutil")
    staging = BUILD / "macos" / "dmg"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    run(["ditto", app, staging / app.name])
    (staging / "Applications").symlink_to("/Applications")
    dmg = DIST / "macos" / f"{FILE_NAME}-{version}-macos-{macos_arch()}.dmg"
    dmg.unlink(missing_ok=True)
    run(["hdiutil", "create", "-volname", f"{APP_NAME} {version}", "-srcfolder", staging, "-ov", "-format", "UDZO", dmg])
    return dmg


def release_dmg(dmg: Path) -> None:
    run_with_retry(["codesign", "--force", "--timestamp", "--sign", SIGN_IDENTITY, dmg])
    notarize(dmg)
    run(["spctl", "-a", "-vvv", "--type", "open", "--context", "context:primary-signature", dmg])
    run(["hdiutil", "verify", dmg])
    sha256_sidecar(dmg)


def macos_arch() -> str:
    return "arm64" if platform.machine().lower() in ("arm64", "aarch64") else platform.machine().lower()


# Windows signing, zip and installer


def find_signtool() -> Path:
    env = os.environ.get("URBRIDGE_SIGNTOOL")
    if env:
        return Path(env)
    found = shutil.which("signtool")
    if found:
        return Path(found)
    kits = Path(os.environ.get("ProgramFiles(x86)", "")) / "Windows Kits" / "10" / "bin"
    tools = sorted(kits.glob("*/x64/signtool.exe"), reverse=True) if kits.exists() else []
    if not tools:
        sys.exit("SignTool.exe was not found. Install the Windows SDK build tools.")
    return tools[0]


def sign_windows(paths: list[Path]) -> None:
    """Azure Artifact Signing, as in PrimusV3. Metadata and dlib paths come from the environment."""
    metadata = os.environ.get("URBRIDGE_WINDOWS_SIGN_METADATA")
    dlib = os.environ.get("URBRIDGE_ARTIFACT_SIGNING_DLIB")
    if not metadata or not dlib:
        sys.exit("Set URBRIDGE_WINDOWS_SIGN_METADATA and URBRIDGE_ARTIFACT_SIGNING_DLIB to sign. See packaging/README.md.")
    signtool = find_signtool()
    for path in paths:
        run([
            signtool, "sign", "/v", "/fd", "SHA256", "/tr", WINDOWS_TIMESTAMP_URL, "/td", "SHA256",
            "/dlib", dlib, "/dmdf", metadata, path,
        ])
        run([signtool, "verify", "/pa", "/v", path])


def windows_zip(folder: Path, version: str) -> Path:
    base = DIST / "windows" / f"{FILE_NAME}-{version}-windows-x64"
    shutil.make_archive(str(base), "zip", root_dir=folder.parent, base_dir=folder.name)
    return base.with_suffix(".zip")


def find_inno() -> Path:
    found = shutil.which("ISCC.exe") or shutil.which("ISCC")
    if found:
        return Path(found)
    for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            for sub in ("Inno Setup 6", "Programs/Inno Setup 6"):
                candidate = Path(base) / sub / "ISCC.exe"
                if candidate.exists():
                    return candidate
    sys.exit("Inno Setup 6 was not found. Install it with `winget install -e --id JRSoftware.InnoSetup`.")


def windows_installer(folder: Path, version: str) -> Path:
    out = DIST / "windows"
    name = f"{FILE_NAME}-{version}-windows-x64-setup"
    script = BUILD / "windows" / "installer.iss"
    script.write_text(
        f"""[Setup]
AppId={{{WINDOWS_APP_ID}
AppName={APP_NAME}
AppVersion={version}
AppPublisher={PUBLISHER}
DefaultDirName={{localappdata}}\\Programs\\{APP_NAME}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={out}
OutputBaseFilename={name}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile={ICON_DIR / "icon.ico"}
UninstallDisplayIcon={{app}}\\{APP_NAME}.exe

[Files]
Source: "{folder}\\*"; DestDir: "{{app}}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Icons]
Name: "{{autoprograms}}\\{APP_NAME}"; Filename: "{{app}}\\{APP_NAME}.exe"
Name: "{{userdesktop}}\\{APP_NAME}"; Filename: "{{app}}\\{APP_NAME}.exe"; Tasks: desktopicon
""",
        encoding="utf-8",
    )
    run([find_inno(), script])
    return out / f"{name}.exe"


# Smoke test


def bundled_example(target: str, built: Path) -> Path:
    if target == "macos":
        candidates = [built / "Contents" / "Resources" / "ur_robot_bridge" / EXAMPLE_NAME]
    else:
        candidates = [built / "_internal" / "ur_robot_bridge" / EXAMPLE_NAME]
    for c in candidates:
        if c.is_file():
            return c
    sys.exit(f"The example config is not in the build: looked for {candidates[0]}")


def launch(target: str, built: Path, args: list[str]) -> subprocess.Popen | None:
    if target == "macos":
        # Through LaunchServices, as a person opens it, not the binary inside.
        run(["open", "-n", built, "--args", *args])
        return None
    return subprocess.Popen([str(built / f"{APP_NAME}.exe"), *args])


def wait_for_status(seconds: float) -> dict | None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        status = instance.running_status(SMOKE_PORT)
        if status is not None:
            return status
        time.sleep(0.5)
    return None


def smoke_once(target: str, built: Path, window: bool) -> None:
    label = "with the window" if window else "without a window"
    print(f"\nSmoke test {label}", flush=True)
    if instance.running_status(SMOKE_PORT) is not None:
        sys.exit(f"A bridge already answers on port {SMOKE_PORT}. Quit it first.")
    args = ["--fake", "--config", str(bundled_example(target, built))]
    if not window:
        args.append("--no-window")
    proc = launch(target, built, args)
    status = wait_for_status(60)
    if status is None:
        if proc is not None:
            proc.kill()
        sys.exit(f"Smoke test failed {label}: no /status on port {SMOKE_PORT} within 60 s")
    if not status["robot"].get("fake"):
        instance.request_shutdown(SMOKE_PORT)
        sys.exit("Smoke test failed: the app is not on the fake robot")
    page = urllib.request.urlopen(f"http://127.0.0.1:{SMOKE_PORT}/", timeout=5).read()
    if b"<html" not in page.lower():
        instance.request_shutdown(SMOKE_PORT)
        sys.exit("Smoke test failed: the status window page is not served")
    if window:
        time.sleep(4)  # the window and WebKit or WebView2 have loaded, and nothing has crashed
        if instance.running_status(SMOKE_PORT) is None:
            sys.exit("Smoke test failed: the app quit after opening its window")
    print(f"  /status: {json.dumps({k: status[k] for k in ('mode',)})}, fake robot, page served", flush=True)
    if not instance.request_shutdown(SMOKE_PORT):
        sys.exit("Smoke test failed: the app did not quit when asked")
    if proc is not None:
        proc.wait(timeout=15)
    print("  quit cleanly", flush=True)


def smoke(target: str, built: Path) -> None:
    smoke_once(target, built, window=False)
    smoke_once(target, built, window=True)
    print("\nSmoke test passed", flush=True)


# Main


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", choices=["macos", "windows"], default="windows" if os.name == "nt" else "macos")
    parser.add_argument("--version", default=__version__, help=f"version in file names (default {__version__})")
    parser.add_argument("--release", action="store_true", help="sign, notarize (macOS), package and write checksums")
    parser.add_argument("--skip-build", action="store_true", help="use the last build")
    parser.add_argument("--smoke-only", action="store_true", help="only smoke test the last build")
    parser.add_argument("--no-smoke", action="store_true", help="skip the smoke test")
    args = parser.parse_args()

    if args.target == "macos" and sys.platform != "darwin":
        sys.exit("macOS builds run on a Mac")
    if args.target == "windows" and os.name != "nt":
        sys.exit("Windows builds run on Windows")

    built = DIST / "macos" / f"{APP_NAME}.app" if args.target == "macos" else DIST / "windows" / APP_NAME
    if args.smoke_only:
        smoke(args.target, built)
        return 0
    if not args.skip_build:
        built = pyinstaller(args.target, args.version)

    if args.target == "macos":
        if args.release:
            sign_app(built)
        if not args.no_smoke:
            smoke(args.target, built)
        if args.release:
            notarize_app(built)
            release_dmg(make_dmg(built, args.version))
    else:
        exe = built / f"{APP_NAME}.exe"
        if args.release:
            sign_windows([exe])
        if not args.no_smoke:
            smoke(args.target, built)
        if args.release:
            sha256_sidecar(windows_zip(built, args.version))
            setup = windows_installer(built, args.version)
            sign_windows([setup])
            sha256_sidecar(setup)

    print(f"\nDone. Output in {DIST / args.target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
