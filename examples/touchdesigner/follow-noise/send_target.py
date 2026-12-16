# send_target: an Execute DAT that sends a /target to UR Robot Bridge.
# Turn on Start, Create and Frame Start on its Execute page.
#
# Every frame it reads the noise1 CHOP, maps it into the working area, and
# sends the point to the bridge as a /target, at most 30 times a second, but
# only while the drive button is on. Positions are in centimetres in the
# robot's base frame.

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
	"""
	lo, hi = box()
	noise = op('noise1')
	point = []
	for i, name in enumerate(['x', 'y', 'z']):
		v = noise[name].eval()                 # about -1 to 1
		v = min(max((v + 1) / 2, 0.0), 1.0)    # now 0 to 1
		point.append(lo[i] + v * (hi[i] - lo[i]))
	return point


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
