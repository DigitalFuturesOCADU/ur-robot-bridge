"""Add gripper steps to a robot program made with the Animaquina add-on.

Open this file in Blender's Text Editor (Scripting tab, Text > Open) and press
the Run Script button, the triangle above the text. It adds "Gripper in a
program" to the Gripper tab of the 3D View's sidebar (press N there).

Mark points of a path as open, closed or in between. Export then asks the
add-on for its normal program and adds the gripper steps to it. At each marked
point the arm stops, the gripper moves, and the arm goes on when the gripper is
done. It writes a .urp and a .script for the pendant.

It only writes files. It never connects to a robot. The program it makes
checks that the gripper is ready before the arm moves, and nothing else: not
the workspace box, the table, or whether the gripper caught anything. Run it in
URSim first, then review it with lab staff.

The program talks to the Robotiq Grippers URCap on the robot's own controller.
"""

import os
import re
from xml.sax.saxutils import escape

MARKS = "gripper_amount"   # a number on each point: 0 open to 1 closed, or below 0 for no step
# Far below 0, so a point Blender puts halfway between a marked point and an
# unmarked one (Subdivide does this) comes out unmarked.
NO_STEP = -1000.0

# The 2F-140's lowest settings, and the highest this script allows. The highest
# are the caps in the bridge's example config, config/arm-a.example.toml.
SPEED_CM_S = (3.0, 10.0)
FORCE_N = (10.0, 40.0)
# What the gripper itself can do, which its 0 to 255 settings stand for.
FULL_SPEED_CM_S = 25.0
FULL_FORCE_N = 125.0


class ExportProblem(Exception):
    """Why there is no program, in words for the person exporting."""


# ---------------------------------------------------------------------------
# The robot program. Plain text in and out, no Blender.

HELPERS = """\
  # Gripper steps, added by gripper_export.py. They talk to the Robotiq
  # Grippers URCap on this controller.
  def gripper_problem(what):
    stopl(1.0)
    popup(what, "Gripper", error=True, blocking=True)
    halt
  end
  def gripper_start():
    if not socket_open("127.0.0.1", 63352, "gripper"):
      gripper_problem("The Robotiq Grippers URCap does not answer. The program has stopped.")
    end
    if socket_get_var("STA", "gripper") != 3:
      gripper_problem("The gripper is not activated. Activate it, then run the program again.")
    end
  end
  def gripper_move(command, position):
    # Send the move, then wait until the fingers arrive or meet an object.
    socket_send_line(command, "gripper")
    local reply = socket_read_byte_list(3, "gripper", 2.0)
    if reply[0] != 3:
      gripper_problem("The gripper did not take a command. The program has stopped.")
    end
    local waited = 0
    while socket_get_var("PRE", "gripper") != position and waited < 2:
      sleep(0.02)
      waited = waited + 0.02
    end
    sleep(0.1)
    while socket_get_var("OBJ", "gripper") == 0 and waited < 10:
      sleep(0.02)
      waited = waited + 0.02
    end
    if waited >= 10 or socket_get_var("PRE", "gripper") != position or socket_get_var("STA", "gripper") != 3:
      gripper_problem("The gripper did not finish its move. The program has stopped.")
    end
  end
"""

_MOVEL = re.compile(r"^\s*movel\(p\[")
_BLEND = re.compile(r"\br=[0-9.eE+-]+(?=\s*\))")


def _held(value, limits):
    return min(max(value, limits[0]), limits[1])


def _register(value, low, high):
    """A speed or force as the gripper's 0 to 255."""
    return max(0, min(255, round((value - low) / (high - low) * 255)))


def words(amount):
    """What a step does, for people."""
    if amount <= 0.0:
        return "open"
    if amount >= 1.0:
        return "close"
    return f"close to {amount:.2f}"


def steps_from(marks):
    """[(point, amount)] from a number per point. A repeat of the last amount is not a step."""
    steps, last = [], None
    for point, value in enumerate(marks):
        if not value >= 0.0:   # below 0, or not a number
            continue
        if value > 1.001:
            raise ExportProblem(f"Point {point + 1} has gripper amount {value:.2f}. Use 0 (open) to 1 (closed)")
        amount = min(round(value, 3), 1.0)
        if amount != last:
            steps.append((point, amount))
            last = amount
    return steps


def add_steps(script, steps, points, speed=SPEED_CM_S[1], force=FORCE_N[1]):
    """The add-on's program with a gripper step after the move to each marked point.

    steps is [(point, amount)], points how many the path has. Speed is in cm/s
    and force in N, both held to this script's limits.
    """
    if not steps:
        raise ExportProblem("No gripper steps. Mark at least one point first")
    lines = script.splitlines()
    if not lines or not re.match(r"def \w+\(\):\s*$", lines[0]):
        raise ExportProblem("The add-on's program does not start as expected, so no steps were added")
    moves = [i for i, line in enumerate(lines) if _MOVEL.match(line)]
    if len(moves) != points:
        raise ExportProblem(f"The path has {points} points but the program has {len(moves)} moves, so no steps were added")

    spe = _register(_held(speed, SPEED_CM_S), SPEED_CM_S[0], FULL_SPEED_CM_S)
    grip = _register(_held(force, FORCE_N), FORCE_N[0], FULL_FORCE_N)
    after = {}
    for point, amount in steps:
        i = moves[point]
        # A blend would let the arm round the corner before the gripper is done.
        lines[i], found = _BLEND.subn("r=0", lines[i])
        if found != 1:
            raise ExportProblem(f"Could not read the move to point {point + 1}, so no steps were added")
        pos = round(amount * 255)
        after[i] = (f"  # Point {point + 1}: {words(amount)}\n"
                    f'  gripper_move("SET POS {pos} SPE {spe} FOR {grip} GTO 1", {pos})')
    out = [lines[0], HELPERS.rstrip("\n"), "  gripper_start()"]
    for i, line in enumerate(lines[1:], start=1):
        out.append(line)
        if i in after:
            out.append(after[i])
    return "\n".join(out) + "\n"


def add_to_urp(urp, script, script_filename):
    """The add-on's .urp, holding this program instead."""
    urp, a = re.subn(r"<cachedContents>.*?</cachedContents>",
                     lambda _: f"<cachedContents>{escape(script)}</cachedContents>", urp, flags=re.S)
    urp, b = re.subn(r"<file>.*?</file>", lambda _: f"<file>{escape(script_filename)}</file>", urp, flags=re.S)
    if (a, b) != (1, 1):
        raise ExportProblem("The add-on's .urp does not look as expected, so nothing was written")
    return urp


# ---------------------------------------------------------------------------
# Blender. The marks are a number on each point of the path's mesh.

try:
    import bpy
except ImportError:   # the tests use the part above without Blender
    bpy = None

if bpy is not None:
    import bmesh

    def path_object(context):
        obj = context.active_object
        return obj if obj is not None and obj.type == "MESH" else None

    def read_marks(context, obj):
        """A number per point, in the order the add-on exports them: the mesh after its modifiers.

        In Edit Mode it is the points being edited, before modifiers.
        """
        if obj.mode == "EDIT":
            bm = bmesh.from_edit_mesh(obj.data)
            layer = bm.verts.layers.float.get(MARKS)
            return [v[layer] if layer is not None else NO_STEP for v in bm.verts]
        mesh = obj.evaluated_get(context.evaluated_depsgraph_get()).data
        marks = mesh.attributes.get(MARKS)
        if marks is None:
            return [NO_STEP] * len(mesh.vertices)
        if marks.domain != "POINT" or marks.data_type != "FLOAT":
            raise ExportProblem(f'The attribute "{MARKS}" must be a float on points')
        return [d.value for d in marks.data]

    class STATION_OT_gripper_mark(bpy.types.Operator):
        bl_idname = "station.gripper_mark"
        bl_label = "Mark gripper step"
        bl_description = "Set what the gripper does once the arm reaches the selected points"
        bl_options = {"REGISTER", "UNDO"}

        amount: bpy.props.FloatProperty(name="Amount", description="0 open, 1 closed, below 0 no step", default=NO_STEP)

        @classmethod
        def poll(cls, context):
            obj = path_object(context)
            return obj is not None and obj.mode == "EDIT"

        def execute(self, context):
            mesh = path_object(context).data
            bm = bmesh.from_edit_mesh(mesh)
            layer = bm.verts.layers.float.get(MARKS)
            if layer is None:
                layer = bm.verts.layers.float.new(MARKS)
                for v in bm.verts:
                    v[layer] = NO_STEP
            chosen = [v for v in bm.verts if v.select]
            if not chosen:
                self.report({"WARNING"}, "Select one or more points of the path first")
                return {"CANCELLED"}
            for v in chosen:
                v[layer] = self.amount
            bmesh.update_edit_mesh(mesh)
            return {"FINISHED"}

    class STATION_OT_gripper_export(bpy.types.Operator):
        bl_idname = "station.gripper_export"
        bl_label = "Export program with gripper"
        bl_description = "Write a .urp and .script with the gripper steps in. Only writes files, never connects to a robot"

        filepath: bpy.props.StringProperty(subtype="FILE_PATH")
        filter_glob: bpy.props.StringProperty(default="*.urp", options={"HIDDEN"})

        @classmethod
        def poll(cls, context):
            return path_object(context) is not None

        def invoke(self, context, event):
            self.filepath = bpy.path.clean_name(path_object(context).name) + ".urp"
            context.window_manager.fileselect_add(self)
            return {"RUNNING_MODAL"}

        def execute(self, context):
            try:
                written = export(context, bpy.path.abspath(self.filepath))
            except (ExportProblem, OSError) as e:
                self.report({"ERROR"}, str(e))
                return {"CANCELLED"}
            self.report({"INFO"}, f"Wrote {written}. Try it in URSim first")
            return {"FINISHED"}

    def active_slot(context):
        """The add-on's settings for the chosen robot, or None."""
        props = getattr(context.scene, "animaquina", None)
        i = props.active_robot_index if props is not None else -1
        return props.robots[i] if props is not None and 0 <= i < len(props.robots) else None

    def export(context, path):
        """Write the program to path (.urp) and beside it (.script). Returns the .urp's path."""
        obj = path_object(context)
        slot = active_slot(context)
        if slot is None or slot.robot_type != "UR":
            raise ExportProblem("Animaquina has no UR robot in this file. Is the add-on switched on?")
        if obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        marks = read_marks(context, obj)
        steps = steps_from(marks)
        if not steps:
            raise ExportProblem("No gripper steps. In Edit Mode, select a point and press Open or Close")

        folder, name = os.path.split(path)
        name = re.sub(r"[^A-Za-z0-9_-]", "_", re.sub(r"\.(urp|script)$", "", name, flags=re.I)) or "gripper_program"
        if not name[0].isalpha():
            name = f"P_{name}"   # it is also the program's name in URScript
        name = name.replace("-", "_")
        before = slot.ur_program_name
        slot.ur_program_name = name
        try:
            try:
                bpy.ops.object.animaquina_export_ur()
            except RuntimeError as e:   # how Blender passes on the add-on's own error
                raise ExportProblem(f"Animaquina could not export this path: {e}") from e
        finally:
            slot.ur_program_name = before
        texts = [bpy.data.texts.get(name + end) for end in (".script", ".urp")]
        if None in texts:
            raise ExportProblem("Animaquina did not make a program")
        script_text, urp_text = texts
        try:
            script = add_steps(script_text.as_string(), steps, len(marks),
                               context.scene.station_gripper_speed, context.scene.station_gripper_force)
            urp = add_to_urp(urp_text.as_string(), script, f"{name}.script")
        except ExportProblem:
            for text in texts:   # so no program without its gripper steps is left under this name
                bpy.data.texts.remove(text)
            raise
        for text, content, end in ((script_text, script, ".script"), (urp_text, urp, ".urp")):
            text.clear()
            text.write(content)
            with open(os.path.join(folder, name + end), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
        return os.path.join(folder, f"{name}.urp")

    class STATION_PT_gripper_export(bpy.types.Panel):
        bl_label = "Gripper in a program"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "Gripper"
        bl_order = 2

        def draw(self, context):
            layout, scene = self.layout, context.scene
            obj = path_object(context)
            if obj is None:
                layout.label(text="Select a path, a mesh with points")
                return
            layout.label(text=f"Path: {obj.name}")
            col = layout.column(align=True)
            col.enabled = obj.mode == "EDIT"
            row = col.row(align=True)
            mark = STATION_OT_gripper_mark.bl_idname
            row.operator(mark, text="Open").amount = 0.0
            row.operator(mark, text="Close").amount = 1.0
            row.operator(mark, text="No step").amount = NO_STEP
            row = col.row(align=True)
            row.prop(scene, "station_gripper_amount", text="Amount", slider=True)
            row.operator(mark, text="Set").amount = scene.station_gripper_amount
            if obj.mode != "EDIT":
                layout.label(text="Press Tab and select points to mark them")

            try:
                marks = read_marks(context, obj)
                steps = steps_from(marks)
            except ExportProblem as e:
                layout.label(text=str(e), icon="ERROR")
                return
            box = layout.box()
            for point, amount in steps[:12]:
                box.label(text=f"Point {point + 1} of {len(marks)}: {words(amount)}")
            if len(steps) > 12:
                box.label(text=f"and {len(steps) - 12} more")
            if not steps:
                box.label(text="No gripper steps yet")
            elif steps[0][1] > 0.0:
                box.label(text="Mark an earlier point Open, to be sure it starts open", icon="INFO")
            col = layout.column(align=True)
            col.prop(scene, "station_gripper_speed", text="Speed (cm/s)")
            col.prop(scene, "station_gripper_force", text="Force (N)")
            layout.operator(STATION_OT_gripper_export.bl_idname, icon="EXPORT")

    CLASSES = (STATION_OT_gripper_mark, STATION_OT_gripper_export, STATION_PT_gripper_export)

    def unregister():
        for cls in reversed(CLASSES):
            old = getattr(bpy.types, cls.__name__, None)
            if old is not None:
                bpy.utils.unregister_class(old)

    def register():
        unregister()   # running the script again replaces the last run
        for cls in CLASSES:
            bpy.utils.register_class(cls)
        scene = bpy.types.Scene
        scene.station_gripper_amount = bpy.props.FloatProperty(
            name="Amount", description="0 open, 1 closed, as in the bridge's messages", default=0.5, min=0.0, max=1.0)
        scene.station_gripper_speed = bpy.props.FloatProperty(
            name="Speed", description="How fast the fingers move, in cm/s", default=SPEED_CM_S[1], min=SPEED_CM_S[0], max=SPEED_CM_S[1])
        scene.station_gripper_force = bpy.props.FloatProperty(
            name="Force", description="How hard the fingers grip, in newtons", default=FORCE_N[1], min=FORCE_N[0], max=FORCE_N[1])

    if __name__ == "__main__":
        register()
