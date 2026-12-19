"""Give the station twin a Robotiq 2F-140 whose fingers move.

Opens the twin that 3dfiles/scripts/build_animaquina_twin.py makes
(3dfiles/animaquina/ur10e_station_twin_solid_gripper.blend), takes out the solid
gripper mesh, and puts in the same gripper as separate parts on their real hinges. The
source file is not changed. Needs Blender 5.2 and the lab's 3dfiles/ folder,
which is not in git:

  /Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup \\
      -P tools/station-twin/rig_gripper.py -- <3dfiles folder> twin/ur10e_station_twin.blend

The linkage. Each finger is a parallelogram: two 100 mm arms hinged on the body
carry the fingertip, so the fingertip slides in and out along an arc and never
turns. The hinge positions are the axes of the pin holes in Robotiq's STEP files,
and both the open and the closed file give the same lengths to 0.01 mm.

The control is the custom property "amount" on the gripper's body, 0 open and
1 closed, as in the bridge's messages. The gap between the fingertips goes down
evenly with it, from 140 mm to 0. Robotiq calls the real relation "quasi-linear".
"""
import math
import os
import sys

import bpy
from mathutils import Matrix, Vector

# Gripper frame: origin on the mounting face, Z out along the tool, the fingers
# move in X. Hinges in mm as (x, z), for the +X finger, from 2F-140_closed.step.
OUTER_HINGE = (30.601, 54.905)  # body to outer arm
INNER_HINGE = (12.700, 61.420)  # body to inner arm
TIP_OUTER_CLOSED = (25.260, 154.762)  # outer arm to fingertip, gripper closed
TIP_INNER_CLOSED = (7.359, 161.277)  # inner arm to fingertip, gripper closed
ARM = 100.0  # mm, hinge to hinge, both arms
STROKE = 140.0  # mm between the fingertips, fully open
PAD_FACE = TIP_INNER_CLOSED[0]  # the closed pads meet at x = 0

# cos(arm angle from +X) = COS_OPEN - COS_SPAN * amount
COS_OPEN = (STROKE / 2 + PAD_FACE - INNER_HINGE[0]) / ARM
COS_SPAN = STROKE / 2 / ARM
ANGLE_OPEN = math.acos(COS_OPEN)

# The parts of 2F-140_open.step as imported: which link each belongs to, and the
# two hinge holes that place it, in the file's own (x, z) mm. The file's fingers
# are not quite mirror images (0.5 mm), so every part is placed by its own holes.
FILE_BODY = (0.288, 0.017)  # the body's centre line and mounting face in the file
FILE_PARTS = {
    "NAUO8": ("outer", +1, (30.889, 54.922), (95.259, 131.449)),
    "NAUO3": ("outer", +1, (30.889, 54.922), (95.259, 131.449)),
    "NAUO6 turned": ("inner", +1, (12.412, 61.437), (77.357, 137.477)),  # see main()
    "NAUO9": ("tip", +1, (95.259, 131.449), (77.357, 137.965)),
    "NAUO11": ("tip", +1, (95.259, 131.449), (77.357, 137.965)),
    "NAUO4": ("outer", -1, (-30.314, 54.922), (-95.259, 130.962)),
    "NAUO2": ("outer", -1, (-30.314, 54.922), (-95.259, 130.962)),
    "NAUO6": ("inner", -1, (-12.412, 61.437), (-77.357, 137.477)),
    "NAUO5": ("tip", -1, (-95.259, 130.962), (-77.358, 137.477)),
    "NAUO7": ("tip", -1, (-95.259, 130.962), (-77.358, 137.477)),
}
BODY_PART = "NAUO1"
UNUSED_PART = "NAUO10"  # the +X inner arm, fitted back to front in the open file

BODY = "Gripper_Robotiq_2F-140"  # the name the old solid mesh had
# Where the old build put the imported file: its origin for the gripper, in metres.
OLD_ORIGIN = Vector((0.00012, -0.21139, 0.0))
LIVE_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gripper_live.py")

ROTATION = f"acos({COS_OPEN:.6f} - {COS_SPAN:.6f} * clamp(amount)) - {ANGLE_OPEN:.6f}"
OPENING = f"{STROKE:g} * (1 - clamp(amount))"


def fail(text):
    print("BUILD FAILED:", text)
    sys.exit(1)


def xz(p, y=0.0):
    """A point (x, z) in mm as a vector in metres."""
    return Vector((p[0] / 1000, y / 1000, p[1] / 1000))


def arm_end(hinge, side):
    """Where the far end of an arm is with the gripper open."""
    x = hinge[0] + ARM * math.cos(ANGLE_OPEN)
    z = hinge[1] + ARM * math.sin(ANGLE_OPEN)
    return (side * x, z)


def import_parts(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    parts = {}
    for o in new:
        if o.type == "MESH":
            me = o.data
            if me.users > 1:
                me = me.copy()
            me.transform(o.matrix_world)
            parts[o.name.split(".")[0]] = me
    for o in new:
        bpy.data.objects.remove(o)
    return parts


def place(me, file_at, file_to, want_to_dir, hinge_y_mid):
    """Move a part so its first hinge is the origin and its second lies along want_to_dir."""
    have = Vector((file_to[0] - file_at[0], file_to[1] - file_at[1]))
    turn = math.atan2(want_to_dir[1], want_to_dir[0]) - math.atan2(have.y, have.x)
    # a turn from +X toward +Z is a negative rotation about +Y
    me.transform(Matrix.Rotation(-turn, 4, "Y") @ Matrix.Translation(-xz(file_at, hinge_y_mid)))


def y_middle(me):
    ys = [v.co.y for v in me.vertices]
    return (min(ys) + max(ys)) / 2 * 1000


def make_object(name, meshes, collection, material):
    objs = []
    for me in meshes:
        me.materials.clear()
        me.materials.append(material)
        me.polygons.foreach_set("material_index", [0] * len(me.polygons))
        o = bpy.data.objects.new(name, me)
        collection.objects.link(o)
        objs.append(o)
    if len(objs) > 1:
        with bpy.context.temp_override(active_object=objs[0], object=objs[0], selected_editable_objects=objs):
            bpy.ops.object.join()
    objs[0].name = name
    objs[0].data.name = name
    return objs[0]


def add_driver(owner, path, index, expression, control):
    fc = owner.driver_add(path, index) if index is not None else owner.driver_add(path)
    for m in list(fc.modifiers):
        fc.modifiers.remove(m)
    d = fc.driver
    d.type = "SCRIPTED"
    v = d.variables.new()
    v.name = "amount"
    v.targets[0].id = control
    v.targets[0].data_path = '["amount"]'
    d.expression = expression
    # Simple expressions run even where Blender blocks scripts in opened files.
    if not d.is_simple_expression:
        fail(f"driver expression needs Python: {expression}")


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) != 2:
        fail("usage: ... -- <3dfiles folder> <output.blend>")
    files, out = (os.path.abspath(a) for a in argv)
    source = os.path.join(files, "animaquina", "ur10e_station_twin_solid_gripper.blend")
    if out == source:
        fail("the output must not be the source file")

    # Animaquina's settings in the file survive a save only while the add-on is on.
    bpy.ops.preferences.addon_enable(module="bl_ext.user_default.animaquina")
    bpy.ops.wm.open_mainfile(filepath=source)
    if not hasattr(bpy.context.scene, "animaquina"):
        fail("Animaquina is not installed in Blender")

    old = bpy.data.objects[BODY]
    collection = old.users_collection[0]
    material = old.data.materials[0]
    parent, bone = old.parent, old.parent_bone
    frame = old.matrix_world @ Matrix.Translation(OLD_ORIGIN)  # the gripper frame in the world
    old_mesh = old.data
    bpy.data.objects.remove(old)
    bpy.data.meshes.remove(old_mesh)

    parts = import_parts(os.path.join(files, "robotiq", "2F-140_open_simplified.glb"))
    # Both inner arms are one part, but the open file has the +X one back to front:
    # a notch near its tip is on the wrong face, 1.2 mm off the closed file. So the
    # other arm, turned half round the tool axis, serves both fingers.
    parts["NAUO6 turned"] = parts["NAUO6"].copy()
    parts["NAUO6 turned"].transform(Matrix.Rotation(math.pi, 4, "Z"))
    bpy.data.meshes.remove(parts.pop(UNUSED_PART))
    if set(parts) != {*FILE_PARTS, BODY_PART}:
        fail(f"unexpected parts in the gripper file: {sorted(parts)}")

    parts[BODY_PART].transform(Matrix.Translation(-xz(FILE_BODY, -211.33)))
    body = make_object(BODY, [parts[BODY_PART]], collection, material)
    body.parent, body.parent_type, body.parent_bone = parent, "BONE", bone
    bpy.context.view_layer.update()
    body.matrix_world = frame

    body["amount"] = 0.0
    body.id_properties_ui("amount").update(
        min=0.0, max=1.0, soft_min=0.0, soft_max=1.0, default=0.0, precision=3, step=1,
        description="How far closed the gripper is. 0 is open, 1 is closed, as in the bridge's /gripper messages")
    body["opening_mm"] = STROKE
    body.id_properties_ui("opening_mm").update(
        min=0.0, max=STROKE, precision=1, description="Gap between the fingertips in mm. Follows amount")
    add_driver(body, '["opening_mm"]', None, OPENING, body)

    # One hidden empty turns with the arms, and every finger part copies its turn.
    # Animaquina's simulation strips drivers from its see-through copy of the arm
    # but keeps constraints, so this way the copy's fingers follow too.
    drive = bpy.data.objects.new("Gripper_drive", None)
    collection.objects.link(drive)
    drive.parent = body
    drive.empty_display_size = 0.01
    drive.hide_select = drive.hide_render = True
    drive.hide_set(True)
    add_driver(drive, "rotation_euler", 1, ROTATION, body)

    for side, label in ((+1, "A"), (-1, "B")):
        hinges = {"outer": OUTER_HINGE, "inner": INNER_HINGE}
        ends = {k: arm_end(h, side) for k, h in hinges.items()}
        made = {}
        for link in ("outer", "inner", "tip"):
            meshes = []
            for name, (part_link, part_side, at, to) in FILE_PARTS.items():
                if (part_link, part_side) != (link, side):
                    continue
                if link == "tip":
                    want = (ends["inner"][0] - ends["outer"][0], ends["inner"][1] - ends["outer"][1])
                else:
                    want = (ends[link][0] - side * hinges[link][0], ends[link][1] - hinges[link][1])
                place(parts[name], at, to, want, y_middle(parts[name]))
                meshes.append(parts[name])
            o = make_object(f"Gripper_finger_{label}_{link}", meshes, collection, material)
            made[link] = o
            if link == "tip":
                o.parent = made["outer"]
                o.location = xz(ends["outer"]) - made["outer"].location
                sign = side  # undo the outer arm's turn, so the fingertip never tilts
            else:
                o.parent = body
                o.location = xz((side * hinges[link][0], hinges[link][1]))
                sign = -side
            o.rotation_mode = "XYZ"
            o.lock_location = o.lock_rotation = o.lock_scale = (True, True, True)
            o.hide_select = True  # a click on a finger then reaches the body, which has the control
            turn = o.constraints.new("COPY_ROTATION")
            turn.name = "Follow the gripper's amount"
            turn.target = drive
            turn.use_x = turn.use_z = False
            turn.invert_y = sign < 0
            turn.target_space = turn.owner_space = "LOCAL"

    # The live display, ready to run in the Scripting tab.
    with open(LIVE_SCRIPT, encoding="utf-8") as fh:
        text = bpy.data.texts.new("gripper_live.py")
        text.write(fh.read())
    text.cursor_set(0)
    shown = 0
    for screen in bpy.data.screens:
        for area in screen.areas:
            for space in area.spaces:
                if space.type == "TEXT_EDITOR":
                    space.text = text
                    shown += area.type == "TEXT_EDITOR"
                elif space.type == "VIEW_3D":
                    space.overlay.show_relationship_lines = False  # the fingers' would cross the view
    if not shown:
        fail("no Text Editor in the file to show gripper_live.py in")

    for _ in range(3):
        bpy.data.orphans_purge(do_recursive=True)
    bpy.context.view_layer.update()
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=out, compress=True, copy=True)
    print("saved", out, f"{os.path.getsize(out) / 1e6:.1f} MB")


main()
