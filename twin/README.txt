UR10e station twin

ur10e_station_twin.blend is a Blender file of one lab robot station: a
Universal Robots UR10e on its stand, a Robotiq 2F-140 gripper and the plywood
work surface. The arm is rigged for Animaquina, a Blender add-on that can
pose, simulate and program UR arms. The wireframe box is the bridge's
workspace box. It does not render.

Set up Blender once, with Blender closed:

  Windows  double-click setup.cmd
  macOS    open Terminal, type bash and a space, drag setup.sh in, press Return

It downloads Animaquina 0.1.0 from its author's GitHub page (18 MB), installs
it, and adds a Gripper tab. It connects to no robot. Then open
ur10e_station_twin.blend, and press N over the 3D view to see the tabs.

The gripper opens and closes, can be keyframed, and can show the bridge's
gripper live. The live display only listens, and so far it has only been
tested with the bridge's fake gripper.

It can also control the gripper on a robot live, beside Animaquina's link to
the arm, from the slider or keyframes. This moves the real gripper. It has run
in URSim, not with a real gripper. Use it on a lab arm only with lab staff.

The Gripper tab can also export a robot program with gripper steps. That has
been run in the URSim simulator, not with a real gripper. The program checks
that the gripper is ready and nothing else. Try yours in URSim and review it
with lab staff before it runs on an arm.

The fingers in the file always stay parallel. The real ones can also wrap
round an object, which the file does not show. As the gripper closes, the
centre of the fingertips moves about 24 mm past the tool point (TCP).

It needs Blender 5.2 LTS or newer. The Animaquina page of the UR Robot Bridge
site walks through the setup and the file, step by step.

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
