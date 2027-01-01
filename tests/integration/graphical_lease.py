#!/usr/bin/python3
"""generalhw lifecycle callbacks delegated to one already-prepared VM lease.

This is controller plumbing, not a graphical runner. The future worker must
keep its TCP-to-FD bridge in a private network namespace and qualify its owned
subprocess cleanup before using it with os-autoinst. No host TCP listener is
created here. All libvirt calls stay in the lease owner's service loop.
"""

import argparse
import array
import os
from pathlib import Path
import re
import socket
import stat
import struct
import sys
import time

from owned_commands import require
from prepare_baseline import URI


def log(event):
    from watch_activity import event as activity
    activity(event)
    # Never include socket paths, run tokens, XML, or backend output.
    print('graphical-lease: [' + event + ']', file=sys.stderr, flush=True)


def open_display(source, domain_id, revalidate, *, index=0):
    """Public graphics FD API on a disposable graphics connection.

    A failed FD RPC can close its libvirt connection. Never issue it on
    the lease's lifecycle connection, which must remain usable for cleanup.
    The second connection grants no new ownership: compare its exact domain
    instance and XML against the guarded lease before attaching anything.
    """
    from e2e_watch import configuration_digest
    connection = source.api.open(URI)
    require(connection is not None, 'graphics:connection')
    display = None
    try:
        require(connection.getURI() == URI, 'graphics:connection')
        domain = connection.lookupByUUIDString(source.uuid)
        revalidate()
        require(domain.UUIDString() == source.uuid and
                domain.ID() == domain_id and
                configuration_digest(domain.XMLDesc(0)) == configuration_digest(source.domain.XMLDesc(0)),
                'graphics:domain-identity')
        log('display-attach-requested')
        # Let libvirt create/label the pair for its confined QEMU process.
        # flags=0 retains authentication. No direct QEMU socket access.
        require(index in (0, 1, 2), 'graphics:display-index')
        descriptor = domain.openGraphicsFD(index, 0)
        try:
            display = socket.socket(fileno=descriptor)
        except BaseException:
            os.close(descriptor)
            raise
        revalidate()
        require(domain.ID() == domain_id and
                configuration_digest(domain.XMLDesc(0)) == configuration_digest(source.domain.XMLDesc(0)),
                'graphics:domain-identity')
    except BaseException:
        if display is not None:
            try:
                display.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            display.close()
        log('display-attach-failed')
        raise
    finally:
        original = sys.exception()
        try:
            connection.close()
        except BaseException:
            if display is not None:
                try:
                    display.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                display.close()
            if original is None:
                raise
            log('graphics-connection-close-failed')
    return display


def read_rfb(peer, count):
    data = bytearray()
    while len(data) < count:
        part = peer.recv(count - len(data))
        require(part, 'graphics:rfb-eof')
        data.extend(part)
    return bytes(data)


def initialize_rfb(peer):
    """Negotiate a shared client on the private, libvirt-attached display."""
    peer.settimeout(5)
    require(read_rfb(peer, 12) == b'RFB 003.008\n', 'graphics:rfb-greeting')
    peer.sendall(b'RFB 003.008\n')
    types = read_rfb(peer, read_rfb(peer, 1)[0])
    require(1 in types, 'graphics:rfb-authentication')
    peer.sendall(b'\x01')
    require(read_rfb(peer, 4) == b'\0' * 4, 'graphics:rfb-authentication')
    peer.sendall(b'\x01')
    header = read_rfb(peer, 24)
    length, = struct.unpack('>I', header[20:24])
    require(length < 4096, 'graphics:rfb-name-size')
    read_rfb(peer, length)


def send_vnc_key(lease, key):
    """Send one nonprinting key over the same guarded display as generalhw."""
    keys = {'up': 0xff52, 'return': 0xff0d, 'shift': 0xffe1, 'super': 0xffeb}
    require(key in keys, 'graphics:unsupported-key')
    adapter = Adapter(lease, running=True, maintenance=True)
    try:
        display = adapter.request('graphics', adapter.run)
        initialize_rfb(display)
        adapter.revalidate()
        display.sendall(struct.pack('>BBHI', 4, 1, 0, keys[key]))
        time.sleep(0.1)
        display.sendall(struct.pack('>BBHI', 4, 0, 0, keys[key]))
        adapter.revalidate()
    finally:
        adapter.close_display()


class Adapter:
    """Accept one generalhw off/on/off attempt; restore at its final off callback."""

    def __init__(self, lease, *, running=False, maintenance=False):
        require(type(maintenance) is bool and (not maintenance or running),
                'graphics:maintenance-binding')
        require(lease.fd is not None and lease.state['phase'] == ('running' if running else 'isolated') and
                lease.view.run == lease.state['run'] and
                lease.view.graphics_type == 'vnc', 'graphics:unprepared-lease')
        lease.guard(off=not running)
        self.lease = lease
        self.run = lease.state['run']
        self.phase = 'running' if running else 'initial'
        self.events = []
        self.display = None
        self.serial = None
        self.maintenance = maintenance
        self.before_restore = None

    @property
    def observer(self):
        return self.lease.watch

    def revalidate(self):
        try:
            require(self.lease.fd is not None and self.lease.state['run'] == self.run,
                    'graphics:expired-lease')
            if self.phase == 'stopped' and self.lease.view.run is None:
                require(self.lease.restored_by_callback and
                        self.lease.state['phase'] == 'cleanup-requested',
                        'graphics:expired-lease')
                self.lease.guard(off=True)
            else:
                require(self.lease.view.run == self.run, 'graphics:expired-lease')
                self.lease.guard()
        except BaseException:
            try:
                self.close_serial()
            finally:
                self.close_display()
                self.lease.close_watch()
            raise

    def close_serial(self):
        if self.serial is not None:
            self.serial.close()

    def close_display(self):
        if self.display is not None:
            display, self.display = self.display, None
            try:
                # Revoke SCM_RIGHTS duplicates held by the owned bridge too.
                try:
                    display.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            finally:
                display.close()
            log('display-closed')

    def close_observer(self):
        # Worker/console cleanup does not release the enclosing VM lease.
        # Its read-only feed also covers between-case audits and restoration.
        if self.lease.fd is None:
            self.lease.close_watch()

    def open_display(self):
        from e2e_watch import graphics_index
        self.revalidate()
        index = graphics_index(self.lease.source, 'vnc')
        return open_display(self.lease.source, self.lease.view.domain_id, self.revalidate, index=index)

    def request(self, action, run):
        require(run == self.run, 'graphics:wrong-run')
        require(action in ('on', 'off', 'status', 'graphics'), 'graphics:unknown-action')
        self.revalidate()
        if self.maintenance and action in ('on', 'off'):
            # A diagnostic worker attaches to an already owned running scene.
            # Backend power callbacks only attach/detach its display; the
            # maintenance owner alone may stop/restore this guest later.
            require(self.phase == 'running' and not self.lease.view.snapshot()[1],
                    'graphics:not-running')
            self.close_display()
            self.events.append('maintenance-' + action)
            return 'ok'
        if action == 'status':
            state = 'off' if self.lease.view.snapshot()[1] else 'on'
            self.events.append('status-' + state)
            log('status-' + state)
            return state
        if action == 'off':
            # generalhw begins with an off-state assertion before power-on.
            # Preserve the prepared pipes until the running guest is restored.
            if self.phase not in ('initial', 'ready'):
                self.close_serial()
            self.close_display()
            # Initial poweroff is an asserted, guarded off state. Subsequent
            # poweroff stops only the instance the lease recorded at start.
            if self.phase in ('initial', 'ready'):
                self.lease.guard(off=True)
                self.phase = 'ready'
                self.events.append('initial-off')
            elif self.phase == 'stopped':
                self.lease.guard(off=True)
                self.events.append('poweroff')
            else:
                if self.before_restore is not None:
                    self.before_restore()
                self.lease.stop_by_restore()
                self.close_observer()
                self.phase = 'stopped'
                self.events.append('poweroff')
            log('poweroff-complete')
            return 'ok'
        if action == 'on':
            require(self.phase == 'ready', 'graphics:unexpected-poweron')
            # Mark first: a failed start must never permit a second create.
            self.phase = 'starting'
            self.lease.start()
            # Lease.start attaches the shared observer before any input.
            self.phase = 'running'
            self.events.append('poweron')
            log('poweron-complete')
            return 'ok'
        require(self.phase == 'running' and not self.lease.view.snapshot()[1],
                'graphics:not-running')
        self.close_display()
        display = self.open_display()
        self.display = display
        # Recheck after acquiring the FD; do not return a replaced endpoint.
        self.revalidate()
        log('display-opened')
        return display


class CallbackServer:
    """Bounded root-only local RPC; service from the lease owner's thread.

    The caller creates a fresh private directory. No path cleanup is inferred:
    the controller retains the directory as private evidence after closing.
    A worker receives only the socket path/run and public lifecycle verbs; it
    never opens its own libvirt connection or reads the lease journal.
    """

    def __init__(self, adapter, directory):
        require(os.geteuid() == 0, 'graphics:root-required')
        self.adapter = adapter
        self.directory = Path(directory)
        metadata = self.directory.lstat()
        require(stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 0 and
                stat.S_IMODE(metadata.st_mode) == 0o700,
                'graphics:private-directory')
        require(self.directory.resolve() == self.directory,
                'graphics:directory-symlink')
        self.identity = (metadata.st_dev, metadata.st_ino)
        # AF_UNIX paths are limited to 107 bytes. Keep only the socket in a
        # short runtime directory; evidence and payloads stay on disk.
        import tempfile
        from tools import test_retention
        from tools.test_storage import runtime_allocation
        runtime = Path(runtime_allocation(tempfile.mkdtemp, prefix='onpc-rpc-'))
        info = runtime.stat()
        self.runtime_record = dict(path=str(runtime), device=info.st_dev,
                                   inode=info.st_ino, mode=0o700)
        self.path = runtime / 'generalhw.sock'
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        try:
            self.listener.bind(str(self.path))
            self.path.chmod(0o600)
            self.listener.listen(1)
            self.listener.settimeout(0.25)
        except BaseException:
            self.listener.close()
            test_retention.remove(self.runtime_record)
            raise

    def serve_once(self):
        """Also revoke the display on idle ownership loss; never spawn a thread."""
        try:
            metadata = self.directory.lstat()
            require((metadata.st_dev, metadata.st_ino) == self.identity and
                    stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 0 and
                    stat.S_IMODE(metadata.st_mode) == 0o700 and
                    self.directory.resolve() == self.directory,
                    'graphics:directory-changed')
            self.adapter.revalidate()
        except BaseException:
            self.adapter.close_display()
            raise
        try:
            peer, _ = self.listener.accept()
        except TimeoutError:
            return False
        with peer:
            peer.settimeout(2)
            try:
                _, uid, _ = struct.unpack('3i', peer.getsockopt(
                    socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')))
                require(uid == 0, 'graphics:callback-peer')
                packet, _, flags, _ = peer.recvmsg(128)
                require(not flags & socket.MSG_TRUNC, 'graphics:oversize-request')
                match = re.fullmatch(rb'([a-z]+) ([0-9a-f]{32})\n', packet)
                require(match is not None, 'graphics:invalid-request')
                action, run = (value.decode('ascii') for value in match.groups())
                result = self.adapter.request(action, run)
                if isinstance(result, socket.socket):
                    peer.sendmsg([b'ok\n'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS,
                                             array.array('i', [result.fileno()]))])
                else:
                    peer.sendall((result + '\n').encode('ascii'))
                return True
            except BaseException:
                self.adapter.close_display()
                log('callback-failed')
                try:
                    peer.sendall(b'failed\n')
                except OSError:
                    pass
                raise

    def close(self):
        try:
            self.adapter.close_serial()
        finally:
            try:
                self.adapter.close_display()
            finally:
                try:
                    self.adapter.close_observer()
                finally:
                    self.listener.close()
                    from tools.test_retention import remove
                    remove(self.runtime_record)


def callback(path, run, action):
    """Public generalhw power/status script protocol, with a bounded reply."""
    require(action in ('on', 'off', 'status') and
            re.fullmatch(r'[0-9a-f]{32}', run) is not None,
            'graphics:invalid-callback')
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
        # The controller owns the bounded restore and off-state verification.
        # Online snapshot restoration may spend 300s on DHCP discovery and
        # another 330s on authenticated SSH readiness before power-on replies.
        # Keep this below the ordinary worker's total 1200s deadline.
        peer.settimeout(900)
        peer.connect(str(path))
        peer.sendall(f'{action} {run}\n'.encode('ascii'))
        result = peer.recv(16)
    require(result in ((b'on\n', b'off\n') if action == 'status' else (b'ok\n',)),
            'graphics:callback-refused')
    return 1 if result == b'on\n' else 0


def lifecycle_variables(path, run):
    """Public generalhw command variables; that backend splits args on spaces."""
    script = Path(__file__).resolve()
    require(Path(path).is_absolute() and
            # Debian source directories include '+' and '~' in their versions.
            # Both remain literal arguments in generalhw's space-split protocol.
            all(re.fullmatch(r'/[A-Za-z0-9_./+~-]+', str(item)) for item in (script, path)) and
            re.fullmatch(r'[0-9a-f]{32}', run) is not None,
            'graphics:invalid-command-arguments')
    import vm_config
    vm = vm_config.selected()
    variables = {'GENERAL_HW_CMD_DIR': '/usr/bin'}
    for name, action in (('POWERON', 'on'), ('POWEROFF', 'off'), ('IS_SHUTDOWN', 'status')):
        variables[f'GENERAL_HW_{name}_CMD'] = 'python3'
        variables[f'GENERAL_HW_{name}_ARGS'] = (
            f'-B {script} --vm {vm.name} --socket {path} --run {run} {action}')
    return variables


def main(argv=None):
    import vm_config
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vm', required=True)
    parser.add_argument('--socket', type=Path, required=True)
    parser.add_argument('--run', required=True)
    parser.add_argument('action', choices=('on', 'off', 'status'))
    args = vm_config.parse_vm_arguments(parser, argv, single=True)
    try:
        vm_config.select(args.vm)
        return callback(args.socket, args.run, args.action)
    except (Exception, KeyboardInterrupt):
        log('callback-failed')
        return 2


if __name__ == '__main__':
    sys.exit(main())
