import signal
import time

import hid

from g910_gkeys.data_mappers.supported_devices import KeyboardInterface, SUPPORTED_DEVICES
from g910_gkeys.misc.logger import Logger


class HIDError(Exception):
    def __init__(self, message: str, errno: int = None):
        super().__init__(message)
        self.errno = errno


class USBDevice:
    log = None
    keyboard: KeyboardInterface = None
    dev = None

    usb_if: int = 1  # Interface
    usb_timeout: int = 1000  # Timeout in MS
    packet_size: int = 64

    def __init__(self, usb_if: int = 1):
        self.log = Logger().logger(__name__)
        if usb_if is not None:
            self.usb_if = usb_if
        self.init_usb_dev()

    def init_usb_dev(self):
        for keyboard in SUPPORTED_DEVICES:
            self.dev = self._open_keyboard(keyboard)
            if self.dev is not None:
                self.keyboard = keyboard  # set keyboard interface
                self.packet_size = self._detect_packet_size(keyboard)
                break
            time.sleep(0.1)

        if self.dev is None:
            self.log.warning("No supported keyboard found.")
            raise RuntimeError("No supported keyboard found.")

        self.log.info(f"Keyboard {self.keyboard.deviceName} found.")
        self.log.debug(f"Using HID interface {self.usb_if} with packet size {self.packet_size} bytes")

    def _open_keyboard(self, keyboard: KeyboardInterface):
        device_infos = hid.enumerate(keyboard.usbVendor, keyboard.usbProduct)
        if not device_infos:
            return None

        matching_info = None
        for device_info in device_infos:
            interface_number = device_info.get("interface_number")
            if interface_number == self.usb_if:
                matching_info = device_info
                break

        if matching_info is None:
            matching_info = device_infos[0]

        self.log.debug(f"Opening HID path {matching_info['path']}")
        try:
            return hid.Device(path=matching_info["path"])
        except hid.HIDException as error:
            self.log.debug(f"Could not open HID path {matching_info['path']}: {error}")
            return None

    @staticmethod
    def _detect_packet_size(keyboard: KeyboardInterface) -> int:
        packet_lengths = []
        packet_groups = [
            keyboard.events.macroKeys.keys(),
            keyboard.events.memoryKeys.keys(),
            keyboard.events.mediaKeys.keys(),
            keyboard.events.releaseEvents.keys(),
            keyboard.events.disableGKeys,
            keyboard.events.disableGKeysResponse,
            keyboard.events.enableGKeys,
            keyboard.events.enableGKeysResponse,
        ]

        for packets in packet_groups:
            for packet in packets:
                if isinstance(packet, bytes):
                    packet_lengths.append(len(packet))

        return max(packet_lengths, default=64)

    @staticmethod
    def _normalize_hid_error(error: Exception) -> HIDError:
        message = str(error)
        lowered = message.lower()

        if "timed out" in lowered or "timeout" in lowered:
            return HIDError(message, errno=110)
        if "no such device" in lowered:
            return HIDError(message, errno=19)
        if "input/output" in lowered or "i/o" in lowered:
            return HIDError(message, errno=5)

        return HIDError(message)

    def write_output_report(self, report_id: int, packet: bytes):
        if not self.dev:
            raise HIDError("No keyboard handle available")

        report = bytearray([report_id])
        report.extend(packet)
        try:
            return self.dev.write(bytes(report))
        except hid.HIDException as error:
            raise self._normalize_hid_error(error) from error

    def read_packet(self):
        if not self.dev:
            return None

        try:
            packet = self.dev.read(self.packet_size, timeout=self.usb_timeout)
        except hid.HIDException as error:
            raise self._normalize_hid_error(error) from error

        if not packet:
            return None

        return packet

    def disable_fkey_to_gkey_binding(self):
        time.sleep(0.5)
        self.log.info("Trying to disable f-key to g-key binding")

        if self.keyboard.disableGKeysInterface:
            for packet in self.keyboard.events.disableGKeys:
                self.log.debug(f"Sending ctrl command to keyboard {str(packet)}...")
                byte_written = self.write_output_report(0x12, packet)
                self.log.debug(f"Completed (sent {byte_written} byte)")

                response_count = len(self.keyboard.events.disableGKeysResponse)
                while response_count:
                    try:
                        confirmation_bytes = self.read_packet()
                        if confirmation_bytes is None:
                            continue
                        if bytes(confirmation_bytes) in self.keyboard.events.disableGKeysResponse:
                            self.log.debug(f"G-key-mode - response: {str(confirmation_bytes)}")
                            if bytes(confirmation_bytes) == packet:
                                self.log.info("G-key-mode - Disabled successfully")
                        else:
                            self.log.warning(f"Warning - G-key-mode - Unknown response: {str(confirmation_bytes)}")
                            return False
                        response_count = response_count - 1
                    except HIDError as e:
                        self.log.debug(str(e))

                time.sleep(0.2)
        return True

    def read(self):
        try:
            return self.read_packet()
        except HIDError as e:
            if e.errno == 110:  # Operation timed out
                pass  # nothing to read from keyboard
            elif e.errno == 19 or e.errno == 5:
                # 19 - No such keyboard
                # 5 - Input/Output Error
                self.log.error(f"USBError {e.errno}")
                time.sleep(0.5)
                self.init_usb_dev()
            else:
                self.log.exception(e)
                signal.raise_signal(signal.SIGQUIT)  # raise sig quit to exit

    def __exit__(self):
        try:
            if self.dev:
                self.dev.close()
                self.dev = None
                self.log.debug("Closed HID device")
        except hid.HIDException as error:
            self.log.error("Could not close HID device: " + str(error))
        except UnboundLocalError:
            pass
