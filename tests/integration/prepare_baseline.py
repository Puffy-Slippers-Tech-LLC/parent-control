
#!/usr/bin/python3
"""Create a reusable internal baseline snapshot of the configured test VM.

Only main() selects real resources. Injectable adapters are for host-safe tests.
The journal binds the named libvirt snapshot to the inspected guest. Explicit
preparation selects either the restored baseline or the powered-off current guest.
Internal verification callers continue to preserve accepted baselines.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from contextvars import ContextVar
import fcntl
from functools import partial
import hashlib
import importlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

# Direct root invocation must also leave checkout imports free of root-owned caches.
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    # Guest adapters import this module for the shared error type. Keep one
    # module instance when the installed dispatcher executes this file directly.
    sys.modules['prepare_baseline'] = sys.modules[__name__]

import prepare_vm as guest_contract
from watch_activity import observed
from baseline_messages import SNAPSHOT, help_message, mode_message
from tests.fixtures.native_trust import ForeignTrustMetadataError
from tools import host_disk


URI = guest_contract.vm_config.URI
DOMAIN = guest_contract.VM.name if guest_contract.VM else None
ANCHOR = guest_contract.VM.disk_anchor if guest_contract.VM else None
BASELINES = guest_contract.VM.baseline_directory if guest_contract.VM else None
# Shared by snapshot creation, validation, VM runners, messages and test fixtures.
# Retained baselines keep their original internal QCOW2 snapshot identity.
PREVIOUS_SNAPSHOT = "oh-no-parent-control-baseline"
SNAPSHOT_NAMES = (SNAPSHOT, 'onpc-baseline', PREVIOUS_SNAPSHOT)
PHASES = ("validation", "shutdown-requested", "source-off", "snapshot-requested", "finalized")
_controller = ContextVar('preparation_controller', default=None)
_pool_descriptors = {}
_event_dispatch = None
_event_dispatch_lock = threading.Lock()


def start_event_dispatch(api):
    """Keep one process-lifetime event pump across in-process VM stages."""
    global _event_dispatch
    with _event_dispatch_lock:
        if _event_dispatch is not None and _event_dispatch[0] == os.getpid():
            require(_event_dispatch[1] is api and _event_dispatch[2].is_alive(),
                    'connection:event-loop-unavailable')
            return
        api.virEventRegisterDefaultImpl()
        def dispatch_events():
            while True:
                try:
                    api.virEventRunDefaultImpl()
                except Exception:
                    log('connection:event-loop-failed')
                    return
        thread = threading.Thread(target=dispatch_events, name='libvirt-events', daemon=True)
        thread.start()
        _event_dispatch = (os.getpid(), api, thread)


@contextmanager
def controller_scope(path, fd, *, watch=None):
    """Let trusted in-process stages borrow the enclosing exclusive lease.

    Duplicates share the same flock open-file description. Closing a stage's
    descriptor cannot release the enclosing controller's lock. No environment
    variable or caller-supplied descriptor can establish this authority.
    """
    token = _controller.set((Path(path), fd, os.getpid(), watch))
    try:
        yield
    finally:
        _controller.reset(token)


def open_controller_lock(path, *, vm_uuid=None, compute=True):
    held = _controller.get()
    if held is not None and held[0] == Path(path) and held[2] == os.getpid():
        owning = _pool_descriptors.get(held[1])
        require(owning is None or vm_uuid is None or owning[3] == vm_uuid,
                'guard:controller-vm-changed')
        info = identity(path, private=True, mode=0o600)
        opened = os.fstat(held[1])
        require((opened.st_dev, opened.st_ino) == (info['device'], info['inode']),
                'guard:controller-lock-changed')
        return os.dup(held[1])
    require(not any(item[1:3] == (os.getpid(), threading.get_ident())
                    for item in _pool_descriptors.values()),
            'state:busy-controller; nested stages must borrow controller_scope')
    from vm_pool import acquire
    pool = acquire(vm_uuid, compute=compute)
    fd = None
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        identity(path, private=True, mode=0o600)
        # Same-reservation subprocesses still serialize their actual mutations.
        # Trusted nested in-process stages borrowed the enclosing description above.
        fcntl.flock(fd, fcntl.LOCK_EX)
        _pool_descriptors[fd] = (pool, os.getpid(), threading.get_ident(), vm_uuid)
        return fd
    except BaseException:
        if fd is not None:
            os.close(fd)
        from vm_pool import release
        release(pool)
        raise


def close_controller_lock(fd):
    owned = _pool_descriptors.pop(fd, None)
    try:
        os.close(fd)
    finally:
        if owned is not None:
            from vm_pool import release
            release(owned[0])


def controller_descriptors(fd, compatibility=None):
    """An explicitly spawned command retains both checkout and operation."""
    owner = _pool_descriptors.get(fd)
    held = _controller.get()
    if owner is None and held is not None and held[2] == os.getpid():
        owner = _pool_descriptors.get(held[1])
    from vm_pool import compute_descriptors
    return (*tuple(value for value in (fd, compatibility, owner[0] if owner else None)
                   if value is not None), *(compute_descriptors(owner[0]) if owner else ()))


def bind_controller(commands, fd, compatibility):
    """Both command adapters retain exactly the enclosing controller's leases."""
    commands.lock_fd = fd
    commands.compatibility_fd = compatibility
    commands.controller_fds = controller_descriptors(fd, compatibility) if fd is not None else ()


def controller_watch():
    held = _controller.get()
    return held[3] if held is not None and held[2] == os.getpid() else None


class CaptureError(RuntimeError):
    """Category-only errors deliberately exclude command output and guest data."""


class MissingAutoBaseline(CaptureError):
    """Auto preparation needs a baseline created in manual mode first."""


def require(condition, category):
    if not condition:
        raise CaptureError(category)


def log(stage, *, failure=False):
    from watch_activity import event
    event(stage)
    message = f"prepare-vm: [{stage}]"
    print('\033[31m' + message + '\033[0m' if failure else message,
          file=sys.stderr, flush=True)


def confirm_preparation(mode, existing, *, assume_yes=False):
    if assume_yes:
        return True
    detected = ' Existing baseline detected.' if existing else ''
    print('\033[31mWARNING:' + detected + '\n' + mode_message(mode) + '\033[0m', flush=True)
    while True:
        try:
            answer = input('Proceed (y/n)? ').strip().lower()
        except EOFError:
            return False
        if answer in ('y', 'n'):
            return answer == 'y'
        print('Please enter y to proceed or n to exit.', flush=True)


def canonical(path):
    path = Path(path)
    require(path.is_absolute() and path == path.resolve(strict=True), "guard:path")
    for part in (path, *path.parents):
        require(not part.is_symlink(), "guard:symlink")
    return path


def identity(path, *, private=False, mode=None):
    path = canonical(path)
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "guard:file-type")
    if private:
        require(info.st_uid == os.geteuid() and info.st_gid == os.getegid(), "guard:owner")
    if mode is not None:
        require(stat.S_IMODE(info.st_mode) == mode, "guard:mode")
    return {"path": str(path), "device": info.st_dev, "inode": info.st_ino}


def digest(path):
    """Hash a selected artifact or source file, never a VM image."""
    before = identity(path)
    with open(path, "rb") as stream:
        info = os.fstat(stream.fileno())
        require((info.st_dev, info.st_ino) == (before["device"], before["inode"]), "guard:file-changed")
        result = hashlib.file_digest(stream, "sha256").hexdigest()
        after = os.fstat(stream.fileno())
    require((info.st_size, info.st_mtime_ns, info.st_ctime_ns) ==
            (after.st_size, after.st_mtime_ns, after.st_ctime_ns), "guard:file-changed")
    require(identity(path) == before, "guard:file-changed")
    return result


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def encode(document):
    return (json.dumps(document, sort_keys=True, indent=2) + "\n").encode()


def parse_json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "guard:duplicate-json-key")
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=unique)


def baseline_sha256(state, directory):
    """Keep verified guest provenance stable across disaster inode rebinding.

    Only the exact rebound state attested by a completed restore inherits its
    original logical identity. A later preparation/rename gets its own digest.
    Ordinary source, snapshot and lease checks remain mandatory at the caller.
    """
    current = hashlib.sha256(encode(state)).hexdigest()
    path = directory / 'restore-vms.json'
    if not os.path.lexists(path):
        return current
    identity(path, private=True, mode=0o600)
    record = parse_json(path.read_bytes())
    require(isinstance(record, dict) and record.get('phase') == 'complete',
            'state:interrupted-vm-restore; rerun tools/restorevm for this VM')
    binding = record.get('baseline_identity')
    if binding is None:
        return current
    require(isinstance(binding, dict) and set(binding) == {'original', 'restored'} and
            all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value)
                for value in binding.values()), 'state:restore-baseline-identity')
    if binding['restored'] == current:
        require(record.get('uuid') == state['source']['layout']['uuid'] and
                record.get('directory') == private_baseline_directory(directory),
                'state:restore-baseline-identity')
        return binding['original']
    return current


class Commands:
    """Every signal targets a pidfd for the child just spawned by this object.

    The inherited journal lock survives controller SIGKILL until the child exits.
    A subsequent invocation refuses that lock instead of discovering/signalling
    a process from disk metadata or a /proc scan.
    """

    def __init__(self):
        self.lock_fd = None
        self.compatibility_fd = None

    def run(self, arguments, *, timeout=120):
        from watch_activity import operation
        with operation('Host $ ' + Path(arguments[0]).name, priority=1):
            return self._run(arguments, timeout=timeout)

    def _run(self, arguments, *, timeout):
        with subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,
                              pass_fds=controller_descriptors(self.lock_fd, self.compatibility_fd)) as child:
            pidfd = os.pidfd_open(child.pid)
            try:
                try:
                    output, _ = child.communicate(timeout=timeout)
                except BaseException:
                    # pidfd stays bound to this child even if its PID is reused.
                    try:
                        signal.pidfd_send_signal(pidfd, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        child.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        signal.pidfd_send_signal(pidfd, signal.SIGKILL)
                        child.wait(timeout=10)
                    raise
            finally:
                os.close(pidfd)
        require(child.returncode == 0, "command:failed")
        return output

    def info(self, path, active=False):
        arguments = ["qemu-img", "info", "--output=json", "-f", "qcow2"]
        if active:
            arguments.append("-U")  # Public read-only information option.
        return parse_json(self.run([*arguments, str(path)]))


def domain_layout(xml, expected_uuid):
    require("<!" not in xml, "guard:xml")
    root = ET.fromstring(xml)
    require(root.tag == "domain" and root.get("type") == "kvm", "guard:domain-type")
    require(len(root.findall("name")) == len(root.findall("uuid")) == 1, "guard:xml")
    require(root.findtext("name") == DOMAIN and root.findtext("uuid") == expected_uuid, "guard:domain-identity")
    require(len(root.findall("devices")) == 1, "guard:xml")
    disks = root.findall("devices/disk")
    system_disks = [disk for disk in disks if disk.get("device") == "disk"]
    require(len(system_disks) == 1, "guard:disk-count")
    optical = [disk for disk in disks if disk not in system_disks]
    require(len(optical) <= 1 and all(disk.get("type") == "file" and disk.get("device") == "cdrom" and
                                    disk.find("readonly") is not None and disk.find("source") is None
                                    for disk in optical), "guard:unexpected-device")
    disk = system_disks[0]
    require(disk.get("type") == "file" and disk.get("device") == "disk", "guard:disk-type")
    require(all(disk.find(name) is None for name in
                ("readonly", "shareable", "mirror", "auth", "encryption", "dataStore")), "guard:disk-layout")
    require(len(disk.findall("source")) == len(disk.findall("driver")) == len(disk.findall("target")) == 1,
            "guard:disk-layout")
    source = disk.find("source")
    require(set(source.attrib) <= {"file", "index"} and bool(source.get("file")), "guard:disk-source")
    require(disk.find("driver").get("type") == "qcow2", "guard:disk-format")
    target = disk.find("target").get("dev", "")
    require(re.fullmatch(r"(?:vd|sd)[a-z]+", target), "guard:disk-target")
    require(not root.findall("devices/hostdev"), "guard:host-device")
    # Offline internal disk snapshots do not capture external firmware/TPM state.
    require(root.find("os/nvram") is None and not root.findall("devices/tpm"),
            "guard:external-device-state")
    return {"uuid": expected_uuid, "disk": source.get("file"), "target": target,
            "empty_optical_drive": bool(optical)}


def recorded_layout(layout):
    """Compare only the maintained disk identity fields in durable records."""
    return {key: layout[key] for key in ('uuid', 'disk', 'target', 'empty_optical_drive')
            if key in layout}


def recorded_source(source):
    return dict(source, layout=recorded_layout(source['layout']))


class LibvirtSource:
    def __init__(self, libvirt):
        guest_contract.vm_config.selected()
        self.api = libvirt
        libvirt.virEventRegisterDefaultImpl()
        self.connection = libvirt.open(URI)
        require(self.connection is not None, "guard:connection")
        try:
            require(self.connection.getURI() == URI, "guard:connection")
            self.domain = self.connection.lookupByName(DOMAIN)
            self.uuid = self.domain.UUIDString()
            require(str(uuid.UUID(self.uuid)) == self.uuid, "guard:uuid")
        except BaseException:
            self.connection.close()
            raise

    def snapshot(self):
        require(self.connection.getURI() == URI, "guard:connection")
        domain = self.connection.lookupByName(DOMAIN)
        require(domain.UUIDString() == self.uuid and domain.isPersistent(), "guard:domain-identity")
        require(not domain.hasManagedSaveImage(0), "guard:managed-save")
        state = domain.state()[0]
        # Shutdown and S3 sleep both retain active storage. Only SHUTOFF
        # authorizes offline operations; sleep retains all identity checks.
        require(state in (self.api.VIR_DOMAIN_RUNNING, self.api.VIR_DOMAIN_SHUTDOWN,
                          self.api.VIR_DOMAIN_SHUTOFF, self.api.VIR_DOMAIN_PMSUSPENDED),
                "guard:domain-state")
        layout = domain_layout(domain.XMLDesc(0), self.uuid)
        inactive = domain_layout(domain.XMLDesc(self.api.VIR_DOMAIN_XML_INACTIVE), self.uuid)
        require(inactive == recorded_layout(layout), "guard:pending-disk-change")
        if state != self.api.VIR_DOMAIN_SHUTOFF:
            try:
                job = domain.blockJobInfo(layout["target"], 0)
            except self.api.libvirtError as error:
                if (error.get_error_code() != self.api.VIR_ERR_OPERATION_INVALID
                        or domain.state()[0] != self.api.VIR_DOMAIN_SHUTOFF):
                    raise
                # Setup can power off between the state and block-job reads.
                # Recheck identity and disk layout at the new offline boundary.
                return self.snapshot()
            require(not job, "guard:block-job")
        return layout, state == self.api.VIR_DOMAIN_SHUTOFF

    @observed('Waiting for VM shutdown')
    def shutdown(self, revalidate, requested, timeout=180, *, request=None):
        changed = threading.Event()
        callback = self.connection.domainEventRegisterAny(
            self.domain, self.api.VIR_DOMAIN_EVENT_ID_LIFECYCLE, lambda *_args: changed.set(), None)
        deadline = time.monotonic() + timeout
        try:
            revalidate()
            if self.snapshot()[1]:
                return
            if not requested:
                require(callable(request), 'shutdown:ssh-transport-required')
                request()
            # Lifecycle events can wake us early. Verify the actual domain
            # state even when no event arrives for the rebooted guest.
            notified = True
            while not self.snapshot()[1]:
                remaining = deadline - time.monotonic()
                require(remaining > 0, "shutdown:timeout")
                notified = changed.wait(min(1, remaining))
                changed.clear()
                require(time.monotonic() < deadline, "shutdown:timeout")
            if not notified:
                log('shutdown:confirmed-without-notification')
            revalidate()
        finally:
            self.connection.domainEventDeregisterAny(callback)

    def close(self):
        self.connection.close()

    def baseline(self):
        matches = [snapshot for snapshot in self.domain.listAllSnapshots(0)
                   if snapshot.getName() in SNAPSHOT_NAMES]
        require(len(matches) <= 1, "snapshot:ambiguous-baseline")
        return matches[0].getXMLDesc(0) if matches else None

    @observed('Restoring the VM baseline before automatic preparation')
    def restore_baseline(self, layout, expected_xml):
        current, off = self.snapshot()
        require(off and current == recorded_layout(layout), 'snapshot:source-changed')
        require(self.baseline() == expected_xml, 'snapshot:changed')
        name = ET.fromstring(expected_xml).findtext('name')
        snapshot = self.domain.snapshotLookupByName(name, 0)
        with host_disk.operation('Restoring the VM baseline'):
            current, off = self.snapshot()
            require(off and current == recorded_layout(layout), 'snapshot:source-changed')
            require(self.baseline() == expected_xml, 'snapshot:changed')
            self.domain.revertToSnapshot(snapshot, 0)
        current, off = self.snapshot()
        require(off and current == recorded_layout(layout), 'snapshot:source-changed')

    @observed('Creating the VM baseline snapshot')
    def create_baseline(self, layout, description):
        current, off = self.snapshot()
        require(off and current == recorded_layout(layout), "snapshot:source-changed")
        require(self.baseline() is None, "snapshot:already-exists")
        root = ET.Element("domainsnapshot")
        ET.SubElement(root, "name").text = SNAPSHOT
        ET.SubElement(root, "description").text = description
        ET.SubElement(root, "memory", snapshot="no")
        disks = ET.SubElement(root, "disks")
        ET.SubElement(disks, "disk", name=layout["target"], snapshot="internal")
        # Offline snapshot: libvirt records the inactive domain XML and stores
        # disk state inside the current QCOW2, with no conversion or overlay.
        with host_disk.operation('Creating the VM baseline snapshot'):
            current, off = self.snapshot()
            require(off and current == recorded_layout(layout), 'snapshot:source-changed')
            require(self.baseline() is None, 'snapshot:already-exists')
            self.domain.snapshotCreateXML(ET.tostring(root, encoding="unicode"),
                                          self.api.VIR_DOMAIN_SNAPSHOT_CREATE_ATOMIC)

    @observed('Deleting all versioned app snapshots')
    def delete_app_snapshots(self, layout):
        # Recognize release-derived names with or without the version prefix.
        # Do not match baseline names or arbitrary manually named snapshots.
        for snapshot in self.domain.listAllSnapshots(0):
            if re.fullmatch(r'onpc-v?[0-9]+(?:\.[0-9]+)*', snapshot.getName()) is None:
                continue
            with host_disk.operation('Deleting a versioned app snapshot'):
                current, off = self.snapshot()
                require(off and current == recorded_layout(layout), 'snapshot:source-changed')
                snapshot.delete(0)  # Delete this snapshot only, never its children.

    @observed('Deleting the VM baseline snapshot')
    def delete_baseline(self, layout):
        current, off = self.snapshot()
        require(off and current == recorded_layout(layout), "snapshot:source-changed")
        matches = [snapshot for snapshot in self.domain.listAllSnapshots(0)
                   if snapshot.getName() in SNAPSHOT_NAMES]
        require(len(matches) <= 1, "snapshot:ambiguous-baseline")
        for snapshot in matches:
            # No revert, metadata-only deletion, or recursive child deletion.
            with host_disk.operation('Deleting the VM baseline snapshot'):
                current, off = self.snapshot()
                require(off and current == recorded_layout(layout), 'snapshot:source-changed')
                snapshot.delete(0)


def snapshot_proof(xml, layout, description):
    require(xml is not None, "snapshot:metadata-missing")
    require(isinstance(xml, str) and "<!" not in xml, "snapshot:missing-or-invalid")
    root = ET.fromstring(xml)
    require(root.tag == "domainsnapshot" and root.findtext("name") in SNAPSHOT_NAMES and
            root.findtext("description") == description and root.findtext("state") == "shutoff",
            "snapshot:identity")
    memory = root.find("memory")
    require(memory is not None and memory.get("snapshot") == "no", "snapshot:memory")
    domain = root.find("domain")
    require(domain is not None and domain_layout(ET.tostring(domain, encoding="unicode"), layout["uuid"]) == recorded_layout(layout),
            "snapshot:domain")
    disks = root.findall("disks/disk")
    selected = [disk for disk in disks if disk.get("snapshot") != "no"]
    require(len(selected) == 1 and selected[0].attrib == {"name": layout["target"], "snapshot": "internal"}
            and len(selected[0]) == 0, "snapshot:disk")
    created = root.findtext("creationTime", "")
    require(created.isdigit() and int(created) > 0, "snapshot:creation-time")
    return {"name": root.findtext("name"), "creation_time": int(created), "storage": "internal", "state": "shutoff"}


def ssh_host_public_key(contents):
    fields = contents.split(maxsplit=2)
    require(len(fields) >= 2 and fields[0] == 'ssh-ed25519' and
            re.fullmatch(r'[A-Za-z0-9+/]{68}', fields[1]), 'guest:ssh-host-key')
    return ' '.join(fields[:2])


def read_ssh_host_public_key(guest):
    return ssh_host_public_key(guest.read_file('/etc/ssh/ssh_host_ed25519_key.pub').decode('ascii'))


def inspect_guest(guestfs, disk, script_digest):
    g = guestfs.GuestFS(python_return_dict=True)
    try:
        g.set_trace(False)
        g.set_verbose(False)
        g.set_backend("direct")
        g.set_network(False)
        g.add_drive_opts(str(disk), readonly=True, format="qcow2")
        g.launch()
        roots = g.inspect_os()
        require(len(roots) == 1, "guest:release")
        mounts = g.inspect_get_mountpoints(roots[0])
        require("/" in mounts, "guest:mounts")
        for mount in sorted(mounts, key=lambda value: (len(value), value)):
            g.mount_ro(mounts[mount], mount)
        os_id, version = guest_contract.inspected_release(g, roots[0])
        marker_path = str(guest_contract.MARKER)
        info = g.lstatns(marker_path)
        require(stat.S_ISREG(info["st_mode"]) and stat.S_IMODE(info["st_mode"]) == 0o600 and
                info["st_uid"] == info["st_gid"] == 0, "guest:marker-permissions")
        raw = g.read_file(marker_path)
        marker = parse_json(raw)
        require(isinstance(marker, dict) and type(marker.get("schema_version")) is int, "guest:marker-schema")
        guest_contract.validate_marker(marker, os_id=os_id)
        fedora_kde = marker.get('fedora_kde', False)
        configured_kde = bool(guest_contract.VM and guest_contract.VM.fedora_kde)
        current_sources = script_digest == guest_contract.preparation_digest()
        require((not fedora_kde or configured_kde) and (not current_sources or fedora_kde == configured_kde),
                'guest:fedora-kde-preparation')
        dependencies = dict(marker['test_dependencies'])
        if not guest_contract.snap_enabled():
            dependencies.pop('snapd', None)
        if os_id in ('ubuntu', 'linuxmint'):
            guest_contract.guest_tools.verify_packages(g.read_file('/var/lib/dpkg/status').decode(),
                packages=[name + '=' + version for name, version in dependencies.items()])
        else:
            guest_contract.selinux_policy(g.read_file('/etc/selinux/config').decode('utf-8'))
            applications = g.inspect_list_applications2(roots[0])
            guest_contract.guest_tools.verify_fedora_packages(
                ((row['app2_name'], row['app2_version']) for row in applications), expected=dependencies)
            require(not any(row['app2_name'].startswith('oh-no-parent-control')
                            for row in applications), 'guest:residue:package')
        if fedora_kde:
            release = guest_contract.parse_os_release(g.read_file('/etc/os-release').decode('utf-8'))
            require(os_id == 'fedora' and release.get('VARIANT_ID') == 'kde',
                    'guest:fedora-kde-edition')
        if os_id != 'linuxmint':
            from chinese_language_assets import verify as verify_chinese
            verify_chinese(g, os_id)
        require(not any(g.exists(path) or g.is_symlink(path)
                        for path in guest_contract.guest_tools.dormant_paths(os_id)),
                'guest:directory-fixture-not-clean')
        require(marker["preparation_script_sha256"] == script_digest, "guest:script-digest")
        if current_sources:
            from baseline_guest import RETIRED_KDE_LOGIN_SOURCE, reject_retired_kde_login
            reject_retired_kde_login(g)
            require(not (g.exists(RETIRED_KDE_LOGIN_SOURCE) or g.is_symlink(RETIRED_KDE_LOGIN_SOURCE)),
                    'guest:retired-kde-login-source-retained')
        require(g.read_file("/etc/hostname").decode().strip() == guest_contract.HOSTNAME and
                g.read_file("/etc/machine-id").decode().strip() == marker["guest"]["machine_id"],
                "guest:identity")

        def text_file(path):
            return g.read_file(path).decode("utf-8", errors="strict")

        passwd = [line.split(":") for line in text_file("/etc/passwd").splitlines()]
        groups = [line.split(":") for line in text_file("/etc/group").splitlines()]
        require(all(len(row) == 7 for row in passwd) and all(len(row) == 4 for row in groups), "guest:accounts")
        require(not any(row[0] == guest_contract.KIOSK_USER for row in passwd), "guest:residue:kiosk-account")
        for account in guest_contract.IDENTITIES:
            rows = [row for row in passwd if row[0] == account.username]
            require(len(rows) == 1, "guest:account-identity")
            row = rows[0]
            uid = marker["accounts"][account.username]["uid"]
            require(int(row[2]) == uid and sum(int(p[2]) == uid for p in passwd) == 1 and
                    row[4] == account.display_name and row[5] == f"/home/{account.username}" and
                    row[6] == guest_contract.INTERACTIVE_SHELL, "guest:account-identity")
            roles = {r[0] for r in groups if account.username in r[3].split(",") or r[2] == row[3]}
            require((guest_contract.administrator_groups(os_id) <= roles) if account.role == "administrator" else
                    not (roles & guest_contract.FORBIDDEN_CHILD_GROUPS), "guest:account-role")
        for block in (text_file("/var/lib/dpkg/status").split("\n\n") if os_id in ('ubuntu', 'linuxmint') else []):
            fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(" "))
            require(fields.get("Package") not in ("oh-no-parent-control", "oh-no-parent-control-dbgsym"),
                    "guest:residue:package")
        from baseline_fixtures import verify as verify_fixtures, verify_clean
        from baseline_console import verify as verify_console
        clean = guest_contract.fixture_boundary(marker) == 'clean'
        if clean:
            verify_clean(g, allow_prior_environment=not current_sources)
            if current_sources:
                from baseline_fixtures import verify_snaps, verify_flatpaks
                if (guest_contract.snap_enabled()
                        and marker.get('snap_prepared', True)):
                    verify_snaps(g)
                verify_flatpaks(g)
            from baseline_guest import verify_clean_sources
            verify_clean_sources(g)
        else:
            verify_fixtures(g, script_digest)
        verify_console(g)
        for category, paths in guest_contract.RESIDUE_PATHS.items():
            require(not any(g.exists(path) or g.is_symlink(path) for path in paths), f"guest:residue:{category}")
        for path in guest_contract.PAM_FILES_TO_SCAN:
            if g.exists(path):
                contents = text_file(path)
                require("oh-no-parent-control" not in contents and "pam_oh_no_parent_control.so" not in contents,
                        "guest:residue:pam-polkit")
        for pattern in ("/usr/lib/*/security/pam_oh_no_parent_control.so",
                        "/usr/lib64/security/pam_oh_no_parent_control.so",
                        "/etc/systemd/system/*oh-no-parent-control*",
                        "/etc/systemd/system.control/*oh-no-parent-control*",
                        "/usr/local/lib/systemd/system/*oh-no-parent-control*",
                        "/run/systemd/system/*oh-no-parent-control*"):
            require(not g.glob_expand(pattern), "guest:residue:service-session")
        return {"preparation_record_sha256": hashlib.sha256(raw).hexdigest(),
                "preparation_script_sha256": script_digest,
                'ssh_host_key': read_ssh_host_public_key(g),
                **({'snap_prepared': marker['snap_prepared']} if 'snap_prepared' in marker else {}),
                **({'fixture_boundary': 'clean'} if clean else {}),
                **({'fedora_kde': True} if fedora_kde else {}),
                **({'ubuntu_version': version} if os_id == 'ubuntu' else {'os_id': os_id, 'version': version}),
                "accounts": marker["accounts"]}
    finally:
        g.close()


def baseline_lock_path(directory):
    """Preparation and execution share one exclusive lease per named VM."""
    return directory / '.lock'


def compatibility_lock(directory):
    """Exclude older controllers using the root lease while named leases overlap."""
    root = guest_contract.vm_config.STATE_ROOT
    if directory.parent != root:
        return None
    path = root / '.lock'
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        identity(path, private=True, mode=0o600)
        fcntl.flock(fd, fcntl.LOCK_SH)
        return fd
    except BaseException:
        os.close(fd)
        raise


def private_baseline_directory(directory):
    canonical(directory)
    info = directory.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and info.st_gid == os.getegid() and
            stat.S_IMODE(info.st_mode) == 0o700, 'guard:baseline-directory')
    return {'device': info.st_dev, 'inode': info.st_ino}


class Capture:
    def __init__(self, source, commands, inspect, *, anchor=None, directory=None,
                 script_digest=None, prepare_guest=None):
        self.source, self.commands, self.inspect = source, commands, inspect
        self.prepare_guest = prepare_guest
        self.anchor = anchor if anchor is not None else guest_contract.vm_config.selected().disk_anchor
        self.directory = directory if directory is not None else guest_contract.vm_config.selected().baseline_directory
        self.script_digest = script_digest or guest_contract.preparation_digest()
        self.state = None
        self.directory_identity = None
        self.verification_totals = {"calls": 0, "failures": 0, "bytes_read": 0,
                                    "duration_seconds": 0.0,
                                    "policy": "metadata-only"}
        self.vm_ownership = None
        self.verification_failure = None
        self.watch = None

    @property
    def lock_path(self):
        return baseline_lock_path(self.directory)

    def begin_vm_ownership(self, owner):
        from vm_ownership import VMOwnership
        if self.verification_failure is not None:
            raise self.verification_failure
        previous = self.vm_ownership
        if previous is not None:
            require(previous.closed, 'guard:ownership-guard-reused')
            if previous.failure is not None:
                raise previous.failure
            previous.check_owner()
        self.vm_ownership = VMOwnership(self, owner)
        self.vm_ownership.check()
        log('snapshot-verification:metadata-only')

    def retire_vm_ownership(self):
        """End this ownership interval, retaining any failure for finalization."""
        if self.vm_ownership is not None:
            try:
                self.vm_ownership.close()
            except BaseException as error:
                if self.verification_failure is None:
                    self.verification_failure = error
                raise

    def inventory(self):
        layout, off = self.source.snapshot()
        path = canonical(layout["disk"])
        chain = []
        while True:
            require(len(chain) < 32 and path not in [Path(item["path"]) for item in chain], "guard:chain-cycle")
            require(path.parent == self.anchor.parent, "guard:chain-location")
            item = identity(path)
            info = self.commands.info(path, active=not off)
            require(info.get("format") == "qcow2" and type(info.get("virtual-size")) is int and
                    info["virtual-size"] > 0 and not info.get("encrypted"),
                    "guard:image-format")
            specific = info.get("format-specific", {}).get("data", {})
            require(not any(specific.get(key) for key in ("data-file", "encrypt", "corrupt")), "guard:image-features")
            item["virtual_size"] = info["virtual-size"]
            chain.append(item)
            backing = info.get("backing-filename")
            if not backing:
                require(path == self.anchor, "guard:anchor")
                break
            require(info.get("backing-filename-format") == "qcow2", "guard:backing-format")
            candidate = Path(backing)
            require(".." not in candidate.parts, "guard:backing-path")
            path = canonical(candidate if candidate.is_absolute() else path.parent / candidate)
            require(info.get("full-backing-filename", str(path)) == str(path), "guard:backing-path")
        require(len({(item["device"], item["inode"]) for item in chain}) == len(chain), "guard:chain-alias")
        return {"layout": layout, "chain": chain}, off

    def revalidate(self, *, off=False):
        current, is_off = self.inventory()
        require(current == recorded_source(self.state["source"]), "guard:source-changed")
        require(not off or is_off, "guard:source-running")
        if self.directory_identity is not None:
            require(self.private_directory() == self.directory_identity, "guard:directory-changed")

    def private_directory(self):
        return private_baseline_directory(self.directory)

    def prepare_private_directory(self, *, refresh=False):
        """Create, or safely repair, the empty controller-state directory.

        An interrupted setup can leave an empty directory at the fixed state
        path. It has no controller state to preserve, so the controller repairs only
        that exact empty directory.  Any entry remains evidence and is refused.
        """
        canonical(self.directory.parent)
        if not os.path.lexists(self.directory):
            if not refresh:
                self.refuse_existing_snapshot()
            self.directory.mkdir(mode=0o700)
            sync_directory(self.directory.parent)

        canonical(self.directory)
        descriptor = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(descriptor)
            require(stat.S_ISDIR(info.st_mode), "guard:baseline-directory")
            if (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != (os.geteuid(), os.getegid(), 0o700):
                require(not os.listdir(descriptor), "guard:baseline-directory")
                os.fchown(descriptor, os.geteuid(), os.getegid())
                os.fchmod(descriptor, 0o700)
                os.fsync(descriptor)
                log("state:repaired-empty-baseline-directory")
        finally:
            os.close(descriptor)
        sync_directory(self.directory.parent)
        return self.private_directory()

    def save(self, phase):
        require(phase in PHASES, "state:phase")
        require(self.private_directory() == self.directory_identity, "guard:directory-changed")
        self.state["phase"] = phase
        fd, name = tempfile.mkstemp(prefix=".phase-", dir=self.directory)
        with os.fdopen(fd, "wb") as stream:
            stream.write(encode(self.state))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, self.directory / "phase.json")
        sync_directory(self.directory)
        log(f"stage:{phase}")

    def read_state(self):
        path = self.directory / "phase.json"
        identity(path, private=True, mode=0o600)
        state = parse_json(path.read_bytes())
        require(isinstance(state, dict) and set(state) == {
            "schema_version", "phase", "directory", "source", "source_digests", "guest",
            "operation", "proof", "script_digest"} and state["schema_version"] == 2 and state["phase"] in PHASES,
            "state:schema")
        require(state["directory"] == self.directory_identity and
                isinstance(state["operation"], str) and re.fullmatch(r"[0-9a-f]{32}", state["operation"]) and
                isinstance(state["script_digest"], str) and re.fullmatch(r"[0-9a-f]{64}", state["script_digest"]),
                "state:identity")
        return state

    def description(self):
        return f"Prepared product-free baseline; operation={self.state['operation']}; preparation={self.state['script_digest']}"

    def proven_snapshot_xml(self, xml):
        """Accept a historical name only for exact metadata attested at rename.

        Libvirt preserves the current domain name on snapshot revert. Its saved
        domain definition retains the old name and cannot be renamed by redefine.
        Keep ordinary domain identity checks strict; this applies only to saved
        metadata bound to our UUID and a private, recorded rename operation.
        """
        if xml is None or '<!' in xml:
            return xml
        root = ET.fromstring(xml)
        if root.findtext('domain/name') == DOMAIN:
            return xml
        for path in self.directory.glob('disk-rename-*.json'):
            identity(path, private=True, mode=0o600)
            record = parse_json(path.read_bytes())
            if (record.get('phase') not in ('references-updated', 'complete') or
                    record.get('domain_uuid') != self.state['source']['layout']['uuid']):
                continue
            for (name, renamed), (validated_name, validated) in zip(
                    record['renamed_snapshots'], record['validated_snapshots'], strict=True):
                if name == validated_name == root.findtext('name') and ET.canonicalize(
                        renamed, strip_text=True) == ET.canonicalize(xml, strip_text=True):
                    return validated
        for path in self.directory.glob('rename-*.json'):
            identity(path, private=True, mode=0o600)
            record = parse_json(path.read_bytes())
            if (record.get('phase') not in ('renamed', 'complete') or record.get('new_name') != DOMAIN or
                    record.get('domain_uuid') != self.state['source']['layout']['uuid']):
                continue
            for name, original in record['snapshots']:
                if name != root.findtext('name') or original != xml:
                    continue
                for domain in root.findall('domain') + root.findall('inactiveDomain'):
                    require(len(domain.findall('name')) == len(domain.findall('uuid')) == 1 and
                            domain.findtext('name') == record['old_name'] and
                            domain.findtext('uuid') == record['domain_uuid'], 'snapshot:rename-identity')
                    domain.find('name').text = DOMAIN
                return ET.tostring(root, encoding='unicode')
        return xml  # The normal strict domain-name check will refuse it.

    def disk_snapshot(self):
        layout, off = self.source.snapshot()
        records = self.commands.info(Path(layout["disk"]), active=not off).get("snapshots", [])
        require(isinstance(records, list) and all(isinstance(item, dict) for item in records),
                "snapshot:disk-metadata")
        matches = [item for item in records if item.get("name") in SNAPSHOT_NAMES]
        require(len(matches) <= 1, "snapshot:duplicate-disk-record")
        return matches[0] if matches else None

    def refuse_existing_snapshot(self):
        require(self.source.baseline() is None and self.disk_snapshot() is None, "snapshot:already-exists")

    def require_idle_attempt(self, *, manual_inventory=None, backup=False):
        preparation = self.directory / 'backup-preparation.json'
        if not backup and os.path.lexists(preparation):
            identity(preparation, private=True, mode=0o600)
            record = parse_json(preparation.read_bytes())
            require(isinstance(record, dict) and record.get('phase') == 'complete',
                    'state:interrupted-vm-backup; rerun tools/backupvm for this VM')
        restore = self.directory / 'restore-vms.json'
        if os.path.lexists(restore):
            identity(restore, private=True, mode=0o600)
            require(parse_json(restore.read_bytes()).get('phase') == 'complete',
                    'state:interrupted-vm-restore; rerun tools/restorevm for this VM')
        for record in self.directory.glob('disk-rename-*.json'):
            identity(record, private=True, mode=0o600)
            rename = parse_json(record.read_bytes())
            require(isinstance(rename, dict) and rename.get('phase') in ('complete', 'rolled-back'),
                    'state:interrupted-disk-rename; preserve state for recovery')
        for record in self.directory.glob('rename-*.json'):
            identity(record, private=True, mode=0o600)
            rename = parse_json(record.read_bytes())
            require(isinstance(rename, dict) and rename.get('phase') in ('complete', 'rolled-back'),
                    'state:interrupted-rename; preserve state for recovery')
        attempt = self.directory / 'system-run.json'
        if os.path.lexists(attempt):
            identity(attempt, private=True, mode=0o600)
            previous = parse_json(attempt.read_bytes())
            if isinstance(previous, dict) and previous.get('phase') == 'complete':
                return None
            if manual_inventory is not None:
                return self.inspect_off_maintenance(previous, manual_inventory)
            raise CaptureError('state:interrupted-run; preserve state for recovery')
        return None

    def inspect_off_maintenance(self, attempt, inventory):
        """Attest an abandoned maintenance owner for explicit manual preparation.

        This never restores the disk or the old domain configuration. Other
        consumers continue to refuse unfinished attempts. Retirement happens
        only after the confirmed preparation and independent inspection succeed.
        """
        category = 'state:interrupted-run; recovery-check:maintenance-journal'
        prestart = ('validated', 'shutdown-requested', 'restore-requested', 'isolated', 'start-requested')
        require(self.state is not None and self.state['phase'] == 'finalized' and
                isinstance(attempt, dict) and set(attempt) == {
                    'schema_version', 'run', 'phase', 'domain_uuid', 'domain_id',
                    'original_xml', 'baseline_sha256'} and
                attempt['schema_version'] == 1 and
                ((attempt['phase'] in ('running', 'cleanup-requested') and
                  type(attempt['domain_id']) is int and attempt['domain_id'] >= 0) or
                 (attempt['phase'] in (*prestart, 'cleanup-requested') and attempt['domain_id'] is None)) and
                isinstance(attempt['run'], str) and re.fullmatch(r'[0-9a-f]{32}', attempt['run']) and
                attempt['domain_uuid'] == self.state['source']['layout']['uuid'] and
                attempt['baseline_sha256'] == baseline_sha256(self.state, self.directory), category)
        owner_path = self.directory / 'vm-control.json'
        require(os.path.lexists(owner_path), 'state:interrupted-run; recovery-check:maintenance-owner-missing')
        identity(owner_path, private=True, mode=0o600)
        owner_raw = owner_path.read_bytes()
        owner = parse_json(owner_raw)
        snapshot = self.source.baseline()
        expected_owner = {
            'run': attempt['run'], 'domain_uuid': attempt['domain_uuid'],
            'baseline_sha256': attempt['baseline_sha256']}
        require(isinstance(owner, dict) and
                set(owner) == set(expected_owner) | {'snapshot_sha256'},
            'state:interrupted-run; recovery-check:maintenance-owner')
        for key, value in expected_owner.items():
            require(owner[key] == value,
                    'state:interrupted-run; recovery-check:maintenance-owner-' + key)
        require(isinstance(owner['snapshot_sha256'], str) and
                re.fullmatch(r'[0-9a-f]{64}', owner['snapshot_sha256']),
                'state:interrupted-run; recovery-check:maintenance-owner-snapshot-digest')
        require(domain_layout(attempt['original_xml'], attempt['domain_uuid']) ==
                recorded_layout(self.state['source']['layout']), 'state:interrupted-run; recovery-check:original-layout')
        require(inventory['layout'] == recorded_layout(self.state['source']['layout']),
                'state:interrupted-run; recovery-check:storage-layout')
        require(inventory['chain'] == self.state['source']['chain'],
                'state:interrupted-run; recovery-check:disk-chain')
        require(self.inventory() == (inventory, True),
                'state:interrupted-run; recovery-check:idle-off')
        self.require_off_maintenance_domain()
        record = self.disk_snapshot()
        if snapshot is None:
            # Manual preparation explicitly replaces an owner-deleted baseline,
            # never restores missing metadata or adopts an orphan disk record.
            require(record is None, 'snapshot:orphan-disk-record; preserve state for recovery')
        else:
            require(owner['snapshot_sha256'] == hashlib.sha256(snapshot.encode()).hexdigest(),
                    'state:interrupted-run; recovery-check:maintenance-snapshot-digest')
            proof = snapshot_proof(self.proven_snapshot_xml(snapshot),
                                   self.state['source']['layout'], self.description())
            require(record is not None, 'snapshot:missing-or-invalid-disk-record')
            proof['disk'] = {key: record.get(key) for key in
                             ('id', 'name', 'date-sec', 'date-nsec', 'vm-state-size')}
            require(proof == self.state['proof'], 'snapshot:changed')
        return {'attempt': attempt, 'system-run.json': (self.directory / 'system-run.json').read_bytes(),
                'vm-control.json': owner_raw}

    def require_off_maintenance_domain(self):
        # virDomainGetID reads the handle's cached ID. After guest poweroff the
        # handle used to start it can still hold its former running instance ID.
        domain = self.source.connection.lookupByName(DOMAIN)
        require(domain.UUIDString() == self.state['source']['layout']['uuid'], 'guard:domain-identity')
        require(domain.ID() == -1 and not domain.autostart(), 'guard:source-running')

    def retire_off_maintenance(self, pending):
        """Preserve both ownership records before closing a superseded attempt."""
        self.revalidate(off=True)
        self.require_off_maintenance_domain()
        require(self.private_directory() == self.directory_identity, 'guard:directory-changed')
        run = pending['attempt']['run']
        for name in ('system-run.json', 'vm-control.json'):
            path = self.directory / name
            identity(path, private=True, mode=0o600)
            raw = pending[name]
            require(path.read_bytes() == raw, 'state:maintenance-record-changed')
            archive = self.directory / f'retired-{name.removesuffix(".json")}-{run}.json'
            if os.path.lexists(archive):
                identity(archive, private=True, mode=0o600)
                require(archive.read_bytes() == raw, 'state:retired-record-mismatch')
            else:
                fd, temporary = tempfile.mkstemp(prefix='.retired-', dir=self.directory)
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, archive)
            sync_directory(self.directory)
        closed = dict(pending['attempt'], phase='complete', outcome='superseded',
                      superseded_by=self.state['operation'])
        fd, temporary = tempfile.mkstemp(prefix='.system-run-', dir=self.directory)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(encode(closed))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.directory / 'system-run.json')
        sync_directory(self.directory)
        log('recovery:off-maintenance-superseded')

    def archive_state(self):
        """Preserve provenance durably before explicit baseline replacement."""
        archive = self.directory / f"retired-{self.state['operation']}.json"
        raw = (self.directory / 'phase.json').read_bytes()
        if os.path.lexists(archive):
            identity(archive, private=True, mode=0o600)
            require(archive.read_bytes() == raw, 'state:retired-record-mismatch')
        else:
            fd, temporary = tempfile.mkstemp(prefix='.retired-', dir=self.directory)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, archive)
        sync_directory(self.directory)

    def replace_prepared_source(self, inventory):
        """Explicit preparation adopts maintenance on the same configured VM.

        Ordinary runners still require exact recorded disks. This path neither
        restores nor deletes user snapshots; only the named automation baseline
        is retired, after matching its metadata against its original record.
        """
        require(self.state['phase'] == 'finalized', 'state:unfinished-preparation')
        require(inventory['layout']['uuid'] == self.state['source']['layout']['uuid'],
                'guard:source-changed')
        self.require_idle_attempt()
        current, off = self.inventory()
        require(off and current == inventory, 'guard:source-changed')
        previous_xml = self.source.baseline()
        if previous_xml is not None:
            proof = snapshot_proof(previous_xml, self.state['source']['layout'], self.description())
            require(all(self.state['proof'].get(key) == value for key, value in proof.items()),
                    'snapshot:changed')
        else:
            require(self.disk_snapshot() is None, 'snapshot:unowned-disk-record')
        self.archive_state()
        current, off = self.inventory()
        require(off and current == inventory, 'guard:source-changed')
        self.source.delete_baseline(inventory['layout'])
        self.refuse_existing_snapshot()
        self.state = {**self.state, 'operation': uuid.uuid4().hex, 'source': inventory,
                      'source_digests': None, 'guest': None, 'proof': None,
                      'script_digest': self.script_digest}
        self.save('validation')
        log('replacement:maintained-source-accepted')

    def replace_missing_baseline(self):
        """Retire only an explicitly deleted baseline under the shared lock."""
        self.revalidate(off=True)
        self.refuse_existing_snapshot()
        self.require_idle_attempt()
        self.archive_state()
        self.revalidate(off=True)
        self.refuse_existing_snapshot()
        self.state = {**self.state, 'operation': uuid.uuid4().hex,
                      'source_digests': None, 'guest': None, 'proof': None,
                      'script_digest': self.script_digest}
        self.save('validation')
        log('replacement:retired-record-preserved')

    @observed('Preparing and validating the VM baseline')
    def run(self, *, replace_missing=False, refresh=False, mode=None, confirm=confirm_preparation):
        from contextlib import nullcontext
        from vm_pool import checkout
        vm_uuid = getattr(self.source, 'uuid', None) or self.source.snapshot()[0]['uuid']
        require(isinstance(vm_uuid, str) and re.fullmatch(
            r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', vm_uuid), 'guard:uuid')
        held = _controller.get()
        borrowing = held is not None and held[0] == self.lock_path and held[2] == os.getpid()
        require(borrowing or not any(item[1:3] == (os.getpid(), threading.get_ident())
                                    for item in _pool_descriptors.values()),
                'state:busy-controller; nested stages must borrow controller_scope')
        with nullcontext() if borrowing else checkout(vm_uuid):
            guest_contract.vm_config.require_online(guest_contract.vm_config.selected())
            return self.run_owned(replace_missing=replace_missing, refresh=refresh,
                                  mode=mode, confirm=confirm)

    def run_owned(self, *, replace_missing=False, refresh=False, mode=None, confirm=confirm_preparation):
        # Resolve the existing disk and chain before filesystem writes/shutdown.
        if mode is not None:
            require(mode in ('auto', 'manual'), 'guard:preparation-mode')
            require(self.source.snapshot()[1], 'guard:source-running; shut down the VM first')
        inventory, _off = self.inventory()
        if mode == 'auto' and self.source.baseline() is None:
            raise MissingAutoBaseline('snapshot:metadata-missing; auto mode requires onpc_baseline')
        refresh = refresh or mode is not None
        if refresh:
            require(_off, 'guard:source-running')
        self.directory_identity = self.prepare_private_directory(refresh=refresh)
        compatibility = compatibility_lock(self.directory)
        fd = None
        try:
            vm_uuid = getattr(self.source, 'uuid', None) or self.source.snapshot()[0]['uuid']
            fd = open_controller_lock(self.lock_path, vm_uuid=vm_uuid)
            guest_contract.vm_config.require_online(guest_contract.vm_config.selected())
            identity(self.lock_path, private=True, mode=0o600)
            bind_controller(self.commands, fd, compatibility)
            from e2e_watch import begin
            begin(self)
            if mode is not None:
                return self.prepare_mode(inventory, mode, confirm)
            if os.path.lexists(self.directory / "phase.json"):
                self.state = self.read_state()
            else:
                if not refresh:
                    self.refuse_existing_snapshot()
                self.state = {"schema_version": 2, "phase": "validation", "directory": self.directory_identity,
                              "source": inventory, "source_digests": None, "guest": None,
                              "operation": uuid.uuid4().hex, "proof": None, "script_digest": self.script_digest}
                self.save("validation")
            if refresh and recorded_source(self.state['source']) != inventory:
                self.replace_prepared_source(inventory)
            self.revalidate(off=refresh)
            if refresh:
                self.require_idle_attempt()
                if self.state['phase'] in ('validation', 'finalized'):
                    self.revalidate(off=True)
                    self.source.delete_baseline(self.state['source']['layout'])
                    self.refuse_existing_snapshot()
                    if self.state['phase'] == 'finalized':
                        self.replace_missing_baseline()
            if (replace_missing and self.state['phase'] == 'finalized'
                    and self.source.baseline() is None):
                self.replace_missing_baseline()
            self.execute(require_off=refresh)
        finally:
            try:
                bind_controller(self.commands, None, None)
                if fd is not None:
                    close_controller_lock(fd)
                if compatibility is not None:
                    os.close(compatibility)
            finally:
                observer = getattr(self, 'watch', None)
                if observer is not None:
                    observer.close()
                    self.watch = None

    def prepare_mode(self, inventory, mode, confirm):
        """Hold the shared lease from confirmation through offline replacement.

        Keep the accepted snapshot and provenance until guest work and independent
        inspection succeed. Failures before replacement leave auto retry possible.
        """
        existing = self.source.baseline()
        recorded = os.path.lexists(self.directory / 'phase.json')
        if recorded:
            self.state = self.read_state()
            require(inventory['layout']['uuid'] == self.state['source']['layout']['uuid'],
                    'guard:source-changed')
            if self.state['phase'] != 'finalized':
                require(inventory == recorded_source(self.state['source']), 'guard:source-changed')
            if existing is not None:
                require(self.state['phase'] in ('snapshot-requested', 'finalized'),
                        'state:unfinished-preparation')
                proof = snapshot_proof(self.proven_snapshot_xml(existing), self.state['source']['layout'], self.description())
                if self.state['phase'] == 'finalized':
                    require(all(self.state['proof'].get(key) == value for key, value in proof.items()),
                            'snapshot:changed')
                else:
                    # A prior create may have completed before its final journal
                    # write. Verify that operation's snapshot, then do this run's
                    # full workflow instead of treating recovery as completion.
                    self.verify_snapshot()
        pending_maintenance = self.require_idle_attempt(
            manual_inventory=inventory if mode == 'manual' else None)
        if mode == 'auto':
            require(recorded and existing is not None, 'snapshot:unowned-baseline')
            self.revalidate(off=True)
            self.verify_snapshot()
        require(self.inventory() == (inventory, True), 'guard:source-changed')
        if not confirm(mode, existing is not None):
            return False
        require(self.inventory() == (inventory, True), 'guard:source-changed')
        require(self.source.baseline() == existing, 'snapshot:changed')
        self.source.delete_app_snapshots(inventory['layout'])
        restored_marker_sha256 = None
        if mode == 'auto':
            self.source.restore_baseline(inventory['layout'], existing)
            if self.state['phase'] == 'finalized':
                restored_marker_sha256 = self.state['guest']['preparation_record_sha256']
        previous = self.state if recorded else None
        # Guest staging and watchvm bind to this operation and the current disks.
        self.state = {'schema_version': 2, 'phase': 'validation', 'directory': self.directory_identity,
                      'source': inventory, 'source_digests': None, 'guest': None,
                      'operation': uuid.uuid4().hex, 'proof': None, 'script_digest': self.script_digest}
        require(self.prepare_guest is not None, 'guest:preparation-unavailable')
        if mode == 'auto':
            self.prepare_guest(self, restored_marker_sha256=restored_marker_sha256)
        else:
            self.prepare_guest(self)
        self.revalidate(off=True)
        observed_guest = self.inspect(Path(inventory['layout']['disk']), self.script_digest)
        self.revalidate(off=True)
        require(self.source.baseline() == existing, 'snapshot:changed')
        if pending_maintenance is not None:
            self.retire_off_maintenance(pending_maintenance)
        prepared = self.state
        if previous is not None:
            self.state = previous
            self.archive_state()
            self.state = prepared
        self.source.delete_baseline(inventory['layout'])
        self.refuse_existing_snapshot()
        self.state['guest'] = observed_guest
        self.save('snapshot-requested')
        self.execute(require_off=True)
        return True

    @observed('Checking snapshot metadata')
    def verify_snapshot(self, *, boundary='checkpoint'):
        started = time.monotonic()
        require(boundary in ('checkpoint', 'acquisition', 'restoration', 'recovery'),
                'guard:verification-boundary')
        event = {"call": self.verification_totals["calls"] + 1,
                 "bytes_read": 0, "outcome": "failed", "mode": "metadata-only", "boundary": boundary}
        self.verification_totals["calls"] += 1

        try:
            if self.verification_failure is not None:
                raise self.verification_failure
            proof = self._verify_snapshot()
            event["outcome"] = "passed"
            return proof
        except BaseException as error:
            if self.verification_failure is None:
                self.verification_failure = error
            raise
        finally:
            duration = max(0.0, time.monotonic() - started)
            self.verification_totals["duration_seconds"] += duration
            self.verification_totals["bytes_read"] += event["bytes_read"]
            self.verification_totals["failures"] += event["outcome"] != "passed"
            event["duration_seconds"] = round(duration, 6)
            # Fixed fields only. The caller's private runner log retains every
            # call, including preparation, finalization and interrupted reads.
            print("baseline:verification " + json.dumps(event, sort_keys=True),
                  file=sys.stderr, flush=True)

    def _verify_snapshot(self):
        self.revalidate()
        proof = snapshot_proof(self.proven_snapshot_xml(self.source.baseline()),
                               self.state["source"]["layout"], self.description())
        record = self.disk_snapshot()
        require(record is not None and isinstance(record.get("id"), str) and
                record.get("name") == proof["name"] and
                type(record.get("date-sec")) is int and record.get("vm-state-size") == 0,
                "snapshot:missing-or-invalid-disk-record")
        # These fields identify the saved disk state and remain stable while
        # normal writes/testing change the current contents of the QCOW2.
        proof["disk"] = {key: record.get(key) for key in ("id", "name", "date-sec", "date-nsec", "vm-state-size")}
        # Legacy source_digests remain in existing journals for identity
        # compatibility. They are never recomputed or compared to image bytes.
        protected = self.vm_ownership
        if protected is not None:
            protected.check_owner()
            if protected.failure is not None:
                raise protected.failure
        self.revalidate()
        if protected is not None:
            if protected.closed:
                protected.check_owner()
            else:
                protected.check()
        if self.state['phase'] == 'finalized':
            require(proof == self.state['proof'], 'snapshot:changed')
        return proof

    def execute(self, *, require_off=False):
        if self.state["phase"] == "finalized":
            require(self.verify_snapshot() == self.state["proof"], "snapshot:changed")
            log("outcome:baseline-snapshot-preserved")
            return
        if self.state["phase"] in ("validation", "shutdown-requested"):
            self.refuse_existing_snapshot()
            if not require_off:
                self.save("shutdown-requested")
                self.source.shutdown(self.revalidate, requested=False)
            self.revalidate(off=True)
            self.save("source-off")
        self.revalidate(off=True)
        top = Path(self.state["source"]["layout"]["disk"])
        if self.state["phase"] == "snapshot-requested" and self.source.baseline() is not None:
            # libvirt may have finished after the controller was interrupted.
            # Verify the journal-bound snapshot; never redefine or replace it.
            log("recovery:verify-created-snapshot")
        else:
            self.refuse_existing_snapshot()
            require(self.state["script_digest"] == self.script_digest, "guest:script-digest")
            if self.state["phase"] == "snapshot-requested":
                self.revalidate(off=True)
            if self.prepare_guest is not None and self.state['phase'] == 'source-off':
                log('stage:guest-preparation')
                self.prepare_guest(self)
                self.revalidate(off=True)
            # Keep schema 2 readable by existing journals without image hashes.
            self.state["source_digests"] = None
            log("stage:offline-inspection")
            observed = self.inspect(top, self.script_digest)
            if self.state["guest"] is not None:
                require(observed == self.state["guest"], "guest:changed")
            self.state["guest"] = observed
            self.revalidate(off=True)
            self.save("snapshot-requested")
            self.revalidate(off=True)
            self.source.create_baseline(self.state["source"]["layout"], self.description())
        self.revalidate(off=True)
        self.state["proof"] = self.verify_snapshot()
        self.save("finalized")
        log("outcome:baseline-snapshot-created")


def prepare_state_root(directory=guest_contract.vm_config.STATE_ROOT):
    """Keep legacy provenance in place while adding per-VM state below it."""
    canonical(directory.parent)
    parent = directory.parent.stat()
    directory.mkdir(mode=0o700, exist_ok=True)
    canonical(directory)
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # Serialize first-use normalization before any per-VM state is created.
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        info = os.fstat(descriptor)
        require(info.st_uid == os.geteuid(), 'guard:baseline-state-root')
        if (info.st_gid, stat.S_IMODE(info.st_mode)) != (os.getegid(), 0o700):
            # mkdir(0700) inherits a setgid parent's group and setgid bit.
            # An earlier interrupted initialization can leave the same empty
            # private shell. Never adopt a foreign or populated directory.
            require(parent.st_mode & stat.S_ISGID and info.st_gid == parent.st_gid and
                    stat.S_IMODE(info.st_mode) == 0o2700 and not os.listdir(descriptor),
                    'guard:baseline-state-root')
            os.fchown(descriptor, os.geteuid(), os.getegid())
            os.fchmod(descriptor, 0o700)
            os.fsync(descriptor)
        current = directory.lstat()
        require((current.st_dev, current.st_ino) == (info.st_dev, info.st_ino) and
                stat.S_ISDIR(current.st_mode) and current.st_uid == os.geteuid() and
                current.st_gid == os.getegid() and stat.S_IMODE(current.st_mode) == 0o700,
                'guard:baseline-state-root')
    finally:
        os.close(descriptor)
    sync_directory(directory.parent)


def recover_off_attempt(source, commands, inspect, *, mode='manual', confirm=None):
    """Recover abandoned test cleanup without restoring owned manual maintenance.

    These reads select the recovery route only. The shared lease revalidates
    the complete journal, domain, disks and baseline under its exclusive lock.
    """
    require(mode in ('auto', 'manual'), 'guard:preparation-mode')
    directory = guest_contract.vm_config.selected().baseline_directory
    if not os.path.lexists(directory):
        return
    private_baseline_directory(directory)
    journal = directory / 'system-run.json'
    if not os.path.lexists(journal):
        return
    identity(journal, private=True, mode=0o600)
    attempt = parse_json(journal.read_bytes())
    require(isinstance(attempt, dict), 'state:invalid-run-journal')
    if attempt.get('phase') == 'complete':
        return
    owned = False
    owner_path = directory / 'vm-control.json'
    if os.path.lexists(owner_path):
        identity(owner_path, private=True, mode=0o600)
        owner = parse_json(owner_path.read_bytes())
        require(isinstance(owner, dict), 'state:invalid-maintenance-owner')
        owned = owner.get('run') == attempt.get('run')
        if owned and mode == 'manual':
            return  # Manual preparation attests and preserves this current disk.
    require(source.snapshot()[1], 'guard:source-running')
    if confirm is not None and not confirm():
        return False
    from check_graphical_recovery import recorded_graphics_type
    from system_runner import Lease
    kind = recorded_graphics_type(source.domain.XMLDesc(0))
    lease = Lease(source, commands, inspect, graphics_type=kind)
    if owned:
        # Matching run IDs select the route; shared recovery rechecks every
        # ownership proof under the lease before restoring the accepted baseline.
        from vm_control import recover_preparation
        lease.view.graphics_type = 'vnc'
        try:
            from e2e_watch import begin
            begin(lease)
            recover_preparation(lease)
        finally:
            lease.release()
    elif kind == 'vnc':
        lease.recover_graphical_cleanup()
    else:
        lease.recover_system_cleanup()
    log('recovery:unfinished-maintenance-cleanup-completed' if owned else
        'recovery:unfinished-test-cleanup-completed')
    return True


def main(argv=None, *, fixtures_only=False):
    argv, _ = guest_contract.vm_config.extract(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog=help_message())
    parser.add_argument('--vm', help='required configured VM name (validated before parsing)')
    guest_contract.vm_config.add_host_argument(parser)
    parser.add_argument("--check-tools", action="store_true", help="check dependencies only; no VM connection or writes")
    parser.add_argument("--replace-missing", action="store_true",
                        help="explicitly retire a deleted baseline and capture the prepared, powered-off guest")
    parser.add_argument('--mode', choices=('auto', 'manual'))
    parser.add_argument('--y', action='store_true', help='proceed without y/n confirmation')
    args = parser.parse_args(argv)
    if not (args.check_tools or args.replace_missing or args.mode):
        parser.error('please choose --mode auto or --mode manual')
    if sum((args.check_tools, args.replace_missing, args.mode is not None)) != 1:
        parser.error('choose exactly one operation')
    if args.y and args.mode is None:
        parser.error('--y requires --mode auto or --mode manual')
    source = None
    capture = None
    try:
        from test_account_password import read_password
        try:
            password = read_password()
        except ValueError as error:
            raise CaptureError(str(error)) from None
        require(Path.cwd() == guest_contract.CHECKOUT and Path(__file__).resolve() ==
                guest_contract.CHECKOUT / "tests/integration/prepare_baseline.py", "guard:checkout")
        require(shutil.which("qemu-img") is not None and shutil.which("virsh") is not None, "tools:missing; run ./setup.sh")
        modules = {}
        for name in ("libvirt", "guestfs"):
            try:
                modules[name] = importlib.import_module(name)
            except ImportError as error:
                raise CaptureError("tools:missing; run ./setup.sh") from error
        if args.check_tools:
            log("tools:available")
            return 0
        require(os.geteuid() == os.getegid() == 0, "guard:root; run tools/prepare-vm on the development host")
        guest_contract.vm_config.require_online(guest_contract.vm_config.selected())
        # libvirt requires continuous event dispatch to answer server keepalives,
        # including during hashing, libguestfs inspection and QEMU checks.
        # The process-lifetime daemon also drains callbacks after close().
        api = modules["libvirt"]
        start_event_dispatch(api)
        source = LibvirtSource(modules["libvirt"])
        require(source.snapshot()[1], "guard:source-running")
        prepare_state_root()
        from baseline_guest import prepare
        commands = Commands()
        inspect = lambda disk, sha: inspect_guest(modules['guestfs'], disk, sha)
        confirmation = partial(confirm_preparation, assume_yes=args.y)
        recovered = None
        if args.mode is not None:
            recovered = recover_off_attempt(source, commands, inspect, mode=args.mode,
                confirm=lambda: confirmation(args.mode, source.baseline() is not None))
            if recovered is False:
                return 3
        capture = Capture(source, commands, inspect,
                          prepare_guest=lambda held, **kwargs: prepare(
                              held, modules['guestfs'], password, mode=args.mode or 'manual',
                              fixtures_only=fixtures_only, **kwargs))
        if args.replace_missing:
            capture.run(replace_missing=True)
        else:
            if not capture.run(mode=args.mode,
                               confirm=(lambda *_: True) if recovered else confirmation):
                return 3
        return 0
    except MissingAutoBaseline:
        print('\033[31maudo mode requires onpc_baseline snapshot. '
              'You may use manual mode to create it if this is a new VM\033[0m',
              file=sys.stderr)
        return 1
    except (Exception, KeyboardInterrupt) as error:
        category = (str(error) if isinstance(error, (CaptureError, ForeignTrustMetadataError,
                                                     guest_contract.PreparationError))
                    else "operation:failed-or-interrupted")
        if not isinstance(error, (CaptureError, guest_contract.PreparationError, KeyboardInterrupt)):
            # Report code locations, never exception text, source lines or locals:
            # guestfs/command errors can contain guest data or staged secrets.
            frames = traceback.extract_tb(error.__traceback__)
            locations = ','.join(f'{Path(frame.filename).name}:{frame.lineno}:{frame.name}'
                                 for frame in frames)
            log(f'unexpected:{type(error).__name__}; locations:{locations}')
        phase = capture.state["phase"] if capture and capture.state else "before-validation"
        log(f"{category}; recovery-phase:{phase}", failure=True)
        if category.startswith("guard:source-running"):
            print('\033[31mprepare-vm: the selected VM is running. '
                  'Shut down the VM completely, then rerun tools/prepare-vm. '
                  'Both auto and manual modes require the VM to be powered off before starting.'
                  '\033[0m', file=sys.stderr)
        if category == "snapshot:metadata-missing":
            print("\033[31mprepare-vm: the recorded baseline has no matching libvirt snapshot metadata; "
                  "retain the disk and controller state; recover verified metadata or "
                  "prepare the powered-off guest and explicitly replace the baseline\033[0m", file=sys.stderr)
        print("\033[31mprepare-vm: resolve the reported condition, then rerun tools/prepare-vm; retain snapshot and controller state\033[0m",
              file=sys.stderr)
        return 1
    finally:
        if source:
            source.close()


if __name__ == "__main__":
    def interrupted(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    sys.exit(main())
