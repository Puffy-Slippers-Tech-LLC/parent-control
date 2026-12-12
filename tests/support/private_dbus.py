"""Private D-Bus fixtures with short, scoped AF_UNIX runtime paths."""

from contextlib import contextmanager
import tempfile
from unittest.mock import patch
from xml.sax.saxutils import escape

from dbusmock.testcase import PrivateDBus
from tools.test_storage import runtime_directory


@contextmanager
def private_bus(kind, *, policy=None):
    with runtime_directory(prefix='onpc-bus-') as runtime:
        # python-dbusmock has no socket-directory argument. Change tempfile's
        # public default only while its synchronous constructor creates the
        # tiny bus config/socket directory; all test payloads keep disk TMPDIR.
        with patch.object(tempfile, 'tempdir', str(runtime)):
            bus = PrivateDBus(kind)
        try:
            if policy is not None:
                # dbusmock exposes no hook for extra policy. Include the file
                # before starting this private daemon, just as on the system bus.
                include = f'<include ignore_missing="yes">{escape(str(policy))}</include>'
                bus._config.write_text(bus._config.read_text().replace(
                    '</busconfig>', include + '</busconfig>'))
            bus.start()
            yield bus
        finally:
            bus.stop()
