from g910_gkeys.lib.usb_device import HIDError, USBDevice
from g910_gkeys.misc.logger import Logger


def change_profile(device: USBDevice, profile: str):
    log = Logger().logger(__name__)
    # set memory key led to corresponding profile
    try:
        device.write_output_report(0x11, device.keyboard.events.memoryKeysLEDs[profile])
        response = device.read()
        if response is None:
            return False
        return bytes(response) == device.keyboard.events.memoryKeysLEDs[profile]
    except HIDError as e:
        if e.errno == 110:  # Operation timed out
            pass
        elif e.errno == 19 or e.errno == 5:
            # 19 - No such keyboard
            # 5 - Input/Output Error
            log.error(f"USBError {e.errno}")
        else:
            log.exception(e)
