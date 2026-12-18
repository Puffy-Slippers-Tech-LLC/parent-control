"""Owner-serviced diagnostics and a separate command channel during a failure hold.

The root helper is the only client. Neither credentials nor checkout receipts
cross this endpoint. Abstract sockets disappear with their owner on a crash.
"""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import re
import socket
import struct
import tempfile
import threading
import time

PROBES = ('memory', 'cpu')
TOP_PROCESSES = 12
JOURNAL_LIMIT = 20
MEMORY_EVENTS = 'memory-events'

MEMORY_PROGRAM = '''import hashlib,json,pathlib,subprocess,time

def events(*filters):
    try:
        result = subprocess.run(['/usr/bin/journalctl', '--boot', '--quiet', '--no-pager',
            '--lines=20', '--output=json', '--output-fields=__MONOTONIC_TIMESTAMP', *filters],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
        if result.stderr or result.returncode not in (0, 1):
            return None
        if result.returncode == 1 and result.stdout:
            return None
        return [int(json.loads(line)['__MONOTONIC_TIMESTAMP'])
                for line in result.stdout.splitlines()]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError):
        return None

p=pathlib.Path
boot=hashlib.sha256(p('/proc/sys/kernel/random/boot_id').read_bytes()).hexdigest()
m={s[0].rstrip(':'):int(s[1]) for line in p('/proc/meminfo').read_text().splitlines()
   if len(s:=line.split())>1 and s[1].isdigit()}
v=dict(line.split() for line in p('/proc/vmstat').read_text().splitlines())
keys=('MemTotal','MemAvailable','MemFree','Cached','Buffers','SReclaimable','Shmem','SwapTotal','SwapFree')
pressure={}
for line in p('/proc/pressure/memory').read_text().splitlines():
    parts=line.split()
    pressure[parts[0]]=dict(item.split('=') for item in parts[1:])
sample = {'boot_sha256':boot,'sample_monotonic_ns':time.monotonic_ns(),
 'meminfo_kib':{k:m[k] for k in keys},
 'vmstat':{k:int(v[k]) for k in ('pswpin','pswpout','pgmajfault','oom_kill')},
 'pressure_total_us':{k:int(pressure[k]['total']) for k in ('some','full')}}
if journal:
    sample['oom_events_monotonic_us'] = {
        'kernel_kills': events('--dmesg', '--grep=[Oo]ut of memory: Killed process [0-9]+'),
        'systemd_oomd': events('_SYSTEMD_UNIT=systemd-oomd.service',
                               '--grep=[Kk]illed |[Mm]emory pressure|[Ss]wap usage')}
assert boot==hashlib.sha256(p('/proc/sys/kernel/random/boot_id').read_bytes()).hexdigest()
print(json.dumps(sample))
'''

CPU_PROGRAM = '''import collections,hashlib,json,os,pathlib,re,time

def boot():
    return hashlib.sha256(pathlib.Path('/proc/sys/kernel/random/boot_id').read_bytes()).hexdigest()

def snapshot():
    cpu = tuple(map(int, pathlib.Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
    pressure = pathlib.Path('/proc/pressure/cpu').read_text().splitlines()[0].split()
    vmstat = dict(line.split() for line in pathlib.Path('/proc/vmstat').read_text().splitlines())
    processes = {}
    with os.scandir('/proc') as entries:
        for entry in entries:
            if not entry.name.isdecimal():
                continue
            try:
                stat = pathlib.Path(entry.path, 'stat').read_text(errors='replace')
            except OSError:
                continue
            close = stat.rindex(')')
            name = re.sub('[^a-zA-Z0-9_.:-]', '_', stat[stat.index('(') + 1:close])[:15]
            fields = stat[close + 2:].split()
            processes[(entry.name, fields[19])] = (name or '_', int(fields[11]) + int(fields[12]))
    return time.monotonic_ns(), cpu, int(pressure[-1].split('=')[1]), vmstat, processes

identity = boot()
begin, cpu_before, pressure_before, vm_before, before = snapshot()
time.sleep(3)
end, cpu_after, pressure_after, vm_after, after = snapshot()
assert identity == boot()
by_name = collections.Counter()
for key in before.keys() & after.keys():
    name, ticks = after[key]
    delta = ticks - before[key][1]
    if delta > 0:
        by_name[name] += delta
cpu_delta = [current - previous for current, previous in zip(cpu_after, cpu_before)]
print(json.dumps(dict(boot_sha256=identity, sample_monotonic_ns=end, interval_ns=end-begin,
    ticks_per_second=os.sysconf('SC_CLK_TCK'), total_ticks=sum(cpu_delta),
    busy_ticks=sum(cpu_delta[:3] + cpu_delta[5:7]), pressure_some_us=pressure_after-pressure_before,
    swap_pages={k:int(vm_after[k])-int(vm_before[k]) for k in ('pswpin','pswpout')},
    matched_process_ticks=by_name.total(), processes=sorted(by_name.items(),
    key=lambda item: (-item[1], item[0]))[:''' + str(TOP_PROCESSES) + '''])))
'''


def address(vm):
    from vm_pool import identity
    return '\0onpc-vm-probe-' + identity(vm)


def peer_uid(peer):
    return struct.unpack('3i', peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]


def execute_held(vm, timeout, command, input_stream):
    """Forward validated guest arguments and open stdio, never keys or host paths."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
        peer.settimeout(timeout + 30)
        try:
            peer.connect(address(vm) + '-held')
        except ConnectionRefusedError:
            return None  # No hold. Only then may the normal guest login run.
        if os.geteuid() != 0 or peer_uid(peer) != 0:
            raise ValueError('vm-probe:untrusted-owner')
        args = ['--timeout', str(timeout), *(['--stdin'] if input_stream else []), '--', *command]
        request = json.dumps([int(os.environ['PKEXEC_UID']), args]).encode()
        socket.send_fds(peer, [request], [1, 2, 0] if input_stream else [1, 2])
        reply = peer.recv(2)
        if len(reply) != 1:
            raise ValueError('vm-probe:held-command-unconfirmed')
        return reply[0]


def _execute_held(lease, transport, peer):
    from vm_config import guest_command_arguments
    from vm_probe import input_payload
    peer.settimeout(2)
    if peer_uid(peer) != 0:
        return
    with ExitStack() as files:
        raw, fds, flags, _ = socket.recv_fds(peer, 131072, 3, socket.MSG_CMSG_CLOEXEC)
        for fd in fds:
            files.callback(os.close, fd)
        if flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
            return
        uid, args = json.loads(raw)
        if type(uid) is not int or uid != lease.live_probe.uid:
            return
        timeout, command, stdin = guest_command_arguments(args)
        if len(fds) != (3 if stdin else 2):
            return
        payload = None
        if stdin:
            payload = input_payload(files.enter_context(os.fdopen(fds[2], 'rb', closefd=False)))
        output = {name: files.enter_context(os.fdopen(fd, 'wb', closefd=False))
                  for name, fd in zip(('stdout', 'stderr'), fds)}
        def forward(data, stream):
            destination = output[stream]
            destination.write(data)
            destination.flush()
        lease.guard()
        transport.call(command, timeout=timeout, check=False, input=payload, on_stream=forward)
        status = transport.commands.last_returncode
        lease.guard()
        peer.send(bytes([status]))


@contextmanager
def held_commands(lease):
    """Only the failing owner serves exec, synchronously under its existing lease."""
    if lease.live_probe is None:
        yield lambda: time.sleep(.1)
        return
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        try:
            transport = diagnostic_transport(lease.live_probe.transport)
            listener.bind(address(lease.source.uuid) + '-held')
            listener.listen(1)
            listener.settimeout(.1)
        except OSError:
            yield lambda: time.sleep(.1)  # Diagnostics must never lose the hold.
            return

        def poll():
            try:
                peer, _ = listener.accept()
            except TimeoutError:
                return
            with peer:
                try:
                    _execute_held(lease, transport, peer)
                except Exception as error:
                    # No reply means unknown outcome. Never replay guest input.
                    print(f'vm-probe: held command failed ({type(error).__name__})', flush=True)

        yield poll


def counter(value):
    return type(value) is int and 0 <= value < 2**63


def validate(sample, probe='memory'):
    memory_fields = {'meminfo_kib', 'vmstat', 'pressure_total_us'}
    cpu_counters = {'interval_ns', 'ticks_per_second', 'total_ticks', 'busy_ticks',
                    'pressure_some_us', 'matched_process_ticks'}
    fields = memory_fields if probe == 'memory' else cpu_counters | {'swap_pages', 'processes'}
    if probe == 'memory' and isinstance(sample, dict) and 'oom_events_monotonic_us' in sample:
        fields.add('oom_events_monotonic_us')
        events = sample['oom_events_monotonic_us']
        if (type(events) is not dict or set(events) != {'kernel_kills', 'systemd_oomd'}
                or any(entries is not None and (type(entries) is not list
                       or len(entries) > JOURNAL_LIMIT or not all(map(counter, entries)))
                       for entries in events.values())):
            raise ValueError('vm-probe:invalid-oom-events')
    if (type(sample) is not dict or set(sample) != {
            'boot_sha256', 'sample_monotonic_ns', *fields}
            or not isinstance(sample['boot_sha256'], str)
            or re.fullmatch('[0-9a-f]{64}', sample['boot_sha256']) is None
            or not counter(sample['sample_monotonic_ns'])):
        raise ValueError('vm-probe:invalid-sample')
    if probe == 'cpu':
        processes = sample['processes']
        if (any(not counter(sample[key]) for key in cpu_counters)
                or not 0 < sample['interval_ns'] <= sample['sample_monotonic_ns']
                or not sample['ticks_per_second'] or not sample['total_ticks']
                or sample['busy_ticks'] > sample['total_ticks']
                or type(processes) is not list or len(processes) > TOP_PROCESSES
                or any(type(row) is not list or len(row) != 2 or type(row[0]) is not str
                       or re.fullmatch('[a-zA-Z0-9_.:-]{1,15}', row[0]) is None
                       or not counter(row[1]) or not row[1] for row in processes)
                or sum(row[1] for row in processes) > sample['matched_process_ticks']
                or len({row[0] for row in processes}) != len(processes)):
            raise ValueError('vm-probe:invalid-sample')
        groups = (('swap_pages', {'pswpin', 'pswpout'}),)
    else:
        groups = (
            ('meminfo_kib', {'MemTotal', 'MemAvailable', 'MemFree', 'Cached', 'Buffers',
                             'SReclaimable', 'Shmem', 'SwapTotal', 'SwapFree'}),
            ('vmstat', {'pswpin', 'pswpout', 'pgmajfault', 'oom_kill'}),
            ('pressure_total_us', {'some', 'full'}))
    for key, fields in groups:
        values = sample[key]
        if (type(values) is not dict or set(values) != fields
                or any(not counter(value) for value in values.values())):
            raise ValueError('vm-probe:invalid-sample')
    return sample


def diagnostic_transport(transport):
    """Never share mutable Commands state with the test or another probe."""
    from owned_commands import Commands
    from vm_transport import Transport
    if transport.commands.directory is None:
        raise ValueError('vm-probe:command-storage-required')
    commands = Commands()
    commands.directory = Path(tempfile.mkdtemp(prefix='live-probe-', dir=transport.commands.directory))
    commands.lock_fd = transport.commands.lock_fd
    commands.controller_fds = transport.commands.controller_fds
    return Transport(dict(transport.config), commands)


class Server:
    def __init__(self, lease, transport):
        self.uid = int(os.environ['PKEXEC_UID'])
        if os.geteuid() != 0 or self.uid <= 0 or lease.fd is None:
            raise ValueError('vm-probe:owner-required')
        config = dict(transport.config)
        if (lease.state['phase'] != 'running' or config['run'] != lease.state['run']
                or config['domain_uuid'] != lease.source.uuid
                or config['domain_id'] != lease.state['domain_id']):
            raise ValueError('vm-probe:running-transport-required')
        self.config = config
        # The probe thread uses the transport guard, never mutable lease state.
        self.transport = diagnostic_transport(transport)
        self.stop = threading.Event()
        self.finished = threading.Event()
        self.finished.set()  # No worker owns guest work until serve() begins.
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        try:
            self.socket.bind(address(config['domain_uuid']))
            self.socket.listen(1)
            self.socket.settimeout(.2)
            self.thread = threading.Thread(target=self.serve, name='live-vm-probe', daemon=True)
        except BaseException:
            self.socket.close()
            raise

    def serve(self):
        self.finished.clear()
        try:
            self._serve()
        finally:
            self.finished.set()

    def _serve(self):
        from watch_activity import operation, current

        while not self.stop.is_set():
            try:
                peer, _ = self.socket.accept()
            except TimeoutError:
                continue
            with peer:
                try:
                    peer.settimeout(2)
                    if peer_uid(peer) != 0:
                        continue
                    raw = peer.recv(256)
                    journal = raw == f'{MEMORY_EVENTS}:{self.uid}'.encode('ascii')
                    probe = ('memory' if journal else next((name for name in PROBES
                             if raw == f'{name}:{self.uid}'.encode('ascii')), None))
                    if self.stop.is_set() or probe is None:
                        continue
                    with operation(f'Probing guest {probe} during the active run', priority=3):
                        try:
                            size = 0
                            def bound(data, stream):
                                nonlocal size
                                size += len(data)
                                if size > 4096:
                                    raise ValueError('vm-probe:oversized-sample')
                            program = f'journal = {journal}\n' + MEMORY_PROGRAM if probe == 'memory' else CPU_PROGRAM
                            sample = validate(json.loads(self.transport.call(
                                ['/usr/bin/python3', '-I', '-c', program], timeout=15 if journal else 10,
                                on_stream=bound)), probe)
                            self.transport.guard(self.config)
                            result = dict(probe=probe, domain_uuid=self.config['domain_uuid'],
                                          run=self.config['run'], domain_id=self.config['domain_id'],
                                          sample=sample)
                            transcript = current()
                            if transcript is not None:
                                transcript.append('\n[VM probe] ' + json.dumps(result) + '\n')
                        except Exception:
                            result = {'error': 'vm-probe:sample-unavailable'}
                        peer.send(json.dumps(result).encode('ascii'))
                except OSError:
                    pass  # A disconnected diagnostic client never fails the test.

    def close(self):
        self.stop.set()
        # Drain the finite owned SSH command before its controller releases
        # ownership or changes the VM lifecycle. Never signal a foreign process.
        # A separate completion event remains authoritative even if an earlier
        # interrupted Thread.join() changed Python's thread bookkeeping.
        self.finished.wait()
        if self.thread.ident is not None:
            self.thread.join()
        self.socket.close()


def request(vm, uid, probe='memory'):
    if os.geteuid() != 0 or uid <= 0:
        raise ValueError('vm-probe:authenticated-helper-required')
    if probe not in PROBES:
        raise ValueError('vm-probe:unsupported-probe')
    def exchange(name):
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
            peer.settimeout(70)
            peer.connect(address(vm))
            if peer_uid(peer) != 0:
                raise ValueError('vm-probe:untrusted-owner')
            peer.send(f'{name}:{uid}'.encode('ascii'))
            return peer.recv(8193)

    try:
        # An owner started before this change can still return the counters.
        raw = (exchange(MEMORY_EVENTS) or exchange(probe)) if probe == 'memory' else exchange(probe)
        if len(raw) > 8192:
            raise ValueError('vm-probe:oversized-reply')
        result = json.loads(raw)
        if type(result) is not dict or result.get('error'):
            raise ValueError('vm-probe:sample-unavailable')
        if (set(result) != {'probe', 'domain_uuid', 'run', 'domain_id', 'sample'}
                or result['probe'] != probe or result['domain_uuid'] != vm
                or not isinstance(result['run'], str)
                or re.fullmatch('[0-9a-f]{32}', result['run']) is None
                or type(result['domain_id']) is not int or result['domain_id'] < 0):
            raise ValueError('vm-probe:invalid-owner-reply')
        validate(result['sample'], probe)
        return result
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError('vm-probe:no-active-owner-or-probe-unavailable') from error
