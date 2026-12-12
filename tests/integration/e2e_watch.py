"""Lease-owned display collector. It never owns or launches a viewer window."""

import array
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import uuid
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
from e2e_watch_protocol import BASE, require
import watch_control

ROOT = Path(__file__).resolve().parents[2]


def checkout_metadata():
    from test_storage import watch_root
    root = watch_root(ROOT)
    value = dict(checkout=str(root))
    if root != ROOT:
        from vm_config import current_branch, selected
        value.update(vm_id=selected().id, branch=current_branch())
    return value


def configuration_digest(xml):
    """Bind live configuration without mistaking runtime reports for edits.

    currentMemory's numeric value changes during boot. Keep its attributes,
    configured maximum memory, device identities and ownership metadata bound.
    Carrier state can change during guarded online-snapshot DHCP renewal; it
    does not change the interface's network, MAC, model or display authority.
    Virtio channel state reports whether the guest agent has connected, rather
    than a configuration change. Keep the channel's type/name/address bound.
    """
    root = ET.fromstring(xml)
    reports = root.findall('currentMemory')
    require(len(reports) <= 1, 'session-memory-report')
    for report in reports:
        require(len(report) == 0 and re.fullmatch('[0-9]+', report.text or ''),
                'session-memory-report')
        report.text = 'runtime'
    for interface in root.findall('devices/interface'):
        if interface.get('type') == 'network':
            source = interface.find('source')
            if source is not None:
                # Libvirt allocates a runtime network-port UUID on reconnect.
                # The network, bridge, portgroup and NIC identity stay bound.
                source.attrib.pop('portid', None)
        links = interface.findall('link')
        require(len(links) <= 1, 'session-network-link')
        for link in links:
            require(set(link.attrib) == {'state'} and link.get('state') in ('up', 'down')
                    and len(link) == 0 and not (link.text or '').strip(),
                    'session-network-link')
            interface.remove(link)
    for target in root.findall('devices/channel/target'):
        if target.get('type') == 'virtio':
            state = target.attrib.pop('state', None)
            require(state is None or state in ('connected', 'disconnected'),
                    'session-channel-state')
    return hashlib.sha256(ET.tostring(root)).hexdigest()


def display_endpoint(root):
    """One private copied-display endpoint for all guarded boot paths."""
    devices = root.find('devices')
    require(devices is not None, 'display-devices')
    displays = devices.findall('graphics')
    types = [display.get('type') for display in displays]
    consoles = types[:-1] if types and types[-1] == 'dbus' else types
    require(consoles in (['vnc'], ['spice'], ['spice', 'vnc']), 'display-layout')
    if types[-1] == 'dbus':
        observer = displays[-1]
        require(observer.attrib == {'type': 'dbus', 'p2p': 'yes'}
                and len(observer) == 1 and observer[0].tag == 'gl'
                and observer[0].attrib == {'enable': 'no'}, 'display-endpoint')
    else:
        observer = ET.SubElement(devices, 'graphics', type='dbus', p2p='yes')
        ET.SubElement(observer, 'gl', enable='no')
    # QEMU cannot combine this CPU-copy display with a SPICE GL context.
    # Baseline preparation keeps the existing primary display, so normalize it
    # here just as isolated test configurations already disable acceleration.
    for gl in displays[0].findall('gl'):
        gl.attrib.clear()
        gl.set('enable', 'no')
    for acceleration in devices.findall('video/model/acceleration'):
        acceleration.set('accel3d', 'no')


def graphics_index(source, kind):
    """Resolve one protocol in the already guarded domain, never a fixed index."""
    displays = ET.fromstring(source.domain.XMLDesc(0)).findall('devices/graphics')
    matches = [index for index, display in enumerate(displays) if display.get('type') == kind]
    require(len(matches) == 1, 'display-protocol')
    return matches[0]


class DisplayAdapter:
    """An attested display owner, with no VM input or lifecycle methods."""

    def __init__(self, source, domain_id, revalidate, run, *, lease=None):
        self.source, self.domain_id, self.revalidate = source, domain_id, revalidate
        self.run, self.lease = run, lease

    def open_display(self):
        from graphical_lease import open_display
        self.revalidate()
        index = graphics_index(self.source, 'dbus')
        return open_display(self.source, self.domain_id, self.revalidate, index=index)


class ProgressPublication:
    """Publish changed controller progress independently of the VM feeds."""

    def __init__(self, progress):
        self.progress = progress
        self.path = None
        self.owner = None
        self.previous = None
        self.publish_lock = threading.Lock()
        uid = os.environ.get('PKEXEC_UID', '')
        if os.geteuid() != 0 or not uid.isdecimal() or int(uid) <= 0:
            return
        try:
            directory = BASE / str(int(uid))
            for parent in (BASE, directory):
                try:
                    parent.mkdir(mode=0o755)
                    parent.chmod(0o755)
                except FileExistsError:
                    pass
                info = parent.lstat()
                require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0
                        and stat.S_IMODE(info.st_mode) == 0o755
                        and parent.resolve() == parent, 'registry-owner')
            from vm_config import selected
            vm = selected().name
            self.path = directory / ('progress-' + vm.encode('ascii').hex() + '.json')
            self.registration = dict(vm=vm, **checkout_metadata())
            from vm_run_times import descriptions
            try:
                self.descriptions = descriptions(ROOT)
            except (OSError, ValueError, KeyError, TypeError):
                self.descriptions = {}
            self.publish()
            self.progress.publish_progress = self.publish
        except Exception:
            log('progress-disabled')

    def publish(self, *, operation_only=False):
        """Replace the bounded publication only when controller text changes."""
        from e2e_watch_protocol import progress_packet
        try:
            include_operation = watch_control.enabled('ssh')
        except (OSError, ValueError):
            include_operation = False
        if operation_only and not include_operation:
            return
        with self.publish_lock:
            if self.path is None:
                return
            stream = None
            try:
                progress = self.progress.snapshot(display=True, worker=False)
                if progress and not include_operation:
                    progress['operation'] = ''
                    progress.pop('operation_started_ns', None)
                comparable = {key: value for key, value in progress.items()
                              if key != 'operation_started_ns'}
                if comparable == self.previous:
                    return
                description = ''
                if progress:
                    case_id = progress['case_id']
                    identifier = int(case_id) if case_id.isdecimal() else case_id
                    metadata = self.descriptions.get((self.progress.suite, identifier), {})
                    description = ' '.join(metadata.get('summary', '').split())
                    description = description.encode()[:1024].decode(errors='ignore')
                value = dict(self.registration, updated_ns=time.monotonic_ns(), lock_owned=True,
                    progress=json.loads(progress_packet(progress)), description=description,
                    suite=self.progress.suite)
                temporary = self.path.with_name(uuid.uuid4().hex + '.progress')
                fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                stream = os.fdopen(fd, 'w')
                # An exclusive POSIX lock requires write permission on this inode.
                fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                json.dump(value, stream, ensure_ascii=False, separators=(',', ':'))
                stream.flush()
                os.fchmod(fd, 0o644)
                temporary.replace(self.path)
                if self.owner is not None:
                    self.owner.close()
                self.owner, stream = stream, None
                self.previous = comparable
            except Exception:
                log('progress-disabled')
            finally:
                if stream is not None:
                    stream.close()
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        pass

    def close(self):
        if self.progress.publish_progress == self.publish:
            self.progress.publish_progress = None
        with self.publish_lock:
            self.path = None
            if self.owner is not None:
                self.owner.close()
                self.owner = None


def log(event):
    print('e2e-watch: [' + event + ']', file=sys.stderr, flush=True)


class Publication:
    """Root-owned registry and socket; only the invoking user receives frames."""

    def __init__(self, uid, run, *, registry='current.json'):
        require(os.geteuid() == 0 and type(uid) is int and uid > 0
                and re.fullmatch('[0-9a-f]{32}', run), 'publication-context')
        self.run = run
        self.directory = BASE / str(uid)
        for directory in (BASE, self.directory):
            try:
                directory.mkdir(mode=0o755)
                directory.chmod(0o755)
            except FileExistsError:
                pass
            info = directory.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0
                    and stat.S_IMODE(info.st_mode) == 0o755
                    and directory.resolve() == directory, 'registry-owner')
        self.path = self.directory / (run + '.sock')
        require(registry in ('current.json', 'activity.json'), 'publication-registry')
        from vm_config import selected
        self.vm_name = selected().name
        self.metadata = dict(run=self.run, vm=self.vm_name, **checkout_metadata())
        # Each command publisher retains its own registration. Parallel child
        # transports must never steal or remove another controller's feed.
        self.current = self.directory / (f'activity-{run}.json' if registry == 'activity.json' else
                                        'current-' + self.vm_name.encode('ascii').hex() + '.json')
        self.frames = registry == 'current.json'
        self.previous = None
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        try:
            self.server.bind(str(self.path))
            self.identity = self.path.lstat().st_ino
            self.path.chmod(0o666)
            self.server.listen(8)
        except BaseException:
            self.server.close()
            raise

    @contextmanager
    def registry_lock(self):
        """Serialize frame handoff and retirement, never VM or socket work."""
        if not self.frames:
            yield
            return
        fd = os.open(self.directory / 'publication.lock',
                     os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_uid == 0
                    and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1,
                    'publication-lock')
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield

    def previous_registration(self):
        """Remember the detached collector that this finite observer replaces."""
        try:
            fd = os.open(self.current, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(fd)
                require(stat.S_ISREG(info.st_mode) and info.st_uid == 0
                        and not info.st_mode & 0o022 and info.st_nlink == 1
                        and info.st_size <= 8192, 'publication-registration')
                value = json.loads(stream.read(8193))
            if (not isinstance(value, dict) or value.get('vm') != self.vm_name
                    or not isinstance(value.get('run'), str)
                    or re.fullmatch('[0-9a-f]{32}', value['run']) is None):
                return None
            if value['run'] == self.run:
                return self.previous
            path = self.directory / (value['run'] + '.sock')
            info = path.lstat()
            require(stat.S_ISSOCK(info.st_mode) and info.st_uid == 0, 'publication-socket')
            return value, path, (info.st_dev, info.st_ino)
        except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
            return None

    def write_registration(self, value):
        temporary = self.directory / (self.run + '.json')
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream)
            os.fchmod(stream.fileno(), 0o644)
        temporary.replace(self.current)

    def publish(self):
        with self.registry_lock():
            if self.frames:
                self.previous = self.previous_registration()
            self.write_registration(self.metadata)

    def close(self):
        self.server.close()
        try:
            if self.path.lstat().st_ino == self.identity:
                self.path.unlink()
        except FileNotFoundError:
            pass
        with self.registry_lock():
            try:
                if json.loads(self.current.read_text()) != self.metadata:
                    return
                if self.previous is not None:
                    value, path, identity = self.previous
                    try:
                        info = path.lstat()
                    except FileNotFoundError:
                        pass
                    else:
                        if stat.S_ISSOCK(info.st_mode) and (info.st_dev, info.st_ino) == identity:
                            self.write_registration(value)
                            return
                self.current.unlink()
            except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
                pass


class Observer:
    """Independent watchdog revokes only the collector's owned QEMU sockets.

    The user only receives shared memory. No viewer socket, process or window
    is involved in VM lifetime or cleanup. A stalled collector is disconnected
    after three seconds, including while the controller waits on guest work.
    """

    def __init__(self, display, uid, run, *, progress=None, memory_source=None):
        self.display = display
        self.progress = progress
        self.memory_source = memory_source
        self.lease_locked = True
        self.child = self.pidfd = self.publication = self.thread = None
        self.control = self.listener = None
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.display_ready = threading.Event()
        self.finished = threading.Event()
        self.cleanup_error = None
        remote_control = remote_listener = None
        try:
            self.publication = Publication(uid, run)
            self.control, remote_control = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            self.listener, remote_listener = socket.socketpair()
            descriptors = [remote_control.fileno(), display.fileno() if display is not None else -1, self.listener.fileno(),
                           remote_listener.fileno(), self.publication.server.fileno()]
            command = ['/usr/bin/python3', '-B', str(Path(__file__).with_name('e2e_watch_collector.py'))]
            for name, fd in zip(('control', 'display', 'listener', 'remote', 'server'), descriptors):
                command.extend(['--' + name, str(fd)])
            command.extend(['--uid', str(uid), '--run', run])
            self.child = subprocess.Popen(command, pass_fds=tuple(fd for fd in descriptors if fd >= 0),
                stdin=subprocess.DEVNULL, env={'PATH': '/usr/bin:/bin', 'HOME': '/root', 'LANG': 'C.UTF-8',
                                             'PKEXEC_UID': str(uid),
                                             **watch_control.environment()})
            self.pidfd = os.pidfd_open(self.child.pid)
            self.control.sendall(b'start')
            self.control.settimeout(.25)
            self.thread = threading.Thread(target=self._monitor, name='e2e-watch', daemon=True)
            self.thread.start()
        except BaseException:
            self._reap()
            raise
        finally:
            for peer in (remote_control, remote_listener):
                if peer is not None:
                    peer.close()

    def _monitor(self):
        deadline = time.monotonic() + 5
        last_progress = None
        last_locked = None
        next_memory = 0
        try:
            while not self.stop.is_set():
                try:
                    message, controls, flags, _ = self.control.recvmsg(
                        16, socket.CMSG_SPACE(16), socket.MSG_CMSG_CLOEXEC)
                    descriptors = array.array('i')
                    try:
                        for level, kind, data in controls:
                            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                                descriptors.frombytes(data[:len(data) - len(data) % descriptors.itemsize])
                        require(not flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC), 'collector-message')
                        if message == b'listener':
                            require(len(descriptors) == 1, 'collector-listener')
                            listener = socket.socket(fileno=descriptors.pop())
                            if self.listener is not None:
                                self.listener.close()
                            self.listener = listener
                        else:
                            require(not descriptors, 'collector-descriptor')
                    finally:
                        for fd in descriptors:
                            os.close(fd)
                except TimeoutError:
                    message = None
                if message in (b'ready', b'beat'):
                    deadline = time.monotonic() + 3
                    if message == b'ready':
                        self.publication.publish()
                        self.ready.set()
                        log('available')
                elif message == b'attached':
                    self.display_ready.set()
                elif message == b'':
                    break
                if (watch_control.enabled('ssh') and self.memory_source is not None
                        and time.monotonic() >= next_memory):
                    next_memory = time.monotonic() + 1
                    memory = None
                    try:
                        import libvirt
                        domain = self.memory_source()
                        instance = domain.ID()
                        if instance >= 0:
                            # Never wait behind snapshot or other domain jobs.
                            reports = domain.connect().domainListGetStats([domain],
                                libvirt.VIR_DOMAIN_STATS_BALLOON,
                                libvirt.VIR_CONNECT_GET_ALL_DOMAINS_STATS_NOWAIT)
                            stats = reports[0][1] if reports else {}
                            maximum, rss = stats.get('balloon.maximum'), stats.get('balloon.rss')
                            if (type(rss) is int and rss >= 0 and type(maximum) is int
                                    and maximum > 0 and domain.ID() == instance):
                                memory = dict(rss_kib=rss, maximum_kib=maximum,
                                              instance=instance, sample_ns=time.monotonic_ns())
                    except Exception:
                        pass  # Missing memory statistics must never disable viewing.
                    try:
                        self.control.send(json.dumps({'memory': memory}).encode(), socket.MSG_DONTWAIT)
                    except BlockingIOError:
                        pass
                if self.lease_locked != last_locked:
                    try:
                        self.control.send(b'lease-locked' if self.lease_locked else b'lease-unlocked',
                                          socket.MSG_DONTWAIT)
                        last_locked = self.lease_locked
                    except BlockingIOError:
                        pass
                if not watch_control.enabled('ssh'):
                    last_progress = None  # Restore cleared metadata on live enable.
                elif self.progress is not None:
                    progress = self.progress.snapshot()
                    if progress != last_progress:
                        from e2e_watch_protocol import progress_packet
                        try:
                            self.control.send(progress_packet(progress), socket.MSG_DONTWAIT)
                            last_progress = progress
                        except BlockingIOError:
                            pass  # Coalesce updates; never block scenario execution.
                if time.monotonic() > deadline:
                    log('collector-timeout')
                    break
        except Exception:
            log('collector-unavailable')
        finally:
            try:
                self._reap()
            except Exception as error:
                self.cleanup_error = error
                log('collector-cleanup-failed')
            finally:
                self.finished.set()

    def attach_display(self, display):
        """Replace only the guarded QEMU endpoint, retaining the published feed."""
        try:
            require(not self.finished.is_set(), 'collector-unavailable')
            self.display_ready.clear()
            self.control.sendmsg([b'display'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS,
                                  array.array('i', [display.fileno()]))])
            require(self.display_ready.wait(6) and not self.finished.is_set(),
                    'collector-attachment-failed')
        finally:
            # The collector owns the received descriptor. Do not shut it down.
            display.close()

    def _reap(self):
        # Shutdown affects all duplicates, including an unresponsive child.
        # These sockets belong solely to D-Bus, never the automation VNC stream.
        for name in ('display', 'listener', 'control'):
            peer = getattr(self, name)
            if peer is not None:
                try:
                    peer.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                peer.close()
                setattr(self, name, None)
        if self.child is not None:
            try:
                self.child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                require(self.pidfd is not None, 'unrecorded-collector')
                try:
                    signal.pidfd_send_signal(self.pidfd, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.child.wait(timeout=2)
            self.child = None
        if self.pidfd is not None:
            os.close(self.pidfd)
            self.pidfd = None
        if self.publication is not None:
            self.publication.close()
            self.publication = None

    def close(self):
        self.stop.set()
        if self.thread is not None:
            self.thread.join(timeout=6)
            require(not self.thread.is_alive(), 'collector-cleanup-timeout')
            if self.cleanup_error is not None:
                # Preserve the pinned identity after an incomplete reap and
                # retry only that cleanup at the owning adapter boundary.
                self._reap()
                self.cleanup_error = None
        else:
            self._reap()


def start(adapter):
    """Optional feed failure disables viewing; never starts a user window."""
    uid = os.environ.get('PKEXEC_UID', '')
    if not uid.isdecimal() or int(uid) <= 0:
        return None
    observer = None
    try:
        if getattr(adapter.lease, 'watch_detached', False) is True:
            from vm_watch_session import Session
            return Session(adapter, int(uid))
        observer = Observer(adapter.open_display(), int(uid), adapter.run,
                            progress=getattr(adapter.lease, 'watch_progress', None),
                            memory_source=lambda: adapter.lease.source.domain)
        if not observer.ready.wait(6) or observer.finished.is_set():
            observer.close()
            log('disabled')
            return None
        return observer
    except Exception:
        if observer is not None:
            observer.close()
        log('disabled')
        return None
    except BaseException:
        if observer is not None:
            observer.close()
        raise


def attach(lease):
    """Reuse the lease feed across guarded starts and snapshot restores."""
    adapter = DisplayAdapter(lease.source, lease.view.domain_id,
                             lease.guard, lease.state['run'], lease=lease)
    if lease.watch_detached:
        lease.close_watch()
        lease.watch = start(adapter)
    else:
        attach_display(lease, adapter)


class BorrowedObserver:
    """A nested stage may attach displays, but cannot close the outer feed."""

    def __init__(self, observer):
        self.observer = observer
        self.previous_progress = observer.progress

    def __getattr__(self, name):
        return getattr(self.observer, name)

    @property
    def progress(self):
        return self.observer.progress

    @progress.setter
    def progress(self, value):
        self.observer.progress = value

    def close(self):
        self.observer.progress = self.previous_progress


def begin(lease):
    """Publish one connected feed for the entire exclusive VM lease."""
    uid = os.environ.get('PKEXEC_UID', '')
    if os.geteuid() != 0 or not uid.isdecimal() or int(uid) <= 0:
        return
    from prepare_baseline import controller_watch
    enclosing = controller_watch()
    if enclosing is not None:
        lease.watch = BorrowedObserver(enclosing)
        return
    observer = None
    try:
        observer = Observer(None, int(uid), uuid.uuid4().hex,
                            progress=getattr(lease, 'watch_progress', None),
                            memory_source=lambda: lease.source.domain)
        require(observer.ready.wait(6) and not observer.finished.is_set(), 'collector-unavailable')
        lease.watch = observer
    except Exception:
        if observer is not None:
            observer.close()
        log('disabled')
    except BaseException:
        if observer is not None:
            observer.close()
        raise


def attach_display(lease, adapter):
    observer = getattr(lease, 'watch', None)
    if observer is not None and observer.finished.is_set():
        observer.close()
        lease.watch = None
    if getattr(lease, 'watch', None) is None:
        begin(lease)
    if lease.watch is not None:
        lease.watch.progress = getattr(lease, 'watch_progress', None)
        observer = lease.watch
        try:
            observer.attach_display(adapter.open_display())
        except Exception:
            observer.close()
            lease.watch = None
            log('disabled')
        except BaseException:
            observer.close()
            lease.watch = None
            raise
