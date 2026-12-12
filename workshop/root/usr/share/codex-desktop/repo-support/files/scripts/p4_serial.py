"""Explicit native-tty or browser serial construction; never opens a port on import."""
from __future__ import annotations
import os
from pathlib import Path
import re
import serial
import stat
import sys

BROWSER_PORT = 'webserial://esp32'


def unopened_serial(path: str, **options):
    """Return a closed connection so callers set DTR/RTS before first open.

    No auto-discovery or fallback: a disconnected browser must never choose a
    different local board. Other URL schemes are deliberately unsupported.
    """
    if not isinstance(path,str) or not path:
        raise serial.SerialException('Select an explicit serial port.')
    if path == BROWSER_PORT:
        package='p4_serial_transport'
        if package not in serial.protocol_handler_packages:
            serial.protocol_handler_packages.insert(0,package)
        return serial.serial_for_url(path, do_not_open=True, **options)
    if '://' in path:
        raise serial.SerialException('Only webserial://esp32 is supported as a browser port.')
    return serial.Serial(port=None, **options)


def is_browser_serial(connection):
    module=sys.modules.get('p4_serial_transport.protocol_webserial')
    return module is not None and isinstance(connection,module.Serial)


def _is_console_cdc(path, sys_devices=Path('/sys/dev/char')):
    """Check the Linux tty's actual USB ancestors, including for /dev/serial aliases."""
    if sys.platform != 'linux' or path == BROWSER_PORT:
        return False
    try:
        info = os.stat(path)
        if not stat.S_ISCHR(info.st_mode):
            return False
        device = (sys_devices / f'{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}').resolve(strict=True)
        if not re.fullmatch(r'ttyACM[0-9]+', device.name):
            return False
        for parent in device.parents:
            vendor = parent / 'idVendor'
            if vendor.is_file():
                return (vendor.read_text().strip(), (parent / 'idProduct').read_text().strip()) == ('303a', '1001')
    except (OSError, ValueError):
        pass
    return False


def open_data_port(path, *, reassert_inactive=False, keep_on_close=False, **options):
    """Open a running console for content or debug traffic without resetting its native USB."""
    inherit = _is_console_cdc(path)
    if inherit:
        # pySerial normally writes both modem lines while opening a POSIX tty.
        # On Espressif's native CDC port either write can restart the console.
        class ConsoleDataPort(serial.Serial):
            opening = False

            def open(self):
                self.opening = True
                try:
                    super().open()
                finally:
                    self.opening = False

            def _update_dtr_state(self):
                if not self.opening:
                    super()._update_dtr_state()

            def _update_rts_state(self):
                if not self.opening:
                    super()._update_rts_state()

        connection = ConsoleDataPort(port=None, **options)
    else:
        connection = unopened_serial(path, **options)
    connection.port = path
    connection.dtr = connection.rts = False
    try:
        connection.open()
        if reassert_inactive and not inherit:
            connection.dtr = False
            connection.rts = False
        if inherit or (keep_on_close and os.name == 'posix' and not is_browser_serial(connection)):
            import termios
            attributes = termios.tcgetattr(connection.fileno())
            if attributes[2] & termios.HUPCL:
                attributes[2] &= ~termios.HUPCL
                termios.tcsetattr(connection.fileno(), termios.TCSANOW, attributes)
        return connection
    except BaseException:
        connection.close()
        raise
