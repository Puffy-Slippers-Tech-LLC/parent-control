"""Shared watch resource sampling and viewer selection."""

from collections import deque
from pathlib import Path
import time


class VMMemory:
    """One minute of host RSS from the existing authenticated VM feed."""

    def __init__(self):
        self.history = deque(maxlen=60)
        self.last = None
        self.instance = None

    def chart(self, meta):
        now = time.monotonic_ns()
        memory = meta.get('memory')
        valid = (isinstance(memory, dict)
                 and all(type(memory.get(key)) is int and memory[key] >= 0
                         for key in ('rss_kib', 'maximum_kib', 'instance', 'sample_ns'))
                 and memory['maximum_kib'] > 0
                 and 0 <= now - memory['sample_ns'] < 3_000_000_000)
        identity = (meta.get('run'), memory['instance']) if valid else None
        if valid and identity != self.instance:
            self.history.clear()
            self.last = None
            self.instance = identity
        if valid and memory['sample_ns'] != self.last:
            self.last = memory['sample_ns']
            self.history.append((self.last, memory['rss_kib']))
        # A stable scale includes QEMU overhead above configured guest RAM.
        scale = max([memory['maximum_kib']] + [value for _, value in self.history]) if valid else 1
        segments, segment, previous = [], [], None
        for stamp, reading in self.history if valid else ():
            if stamp < now - 59_000_000_000:
                continue
            if previous is not None and stamp - previous > 2_500_000_000:
                if segment:
                    segments.append(segment)
                segment = []
            segment.append(((stamp - now + 59_000_000_000) / 59_000_000_000,
                            1 - reading / scale))
            previous = stamp
        if segment:
            segments.append(segment)
        return dict(text=f"{memory['rss_kib'] * 1024 / 1e9:.1f} GB" if valid else '—',
                    segments=segments, sample=self.last if valid else None)


class ResourceUsage:
    """Host utilization sampled once per second, without external commands."""

    def __init__(self, proc=Path('/proc'), block=Path('/sys/block'), clock=time.monotonic,
                 cgroups=Path('/sys/fs/cgroup'), sys_class=Path('/sys/class')):
        self.proc, self.block, self.clock = proc, block, clock
        self.cgroups = cgroups
        self.sys_class = sys_class
        self.previous_cpu = self.previous_disks = None
        self.last = None
        self.label = ''
        self.history = deque(maxlen=60)
        self.charts = []
        self.vms_running = False

    def vm_scopes(self):
        try:
            return [scope for scope in (self.cgroups / 'machine.slice').iterdir()
                    if scope.name.startswith('machine-qemu') and scope.name.endswith('.scope')]
        except FileNotFoundError:
            return []

    def vm_ram(self, scopes):
        """VM working set: charged memory less reclaimable inactive file cache."""
        if 'memory' not in (self.cgroups / 'cgroup.controllers').read_text().split():
            raise ValueError('cgroup v2 memory accounting unavailable')
        total = 0
        for scope in scopes:
            try:
                # Includes descendant emulator/vCPU/helper groups exactly once.
                # Keep guest RAM (including shmem), QEMU and kernel overhead;
                # exclude inactive disk cache that can be reclaimed by the host.
                current = int((scope / 'memory.current').read_text())
                stats = dict(row.split() for row in (scope / 'memory.stat').read_text().splitlines())
                inactive_file = int(stats['inactive_file'])
            except FileNotFoundError:
                if not scope.exists():  # VM stopped during this sample.
                    continue
                raise
            if current < 0 or inactive_file < 0:
                raise ValueError('invalid VM memory accounting')
            total += max(0, current - inactive_file)
        return total

    def cpu_temperature(self):
        # Intel package temperature. On AMD, prefer the die temperature to Tctl.
        channels = {'coretemp': ('temp1_input',), 'k10temp': ('temp2_input', 'temp1_input')}
        readings = []
        for sensor in (self.sys_class / 'hwmon').glob('hwmon*'):
            try:
                driver = (sensor / 'name').read_text().strip()
            except (OSError, ValueError):
                continue
            for channel in channels.get(driver, ()):
                try:
                    readings.append(int((sensor / channel).read_text()))
                except (OSError, ValueError):
                    continue
                break
        if not readings:
            for zone in (self.sys_class / 'thermal').glob('thermal_zone*'):
                try:
                    if (zone / 'type').read_text().strip() in ('x86_pkg_temp', 'cpu-thermal', 'cpu_thermal'):
                        readings.append(int((zone / 'temp').read_text()))
                except (OSError, ValueError):
                    continue
        return max(readings) / 1000 if readings else None

    def text(self, *, enabled=True):
        if not enabled:
            self.previous_cpu = self.previous_disks = self.last = None
            self.label = ''
            self.history.clear()
            self.charts = []
            self.vms_running = False
            return ''
        now = self.clock()
        if self.last is not None and now - self.last < 1:
            return self.label
        interval = now - self.last if self.last is not None else 0
        self.last = now
        cpu = memory = disk = host_memory = None
        vm_bytes = host_bytes = total_bytes = None
        try:
            # Guest counters are already included in user/nice; count them once.
            ticks = list(map(int, (self.proc / 'stat').read_text().splitlines()[0].split()[1:9]))
            total, idle = sum(ticks), ticks[3] + ticks[4]
            if self.previous_cpu is not None:
                elapsed, resting = total - self.previous_cpu[0], idle - self.previous_cpu[1]
                if elapsed > 0 and 0 <= resting <= elapsed:
                    cpu = 100 * (elapsed - resting) / elapsed
            self.previous_cpu = total, idle
        except (OSError, ValueError, IndexError):
            self.previous_cpu = None
        temperature = self.cpu_temperature()
        try:
            values = {key: int(value.split()[0]) for key, value in
                      (row.split(':', 1) for row in (self.proc / 'meminfo').read_text().splitlines())}
            if values['MemTotal'] > 0:
                total_bytes = values['MemTotal'] * 1024
                available = values['MemAvailable'] * 1024
                if 0 <= available <= total_bytes:
                    host_bytes = total_bytes - available
                    host_memory = 100 * host_bytes / total_bytes
        except (OSError, ValueError, IndexError, KeyError):
            pass
        self.vms_running = False
        try:
            scopes = self.vm_scopes()
            self.vms_running = bool(scopes)
            if total_bytes is not None:
                vm_bytes = self.vm_ram(scopes)
                memory = 100 * vm_bytes / total_bytes
        except (OSError, ValueError, IndexError, KeyError):
            pass
        try:
            disks = {}
            for row in (self.proc / 'diskstats').read_text().splitlines():
                fields = row.split()
                # Whole physical devices only: exclude partitions, loop devices
                # and stacked virtual mappings of the same underlying disks.
                if (self.block / fields[2] / 'device').exists():
                    disks[tuple(fields[:3])] = int(fields[12])
            if self.previous_disks is not None and interval > 0:
                # Use elapsed I/O busy time (iostat %util), rather than summed
                # request times, which double-count concurrent I/O. A busy
                # device is not necessarily at its throughput limit on NVMe.
                activity = [(busy - self.previous_disks[key]) / (interval * 10)
                            for key, busy in disks.items()
                            if key in self.previous_disks and busy >= self.previous_disks[key]]
                if activity:
                    disk = max(activity)
            self.previous_disks = disks
        except (OSError, ValueError, IndexError):
            self.previous_disks = None
        def percentage(value):
            return f'{max(0, min(100, value)):3.0f}%' if value is not None else '   —'
        self.history.append((now, cpu, memory, disk, host_memory))

        def history_segments(index):
            segments, segment, previous = [], [], None
            for sample in self.history:
                stamp, reading = sample[0], sample[index]
                if stamp < now - 59:
                    continue
                if reading is None or (previous is not None and stamp - previous > 2.5):
                    if segment:
                        segments.append(segment)
                        segment = []
                if reading is not None:
                    segment.append(((stamp - now + 59) / 59, 1 - max(0, min(100, reading)) / 100))
                previous = stamp
            if segment:
                segments.append(segment)
            return segments

        self.charts = []
        for index, (name, value) in enumerate(zip(('CPU', 'VM/Host RAM', 'Disk'), (cpu, memory, disk)), 1):
            text = percentage(value)
            if name == 'CPU' and temperature is not None:
                text += f' | {temperature:.0f}°C'
            if name == 'VM/Host RAM':
                vm_text = f'{vm_bytes / 1e9:.1f}' if vm_bytes is not None else '—'
                host_text = f'{host_bytes / 1e9:.1f}' if host_bytes is not None else '—'
                text = f'{vm_text}/{host_text} GB'
            chart = dict(label=name, text=text, segments=history_segments(index))
            if name == 'VM/Host RAM':
                chart['host_segments'] = history_segments(4)
            self.charts.append(chart)
        self.label = ' | '.join(f'{chart["label"]}: {chart["text"]}' for chart in self.charts)
        return self.label


def viewer_entries(entries, *, scope='all', vm_ids=None, current_vms=None):
    """Keep checkout UI workers, followed by one source per VM in ID order."""
    result, vms = {}, {}
    for entry, value in entries.items():
        if scope != 'all' and entry[0] != scope:
            continue
        if entry[1].startswith('ui-'):
            result[entry] = value
            continue
        if (scope == 'all' and current_vms is not None and entry[1] not in current_vms
                and not (value[2] or value[3])):
            # Other worktrees can retain a retired VM name/layout. Keep their
            # live controllers observable, without adding stale idle global tabs.
            continue
        previous = vms.get(entry[1])
        # Prefer the current controller, then a running unlocked display, over
        # an idle registration from another checkout. Ties keep discovery order.
        if previous is None or (value[3], value[2]) > (previous[1][3], previous[1][2]):
            vms[entry[1]] = entry, value
    ids = vm_ids or {}
    for entry, value in sorted(vms.values(), key=lambda item: (
            ids.get(item[0]) is None, int(ids.get(item[0]) or 0))):
        result[entry] = value
    return result


if __name__ == '__main__':
    # A resource-only bridge, also sent over SSH without a remote checkout.
    import json
    import sys

    usage = ResourceUsage()
    for line in sys.stdin:
        request = json.loads(line)
        if request.get('protocol') != 1:
            raise ValueError('Watch protocol 1 required')
        enabled = request.get('enabled', True)
        if type(enabled) is not bool:
            raise ValueError('Watch enabled must be boolean')
        print(json.dumps(dict(protocol=1, entries=[], runs=[], checkouts=[],
                              watch_launchers=[], watch_ssh=enabled,
                              capabilities=dict(sessions=False, artifacts=False),
                              resources=usage.text(enabled=enabled), resource_sample=usage.last,
                              resource_charts=usage.charts, vms_running=usage.vms_running)), flush=True)
