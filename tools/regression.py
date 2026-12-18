"""Run established suites, with a quiet dashboard and durable streaming report."""

from dataclasses import dataclass, fields, replace
from contextlib import ExitStack
import codecs
from datetime import datetime, timezone
import html
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import uuid

from host_dispatch import tool_host
from regression_events import PREFIX, completed_cases
from launcher_progress import format_duration
from regression_process import Control
from vm_controller_progress import publishing as controller_progress
import test_launcher as host
from regression_schedule import Job, WAITING_FOR_BRANCH, run_jobs
from regression_inputs import identity as source_identity
from regression_resources import Admission, PRESSURE_RECOVERY_SECONDS, vm_demand
from regression_ui import buckets as ui_buckets
from regression_unit import buckets as unit_buckets
from regression_cleanup import buckets as cleanup_buckets
from test_progress import percentage
from test_results import OBSERVATION_BLOCKED_STATUS
from vm_selection import vm_config


CATEGORY_NAMES = {
    'unit': 'Unit and contracts', 'component': 'Private D-Bus components',
    'ui': 'UI inventory', 'fixture-runtime': 'Fixture runtime',
    'source': 'Source and traceability', 'static': 'Static checks',
    'child-node': 'Child Node', 'child-gjs': 'Child GJS',
    'backend': 'Backend prerequisites', 'publish': 'Publishing tests',
    'publish-deb': 'DEB publishing tests', 'publish-rpm': 'RPM publishing tests',
    'system': 'Installed-system tests', 'e2e': 'Ready E2E scenarios',
    'traceability': 'Traceability', 'coverage': 'Python coverage',
    'check': 'Make check', 'component-all': 'Component checks',
    'fixtures': 'Test fixtures', 'artifacts': 'Package build A',
    'graphical-worker': 'Graphical worker containment', 'package-notice': 'Package notice lifecycle',
    'fast': 'Fast tests',
}

OBSERVATION_BLOCKED = 'Observation blocked'


def category_status(categories):
    if any(item.state == 'Failed' or item.failures for item in categories):
        return 1
    if any(item.state == OBSERVATION_BLOCKED for item in categories):
        return OBSERVATION_BLOCKED_STATUS
    return int(any(item.state != 'Passed' for item in categories))


def duration_text(seconds):
    if seconds >= 3600:
        return format_duration(seconds, short=True)
    minutes, seconds = divmod(max(0, int(seconds + 0.5)), 60)
    return f'{minutes:02d}:{seconds:02d}'


def authorization():
    from dev_privileges import check
    check('/usr/local/libexec/onpc-test-runner')
    installed = Path('/usr/local/libexec/onpc-test-runner').read_text()
    if any(option not in installed for option in ('--unattended', '--skip-backing-verification',
                                                  '--retention-run=')):
        raise ValueError('installed dispatcher needs ./setup.sh --test-tools-only')


@dataclass
class Category:
    name: str
    total: int | None = None
    done: int = 0
    state: str = 'Pending'
    failures: int = 0
    failed_nodeids: tuple[str, ...] = ()
    elapsed: float = 0.0
    started: float | None = None
    waiting: float = 0.0
    wait_reason: str = ''
    host: bool = False
    branch: int | None = None
    launch_order: int = 0
    nodeids: tuple[str, ...] | None = None
    phase: str = 'host'
    retry_category: str | None = None
    count_overall: bool = True
    resumed_nodeids: tuple[str, ...] = ()
    selection_args: tuple[str, ...] | None = None
    error_detail: str = ''  # Presentation only; never used for verdicts or retries.
    live_case: str = ''
    live_step: str = ''
    live_operation: str = ''
    inventory_preview: bool = False

    def vm_progress(self, text):
        """Carry shared labels across VM hosts without exposing raw guest logs."""
        suite = self.retry_category
        if text.startswith(suite + ':case='):
            self.live_case = text.partition('=')[2][:512]
            self.live_step = self.live_operation = ''
        elif text.startswith(suite + ':step='):
            self.live_step = text.partition('=')[2][:1024]
            self.live_operation = ''
        elif text.startswith(suite + ':operation='):
            self.live_operation = text.partition('=')[2][:512]
        elif text.startswith('test-artifacts: stage=build outcome=started'):
            self.live_step = 'Building the test package'
        elif text.startswith('fixture-bundle: transaction='):
            self.live_step = 'Preparing the runtime fixtures'
        elif stage := (re.fullmatch(r'check-system: \[(?:stage|transport):([a-z0-9-]+)\]', text)
                       or re.fullmatch(r'check-system: \[timing:stage=[a-z-]+ operation=([a-z0-9-]+) state=started\]', text)
                       or re.fullmatch(r'e2e-timing: stage=(snapshot-[a-z-]+) state=started', text)):
            self.live_operation = 'VM stage: ' + stage[1].replace('-', ' ')

    @property
    def progress_done(self):
        return self.done + len(self.resumed_nodeids)

    @property
    def progress_total(self):
        return None if self.total is None else self.total + len(self.resumed_nodeids)

    def duration(self, now):
        seconds = self.elapsed + (now - self.started if self.started is not None else 0)
        return duration_text(seconds)

    def stop_timer(self):
        if self.started is not None:
            self.elapsed += time.monotonic() - self.started
            self.started = None


class Dashboard:
    ANSI = re.compile(r'\x1b\[[?0-9;]*[A-Za-z]')

    def __init__(self, categories, stream=None):
        self.categories = categories
        self.additional_categories = []
        self.stream = stream or sys.stdout
        self.lines = 0
        self.terminal_size = None
        self.alternate_screen = False
        self.finished = False
        self.last = 0.0
        self.started = time.monotonic()
        self.host_started = None
        self.host_elapsed = None
        self.cleanup_started = None
        self.cleanup_elapsed = None
        self.control = None
        self.cleanup_finished = False
        self.controller_category = ('tests', 1, 1)
        self.controller_last = 0.0
        self.controller_key = None

    def controller(self, now, lines, *, force=False):
        if not hasattr(self.stream, 'controller'):
            return
        name, index, total = self.controller_category
        interrupted = self.control is not None and (
            self.control.interrupted or self.control.stopped.is_set())
        key = (name, index, total, interrupted)
        if not force and key == self.controller_key and now - self.controller_last < 5:
            return
        overall = next((self.ANSI.sub('', line) for line in lines
                        if self.ANSI.sub('', line).startswith('Overall - ')), '')
        summary = f'Category: {name} ({index}/{total}) | {overall}'
        if interrupted:
            summary += ' | ' + ('Shutdown finished' if self.cleanup_finished else 'Shutting down safely')
        elif self.finished:
            status = category_status(self.categories)
            summary += ' | ' + ('Passed' if status == 0 else
                                 OBSERVATION_BLOCKED if status == OBSERVATION_BLOCKED_STATUS else 'Failed')
        self.stream.controller(str(key), [summary])
        self.controller_key, self.controller_last = key, now

    @staticmethod
    def counts(done, failures, total):
        passed = max(0, done - failures)
        counts = f'\033[0m(\033[32m{passed}\033[0m/'
        if failures:
            counts += f'\033[31m{failures}\033[0m/'
        return counts + f'{total})'

    def category(self, item, now, *, show_counts=True):
        total = '?' if item.progress_total is None else str(item.progress_total)
        routine = (WAITING_FOR_BRANCH, 'waiting for required host jobs')
        reason = '' if item.wait_reason in routine else item.wait_reason
        if item.state == 'Pending':
            if item.wait_reason:
                suffix = ': ' + reason if reason else ''
                counts = f' ({total})' if show_counts else ''
                return f'\033[33m[Waiting] {item.name}{suffix}{counts}\033[0m'
            counts = f' ({total})' if show_counts else ''
            return f'\033[90m[Pending] {item.name}{counts}\033[0m'
        percent = ('?' if item.progress_total is None else
                   str(int(100 * item.progress_done / max(item.progress_total, 1))))
        label = {'Passed': '✓', 'Failed': '✗', 'Interrupted': '✗',
                 'Blocked': '✗'}.get(item.state, item.state)
        color = {'Passed': '0', 'Failed': '31', 'Interrupted': '31',
                 'Blocked': '31', OBSERVATION_BLOCKED: '33',
                 'Running': '97;1', 'Pending': '90'}[item.state]
        counts = (f' - {percent}% ' + self.counts(item.progress_done, item.failures, total)
                  if show_counts else '')
        return (f'\033[{color}m[{label}] {item.name}' + counts
                + f' - {item.duration(now)}'
                + (f' ({reason})' if reason else '') + '\033[0m')

    def branches(self, items, now, phase='host'):
        lines = []
        phase_elapsed = getattr(self, phase + '_elapsed')
        phase_started = getattr(self, phase + '_started')
        by_branch = {}
        for item in items:
            if item.branch is not None:
                by_branch.setdefault(item.branch, []).append(item)
        for branch, assigned in sorted(by_branch.items()):
            assigned.sort(key=lambda item: item.launch_order)
            if lines:
                lines.append('│')
            active = any(item.state == 'Running' for item in assigned)
            state = 'running' if active else 'idle' if phase_elapsed is None else 'finished'
            style = {'running': '\033[1m', 'idle': '\033[90m',
                     'finished': ('\033[0m' if all(item.state == 'Passed' for item in assigned)
                                  else '\033[1;31m')}[state]
            elapsed = sum(item.elapsed + (now - item.started if item.started is not None else 0)
                          for item in assigned)
            lines.append(f'{style}├─ Host branch {branch} — {state} - {duration_text(elapsed)}\033[0m')
            for index, item in enumerate(assigned):
                connector = '└─ ' if index == len(assigned) - 1 else '├─ '
                lines.append('│  ' + connector + self.category(item, now))
        unassigned = [item for item in items if item.branch is None]
        if unassigned:
            lines.append('│')
            lines.append('│  Unassigned host work — waiting for a branch and headroom')
            lines.extend('│    ' + self.category(item, now) for item in unassigned)
        if phase_elapsed is None:
            state = 'waiting for cleanup prerequisites' if phase == 'cleanup' else 'waiting for host work'
        else:
            state = 'passed' if all(item.state == 'Passed' for item in items) else 'incomplete or failed'
        elapsed = phase_elapsed
        if phase_started is not None:
            elapsed = (now - self.started if elapsed is None else
                       phase_started - self.started + elapsed)
        timing = '' if elapsed is None else f' — {duration_text(elapsed)} wall time'
        lines.append('│')
        join = 'Join cleanup prerequisites' if phase == 'cleanup' else 'Join host branches'
        summary = f'└─ {join} — {state}{timing}'
        lines.append(summary)
        return lines

    def render(self, now):
        lines = []
        # Preparation stays in reports and status accounting, but successful
        # preparation is no longer useful in the live case display.
        visible = [item for item in self.categories if item.count_overall or item.state != 'Passed']
        hosts = [item for item in visible if item.host]
        rendered = set()
        for item in visible:
            if item.retry_category == 'system':
                if 'system' not in rendered:
                    rendered.add('system')
                    checks = [other for other in self.categories
                              if other.retry_category == 'system' and other.count_overall]
                    if checks:
                        lines.extend(('│  ' if hosts else '') + line
                                     for line in self.system(checks, now))
                continue
            if item.host:
                if item.phase not in rendered:
                    rendered.add(item.phase)
                    if lines:
                        lines.append('│')
                    phase_items = [other for other in hosts if other.phase == item.phase]
                    if item.phase == 'cleanup':
                        heading = 'Cleanup safety prerequisites'
                        lines.append(heading)
                    lines.extend(self.branches(phase_items, now, item.phase))
            else:
                lines.append(('│  ' if hosts else '') + self.category(item, now))
        for item in visible:
            if item.state == 'Running':
                lines.extend('  ' + detail for detail in
                             (item.live_case, item.live_step, item.live_operation) if detail)
        counted = [item for item in (*self.categories, *self.additional_categories)
                   if item.phase != 'cleanup' and item.count_overall]
        failures = sum(sum(case in item.nodeids for case in item.failed_nodeids) if item.nodeids is not None
                       else min(item.failures, item.progress_done) for item in counted)
        passed = sum(max(0, item.progress_done - item.failures) for item in counted)
        total = (None if any(item.progress_total is None for item in counted) else
                 sum(item.progress_total for item in counted))
        overall_counts = getattr(self.stream, 'overall_counts', None)
        if overall_counts is not None:
            passed, failures, total = overall_counts(passed, failures, total)
        color = '31' if any(c.state in ('Failed', 'Interrupted', 'Blocked') for c in self.categories) else (
            '33' if any(c.state == OBSERVATION_BLOCKED for c in self.categories) else
            '0' if all(c.state == 'Passed' for c in self.categories) else '97;1')
        lines.append('')
        lines.append(f'\033[{color}mOverall - {percentage(passed, failures, total)}% '
                     + self.counts(passed + failures, failures, '?' if total is None else total)
                     + f' - {duration_text(now - self.started)}\033[0m')
        if self.control is not None and (self.control.interrupted or
                                        self.control.stopped.is_set()):
            notice = ('Tests interrupted. Shutdown finished; see cleanup results above.'
                      if self.cleanup_finished else
                      'Tests interrupted. Shutting down safely; please wait for cleanup to finish.')
            lines.append('\033[31;1m' + notice + '\033[0m')
        return lines

    def system(self, checks, now):
        """Summarize the selected checks without flooding each VM's dashboard."""
        state = next((state for state in ('Failed', 'Interrupted', OBSERVATION_BLOCKED, 'Blocked', 'Running')
                      if any(item.state == state for item in checks)),
                     'Passed' if all(item.state == 'Passed' for item in checks) else 'Pending')
        summary = Category(CATEGORY_NAMES['system'],
                           None if any(item.progress_total is None for item in checks) else
                           sum(item.progress_total for item in checks),
                           done=sum(item.progress_done for item in checks), state=state,
                           failures=sum(item.failures for item in checks),
                           elapsed=sum(item.elapsed + (now - item.started if item.started is not None else 0)
                                       for item in checks))
        lines = [self.category(summary, now)]
        # Keep the active check, admission reasons and failures actionable. Full
        # per-check results remain in the report and progress inventory.
        lines.extend('  ' + self.category(replace(item, name='Check: ' + item.name.removeprefix(
                         CATEGORY_NAMES['system'] + ' — ')), now, show_counts=False)
                     for item in checks
                     if item.state in ('Running', 'Failed', 'Interrupted', 'Blocked', OBSERVATION_BLOCKED)
                     or item.wait_reason)
        return lines

    @classmethod
    def fit(cls, line, width):
        """Keep each terminal row on one physical line, ignoring ANSI colors."""
        if len(cls.ANSI.sub('', line)) <= width:
            return line
        parts, remaining = [], max(0, width - 1)
        for part in re.split(r'(\x1b\[[0-9;]*[A-Za-z])', line):
            if cls.ANSI.fullmatch(part):
                parts.append(part)
            elif len(part) <= remaining:
                parts.append(part)
                remaining -= len(part)
            else:
                parts.append(part[:remaining])
                break
        return ''.join(parts) + '…\033[0m'

    @classmethod
    def fit_height(cls, lines, height, *, priority=None):
        """Keep live rows reachable by cursor-up, with urgent status visible."""
        if len(lines) <= height:
            return lines

        def category_priority(plain):
            if plain.startswith(('Overall - ', 'Running category [', 'Tests interrupted.')):
                return 0
            if any(f'[{state}]' in plain for state in ('Running', 'Waiting', '✗', OBSERVATION_BLOCKED)):
                return 1
            if plain.startswith(('├─ Host branch ', '└─ Join ')):
                return 2
            if plain in ('', '│'):
                return 4
            return 3

        # Preserve the tree's order after choosing which rows fit. The complete
        # category inventory remains in the report and non-terminal output.
        count = max(1, height - 1)
        priority = category_priority if priority is None else priority
        selected = sorted(sorted(range(len(lines)),
                                 key=lambda index: priority(cls.ANSI.sub('', lines[index])))[:count])
        visible = [lines[index] for index in selected]
        if height > 1:
            visible.insert(0, f'… {len(lines) - count} rows hidden; full details in run report')
        return visible

    def draw(self, *, force=False):
        if self.finished:
            return
        now = time.monotonic()
        if not force and now - self.last < 1:
            return
        self.last = now
        lines = self.render(now)
        self.controller(now, lines)
        if hasattr(self.stream, 'frame'):
            self.stream.frame(lines)
            return
        self.draw_lines(lines)

    def draw_lines(self, lines, *, priority=None):
        """Render a local or reconnected frame using this terminal's size."""
        if hasattr(self.stream, 'frame'):
            self.stream.frame(lines)
            return
        tty = self.stream.isatty()
        prefix = f'\033[{self.lines}F' if self.lines and tty else ''
        ending = '\n'
        if tty:
            # Query the terminal we actually draw into. shutil prefers LINES
            # and COLUMNS from the environment, which can outlive a resize and
            # let frames scroll beyond the reach of the next cursor-up.
            try:
                size = os.get_terminal_size(self.stream.fileno())
            except (OSError, ValueError):
                size = shutil.get_terminal_size()
            width = max(1, size.columns - 1)
            # Reserve a row for the trailing newline: cursor-up cannot reach
            # rows that have already scrolled out of the terminal viewport.
            lines = self.fit_height(lines, max(1, size.lines - 1), priority=priority)
            lines = [self.fit(line, width) for line in lines]
            if self.terminal_size is not None and size != self.terminal_size:
                # Resizing can reflow old rows, invalidating our cursor offset.
                prefix = '\033[H\033[2J'
            self.terminal_size = size
            if size.lines <= 1:
                prefix = '\r\033[2K'
                ending = ''
            if not self.alternate_screen:
                # Keep live frames out of scrollback, including rows pushed
                # beyond the viewport by terminal resize/reflow.
                self.alternate_screen = True
                prefix = '\033[?1049h\033[H\033[2J' + prefix
        self.stream.write(prefix + '\n'.join('\033[2K' + line for line in lines)
                          + ending + ('\033[J' if tty else ''))
        self.stream.flush()
        self.lines = len(lines)

    def restore_terminal(self):
        if self.alternate_screen:
            self.stream.write('\033[?1049l')
            self.stream.flush()
            self.alternate_screen = False
            self.lines = 0
            self.terminal_size = None

    def finish(self, *, reloading=False):
        """Leave one complete summary in the normal terminal history."""
        self.restore_terminal()
        if not self.finished:
            self.finished = True
            # Retire live details before publishing the durable summary; an
            # attached observer may still poll while evidence is finalized.
            if hasattr(self.stream, 'frame'):
                self.stream.frame([])
            if reloading:
                if hasattr(self.stream, 'controller'):
                    self.stream.controller('reload', ['run-tests: reload requested; completed work retained'])
                self.stream.flush()
                return
            self.controller(time.monotonic(), self.render(time.monotonic()), force=True)
            self.stream.write('\n'.join(self.render(time.monotonic())) + '\n')
            self.stream.flush()


class Report:
    def __init__(self, root):
        self.root = root
        self.observation = ExitStack()
        self.retention_session = None
        self.commands = []
        try:
            self.initialize(root)
        except BaseException:
            self.observation.close()
            if getattr(self, 'stream', None) is not None:
                self.stream.close()
            self.release_session(*sys.exc_info())
            raise

    def initialize(self, root):
        from test_storage import directory
        parent = directory('reports', root=root)
        for path in (parent, *parent.parents):
            if path.is_symlink():
                raise ValueError('report path contains a symlink')
        parent.mkdir(parents=True, exist_ok=True)
        name = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-') + uuid.uuid4().hex[:8]
        self.directory = parent / name
        from test_retention import retain, token, Store, VARIABLE
        if token() is None:
            # Cleanup-gate reports have no aggregate owner. Their controller
            # already holds checkout activity ownership for the report's life.
            # Give these reports their own bounded ring, just like reconnect
            # transcripts, without adopting fixture recovery authority.
            store = Store(directory('state', root=root) / 'standalone-reports')
            self.retention_session = store.execution_session()
            self.retention_session.__enter__()
        created = None
        try:
            self.directory.mkdir(mode=0o700)
            created = self.directory.stat()
            retain(self.directory)
        except BaseException:
            failure = sys.exc_info()
            try:
                if created is not None:
                    # A failed sync can follow a committed registration. Prove
                    # absence under the held source owner before removing even
                    # an empty creation; uncertainty preserves it.
                    journal, run = json.loads(os.environ[VARIABLE])
                    owner = Store(journal)
                    binding = owner.producer_binding()
                    with owner.locked(binding[1], 'writer.lock'):
                        state = owner.read(binding[1])
                        registered = (state is None or state['run'] != run or any(
                            record['path'] == str(self.directory)
                            for entry in [*state['history'], state] for record in entry['paths']))
                        if not registered:
                            current = self.directory.lstat()
                            if (current.st_dev, current.st_ino) != (created.st_dev, created.st_ino):
                                raise ValueError('report allocation changed after failed registration')
                            self.directory.rmdir()
            finally:
                self.release_session(*failure)
            raise
        try:
            self.stream = (self.directory / 'report.md').open('x', encoding='utf-8')
        except BaseException:
            self.release_session(*sys.exc_info())
            raise
        os.chmod(self.directory / 'report.md', 0o600)
        self.dirty = set()
        self.last_sync = time.monotonic()
        self.last_snapshot = -float('inf')
        self.pending_categories = None
        self.inventory = None
        self.inventory_revision = 0
        self.progress = None
        self.write('# Established regression run\n\nStarted: ' + name +
                   '\n\nLive output follows. A missing final result means an incomplete run.\n'
                   'Counts are pytest cases, registered VM executions/E2E variants, and '
                   'one check per non-pytest command. Pending roadmap cases are excluded.\n')

    def write(self, value):
        self.stream.write(value)
        self.stream.flush()
        self.dirty.add(Path(self.stream.name))

    def snapshot(self, categories, *, force=True):
        now = time.monotonic()
        if not force and now - self.last_snapshot < 1:
            self.pending_categories = categories
            return
        # Inventories are immutable tuples during execution. Keep their bytes
        # separate from ticking counts, rather than copying thousands of case
        # IDs through asdict and rewriting them on every progress publication.
        inventory = tuple((item.name, item.nodeids, item.resumed_nodeids) for item in categories)
        if inventory != self.inventory:
            revision = self.inventory_revision + 1
            # A status reader may still hold the previous snapshot. Retain its
            # immutable inventory so atomic replacement cannot cross its IDs.
            self.publish(f'inventory-{revision:03d}.json',
                         [dict(name=name, nodeids=nodes, resumed_nodeids=resumed)
                          for name, nodes, resumed in inventory])
            self.inventory = inventory
            self.inventory_revision = revision
        progress = [dict(
            {field.name: getattr(item, field.name) for field in fields(item)
             if field.name not in ('nodeids', 'resumed_nodeids')},
            done=item.progress_done, total=item.progress_total,
            inventory_file=f'inventory-{self.inventory_revision:03d}.json', inventory_index=index)
            for index, item in enumerate(categories)]
        # Forced calls still synchronize through checkpoint, but need not
        # replace an identical status file at every scheduling pass.
        if progress != self.progress:
            self.publish('progress.json', progress)
            self.progress = progress
        self.last_snapshot = now
        self.pending_categories = None

    def publish(self, name, value):
        path = self.directory / name
        temporary = path.with_suffix('.tmp')
        with temporary.open('w', encoding='utf-8') as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(value, stream, separators=(',', ':'))
            stream.flush()
        os.replace(temporary, path)
        self.dirty.add(path)
    def command(self, record):
        previous = next((item for item in self.commands if item['sequence'] == record['sequence']), None)
        if previous is not None:
            if previous != record:
                raise ValueError('closed command evidence changed')
            self.checkpoint(force=True)
            return
        self.publish(f'command-{record["sequence"]:03d}.json', record)
        self.commands.append(record)
        self.checkpoint(force=True)

    def resources(self, sample):
        path = self.directory / 'resources.jsonl'
        with path.open('a', encoding='utf-8') as stream:
            os.chmod(path, 0o600)
            stream.write(json.dumps(sample, sort_keys=True) + '\n')
            stream.flush()
        self.dirty.add(path)

    def schedule(self, event):
        with (self.directory / 'schedule.jsonl').open('a', encoding='utf-8') as stream:
            os.chmod(stream.name, 0o600)
            stream.write(json.dumps({'monotonic': time.monotonic(), **event}, sort_keys=True) + '\n')
            stream.flush()
        self.dirty.add(self.directory / 'schedule.jsonl')

    def checkpoint(self, *, force=False):
        # Keep output immediately readable, but do not turn thousands of test
        # events into synchronous disk barriers that close our own I/O gate.
        if self.pending_categories is not None:
            self.snapshot(self.pending_categories, force=force)
        now = time.monotonic()
        if not force and now - self.last_sync < 5:
            return
        inventories = {path for path in self.dirty if path.name.startswith('inventory-')}
        for path in sorted(inventories):
            with path.open('rb') as stream:
                os.fsync(stream.fileno())
        if inventories:
            # Persist both immutable payloads and their directory entries before
            # status can become durable with references to these revisions.
            self.sync_directory()
        for path in sorted(self.dirty - inventories):
            with path.open('rb') as stream:
                os.fsync(stream.fileno())
        if self.dirty:
            self.sync_directory()
        self.dirty.clear()
        self.last_sync = time.monotonic()

    def sync_directory(self):
        descriptor = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def release_session(self, *error):
        session, self.retention_session = self.retention_session, None
        if session is not None:
            session.__exit__(*(error or (None, None, None)))

    def close(self, *, release=True):
        try:
            try:
                if not self.stream.closed:
                    self.checkpoint(force=True)
            finally:
                try:
                    self.stream.close()
                finally:
                    self.observation.close()
        except BaseException:
            self.release_session(*sys.exc_info())
            raise
        if release:
            self.release_session()


class Execution:
    """A single category's decoder, durable output and result, coordinator-only."""

    def __init__(self, run, item, *, collect=False, events=False, units=None,
                 defer_failure_stop=False, command=()):
        self.run, self.item = run, item
        self.collect, self.events, self.units = collect, events, units
        self.defer_failure_stop = defer_failure_stop
        self.pending = b''
        self.decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        self.captured, self.finished, self.failed = [], set(), set()
        self.inventory_seen = False
        self.resume_empty = False
        self.fixture_failed = False
        self.vm_cleanup_failed = False
        self.infrastructure_failed = False
        self.argv = list(command)
        self.exit_status = None
        self.result_closed = False
        self.command_recorded = False
        self.output_tail = ''
        self.output_error_summary = ''
        self.observation_blocker = {}
        self.vm_hold_failed = False
        self.recording_case = None
        self.recording_failed = False
        from vm_run_times import Tracker
        self.run_times = Tracker(run.root, item.retry_category)
        run.sequence += 1
        self.sequence = run.sequence
        filename = f'category-{run.sequence:03d}.log'
        self.raw = (run.report.directory / filename).open('xb')
        os.chmod(self.raw.name, 0o600)
        try:
            item.state = 'Running'
            item.live_case = item.live_step = item.live_operation = ''
            item.started = time.monotonic()
            run.report.snapshot(run.categories)
            run.report.write('\n## ' + item.name + (' — collection' if collect else '')
                             + (f' — host branch {item.branch}' if item.branch is not None else '')
                             + '\n\nRaw output: [' + filename + '](' + filename + ')\n')
            run.dashboard.draw(force=True)
            if not collect and not events:
                from test_commands import CATEGORIES
                spec = CATEGORIES.get(item.retry_category)
                if spec is not None and spec.scope == 'vm':
                    args = item.selection_args or []
                    self.recording_case = args[0].removesuffix('.py') if args else item.retry_category
                    self.recording_event('started')
        except BaseException:
            self.close()
            raise

    def recording_event(self, kind):
        from vm_recording import report_event
        self.run_times.event(dict(kind=kind, nodeid=self.recording_case))
        record = report_event(self.run.root, self.item.retry_category,
                              dict(kind=kind, nodeid=self.recording_case),
                              timing_metadata=self.run_times.metadata)
        if kind == 'failure':
            self.recording_failed = True
        self.recording_result(record)

    def recording_result(self, record):
        from vm_recording import describe
        if record:
            text = describe(record)
            self.run.report.write('\n' + text + '\n')
            self.raw.write((text + '\n').encode())
            self.raw.flush()
            if record['failed']:
                self.item.error_detail += '\n' + text

    def line(self, raw):
        line = raw.decode('utf-8', errors='replace')
        if self.collect or line.startswith('run-tests: output='):
            self.captured.append(line)
        if not line.startswith(PREFIX):
            from launcher_render import clean
            text = clean(line).strip()
            if self.item.retry_category in ('system', 'e2e'):
                self.item.vm_progress(text)
            try:
                result = json.loads(text)
            except ValueError:
                self.output_tail = (self.output_tail + '\n' + text)[-8000:]
            else:
                # Decode complete records before bounding presentation text: a
                # qualification result can exceed the entire output-tail limit.
                # Metadata stays in the raw log, never in the Error panel.
                if isinstance(result, dict):
                    outcomes = result.get('outcomes', {})
                    failed = [(phase, outcome) for phase, outcome in outcomes.items()
                              if isinstance(outcome, dict) and outcome.get('outcome') == 'failed'
                              ] if isinstance(outcomes, dict) else []
                    if not failed and result.get('outcome') == 'failed':
                        failed = [('check', result)]
                    failures = []
                    for phase, outcome in failed:
                        code = outcome.get('category')
                        code = code if isinstance(code, str) else ''
                        reason = (code.split(':')[-1].replace('-', ' ').replace('_', ' ')
                                  if code else 'no reason supplied')
                        failures.append(f'{phase.capitalize()} failed: {reason}.' +
                                        (f' ({code})' if code else ''))
                    if failures:
                        self.output_error_summary = '\n'.join(failures)[:2000]
                        if (self.recording_case and not self.recording_failed
                                and not self.run.control.stopped.is_set()):
                            self.recording_event('failure')
                elif not isinstance(result, list):
                    self.output_tail = (self.output_tail + '\n' + text)[-8000:]
        if line.startswith(PREFIX):
            event = json.loads(line[len(PREFIX):])
            if event['kind'] == 'product-failure-observation' and event.get('outcome') == 'blocked':
                case, diagnostics = event.get('nodeid'), event.get('diagnostics')
                if isinstance(case, str) and isinstance(diagnostics, list):
                    detail = '\n'.join(message[:2000] for message in diagnostics[:12]
                                       if isinstance(message, str))[:4000]
                    self.observation_blocker = dict(case=case, detail=detail)
                return
            if event['kind'] == 'vm-repair-hold':
                from repair_hold import EVENT
                self.vm_hold_failed |= event['active'] is True
                print(EVENT + json.dumps(event), flush=True)
                return
            if event['kind'] == 'vm-cleanup':
                self.vm_cleanup_failed |= event.get('passed') is not True
                if self.run.checkpoint is not None:
                    self.run.checkpoint.queue_vm_cleanup = event.get('passed') is True
                    self.run.checkpoint.queue_vm_interrupted = event.get('interrupted') is True
                return
        if self.events and line.startswith(PREFIX):
            item = self.item
            if not self.collect:
                from vm_recording import report_event
                self.run_times.event(event)
                self.recording_result(report_event(self.run.root, item.retry_category, event,
                                                   timing_metadata=self.run_times.metadata))
            if event['kind'] == 'collection':
                if self.inventory_seen:
                    raise ValueError('duplicate test inventory event')
                self.inventory_seen = True
                self.resume_empty = event.get('resume_empty', False)
                if item.total is not None and item.total != event['total']:
                    raise ValueError('test inventory changed after collection')
                item.total = event['total']
                if 'nodeids' in event:
                    ids = tuple(event['nodeids'])
                    if len(ids) != item.total or len(set(ids)) != len(ids):
                        raise ValueError('invalid test inventory IDs')
                    if item.nodeids is not None and set(ids) != set(item.nodeids):
                        raise ValueError('test inventory IDs changed after collection')
                    item.nodeids = ids
                    if item.retry_category == 'system' and self.run.checkpoint is not None:
                        # Lifecycle prerequisites may replay retained passes;
                        # count only cases absent from this execution inventory.
                        item.resumed_nodeids = tuple(sorted(
                            set(item.resumed_nodeids) - set(ids)))
                elif item.nodeids is not None:
                    raise ValueError('missing test inventory IDs')
                if 'resumed_nodeids' in event:
                    resumed = tuple(event['resumed_nodeids'])
                    completed_cases(json.dumps(event['resumed_nodeids']))
                    if set(resumed) & set(item.nodeids or ()):
                        raise ValueError('invalid resumed test inventory IDs')
                    if item.resumed_nodeids and set(resumed) != set(item.resumed_nodeids):
                        raise ValueError('resumed test inventory IDs changed after collection')
                    item.resumed_nodeids = resumed
            elif event['kind'] == 'finished' and not self.collect:
                if event['nodeid'] in self.finished:
                    raise ValueError('duplicate test completion')
                if item.nodeids is not None and event['nodeid'] not in item.nodeids:
                    raise ValueError('uncollected test completion')
                self.finished.add(event['nodeid'])
                item.done = len(self.finished)
            elif event['kind'] == 'failure':
                # Repair the first observed failure before later fallout. A
                # lexical sort can select a dependent case and exhaust its
                # repair budget while the original cause remains untouched.
                if event['nodeid'] not in self.failed:
                    item.failed_nodeids += (event['nodeid'],)
                self.failed.add(event['nodeid'])
                item.failures = len(self.failed)
                if not item.error_detail and isinstance(event.get('detail'), str):
                    item.error_detail = event['detail'][-2000:]
                if event.get('when') in ('setup', 'teardown'):
                    self.fixture_failed = True
                    from test_retention import preserve_for_recovery
                    preserve_for_recovery()
            if not self.collect and self.run.checkpoint is not None:
                self.run.checkpoint.event(item.retry_category, event, self.failed)
            self.run.report.snapshot(self.run.categories, force=event['kind'] == 'failure')
            if event['kind'] == 'failure':
                self.run.report.checkpoint(force=True)
                if not self.run.continue_on_errors and not (self.defer_failure_stop or item.inventory_preview):
                    self.run.control.fail()
            self.run.dashboard.draw()
            if self.fixture_failed and not self.defer_failure_stop:
                # Refuse new branches as soon as the durable event arrives.
                # Waiting for pytest to exit permits unrelated work to start
                # while a fixture has already lost storage or cleanup safety.
                self.run.control.fail()

    def output(self, data):
        # Each fragment has a category label. UTF-8 and partial lines remain
        # independent even when several children stream their failures together.
        self.raw.write(data)
        self.raw.flush()
        self.run.report.dirty.add(Path(self.raw.name))
        self.run.report.write('\n<p><b>' + html.escape(self.item.name) + '</b></p>\n<pre>'
                              + html.escape(self.decoder.decode(data)) + '</pre>\n')
        self.pending += data
        while b'\n' in self.pending:
            raw, self.pending = self.pending.split(b'\n', 1)
            self.line(raw)

    def finish(self, status):
        item, run = self.item, self.run
        self.exit_status = status
        try:
            if self.pending:
                # Cancellation can interrupt a large inventory write midway
                # through its JSON record. The raw/report output already keeps
                # those bytes; an unterminated event is not result evidence.
                # Complete lines still pass every validation in output().
                if not (run.control.stopped.is_set() and self.events
                        and self.pending.startswith(PREFIX.encode())):
                    self.line(self.pending)
                self.pending = b''
            observation_blocked = (not self.collect and item.retry_category in ('system', 'e2e')
                                   and status == OBSERVATION_BLOCKED_STATUS)
            if observation_blocked and (item.failures or self.output_error_summary or self.vm_cleanup_failed):
                # Keep independently reported failure evidence repairable.
                observation_blocked = False
                status = 1
                self.infrastructure_failed = self.vm_cleanup_failed
            tail = self.decoder.decode(b'', final=True)
            run.report.write('\n' + html.escape(tail) + '\n' + item.name +
                             ' — Exit status: ' + str(self.exit_status) + '\n')
            if self.collect:
                item.state = 'Passed' if self.resume_empty and status == 0 else 'Pending' if status == 0 else 'Failed'
            else:
                if item.nodeids is not None and not self.inventory_seen and not run.control.stopped.is_set():
                    raise ValueError('missing test execution inventory')
                if not self.events and not observation_blocked and not run.control.stopped.is_set():
                    before = item.done
                    item.done = (min(item.total or 1, item.done + self.units)
                                 if self.units is not None else item.total or 1)
                    if status:
                        item.failures += item.done - before
                item.state = ('Failed' if self.fixture_failed or item.failures or self.vm_hold_failed and status else
                              OBSERVATION_BLOCKED if observation_blocked else
                              'Interrupted' if run.control.stopped.is_set() else
                              'Failed' if status or item.failures else
                              'Passed' if item.done == item.total else
                              'Running' if self.units else 'Failed')
            item.stop_timer()
            if item.state == 'Failed' and not item.error_detail:
                detail = self.output_error_summary or self.output_tail.strip()[-2000:]
                item.error_detail = (detail or f'Command exited with status {status}.')
            if item.state == OBSERVATION_BLOCKED:
                item.wait_reason = 'required product failure observations are incomplete'
                if run.checkpoint is not None:
                    run.checkpoint.queue_observation_blocker = dict(
                        self.observation_blocker, output=str(self.raw.name))
            if item.state == 'Failed':
                item.error_detail += '\nOutput: ' + str(self.raw.name)
            if self.recording_case:
                if item.state == 'Failed' and not self.recording_failed:
                    self.recording_event('failure')
                if item.state not in ('Interrupted', OBSERVATION_BLOCKED):
                    self.recording_event('finished')
                self.recording_case = None
            self.run_times.finish()
            self.result_closed = True
            run.report.snapshot(run.categories)
            run.dashboard.draw(force=True)
            if self.fixture_failed:
                raise ValueError('test fixture setup or cleanup failed; further host work refused')
            if (not self.collect and self.events and not observation_blocked
                    and status not in (0, 1) and not run.control.stopped.is_set()):
                self.infrastructure_failed = True
                from test_retention import preserve_for_recovery
                preserve_for_recovery()
                raise ValueError('test infrastructure failed; further host work refused')
            if item.state == 'Failed' and not (run.continue_on_errors or item.inventory_preview):
                run.report.checkpoint(force=True)
                run.control.fail()
            return status, '\n'.join(self.captured)
        finally:
            self.close()

    def close(self):
        self.item.stop_timer()
        if not self.raw.closed:
            try:
                self.run.report.checkpoint(force=True)
            finally:
                self.raw.close()
        if not self.command_recorded:
            from vm_selection import VARIABLE
            category = self.item.retry_category or self.item.name
            if category == 'coverage':
                # Coverage outputs are part of the command's actual result.
                # Validate their presence/type without copying them into proof archives.
                if self.item.state == 'Passed':
                    from test_retention import Store, VARIABLE as RETENTION_VARIABLE, directory, owner_descriptor, private
                    directories = [Path(line.removeprefix('run-tests: output='))
                                   for line in self.captured if line.startswith('run-tests: output=')]
                    try:
                        if len(directories) != 1:
                            raise ValueError('coverage command needs one output directory')
                        owner_descriptor()
                        journal, owner_run = json.loads(os.environ[RETENTION_VARIABLE])
                        store = Store(journal)
                        with store.opened() as journal_fd, store.locked(journal_fd, 'writer.lock', shared=True):
                            state = store.read(journal_fd)
                            if state is None or state['run'] != owner_run or state['finished']:
                                raise ValueError('coverage command has no active output owner')
                            target = directory(directories[0])
                            try:
                                info = os.fstat(target)
                                private(info)
                                record = dict(path=str(directories[0]), device=info.st_dev,
                                              inode=info.st_ino, mode=0o700)
                                if record not in state['paths']:
                                    raise ValueError('coverage output is not registered to this run')
                                for name in ('coverage.xml', '.coverage'):
                                    private(os.stat(name, dir_fd=target, follow_symlinks=False), regular=True)
                            finally:
                                os.close(target)
                    except (OSError, ValueError) as error:
                        self.item.state = 'Failed'
                        self.item.failures = max(1, self.item.failures)
                        raise ValueError('coverage command did not produce valid result files') from error
            status = ('diagnostic' if self.collect else
                      'failed' if self.item.state == 'Failed' else
                      'interrupted' if self.run.control.stopped.is_set() else
                      'passed' if self.result_closed and self.item.state == 'Passed' else 'diagnostic')
            record = dict(sequence=self.sequence, category=category, check=category,
                name=self.item.name, argv=self.argv,
                target=os.environ.get(VARIABLE, '') if category in ('system', 'e2e') else '',
                collect=self.collect, events=self.events,
                selected_ids=list(self.item.nodeids or ()), resumed_ids=list(self.item.resumed_nodeids),
                completed_ids=sorted(self.finished), failed_ids=list(self.item.failed_nodeids),
                exit_status=self.exit_status, state=self.item.state, status=status,
                cleanup='failed' if self.fixture_failed or self.infrastructure_failed else
                        'complete' if self.result_closed else 'pending',
                log=str(Path(self.raw.name)))
            self.run.report.command(record)
            self.command_recorded = True


class Run:
    def __init__(self, root, report, control, *, host_only=False,
                 host_builds=False, serial_builds=False, continue_on_errors=False, scope=None,
                 phases=None):
        self.root, self.report, self.control = root, report, control
        self.checkpoint = None
        self.continue_on_errors = continue_on_errors
        self.phases = phases if phases is not None else (
            ('host',) if host_only or host_builds else ('host', 'system', 'e2e'))
        self.serial_builds = serial_builds
        self.includes_vm = any(kind in self.phases for kind in ('system', 'e2e'))
        self.host_workers = (tool_host(root).host_test_concurrency
                             if (root / 'config/environment.json').exists()
                             else vm_config.DEFAULT_HOST_TEST_CONCURRENCY)
        self.verification_mode = ('not applicable; host-only run' if not self.includes_vm else
                                  'metadata-only; image contents are not scanned')
        self.report.write('\nScope: ' + (scope or ('complete regression' if
                          self.phases == ('host', 'system', 'e2e') else ' + '.join(self.phases))) + '\n')
        if scope is None:
            self.report.write('\nBuild scheduling: ' + ('after host join (serial comparison)' if serial_builds else
                              'qualified host companions') + '\n')
        self.report.write('\nVM backing verification: ' + self.verification_mode + '\n')
        self.report.write(f'\nHost test concurrency limit: {self.host_workers}\n')
        self.categories = [Category('Discovery and prerequisites', 1, count_overall=False)]
        self.dashboard = Dashboard(self.categories)
        self.dashboard.controller_category = (self.phases[0], 1, len(self.phases))
        self.dashboard.control = control
        self.artifacts = {}
        self.sequence = 0
        self.inputs = None
        self.admission = Admission(observe=self.observe_resources)
        self.vm_extras = []
        if self.includes_vm:
            self.report.observation.enter_context(controller_progress(root, report.directory))

    def prepare_vm_selections(self):
        from test_commands import execution_selections
        for kind, args in execution_selections(self.root, [(kind, []) for kind in self.phases
                                                         if kind in ('system',)]):
            if not args:  # The ordinary current-package system suite.
                continue
            item = Category(CATEGORY_NAMES[kind] + ' — ' + ' '.join(args),
                            1 if args[0].startswith('check_') else None,
                            retry_category=kind, selection_args=tuple(args))
            self.vm_extras.append((kind, args, item))

    def observe_resources(self, sample):
        self.report.resources({**sample, 'running_categories': [item.name for item in self.categories
                                                             if item.state == 'Running']})

    def result_status(self):
        return category_status(self.categories)

    def command(self, category, *args):
        if category == 'ui':
            return [str(self.root / 'tools/run-ui-tests'), '--unattended', *args]
        from vm_selection import arguments
        vm_args = arguments() if category in ('system', 'e2e') else []
        return [str(self.root / 'tools/run-tests'), category, '--unattended', *args, *vm_args]

    def resume_category(self, item, kind=None):
        kind = kind or item.retry_category
        if kind in ('unit', 'component', 'ui', 'fixture-runtime', 'coverage'):
            # Discover the current cases, then omit clear passes individually.
            return False
        if self.checkpoint is not None and self.checkpoint.retry_case and item.selection_args is not None:
            retry = self.checkpoint.retry_case
            if kind == 'system':
                selected, _ = self.system_resume_cases(item.selection_args)
                omit = retry not in selected
            else:
                omit = False
            if omit:
                # A focused retry omits sibling attempts without saving passes
                # or counting unexecuted work as coverage.
                item.total, item.done, item.state, item.count_overall = 0, 0, 'Passed', False
                return True
        from test_commands import system_check_selection
        check = system_check_selection(item.selection_args or ()) if kind == 'system' else None
        if check and self.checkpoint is not None:
            if check not in self.checkpoint.passed(kind):
                return False
            item.done, item.state = 1, 'Passed'
            return True
        # Builders must provide fresh validated paths for dependent commands.
        if self.checkpoint is None or kind == 'artifacts' or not self.checkpoint.complete(kind):
            return False
        item.retry_category = kind
        groups = self.checkpoint.entry(kind)['args'] if kind == 'system' else []
        if (kind == 'system' and item.selection_args is not None
                and groups and isinstance(groups[0], list)):
            selected, passed = self.system_resume_cases(item.selection_args)
            if passed - selected:
                raise ValueError('selection:resume-inventory-changed')
            item.nodeids = tuple(sorted(selected))
            item.total = len(selected)
        if item.total is None:
            item.total = max(1, len(self.checkpoint.passed(kind)))
        item.done, item.state = item.total, 'Passed'
        self.report.write('\nResume: previously completed category ' + kind + '\n')
        return True

    def known_failure(self, item, cases):
        checkpoint = self.checkpoint
        if checkpoint is None or checkpoint.results is None:
            return False
        entry = checkpoint.entry(item.retry_category)
        if entry is None:
            return False
        failure = checkpoint.results.select_failure(item.retry_category, checkpoint.family,
            cases, entry['args'])
        if failure is None:
            return False
        item.state = 'Failed'
        item.failed_nodeids = (failure['case'],) if failure['case'] else ()
        if item.failed_nodeids:
            item.done = item.failures = 1
        item.error_detail = 'Retained failure selected for repair; no test was rerun.'
        return True

    def command_environment(self, command, *, use_checkpoint=True):
        environment = host.environment(self.root)
        kind = ('ui' if Path(command[0]).name == 'run-ui-tests' else
                command[1] if Path(command[0]).name == 'run-tests' and len(command) > 1 else None)
        if (use_checkpoint and self.checkpoint is not None
                and kind in ('unit', 'component', 'ui', 'fixture-runtime', 'coverage')):
            from test_checkpoint import EXCLUDE, ONLY
            environment[EXCLUDE] = self.checkpoint.environment(kind)
            if self.checkpoint.retry_case:
                environment[ONLY] = self.checkpoint.retry_case
        return environment

    def system_resume_cases(self, options):
        import runpy
        from vm_selection import vm_config
        options, target = vm_config.extract(list(options), required=False)
        target = target or vm_config.selected()
        sys.path.insert(0, str(self.root / 'tests/integration'))
        try:
            import system_runner
        finally:
            sys.path.pop(0)
        dispatcher = runpy.run_path(str(self.root / 'tools/onpc-test-runner'))
        inventories = {area: system_runner.collect_area_cases(area)
                       for area in system_runner.AREA_SOURCES}

        def identities(options):
            from test_commands import system_check_selection
            check = system_check_selection(options)
            if check:
                return {check}
            # Reuse the dispatcher's public parser, then read only its
            # normalized selectors; do not implement another CLI parser.
            options, selector = vm_config.extract_selector(list(options))
            from test_commands import vm_input_options
            native_inputs = '--native-inputs' in options or any(
                value == '--native-artifacts' or value.startswith('--native-artifacts=')
                for value in options)
            options, upgrade_inputs = vm_input_options('system', options)
            configured = vm_config.load(selector) if selector is not None else None
            if configured is not None and configured.name != target.name:
                raise ValueError('vm-config: resume target differs from selection')
            normalized = dispatcher['selection'](self.root,
                ['system', *(arg for arg in options if arg != '--unattended'),
                 '--vm', target.name],
                allow_missing_artifacts=True)
            normalized, configured = vm_config.extract(normalized, required=True)
            selectors = dict(arg.split('=', 1) for arg in normalized
                             if arg.startswith(('--area=', '--test=', '--id=')))
            selection = system_runner.resolve_selection(
                selectors.get('--area'), selectors.get('--test'), inventories=inventories,
                **({'recording_ids': selectors['--id']} if '--id' in selectors else {}),
                qualification_failure='--qualification-failure' in normalized,
                **({'native_inputs': True} if native_inputs else {}),
                fresh_install=upgrade_inputs or '--previous-artifacts' in normalized,
                target_family=configured.family,
                target_package_format=configured.require_package_format())
            return {execution.phase + '::' + execution.case_id
                    for execution in selection.executions}

        selected = identities(options)
        groups = self.checkpoint.entry('system')['args']
        groups = groups if groups and isinstance(groups[0], list) else [groups]
        siblings = set().union(*(identities(options) for options in groups))
        if self.checkpoint.retry_case and self.checkpoint.retry_case not in siblings:
            raise ValueError('case retry is outside the selected system inventory')
        passed = self.checkpoint.passed('system') & selected
        return selected, passed

    def resume_command(self, item, command):
        kind = item.retry_category
        passed = self.checkpoint.passed(kind) if self.checkpoint is not None else set()
        retry = self.checkpoint.retry_case if self.checkpoint is not None else None
        if (not passed and not retry) or kind not in ('system', 'e2e'):
            return command
        if kind == 'system':
            from test_commands import system_check_selection
            if system_check_selection(command[2:]):
                return command
            groups = self.checkpoint.entry(kind)['args']
            selected = passed
            if retry or groups and isinstance(groups[0], list):
                selected, passed = Run.system_resume_cases(self, command[2:])
            if retry:
                if retry not in selected:
                    raise ValueError('case retry is outside the selected system inventory')
                # The installed runner preserves any required lifecycle history.
                # These omissions are selection, never saved passing results.
                requested = ({node for node in selected - passed
                              if node.partition('::')[0] == self.checkpoint.retry_area}
                             if self.checkpoint.retry_area else {retry})
                return [*command, '--completed-cases=' + json.dumps(sorted(selected - requested))]
            item.resumed_nodeids = tuple(sorted(passed & selected))
            if not passed:
                return command
            return [*command, '--completed-cases=' + json.dumps(sorted(passed))]
        import runpy
        options = [arg for arg in command[2:] if arg != '--unattended']
        runner = runpy.run_path(str(self.root / 'tests/e2e/runner.py'))
        plan = runner['preflight'](options, root=self.root, allow_missing_artifacts=True)
        remaining = [case for case in plan['cases'] if
                     (case['case_id'] == retry if retry else case['case_id'] not in passed)]
        if retry and not remaining:
            raise ValueError('case retry is outside the selected E2E inventory')
        # If only suite finalization failed, rerun its final case to exercise
        # the controller and its cleanup rather than claiming an empty pass.
        remaining = remaining or plan['cases'][-1:]
        filtered = []
        skip_value = False
        for arg in options:
            if skip_value:
                skip_value = False
            elif arg in ('--scenario', '--id'):
                skip_value = True
            elif arg == '--ready' or arg.startswith(('--scenario=', '--id=')):
                continue
            else:
                filtered.append(arg)
        filtered.append('--id=' + ','.join(str(case['coverage_id']) for case in remaining))
        item.nodeids = tuple(case['case_id'] for case in remaining)
        item.total = len(remaining)
        item.resumed_nodeids = tuple(case['case_id'] for case in plan['cases']
                                    if case not in remaining and case['case_id'] in passed)
        return [*command[:2], '--unattended', *filtered]

    def execute(self, item, command, *, collect=False, events=False, units=None):
        from test_commands import system_check_selection
        if self.control.stopped.is_set():
            item.state = 'Interrupted'
            return 130, ''
        from launcher_reload import check
        check()
        item.retry_category = ('ui' if Path(command[0]).name == 'run-ui-tests' else
                               command[1] if Path(command[0]).name == 'run-tests' else None)
        if not collect and self.resume_category(item):
            return 0, ''
        if not collect:
            command = self.resume_command(item, command)
            if item.retry_category == 'system' and self.checkpoint is not None and not system_check_selection(command[2:]):
                # The controller announces the remaining resolved inventory.
                item.total = None
        if not collect and len(command) > 1 and command[1] in ('publish', 'publish-deb', 'publish-rpm', 'artifacts', 'fixtures', 'system', 'e2e'):
            # Fixture construction shares artifact admission: two CPU slots,
            # 4 GiB memory and the build I/O threshold, including target images.
            self.wait_for_resources(item, 'artifacts' if command[1] == 'fixtures' else command[1])
            if self.control.stopped.is_set():
                item.state = 'Interrupted'
                return 130, ''
        # VM controllers own failure handling, collection and the final suite
        # audit. Report their events immediately without cancelling that cleanup.
        # finish() still stops subsequent work after the controller exits.
        execution = Execution(self, item, collect=collect, events=events, units=units,
                              defer_failure_stop=len(command) > 1 and command[1] in ('system', 'e2e'),
                              command=command)

        def tick():
            # Serial builders and VM controllers also need observations during
            # execution, not just the sample that admitted their launch. Report
            # writes remain on the coordinator and retain normal cancellation.
            self.admission.update()
            self.report.checkpoint()
            self.dashboard.draw()

        try:
            vm_step = (self.checkpoint is not None and item.retry_category in ('system', 'e2e')
                       and 'queue_assignment' in self.checkpoint.state)
            def started():
                if vm_step:
                    self.checkpoint.queue_vm_started = True
                    self.checkpoint.queue_vm_cleanup = False
                    self.checkpoint.queue_vm_interrupted = False
            status = self.control.run(command, cwd=self.root,
                                      env=self.command_environment(command, use_checkpoint=not item.inventory_preview),
                                      output=execution.output, cooperative=True,
                                      tick=tick, started=started,
                                      **({'preserve_exit': True} if vm_step else {}))
            if vm_step:
                self.checkpoint.queue_vm_exit = status
            result = execution.finish(status)
            if item.retry_category == 'system' and system_check_selection(command[2:]):
                case = system_check_selection(command[2:])
                passed = item.state == 'Passed' or (vm_step and status == 0 and item.state == 'Interrupted')
                failed = item.state == 'Failed'
                # finish() may have stopped dispatch for this completed failure.
                if self.checkpoint is not None and (passed or failed):
                    self.checkpoint.event('system',
                        dict(kind='finished' if passed else 'failure', nodeid=case), set())
                if failed:
                    item.failed_nodeids = (case,)
            return result
        finally:
            execution.close()

    def wait_for_resources(self, item, kind):
        from launcher_reload import check
        if kind in ('system', 'e2e'):
            self.admission.demands[kind] = vm_demand(self.root)
        started = time.monotonic()
        previous = None
        while not self.control.stopped.is_set() and not self.admission.allows(kind, []):
            check()
            item.wait_reason = self.admission.reason
            if item.wait_reason != previous:
                self.report.write('\nScheduler: ' + item.wait_reason + '\n')
                self.report.snapshot(self.categories)
                previous = item.wait_reason
            self.report.checkpoint()
            self.dashboard.draw()
            self.control.stopped.wait(2)
        item.waiting += time.monotonic() - started
        item.wait_reason = ''
        if not self.control.stopped.is_set():
            check()

    def host_jobs(self, jobs, *, phase='host'):
        jobs = [job for job in jobs if not self.resume_category(job.item, job.item.retry_category or job.kind)]
        original_commands = [(job, job.command) for job in jobs]
        resolved_commands = {}
        for job, original in original_commands:
            if callable(original):
                def resolve(job=job, original=original):
                    command = original()
                    resolved_commands[id(job)] = command
                    return command
                job.command = resolve
            else:
                resolved_commands[id(job)] = original
        queued = time.monotonic()
        before = sum(job.item.elapsed for job in jobs)
        setattr(self.dashboard, phase + '_started', queued)
        setattr(self.dashboard, phase + '_elapsed', None)
        for job in jobs:
            job.item.host = True
            job.item.phase = phase

        def begin(job):
            # Bucket builders retain the public category explicitly. Resource
            # kinds and future command-name prefixes do not define ownership.
            # Do not evaluate deferred commands again just to label evidence.
            job.item.retry_category = job.item.retry_category or job.kind
            occupied = {other.item.branch for other in jobs if other.item.state == 'Running'}
            job.item.branch = next(branch for branch in range(1, self.host_workers + 1)
                                   if branch not in occupied)
            job.item.launch_order = self.sequence + 1
            job.item.waiting += time.monotonic() - queued
            job.item.wait_reason = ''
            self.report.schedule({'event': 'start', 'job': job.key or job.item.name,
                                  'phase': phase,
                                  'kind': job.kind, 'branch': job.item.branch,
                                  'companions': [other.kind for other in jobs
                                                 if other.item.state == 'Running'],
                                  'estimate_seconds': job.estimate,
                                  'requires': job.requires})
            return Execution(self, job.item, events=job.events,
                             command=resolved_commands[id(job)])

        def command(argv, output):
            return self.control.run(argv, cwd=self.root, env=self.command_environment(argv),
                                    output=output, cooperative=True)

        def waiting(job, reason):
            job.item.wait_reason = reason
            self.report.schedule({'event': 'waiting', 'job': job.key or job.item.name, 'reason': reason})
            self.report.write('\nScheduler: ' + job.item.name + ': ' + reason + '\n')
            self.report.snapshot(self.categories)
            self.dashboard.draw(force=True)

        def blocked(job, reason):
            job.item.state, job.item.wait_reason = 'Blocked', reason
            job.item.waiting = time.monotonic() - queued
            self.report.schedule({'event': 'blocked', 'job': job.key or job.item.name,
                                  'reason': reason, 'requires': job.requires})
            self.report.snapshot(self.categories)

        def tick():
            self.report.checkpoint()
            self.dashboard.draw()

        try:
            if phase == 'cleanup' and len(jobs) > 1 and hasattr(self.admission, 'overlap_ready'):
                # Sample CPU/memory headroom before the first bucket adds load.
                # Give hysteresis one recovery window plus a sample. This is bounded;
                # missing metrics and persistent pressure retain normal fallback.
                deadline = queued + PRESSURE_RECOVERY_SECONDS + 2
                while (not self.control.stopped.is_set() and time.monotonic() < deadline
                       and not self.admission.overlap_ready()):
                    for job in jobs:
                        if not job.item.wait_reason:
                            waiting(job, 'warming up cleanup parallel admission')
                    tick()
                    self.control.stopped.wait(.1)
            maximum = run_jobs(jobs, control=self.control, begin=begin, run_command=command,
                               max_workers=self.host_workers, admission=self.admission, waiting=waiting,
                               tick=tick, complete=self.complete_host, blocked=blocked)
        finally:
            for job, original in original_commands:
                job.command = original
            setattr(self.dashboard, phase + '_elapsed', time.monotonic() - queued)
            self.dashboard.draw(force=True)
        elapsed = time.monotonic() - queued
        executed = sum(job.item.elapsed for job in jobs) - before
        self.report.write(f'\n{phase.capitalize()} scheduling: wall={elapsed:.3f}s '
                          f'category-execution={executed:.3f}s maximum-active={maximum}\n')

    def complete_host(self, job, result):
        status, output = result
        if job.key in ('build-a', 'build-b', 'build-vm') and status == 0:
            matches = re.findall(r'^run-tests: output=(/[^\n]+/onpc-test-artifacts-[A-Za-z0-9_-]+)$', output, re.M)
            if (len(matches) != 1 or job.key in self.artifacts
                    or job.key != 'build-vm' and matches[0] in self.artifacts.values()):
                job.item.state = 'Failed'
                job.item.failures = max(1, job.item.failures)
                self.report.snapshot(self.categories)
                raise ValueError('package build output invalid; package-bearing suites refused')
            self.artifacts[job.key] = matches[0]
        self.report.schedule({'event': 'finish', 'job': job.key or job.item.name,
                              'phase': job.item.phase,
                              'kind': job.kind, 'state': job.item.state,
                              'elapsed_seconds': job.item.elapsed, 'waiting_seconds': job.item.waiting})

    def publishing_jobs(self, items):
        from test_commands import PUBLISH_CATEGORIES
        return [Job(kind, item, self.command(kind), estimate=estimate, key=kind)
                for kind, item, estimate in zip(PUBLISH_CATEGORIES, items, (360, 120), strict=True)]

    def build_jobs(self, publishing, builds):
        # Estimates come from retained complete runs; they only order work.
        # Deferred comparison arguments are resolved on the coordinator after
        # both successful builders have supplied distinct artifact directories.
        return [*(self.publishing_jobs(publishing)
                  if publishing is not None else []),
                Job('artifacts', builds[0], self.command('artifacts', 'build'),
                    estimate=7, key='build-a'),
                Job('artifacts', builds[1], self.command('artifacts', 'build'),
                    estimate=7, key='build-b'),
                Job('artifacts', builds[2], lambda: self.command('artifacts', 'compare',
                    self.artifacts['build-a'], self.artifacts['build-b']),
                    estimate=1, key='compare', requires=('build-a', 'build-b'))]

    def pytest_jobs(self, kind, inventory, args, *, exact=False):
        """Share module isolation and scheduling across host and selected runs."""
        if inventory.state == 'Passed' and not inventory.total:
            return []
        if os.environ.get('ONPC_TEST_REVERSE') == '1':
            # One worker recollects the original selection and reverses it once.
            return [Job(kind, inventory, self.command(kind, *args),
                        events=True)] if inventory.nodeids else []
        nodeids = (*inventory.nodeids, *inventory.resumed_nodeids)
        buckets = ui_buckets(nodeids) if kind == 'ui' else unit_buckets(nodeids, self.host_workers)
        retained = set(inventory.resumed_nodeids)
        items = []
        for bucket in buckets:
            pending = tuple(node for node in bucket.nodeids if node not in retained)
            items.append(Category(bucket.name, len(pending), nodeids=pending,
                                  resumed_nodeids=tuple(node for node in bucket.nodeids if node in retained),
                                  retry_category=kind, state='Pending' if pending else 'Passed'))
        position = self.categories.index(inventory)
        self.categories[position:position + 1] = items
        return [Job(bucket.kind, item,
                    self.command(kind, *args, *(item.nodeids if exact else bucket.paths)),
                    events=True, estimate=bucket.estimate)
                for bucket, item in zip(buckets, items, strict=True) if item.nodeids]

    def run(self):
        from test_commands import PUBLISH_CATEGORIES, suite_inventory
        self.prepare_vm_selections()
        inventory = suite_inventory(('host',))
        self.inputs = source_identity(self.root)
        self.report.write('\nInitial source inputs SHA-256 (informational): ' + self.inputs + '\n')
        if 'host' not in self.phases:
            return self.run_vm_only()
        discovery = self.categories[0]
        pytest_kinds = ('unit', 'component', 'ui', 'fixture-runtime')
        suites = [(CATEGORY_NAMES[kind], kind, inventory[kind]['args']) for kind in pytest_kinds]
        suite_items = [Category(name) for name, _, _ in suites]
        fixed = [(CATEGORY_NAMES.get(kind, inventory[kind]['description']), kind) for kind in inventory
                 if kind not in (*pytest_kinds, 'artifacts', *PUBLISH_CATEGORIES)]
        fixed_items = [Category(name, 1) for name, _ in fixed]
        publishing = [Category(CATEGORY_NAMES[kind], 1) for kind in PUBLISH_CATEGORIES]
        builds = [Category(name, 1) for name in ('Package build A', 'Package build B',
                                               'Package reproducibility')]
        system = Category(CATEGORY_NAMES['system']) if 'system' in self.phases else None
        if system is not None:
            system.selection_args = ()
        graphical = Category(CATEGORY_NAMES['e2e']) if 'e2e' in self.phases else None
        self.categories.extend([*suite_items, *fixed_items, *publishing, *builds])
        self.categories.extend([*(item for item in (system,) if item is not None),
                                *(item for _, _, item in self.vm_extras),
                                *(item for item in (graphical,) if item is not None)])
        discovery.state = 'Running'
        discovery.started = time.monotonic()
        self.dashboard.draw(force=True)

        # Collection uses the same launchers/selections as execution. No
        # manually maintained case counts or roadmap completion documents.
        selections = [(kind, args, item) for (_, kind, args), item in zip(suites, suite_items)]
        for kind, args, item in selections:
            if self.control.stopped.is_set():
                return
            status, _ = self.execute(item, self.command(kind, *args, '--collect-only', '-q'),
                                     collect=True, events=True)
            if status or (not item.total and item.state != 'Passed'):
                if self.control.stopped.is_set():
                    return
                raise ValueError('pytest collection failed or collected no tests')
        unit_jobs = self.pytest_jobs('unit', suite_items[0], ['-q', '--durations=0'])
        ui_jobs = self.pytest_jobs('ui', suite_items[2], [*inventory['ui']['args'], '-q', '--durations=0'])
        if self.includes_vm:
            ready = self.discover_vm(system, graphical)
            if self.control.stopped.is_set():
                return
            authorization()
        discovery.done, discovery.state = 1, 'Passed'
        discovery.stop_timer()

        estimates = {'component': 20, 'fixture-runtime': 12}
        jobs = [Job(kind, item, self.command(kind, *args, '-q'), events=True,
                    estimate=estimates[kind]) for (_, kind, args), item in zip(suites, suite_items)
                if kind not in ('unit', 'ui')]
        jobs.extend(unit_jobs)
        jobs.extend(ui_jobs)
        jobs.extend(Job(kind, item, self.command(kind, *inventory[kind]['args']), estimate=1)
                    for (_, kind), item in zip(fixed, fixed_items))
        package_jobs = self.build_jobs(publishing, builds)
        if not self.serial_builds:
            jobs.extend(package_jobs)
        self.host_jobs(jobs)
        if self.control.stopped.is_set():
            return
        if self.serial_builds:
            outcomes = {}
            for job in package_jobs:
                if not all(outcomes.get(key) for key in job.requires):
                    job.item.state = 'Blocked'
                    job.item.wait_reason = 'required host job failed'
                    self.report.snapshot(self.categories)
                    continue
                self.report.schedule({'event': 'start', 'job': job.key, 'kind': job.kind,
                                      'branch': None, 'companions': [], 'requires': job.requires,
                                      'estimate_seconds': job.estimate})
                result = self.execute(job.item, job.command() if callable(job.command) else job.command)
                if self.control.stopped.is_set():
                    return
                self.complete_host(job, result)
                outcomes[job.key] = job.item.state == 'Passed'
        if not self.includes_vm:
            return
        if any(job.item.state != 'Passed' for job in package_jobs):
            for item in (system, *(item for _, _, item in self.vm_extras), graphical):
                if item is not None:
                    item.state, item.wait_reason = 'Blocked', 'package qualification failed'
            self.report.snapshot(self.categories)
            return
        self.vm_tests(system, graphical, ready)

    def run_vm_only(self):
        """Prepare verified inputs; keep all selected VM work sequential."""
        discovery = self.categories[0]
        build = Category('Package input preparation', 1, count_overall=False)
        system = Category(CATEGORY_NAMES['system']) if 'system' in self.phases else None
        if system is not None:
            system.selection_args = ()
        graphical = Category(CATEGORY_NAMES['e2e']) if 'e2e' in self.phases else None
        self.categories.extend([build, *(item for item in (system,) if item is not None),
                                *(item for _, _, item in self.vm_extras),
                                *(item for item in (graphical,) if item is not None)])
        discovery.state, discovery.started = 'Running', time.monotonic()
        ready = self.discover_vm(system, graphical)
        if self.control.stopped.is_set():
            return
        # A queued standalone check or upgrade history does not consume the
        # current-package suite's bundle. Apply its existing resume selection
        # before preparing inputs, rather than only when executing that suite.
        if system is not None and self.resume_category(system, 'system'):
            system = None
        if system is None and not ready and not self.vm_extras:
            # Successful collection is not customer coverage. No executable
            # consumer needs package inputs or privileged VM prerequisites.
            self.categories.remove(build)
            discovery.done, discovery.state = 1, 'Passed'
            discovery.stop_timer()
            self.vm_tests(system, graphical, ready)
            return
        authorization()
        discovery.done, discovery.state = 1, 'Passed'
        discovery.stop_timer()
        if system is None and not ready:
            self.categories.remove(build)
            return self.vm_tests(system, graphical, ready)
        self.host_jobs([Job('artifacts', build, self.command('artifacts', 'prepare', '--for-vm'), key='build-a')])
        if self.control.stopped.is_set() or build.state != 'Passed':
            return
        self.vm_tests(system, graphical, ready)

    def cleanup_jobs(self, safety):
        buckets = cleanup_buckets(safety.nodeids, self.host_workers)
        items = [Category(bucket.name, len(bucket.nodeids), nodeids=bucket.nodeids,
                          host=True, phase='cleanup', retry_category='unit') for bucket in buckets]
        position = self.categories.index(safety)
        self.categories[position:position + 1] = items
        jobs = [Job(bucket.kind, item, self.command('unit', *bucket.paths, '-q', '--durations=0'),
                    events=True, estimate=bucket.estimate)
                for bucket, item in zip(buckets, items, strict=True)]
        self.host_jobs(jobs, phase='cleanup')
        if self.control.stopped.is_set():
            return
        if any(item.state != 'Passed' for item in items):
            raise ValueError('cleanup safety prerequisites failed; protected suites refused')
        # The scheduler has joined every worker; Execution validated each exact
        # inventory, completion and exit. Persist before reuse.
        self.report.snapshot(self.categories)
        self.report.checkpoint(force=True)
        import test_activity
        test_activity.record_cleanup(self.inputs)
        self.report.write('\nHost cleanup prerequisites: passed; owned host workers reuse '
                          'this gate for the current activity.\n')

    def discover_vm(self, system, graphical):
        if system is not None:
            status, listing = self.execute(system, self.command('system', '--list'), collect=True)
            if self.control.stopped.is_set():
                return []
            match = re.search(r'expected-executions: (\d+)', listing)
            if status or match is None:
                raise ValueError('installed-system inventory failed')
            system.total = int(match[1])
        if graphical is None:
            return []
        status, listing = self.execute(graphical, self.command('e2e', '--list', '--ready'), collect=True)
        if self.control.stopped.is_set():
            return []
        if status:
            raise ValueError('E2E inventory failed')
        inventory = json.loads(listing[listing.index('{'):])
        ready = [case['case_id'] for case in inventory['cases'] if case.get('category') != 'installed-system']
        graphical.total = len(ready)
        graphical.nodeids = tuple(ready)
        self.report.write('\nReady E2E variants: ' + ', '.join(ready) + '\n'
                          'Pending variants excluded: ' + str(len(inventory['excluded_pending_cases'])) + '\n')
        return ready

    def vm_tests(self, system, graphical, ready):
        artifacts = self.artifacts.get('build-a')
        if 'host' in self.phases and (system is not None or ready):
            build = Category('VM package input preparation', 1, count_overall=False)
            self.categories.insert(self.categories.index(system or graphical), build)
            self.host_jobs([Job('artifacts', build, self.command('artifacts', 'prepare',
                '--for-vm', '--candidate', artifacts), key='build-vm')])
            if self.control.stopped.is_set() or build.state != 'Passed':
                return
            artifacts = self.artifacts['build-vm']
        if system is not None:
            self.dashboard.controller_category = ('system', self.phases.index('system') + 1, len(self.phases))
            status, _ = self.execute(system, self.command('system', '--artifacts', artifacts), events=True)
            if status == OBSERVATION_BLOCKED_STATUS or self.control.stopped.is_set():
                return
            if status or system.state != 'Passed':
                raise ValueError('installed-system attempt failed; subsequent VM attempts refused')
        for kind, args, item in self.vm_extras:
            self.dashboard.controller_category = (kind, self.phases.index(kind) + 1, len(self.phases))
            status, _ = self.execute(item, self.command(kind, *args), events=kind == 'system' and not args[0].startswith('check_'))
            if status == OBSERVATION_BLOCKED_STATUS or self.control.stopped.is_set():
                return
            if status or item.state != 'Passed':
                raise ValueError('guarded VM check failed; subsequent VM attempts refused')
        if graphical is not None and ready:
            self.dashboard.controller_category = ('e2e', self.phases.index('e2e') + 1, len(self.phases))
            # One dispatcher invocation keeps prerequisite checks and the VM
            # lease at suite scope. The controller reports each case and stops
            # on case/transition failure; its final status includes suite cleanup.
            self.execute(graphical, self.command('e2e', '--artifacts', artifacts,
                                                 '--ready'), events=True)
        elif graphical is not None:
            graphical.state = 'Interrupted' if self.control.stopped.is_set() else 'Failed'
            if graphical.state == 'Failed':
                graphical.wait_reason = 'no ready E2E variants'
                self.report.write('\nE2E execution refused: no ready E2E variants; '
                                  'no customer scenarios executed. See '
                                  '`tests/e2e/scenarios.json` pending_reason fields '
                                  'for implementation and qualification blockers.\n')


def main(root=None, *, host_only=False, host_builds=False, serial_builds=False,
         continue_on_errors=False, selections=None, phases=None, stop_on_error=False, checkpoint=None,
         accounting=None):
    import test_retention
    import test_activity
    root = root or Path(__file__).resolve().parents[1]
    if checkpoint is not None:
        checkpoint.queue_finalized = False
        checkpoint.queue_vm_cleanup = False
        checkpoint.queue_vm_interrupted = False
        checkpoint.queue_vm_started = False
        checkpoint.queue_vm_exit = None
        checkpoint.queue_failures = []
        checkpoint.queue_observation_blocker = {}
    # Keep repeated interrupts cooperative through storage rotation/finalization,
    # including after the inner command controller has restored its handlers.
    with Control().installed() as storage_control:
        store = test_retention.Store(test_activity.retention_path(root))
        with store.execution_session():
            if storage_control.stopped.is_set():
                return 130
            status = retained_main(root,
                                   host_only=host_only, host_builds=host_builds,
                                   serial_builds=serial_builds, continue_on_errors=continue_on_errors,
                                   selections=selections, phases=phases, stop_on_error=stop_on_error,
                                   checkpoint=checkpoint, accounting=accounting)
        return 130 if storage_control.stopped.is_set() and status != 1 else status


def retained_main(root=None, *, host_only=False, host_builds=False, serial_builds=False,
                  continue_on_errors=False, selections=None, phases=None, stop_on_error=False, checkpoint=None,
                  accounting=None):
    root = root or Path(__file__).resolve().parents[1]
    report = None
    run = None
    status = 1
    failed = False
    reloading = False
    qualified = False
    from launcher_reload import ReloadRequested, STATUS as RELOAD_STATUS
    with Control().installed() as control:
        try:
            report = Report(root)
            if selections is None:
                run = Run(root, report, control, host_only=host_only,
                          host_builds=host_builds, serial_builds=serial_builds,
                          continue_on_errors=continue_on_errors, phases=phases)
            else:
                from regression_selection import SelectedRun
                run = SelectedRun(root, report, control, selections, stop_on_error=stop_on_error,
                                  accounting=accounting)
            run.checkpoint = checkpoint
            run.run()
            status = run.result_status()
            qualified = True
        except ReloadRequested:
            reloading, status = True, RELOAD_STATUS
        except (Exception, KeyboardInterrupt) as error:
            failed = not isinstance(error, KeyboardInterrupt)
            if report is None and failed:
                print(f'Report initialization failed: {type(error).__name__}: {error}',
                      file=sys.stderr)
            if report is not None:
                try:
                    report.write('\nRunner failure: ' + html.escape(str(error)) + '\n')
                except OSError:
                    if run is not None:
                        run.dashboard.restore_terminal()
                    print('Regression evidence storage failed; owned cleanup has finished.', file=sys.stderr)
            if run is not None:
                for item in run.categories:
                    if item.state == 'Running':
                        item.state = 'Failed'
        finally:
            if control.failure_stopped:
                status = 1
            elif control.stopped.is_set() and not failed:
                status = 130
            if reloading and run is not None and any(
                    item.failures or item.state == 'Failed' for item in run.categories):
                reloading, status = False, 1
            try:
                if run is not None:
                    run.dashboard.cleanup_finished = True
                    for item in run.categories:
                        item.stop_timer()
                        if item.state in ('Running', 'Pending'):
                            item.state = ('Pending' if reloading and status == RELOAD_STATUS else
                                          'Interrupted' if status == 130 else 'Blocked')
                    report.snapshot(run.categories)
                    if checkpoint is not None:
                        checkpoint.finish(run.categories)
                    report.write('\n## Final result\n\n' + ('Reload requested; progress retained' if reloading and status == RELOAD_STATUS else
                                 'Passed' if status == 0 else
                                 'Observation blocked. Owned cleanup finished.' if status == OBSERVATION_BLOCKED_STATUS else
                                 'Interrupted; owned child cleanup finished' if status == 130 else 'Failed') + '\n')
                    report.write('\nVM backing verification: ' + run.verification_mode + '\n')
                    summary = '\n'.join(run.dashboard.render(time.monotonic()))
                    report.write('\n<pre>' + html.escape(Dashboard.ANSI.sub('', summary)) + '</pre>\n')
                elif report is None:
                    print('\033[31m[✗] Report initialization - 0% (0/1)\033[0m')
            except (Exception, KeyboardInterrupt):
                qualified = False
                status = 1
                if run is not None:
                    run.dashboard.restore_terminal()
                print('Regression final evidence could not be saved; result is failed.', file=sys.stderr)
            finally:
                if run is not None:
                    try:
                        run.dashboard.finish(**({'reloading': True} if reloading and status == RELOAD_STATUS else {}))
                    except (Exception, KeyboardInterrupt):
                        qualified = False
                        status = 1
                        run.dashboard.restore_terminal()
                        print('Regression final display could not be saved; result is failed.', file=sys.stderr)
                if report is not None:
                    try:
                        report.close(release=False)
                    except (Exception, KeyboardInterrupt):
                        qualified = False
                        status = 1
                        print('Regression final evidence could not be synced; result is failed.', file=sys.stderr)
    if run is not None and run.includes_vm:
        try:
            from vm_recording import report_finished
            report_finished()
        except (Exception, KeyboardInterrupt) as error:
            qualified = False
            status = 1
            print(f'Regression recording finalization failed: {error}', file=sys.stderr, flush=True)
    if report is not None and (status == 1 or (run is not None and any(
            item.failures or item.state == 'Failed' for item in run.categories))):
        from vm_selection import PREPARATION_INSTRUCTIONS
        prompt = ('Investigate and fix the failures in '
              f'{(report.directory / "report.md").resolve()}. '
              'Read the adjacent progress.json for category results and follow '
              'any detailed evidence paths in the report. Fix the root causes, '
              'On a behavior mismatch, report expected versus actual behavior, never assume app behavior is expected and test expectation is wrong. '
              'Obtain developer confirmation before accepting the change or altering expectations unless that exact behavior change '
              'is already authorized. Never weaken, skip or delete a check to match the app. '
              'ONLY rerun the relevant checks, do NOT run more tests than necessary to validate the fixes, and report anything still unresolved. '
              'If the run was manually interrupted, ignore the interruption, and just fix the recorded failures. '
              + PREPARATION_INSTRUCTIONS)
        retries = list(dict.fromkeys(item.retry_category for item in run.categories
                                     if (item.failures or item.state == 'Failed')
                                     and item.retry_category)) if run is not None else []
        handoff = report.directory / 'failure.json'
        from vm_selection import VARIABLE
        failures = failure_targets(run.categories, vm=os.environ.get(VARIABLE, '')) if run else []
        try:
            handoff.write_text(json.dumps({'prompt': prompt, 'categories': retries,
                                          'failures': failures,
                                          'error_details': [dict(category=item.retry_category,
                                              detail=item.name + ': ' + item.error_detail)
                                              for item in run.categories
                                              if item.error_detail and item.retry_category]
                                              if run else []}, indent=2))
            handoff.chmod(0o600)
            with handoff.open('rb') as stream:
                os.fsync(stream.fileno())
            report.sync_directory()
            print(f'Failure handoff: {handoff.resolve()}', flush=True)
            print("For failure investigation, read and follow the handoff's prompt field.", flush=True)
        except OSError:
            qualified = False
            status = 1
            print('Regression failure handoff could not be saved; original report preserved.',
                  file=sys.stderr, flush=True)
    if report is not None:
        report.release_session()
    if checkpoint is not None:
        # This bounded attempt result is published only after all report and
        # command finalizers. The outer retention session must also exit before
        # the worker can submit it to the pass coordinator.
        checkpoint.queue_finalized = qualified
        checkpoint.queue_failures = list(dict.fromkeys(case for item in run.categories
            for case in item.failed_nodeids)) if run is not None else []
    if reloading and status == RELOAD_STATUS and not control.stopped.is_set():
        raise ReloadRequested()
    return status


def failure_targets(categories, *, vm=''):
    """Keep case identities separate from changing report paths and worker buckets."""
    targets = []
    for item in categories:
        if not item.retry_category or not (item.failures or item.state == 'Failed'):
            continue
        scope = vm if item.retry_category in ('system', 'e2e') else ''
        for case in item.failed_nodeids or ('',):
            target = dict(category=item.retry_category, case=case, vm=scope)
            if target not in targets:
                targets.append(target)
    return targets
