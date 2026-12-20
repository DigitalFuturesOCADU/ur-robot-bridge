# buttons: a Panel Execute DAT watching the stop and resume buttons.
# Set Panels to "stop resume", Panel Value to state, and turn on Off to On.
#
# Stop turns Drive off and sends /stop. Resume sends /resume, which clears a
# stop this project made. A stop made in the bridge's window, or by the robot,
# is cleared in the window.

def onOffToOn(panelValue):
	bridge = op('send_target').module
	if panelValue.owner.name == 'stop':
		bridge.stop_arm()
	elif panelValue.owner.name == 'resume':
		bridge.send('/resume')
	return
