"""Answer the panel widget with sample screen time. The rest of the desktop is real."""
import json
from pathlib import Path
import sys
import time

from gi.repository import Gio, GLib

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'broker')]
from oh_no_parent_control.preferences import default_notifications  # noqa: E402
from oh_no_parent_control.service import BUS_NAME, INTROSPECTION_XML, OBJECT_PATH  # noqa: E402

SAMPLE_SECONDS = 45 * 60
# The request overlay saves the language here in a preview.
LANGUAGE = Path('/run/onpc-preview/state/language')


def main():
    end = time.monotonic() + SAMPLE_SECONDS

    def remaining():
        left = max(0, round(end - time.monotonic()))
        return left, 0, 0, left

    replies = {
        'GetTimeStatus': lambda: GLib.Variant('(uuuu)', remaining()),
        'GetOwnSoftAppLockSeconds': lambda: GLib.Variant('(u)', (0,)),
        'GetOwnNotifications': lambda: GLib.Variant('(s)', (json.dumps(default_notifications()),)),
        'GetOwnLanguage': lambda: GLib.Variant('(s)', (LANGUAGE.read_text() if LANGUAGE.exists() else '',)),
        'PrepareOwnSession': lambda: GLib.Variant('(b)', (True,)),
    }

    def call(_connection, _sender, _path, _interface, method, _arguments, invocation):
        if method in replies:
            invocation.return_value(replies[method]())
        else:
            invocation.return_dbus_error(BUS_NAME + '.Error.Unavailable', 'Not part of the preview')

    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    interface = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION_XML).interfaces[0]
    bus.register_object_with_closures2(OBJECT_PATH, interface, call, None, None)
    loop = GLib.MainLoop()
    Gio.bus_own_name_on_connection(bus, BUS_NAME, Gio.BusNameOwnerFlags.NONE, None, lambda *_: loop.quit())
    loop.run()


if __name__ == '__main__':
    main()
