# send_target: an Execute DAT that sends a /target to UR Robot Bridge.
# Turn on Start, Create and Frame Start on its Execute page.
#
# Change next_target() to make your own motion. Everything else asks the
# bridge for the working area, sends at most 30 targets a second while the
# drive button is on, and shows the robot's state in the robot table.
# Positions are in centimetres in the robot's base frame.

import math

SEND_EVERY = 0.03   # seconds between targets, so at most about 30 a second
ASK_EVERY = 2.0     # seconds between /workspace requests, until a reply comes

# Starting values for the working area in cm. The bridge's reply replaces them.
BOX_MIN = [-40.0, -90.0, 15.0]
BOX_MAX = [40.0, -40.0, 65.0]

last_sent = -1.0
last_ask = -100.0


def next_target():
	"""Your motion goes here. Return [x, y, z] in cm, or None to send nothing.

	You can add the tool's angle in degrees: [x, y, z, yaw] or
	[x, y, z, yaw, tilt_x, tilt_y]. With None the arm pauses a quarter of a
	second later.

	This one goes round a slow circle of 15 cm radius in the middle of the box,
	once every 30 seconds, about 3 cm/s. When drive turns on far from the
	circle, the bridge approaches at 5 cm/s and follows once it is within
	5 cm, so a first motion faster than that is never caught. To follow a CHOP
	instead, read it with op('noise1')['x'].eval() and map it into box().
	"""
	lo, hi = box()
	middle = [(lo[i] + hi[i]) / 2 for i in range(3)]
	angle = absTime.seconds / 30 * 2 * math.pi
	return [
		middle[0] + 15 * math.cos(angle),
		middle[1] + 15 * math.sin(angle),
		middle[2],
	]


def onStart():
	# Every time the project opens, Drive starts off and the box is asked for
	# again.
	reset()
	return


def onCreate():
	# The same when this network is dropped into a project as a .tox.
	reset()
	return


def onFrameStart(frame):
	global last_sent, last_ask
	now = absTime.seconds
	table = op('robot')

	# OSC has no connection, so ask for the box until the bridge replies.
	if table['box_min', 1] is None and now - last_ask > ASK_EVERY:
		last_ask = now
		send('/workspace')

	# Show whether the bridge is answering.
	heard = table['heard_at', 1]
	if heard is None or now - float(heard.val) > 1.0:
		show('bridge', 'no reply. Is UR Robot Bridge open?')

	driving = bool(op('drive').par.value0.eval())
	show('drive', 'on' if driving else 'off')
	if not driving or now - last_sent < SEND_EVERY:
		return

	target = next_target()
	if target is not None:
		last_sent = now
		send('/target', *target)
	return


# Helpers, shared with osc_in_callbacks and buttons.

def reset():
	"""Turn Drive off and empty the robot table, so the box is asked for again."""
	op('drive').par.value0 = 0
	op('robot').clear()


def box():
	"""The working area as two lists, [min x y z] and [max x y z], in cm."""
	table = op('robot')
	if table['box_min', 1] is None:
		return BOX_MIN, BOX_MAX
	lo = [float(v) for v in table['box_min', 1].val.split()]
	hi = [float(v) for v in table['box_max', 1].val.split()]
	return lo, hi


def send(address, *values):
	"""Send one OSC message to the bridge, with every number as a float."""
	op('oscout1').sendOSC(address, [float(v) for v in values])


def show(name, value):
	"""Write one row of the robot table, so you can see it."""
	table = op('robot')
	if table.row(name) is None:
		table.appendRow([name, value])
	else:
		table[name, 1] = value


def stop_arm():
	"""Turn Drive off and send /stop."""
	op('drive').par.value0 = 0
	send('/stop')
