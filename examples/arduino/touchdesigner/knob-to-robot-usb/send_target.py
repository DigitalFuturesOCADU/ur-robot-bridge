# send_target: an Execute DAT that sends a /target to UR Robot Bridge.
# Turn on Start, Create and Frame Start on its Execute page.
#
# It reads the knob and the button from the arduino table and slides the tool
# from side to side through the middle of the working area. It sends a /target
# at most 30 times a second, and only while the drive button is on here and the
# button on the Arduino is held. Positions are in centimetres in the robot's
# base frame.
#
# The button is a convenience, not a safety device.

SEND_EVERY = 0.03   # seconds between targets, so at most about 30 a second
ASK_EVERY = 2.0     # seconds between /workspace requests, until a reply comes

# Starting values for the working area in cm. The bridge's reply replaces them.
BOX_MIN = [-40.0, -90.0, 15.0]
BOX_MAX = [40.0, -40.0, 65.0]

MAX_STEP = 0.4      # cm the target may move each time. 0.4 is about 12 cm a second

last_sent = -1.0
last_ask = -100.0
smooth_knob = 0.0   # the knob, eased, because it is a little noisy
current = None      # the point being sent, or None when nothing is sent


def next_target():
	"""Your motion goes here. Return [x, y, z] in cm, or None to send nothing.

	You can add the tool's angle in degrees: [x, y, z, yaw] or
	[x, y, z, yaw, tilt_x, tilt_y]. With None the arm pauses a quarter of a
	second later.
	"""
	global smooth_knob, current
	knob = float(op('arduino')['knob', 1])
	smooth_knob += (knob - smooth_knob) * 0.2

	tool = tool_position()
	if not button_held() or tool is None:
		current = None
		return None

	# Begin from where the tool is now, so it never jumps.
	if current is None:
		current = tool

	# The knob sets x. y and z are the middle of the working area.
	lo, hi = box()
	goal = [
		lo[0] + smooth_knob / 1023 * (hi[0] - lo[0]),
		(lo[1] + hi[1]) / 2,
		(lo[2] + hi[2]) / 2,
	]

	# Move toward the goal by one small step.
	distance = sum((g - c) ** 2 for g, c in zip(goal, current)) ** 0.5
	if distance > MAX_STEP:
		current = [c + (g - c) * MAX_STEP / distance for g, c in zip(goal, current)]
	else:
		current = goal
	return current


def button_held():
	"""True while the Arduino's button is held and its lines are still coming."""
	table = op('arduino')
	heard = float(table['heard_at', 1])
	return table['button', 1] == '1' and absTime.seconds - heard < 0.3


def tool_position():
	"""Where the tool is, [x, y, z] in cm, or None if it is stopped or unknown."""
	table = op('robot')
	if table['tool', 1] is None or table['mode', 1] == 'stopped':
		return None
	if absTime.seconds - float(table['heard_at', 1]) > 1.0:
		return None   # the bridge has gone quiet
	return [float(v) for v in table['tool', 1].val.split()]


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
	global last_sent, last_ask, current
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
	if not driving:
		current = None
		return
	if now - last_sent < SEND_EVERY:
		return

	last_sent = now
	target = next_target()
	if target is not None:
		send('/target', *target)
	return


# Helpers, shared with osc_in_callbacks and buttons.

def reset():
	"""Turn Drive off and empty the tables, so the box is asked for again."""
	op('drive').par.value0 = 0
	op('robot').clear()
	table = op('arduino')
	table.clear()
	table.appendRow(['knob', 0])
	table.appendRow(['button', 0])
	table.appendRow(['heard_at', -100])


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
