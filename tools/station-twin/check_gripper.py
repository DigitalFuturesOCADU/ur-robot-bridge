"""Check the twin's moving gripper against Robotiq's CAD. Never connects to anything.

  /Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup \\
      -P tools/station-twin/check_gripper.py -- <3dfiles folder> <station twin .blend>

It compares the open and closed poses with Robotiq's open and closed STEP files,
checks that the linkage stays joined in between, and that the gripper keys,
follows the arm and follows in Animaquina's simulation copy. The arm's own
checks are in 3dfiles/scripts/check_animaquina_twin.py. Run both.
"""
import os
import sys

import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

FILES, PATH = (os.path.abspath(a) for a in sys.argv[sys.argv.index("--") + 1:])

bpy.ops.preferences.addon_enable(module="bl_ext.user_default.animaquina")
bpy.ops.wm.open_mainfile(filepath=PATH)
from bl_ext.user_default.animaquina.runtime import simulation  # noqa: E402

scene = bpy.context.scene
body = bpy.data.objects["Gripper_Robotiq_2F-140"]
LINKS = {(s, k): bpy.data.objects[f"Gripper_finger_{s}_{k}"] for s in "AB" for k in ("outer", "inner", "tip")}
fails = []


def check(name, ok, detail=""):
    print(f'{"ok  " if ok else "FAIL"} {name} {detail}')
    if not ok:
        fails.append(name)


def set_amount(a):
    body["amount"] = a
    body.update_tag()
    bpy.context.view_layer.update()


def points(o):
    """An object's vertices in the gripper frame, in mm, as Blender evaluates it."""
    e = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    m = body.matrix_world.inverted() @ e.matrix_world
    return [(m @ v.co) * 1000 for v in e.data.vertices]


def opening_shown():
    return body.evaluated_get(bpy.context.evaluated_depsgraph_get())["opening_mm"]


def cad(name, centre, turned=False):
    """One of Robotiq's files as a search tree, in the gripper frame, in mm."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=os.path.join(FILES, "robotiq", name))
    new = [o for o in bpy.data.objects if o not in before]
    verts, faces = [], []
    off = Vector(centre)
    spin = Matrix.Rotation(3.141592653589793 if turned else 0.0, 3, "Z")
    for o in new:
        if o.type == "MESH":
            n = len(verts)
            verts += [spin @ ((o.matrix_world @ v.co) * 1000 - off) for v in o.data.vertices]
            faces += [[n + i for i in p.vertices] for p in o.data.polygons]
    for o in new:
        bpy.data.objects.remove(o)
    return BVHTree.FromPolygons(verts, faces)


# 1. The file works where Blender blocks scripts, as it does for a downloaded file
drivers = [fc.driver for o in (body, bpy.data.objects["Gripper_drive"]) for fc in o.animation_data.drivers]
check("two drivers, neither needing Python", len(drivers) == 2 and all(d.is_simple_expression and d.is_valid for d in drivers))
check("opens with the gripper open", body["amount"] == 0.0)
text = bpy.data.texts.get("gripper_live.py")
shown = [a for s in bpy.data.screens for a in s.areas if a.type == "TEXT_EDITOR" and a.spaces.active.text == text]
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "gripper_live.py"), encoding="utf-8") as fh:
    check("the live script is in the Text Editor, and up to date", bool(shown) and text.as_string().strip() == fh.read().strip())

# 2. Both ends against the CAD
for amount, name, off, limit in ((0.0, "2F-140_open_from_step.glb", (0.288, -211.33, 0.017), 0.6),
                                 (1.0, "2F-140_closed_from_step.glb", (0, 0, 0), 0.25)):
    tree = cad(name, off)
    # The open file has its +X inner arm on back to front, unlike the closed file,
    # so in the open pose finger A's inner arm is held against the file's other one.
    other = cad(name, off, turned=True) if amount == 0 else tree
    set_amount(amount)
    print(f"     amount {amount:g} against {name}, distance from the rig's surface to the CAD's, mm")
    worst = 0.0
    for (s, k), o in LINKS.items():
        near = other if (s, k) == ("A", "inner") else tree
        d = sorted(near.find_nearest(p)[3] for p in points(o))
        worst = max(worst, d[-1])
        print(f"       {s} {k:5s} middle {d[len(d) // 2]:.3f}  95% {d[int(len(d) * .95)]:.3f}  largest {d[-1]:.3f}")
    check(f"fingers at amount {amount:g} within {limit:g} mm of the CAD", worst < limit, f"largest {worst:.3f} mm")

# 3. The travel
rows = []
join = turn = 0.0
for i in range(11):
    a = i / 10
    set_amount(a)
    dg = bpy.context.evaluated_depsgraph_get()
    inv = body.matrix_world.inverted()
    pads = {s: points(LINKS[s, "tip"]) for s in "AB"}
    gap = min(p.x for p in pads["A"]) - max(p.x for p in pads["B"])
    end = max(p.z for p in pads["A"] + pads["B"])
    rows.append((a, gap, end, opening_shown()))
    for s, side in (("A", 1), ("B", -1)):
        inner = inv @ LINKS[s, "inner"].evaluated_get(dg).matrix_world
        tip = inv @ LINKS[s, "tip"].evaluated_get(dg).matrix_world
        # The inner arm's far hinge, and the same hinge on the fingertip.
        open_end = Vector((side * 64.659, 0, 76.2851)) / 1000
        on_tip = Vector((side * -17.901, 0, 6.515)) / 1000
        join = max(join, ((inner @ open_end) - (tip @ on_tip)).length * 1000)
        turn = max(turn, max(abs(tip.to_3x3()[r][c] - (r == c)) for r in range(3) for c in range(3)))
for a, gap, end, shown_mm in rows:
    print(f"     amount {a:.1f}: gap {gap:6.2f} mm, shown {shown_mm:6.2f}, length {end:.2f} mm, fingertips out by {end - rows[0][2]:5.2f}")
check("gap matches the opening shown", max(abs(g - s) for _, g, _, s in rows) < 0.2,
      f"largest difference {max(abs(g - s) for _, g, _, s in rows):.3f} mm")
check("the inner arm stays joined to the fingertip", join < 0.02, f"largest gap {join:.4f} mm")
check("the fingertips never tilt", turn < 1e-5, f"{turn:.1e}")
check("length matches Robotiq's drawings, 210 open and 233 closed", abs(rows[0][2] - 210) < 0.6 and abs(rows[-1][2] - 233) < 0.6)

# 4. Animating it
for frame, a in ((1, 0.0), (21, 1.0)):
    body["amount"] = a
    body.keyframe_insert('["amount"]', frame=frame)
scene.frame_set(11)
mid = opening_shown()
scene.frame_set(21)
check("keyframes move the fingers", 60 < mid < 80 and abs(opening_shown()) < 1e-3, f"{mid:.1f} mm half way, then {opening_shown():.1f}")
body.animation_data.action = None
scene.frame_set(1)

# 5. With the arm
slot = scene.animaquina.robots[scene.animaquina.active_robot_index]
set_amount(0.3)
arm = slot.rig_armature
rel = []
for q in ([74.46, -95.58, 103.62, -98.04, -90, 164.46], [10, -60, 40, -120, 30, 75]):
    slot.joints_deg = q
    bpy.context.view_layer.update()
    flange = arm.matrix_world @ arm.pose.bones["tcp"].matrix
    rel.append(flange.inverted() @ LINKS["B", "tip"].matrix_world)
check("the fingers follow the arm", max(abs(rel[0][r][c] - rel[1][r][c]) for r in range(4) for c in range(4)) < 1e-5)
slot.joints_deg = (74.46, -95.58, 103.62, -98.04, -90, 164.46)
bpy.context.view_layer.update()

err = simulation.setup_simulation(slot, enable_blender_ik=True)
check("Set Simulation works with the moving gripper", err == "", err)
copy = next((o for o in slot.sim_collection.all_objects if "finger_A_tip" in o.name), None)
gaps = []
for a in (0.0, 1.0):
    set_amount(a)
    m = copy.parent.parent.matrix_world.inverted() @ copy.matrix_world
    gaps.append(m.translation.x * 1000)
check("the simulation copy's fingers follow too", abs(gaps[0] - gaps[1] - 70) < 0.1, f"moved {gaps[0] - gaps[1]:.2f} mm")
simulation.delete_sim_collection(slot)

print("\nRESULT:", "all checks passed" if not fails else f"{len(fails)} failed: {fails}")
sys.exit(1 if fails else 0)
