# serial_callbacks: the Callbacks DAT of the Serial DAT.
#
# The Arduino sends one line about 30 times a second, such as 512,1
# The first number is the knob, 0 to 1023. The second is 1 while the button is
# held. This writes both to the arduino table, where you can see them and
# send_target can read them.

def onReceive(dat, rowIndex, message, byteData):
	parts = message.strip().split(',')
	if len(parts) != 2:
		return   # a line that was cut short, for example the first one
	try:
		knob = int(parts[0])
		button = int(parts[1])
	except ValueError:
		return

	table = op('arduino')
	table['knob', 1] = knob
	table['button', 1] = button
	table['heard_at', 1] = absTime.seconds
	return
