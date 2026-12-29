"""The Gripper tab for the UR10e station twin: the live display, live control, and the program export.

gripper_live.py and gripper_export.py also work on their own, from Blender's Text
Editor. As an extension they are there each time Blender opens.
"""

import bpy

from . import gripper_drive, gripper_export, gripper_live

_shown = None   # the live display, kept here because Blender forgets it when a file opens


@bpy.app.handlers.persistent
def _keep(_file):
    bpy.app.driver_namespace.setdefault(gripper_live._KEY, _shown)


def register():
    global _shown
    gripper_live.register()
    _shown = gripper_live.live()
    gripper_export.register()
    gripper_drive.register()
    bpy.app.handlers.load_post.append(_keep)


def unregister():
    global _shown
    bpy.app.handlers.load_post.remove(_keep)
    gripper_drive.unregister()
    gripper_export.unregister()
    bpy.app.driver_namespace.pop(gripper_live._KEY, None)
    _shown.shutdown()
    _shown = None
