UR10e station twin

ur10e_station_twin.blend is a Blender file of one lab robot station: a
Universal Robots UR10e on its stand, a Robotiq 2F-140 gripper and the plywood
work surface. The arm is rigged for Animaquina, a Blender add-on that can
pose, simulate and program UR arms. The wireframe box is the bridge's
workspace box. It does not render.

The gripper opens and closes, can be keyframed, and can show the bridge's
gripper live. Open the Scripting tab, press Run Script, go back to Layout,
press N over the 3D view and click the Gripper tab. Do this each time you open
the file. The live display only listens, and so far it has only been tested
with the bridge's fake gripper.

The fingers in the file always stay parallel. The real ones can also wrap
round an object, which the file does not show. As the gripper closes, the
centre of the fingertips moves about 24 mm past the tool point (TCP).

It needs Blender 5.2 LTS or newer, and the Animaquina add-on 0.1.0. The
Animaquina page of the UR Robot Bridge site walks through installing the
add-on and using the file, step by step.

Work on a copy, so you can always go back to this one.

Animaquina performs no safety function, and neither does this file or its
box. The robot's own safety settings and the lab's process do that.

Credits
  UR10e meshes: Universal Robots' official models, from
    github.com/UniversalRobots/Universal_Robots_ROS2_Description,
    BSD-3-Clause. See LICENSE-ur_description.txt.
  Gripper and coupling: Robotiq's CAD for the 2F-140, from robotiq.com.
  Animaquina, by Luis Pacheco, GPL-3.0, is not included.
    github.com/luigipacheco/animaquina

Made from the lab's 3D files by scripts/import_animaquina.py in the
ur-robot-bridge repository. Edit the source, not this copy.
