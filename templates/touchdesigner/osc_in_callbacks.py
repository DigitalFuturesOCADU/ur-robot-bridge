# osc_in_callbacks: the Callbacks DAT of the OSC In DAT on port 9001.
#
# The bridge sends /state 30 times a second, /status when something changes,
# and /workspace in reply to /workspace. This writes what came in to the
# robot table, where you can see it and send_target can read the box.

def onReceiveOSC(dat, rowIndex, message, byteData, timeStamp, address, args, peer):
	bridge = op('send_target').module
	if address == '/state':
		# x y z in cm, mode, busy (0 or 1), yaw, tilt_x, tilt_y in degrees
		x, y, z, mode, busy = args[0:5]
		bridge.show('bridge', 'answering')
		bridge.show('heard_at', absTime.seconds)
		bridge.show('mode', mode + (' (busy)' if busy == 1 else ''))
		bridge.show('tool', '{:.1f} {:.1f} {:.1f}'.format(x, y, z))
	elif address == '/status':
		bridge.show('status', args[0])
	elif address == '/workspace':
		# min x y z, then max x y z, in cm
		bridge.show('box_min', '{} {} {}'.format(*args[0:3]))
		bridge.show('box_max', '{} {} {}'.format(*args[3:6]))
	return
