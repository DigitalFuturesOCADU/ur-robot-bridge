"""Set up Blender for the UR10e station twin. Run it with setup.sh (macOS) or setup.cmd (Windows).

It installs two add-ons into Blender and switches them on:

  Animaquina 0.1.0, by Luis Pacheco, downloaded from its GitHub releases page
  UR Station Gripper, the Gripper tab, from the folder beside this file

Then it opens the station file to check that both work. It never connects to a
robot. Running it again is fine: what is already there is left alone.
"""

import hashlib
import os
import sys
import tempfile
import traceback
import urllib.request
import zipfile

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
STATION = os.path.join(HERE, "ur10e_station_twin.blend")
GRIPPER = os.path.join(HERE, "station_gripper")
REPO = "user_default"
NEEDS = (5, 2, 0)

# The one release this was tested with. A different file is refused.
VERSION = "0.1.0"
NAME = f"animaquina-{VERSION}.zip"
URL = f"https://github.com/luigipacheco/animaquina/releases/download/{VERSION}/{NAME}"
SHA256 = "24e4014ecf44ac9c2ef594cc20165a24439df7201134ff5b38990d5e2198de63"
# Drivers compiled for Windows. The add-on works without them, except for some
# live robot features, which the course does not use.
WINDOWS_ONLY = "animaquina/vendor_py/"


class Stop(Exception):
    """Why setup cannot go on, and what to do."""


def say(text):
    for line in text.splitlines():
        print(f"[setup] {line}", flush=True)   # setup.sh shows only these lines


def installed_version(name):
    """The version of an installed extension, or None."""
    path = os.path.join(bpy.utils.user_resource("EXTENSIONS"), REPO, name, "blender_manifest.toml")
    try:
        import tomllib
        with open(path, "rb") as f:
            return tomllib.load(f)["version"]
    except (OSError, ValueError, KeyError):
        return None


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def get_animaquina(folder):
    """The release zip: the one beside this file if someone put it there, or a download."""
    beside = os.path.join(HERE, NAME)
    if os.path.isfile(beside):
        path = beside
        say(f"Using the {NAME} in this folder")
    else:
        path = os.path.join(folder, NAME)
        say("Downloading Animaquina from GitHub (18 MB)")
        try:
            with urllib.request.urlopen(URL, timeout=60) as reply, open(path, "wb") as f:
                while chunk := reply.read(1 << 16):
                    f.write(chunk)
        except OSError as e:
            raise Stop(f"The download did not work: {e}\n"
                       f"Check the internet connection and try again. Or download it in a browser from\n  {URL}\n"
                       "put the zip in this folder without unzipping it, and run setup again.") from e
    if sha256(path) != SHA256:
        raise Stop(f"{NAME} is not the file this setup was tested with, so it was not installed.\n"
                   "If you put it in this folder yourself, delete it and run setup again.")
    return path


def without_windows_drivers(path, folder):
    """A copy of the release zip without the drivers only Windows can load."""
    out = os.path.join(folder, f"animaquina-{VERSION}-python.zip")
    with zipfile.ZipFile(path) as old, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
        for item in old.infolist():
            if not item.filename.startswith(WINDOWS_ONLY):
                new.writestr(item, old.read(item))
    return out


def pack_gripper(folder):
    out = os.path.join(folder, "ur_station_gripper.zip")
    try:
        names = [n for n in sorted(os.listdir(GRIPPER)) if n.endswith((".py", ".toml"))]
    except OSError as e:
        raise Stop("The station_gripper folder is missing. Unzip the whole download, then run setup from inside it.") from e
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in names:
            z.write(os.path.join(GRIPPER, name), name)
    return out


def install(path, name):
    try:
        bpy.ops.extensions.package_install_files(filepath=path, repo=REPO, enable_on_install=True)
    except RuntimeError as e:
        raise Stop(f"Blender could not install {name}: {e}") from e


def enable(name):
    module = f"bl_ext.{REPO}.{name}"
    if module not in bpy.context.preferences.addons:
        bpy.ops.preferences.addon_enable(module=module)
    if module not in bpy.context.preferences.addons:
        raise Stop(f"{name} is installed but Blender could not switch it on. Ask the course staff.")


def check():
    if not os.path.isfile(STATION):
        raise Stop("ur10e_station_twin.blend is missing. Unzip the whole download, then run setup from inside it.")
    bpy.ops.wm.open_mainfile(filepath=STATION)
    props = getattr(bpy.context.scene, "animaquina", None)
    if props is None or not len(props.robots):
        raise Stop("Animaquina is on, but does not find the arm in the station file. Ask the course staff.")
    for panel in ("STATION_PT_gripper", "STATION_PT_gripper_control", "STATION_PT_gripper_export"):
        if not hasattr(bpy.types, panel):
            raise Stop("The Gripper tab did not load. Ask the course staff.")


def main():
    say(f"Blender {bpy.app.version_string}")
    if bpy.app.version < NEEDS:
        raise Stop("This needs Blender 5.2 LTS or newer. Get it from blender.org, then run setup again.")
    with tempfile.TemporaryDirectory() as folder:
        found = installed_version("animaquina")
        if found == VERSION:
            say(f"Animaquina {VERSION} is already installed")
        elif found is not None:
            raise Stop(f"Blender already has Animaquina {found}, and the station was tested with {VERSION}.\n"
                       "To change it, remove Animaquina in Blender's Preferences > Add-ons, then run setup again.")
        else:
            path = get_animaquina(folder)
            if sys.platform != "win32":
                path = without_windows_drivers(path, folder)
            say("Installing Animaquina")
            install(path, "Animaquina")
        say("Installing the Gripper tab")
        install(pack_gripper(folder), "the Gripper tab")
    enable("animaquina")
    enable("ur_station_gripper")
    bpy.ops.wm.save_userpref()
    say("Checking with the station file")
    check()
    say("Done. Open ur10e_station_twin.blend in Blender, and press N over the 3D view.")
    say("The Animaquina and Gripper tabs are on the right.")


if __name__ == "__main__":
    try:
        main()
    except Stop as problem:
        say(f"Setup stopped. {problem}")
        os._exit(1)   # Blender would otherwise report success
    except Exception:
        say("Setup stopped on something unexpected. Show this to the course staff:")
        say(traceback.format_exc())
        os._exit(1)
