"""Request/response adapter for watch feeds and shared launcher sessions.

Feeds remain view only, without a listening port, VM lease or saved screenshots.
Session chat uses the launcher's existing owner-checked mailbox.
The extension requests at most one snapshot at a time over its private stdio.
"""

import argparse
import base64
from contextlib import redirect_stdout
import hashlib
import json
import re
import shlex
from pathlib import Path
import struct
import subprocess
import sys
import time
from urllib.parse import unquote, urlsplit
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from e2e_watch_viewer import AsyncFeed, Feed, activity_text, display_progress, progress_text, WAITING, CONNECTED
from ui_watch_transport import Feeds, label
from watch_checkouts import Discovery, checkout, identity, matching_files
from watch_model import ResourceUsage, VMMemory, viewer_entries
from watch_output import Output, SessionOutput, JsonReader, active_launchers, watch_closed, TAIL_BYTES
from tests.integration.watch_activity import TerminalControls

CASE_FIELDS = ('heading', 'description', 'step')
TASK_ID = r'[A-Za-z0-9][A-Za-z0-9._-]*'
TEXT_LIMIT = 2 * 1024 * 1024


def inline_video(stream):
    """Transfer the published WebM unchanged, bounded by the bridge limit."""
    limit = 64 * 1024 * 1024
    if stream.seek(0, 2) > limit:
        raise ValueError('Recording exceeds the inline transfer limit; open it on the source host.')
    stream.seek(0)
    data = stream.read(limit + 1)
    if not data:
        raise ValueError('Recording is empty.')
    if len(data) > limit:
        raise ValueError('Recording exceeds the inline transfer limit; open it on the source host.')
    return dict(kind='video', data=base64.b64encode(data).decode('ascii'))


def recording_artifact(uri, anchor, host, *, inline=True):
    """Read only a current publication in this host's remote operation store."""
    parsed = urlsplit(uri)
    path = Path(unquote(parsed.path))
    base = Path(anchor) / 'output/test-runs/host/remote'
    if (parsed.scheme != 'onpc-recording' or parsed.netloc != host
            or parsed.query or parsed.fragment or not path.is_absolute()
            or '..' in path.parts or not path.is_relative_to(base)):
        raise ValueError('Invalid recording URI or storage host.')
    parts = path.relative_to(base).parts
    if (len(parts) != 5 or re.fullmatch('[0-9a-f]{64}', parts[0]) is None
            or parts[1:4] != ('output', 'test-runs', 'recordings') or path.suffix != '.webm'):
        raise ValueError('Recording outside this host\'s managed remote storage.')
    from recording_storage import Store
    with Store(root=path.parents[3], create=False).open_published(path) as stream:
        if inline:
            return inline_video(stream)
        return dict(kind='file', uri=path.as_uri(), media_type='video/webm')


def remote_recording_artifact(uri):
    """Use current source for one read, preserving the remote host's checkout."""
    from host_dispatch import tool_host
    from vm_selection import vm_config
    root = Path(__file__).resolve().parents[1]
    document = vm_config.read_document(root / 'config/environment.json', validate_agent=False)
    host = vm_config.host_registry(document).get(urlsplit(uri).netloc)
    if host is None or host.name == tool_host(root, document).name:
        raise ValueError('Recording host is not a remote registered host.')
    from regression_process import Control
    from remote_sources import RemoteVM
    import test_launcher
    import test_source
    environment = test_launcher.environment(root)
    for variable in ('ONPC_TEST_VM', 'ONPC_VM_CHECKOUT', 'ONPC_VM_RECORDING_CONTROL',
                     'ONPC_TEST_FAMILY_WORK', 'ONPC_TEST_VM_WORKER', 'ONPC_TEST_VM_BATCH'):
        environment.pop(variable, None)
    data = bytearray()
    def received(block):
        if len(data) + len(block) > 96 * 1024 * 1024:
            raise ValueError('Recording response exceeds transfer limit.')
        data.extend(block)
    # A Watch request must not wait behind a repair past the bridge deadline.
    # Keep the source guard, returning its refusal as an artifact error instead.
    with test_source.reader(root, wait=False), Control().installed() as control:
        status = RemoteVM(root, host=host).run(control,
            ['/usr/bin/python3', '-B', str(root / 'tools/watch_webview.py'),
             '--root', str(root), '--recording', uri], env=environment,
            output=received, stderr_output=lambda block: None, timeout=60)
    if status:
        raise ValueError(f'Recording read failed on {host.name} (status {status}).')
    return json.loads(data)


def task_queue_artifact(path, task, *, inline):
    from watch_output import open_private
    with open_private(path) as stream:
        data = stream.read(TEXT_LIMIT + 1)
    if len(data) > TEXT_LIMIT:
        raise ValueError('Task queue exceeds the text limit.')
    text = data.decode('utf-8')
    row = re.search(rf'^\| \[x\] \|[ \t]*{re.escape(task)}[ \t]*\|',
                    text.split('## Deferred future work', 1)[0], re.MULTILINE)
    if not row:
        raise ValueError(f'Completed task {task} is no longer in the queue.')
    line = text.count('\n', 0, row.start())
    if inline:
        return dict(kind='text', text=text, line=line)
    return dict(kind='file', uri=path.as_uri(), media_type='text/markdown', line=line)


def status_spans(lines, *, session_waiting=False, launcher=False, branches=(), task_queue=None):
    """Keep status colors and emphasis without sending HTML or terminal controls."""
    from rich.text import Text
    from rich.console import Console
    from rich.style import Style
    from document_checks import references
    from launcher_render import BLUE, COMPACT_LINE, SESSION_LINE, clean, compact_text
    console = Console()
    git_names = re.compile(r'(?<![\w/.-])(?:' + '|'.join([
        *(re.escape(name) for name in sorted(branches, key=len, reverse=True)),
        r'[0-9a-fA-F]{64}', r'[0-9a-fA-F]{7,40}',
    ]) + r')(?![\w/-]|\.[\w/-])') if launcher else None
    rows = []
    waiting_heading = False
    for line in lines:
        compact = not launcher and isinstance(line, str) and line.startswith(COMPACT_LINE)
        text = line.copy() if isinstance(line, Text) else (
            compact_text(line) if compact else Text.from_ansi(
                line if launcher else line.replace(SESSION_LINE, '')))
        if not compact and '](' in text.plain:
            # Transcript rows include presentation indentation. Parse the prose
            # without treating that indentation as a Markdown code block.
            prose = text.plain.lstrip(' ')
            indent = len(text.plain) - len(prose)
            linked = Text()
            position = 0
            for reference in references(prose):
                try:
                    uri = urlsplit(reference.destination)
                except ValueError:
                    continue
                if (reference.kind != 'inline' or uri.scheme not in ('file', 'onpc-recording')
                        or (uri.scheme == 'file' and uri.netloc)
                        or uri.query or uri.fragment or not uri.path.startswith('/')
                        or not unquote(uri.path).endswith('.webm')):
                    continue
                start, end = indent + reference.start, indent + reference.end
                linked.append_text(text[position:start])
                label = text[indent + reference.label_start:indent + reference.label_end]
                label.stylize(Style(color=BLUE, underline=True, link=reference.destination))
                linked.append_text(label)
                position = end
            linked.append_text(text[position:])
            text = linked
        if task_queue and (completed := re.match(rf'^✓ (Task ({TASK_ID})):', text.plain)):
            # Completed briefs can be removed by the plan's close-out.
            text.stylize(Style(link=f'{task_queue}#task={completed[2]}'), *completed.span(1))
        if launcher:
            # Resolve branch names from Git and recognize Git object
            # IDs independently of the wording of an agent's closing summary.
            for match in git_names.finditer(text.plain):
                text.stylize('green', *match.span())
            # Preserve launcher emphasis as text spans in the webview, too.
            spans = []
            for segment in text.render(console):
                style = segment.style
                color = style.color if style else None
                # Match the Status session blue for launcher command emphasis,
                # including retained output using ANSI bright blue.
                if color and color.type.name == 'STANDARD' and color.number == 12:
                    color = Style(color=BLUE).color
                themed = color and (color.type.name == 'DEFAULT' or
                                   (color.type.name == 'STANDARD' and color.number in (0, 7, 15)))
                spans.append(dict(text=clean(segment.text), bold=bool(style and style.bold),
                                  link=style.link if style else None,
                                  color=color.get_truecolor().hex if color and not themed else None))
            rows.append(spans)
            continue
        summary_label = re.match(r'^(Tasks:|Total Duration:|Ended:)', text.plain)
        if summary_label:
            text.stylize('bold', 0, summary_label.end())
        family_progress = re.fullmatch(r'\S+ \| (?:system|e2e): \((\d+)/\d+\)', text.plain)
        if family_progress:
            text.stylize('green', *family_progress.span(1))
        heading = re.fullmatch(r'VM: (.+) \(([^()]*)\)', text.plain)
        if heading:
            text = text[4:]
            text.stylize('bold', 0, len(heading[1]))
            if session_waiting and heading[2] == 'Waiting for input':
                text = text[:len(heading[1])] + Text(' (')
                text.append('Waiting for session intervention',
                            style=Style(color='red', meta={'waiting': True}))
                text.append(')')
                waiting_heading = True
        match = re.search(r'Waiting for input', text.plain)
        if match:
            text.stylize('red', match.start(), match.end())
        if session_waiting and re.fullmatch(r'Paused\s*[—-]\s*waiting for your answer', text.plain.strip()):
            if waiting_heading:
                continue
            text = Text()
            text.append('Paused - waiting for your answer',
                        style=Style(color='red', meta={'waiting': True}))
        summary = re.fullmatch(r'(?:Round \d+: )?(Category: .+?) \| (Overall - .+)', text.plain)
        display_lines = ([Text('• ') + text[summary.start(index):summary.end(index)]
                          for index in (1, 2)] if summary else [text])
        for display_line in display_lines:
            spans = []
            for segment in display_line.render(console):
                style = segment.style
                color = style.color if style else None
                meta = style.meta if style else {}
                # Neutral terminal foregrounds must follow VS Code's light/dark theme.
                themed = color and (color.type.name == 'DEFAULT' or
                                   (color.type.name == 'STANDARD' and color.number in (0, 7, 15)))
                span = dict(text=clean(segment.text), bold=bool(style and style.bold),
                            compact=compact,
                            waiting=bool(meta.get('waiting')),
                            link=style.link if style else None,
                            color=color.get_truecolor().hex if color and not themed else None)
                if column := meta.get('vm_column'):
                    span['vm_column'] = column
                if (ended_at := meta.get('ended_at')) is not None:
                    span['ended_at'] = ended_at
                spans.append(span)
            rows.append(spans)
    return rows


def png(pixels, width, height, stride, *, rgba=False, red_first=False):
    """Encode already-validated frame bytes without GTK or extra dependencies."""
    channels = 4 if rgba else 3
    rows = bytearray()
    for y in range(height):
        source = pixels[y * stride:y * stride + width * 4]
        row = bytearray(width * channels)
        row[0::channels] = source[0 if red_first else 2::4]
        row[1::channels] = source[1::4]
        row[2::channels] = source[2 if red_first else 0::4]
        if rgba:
            row[3::channels] = source[3::4]
        rows.append(0)  # PNG filter: None
        rows.extend(row)

    def chunk(kind, data):
        return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data))

    encoded = (b'\x89PNG\r\n\x1a\n' +
               chunk(b'IHDR', struct.pack('!2I5B', width, height, 8, 6 if rgba else 2, 0, 0, 0)) +
               chunk(b'IDAT', zlib.compress(rows, 1)) + chunk(b'IEND', b''))
    return 'data:image/png;base64,' + base64.b64encode(encoded).decode('ascii')


def launcher_arguments(record, kind, *, branch, execution_plan=False, value=None):
    """Share the displayed action's arguments with its actual invocation."""
    if kind == 'resume' and not execution_plan and 'requested_argv' not in record:
        return ['--branch', branch, '--resume']
    test_controls = record.get('launcher') == 'run-tests' and kind in ('reload', 'watch-view', 'watch-ssh')
    argv = (record.get('stop_argv', record['argv']) if kind in ('stop', 'cancel-stop')
            else record['argv'] if kind == 'add-session' or test_controls
            else record.get('requested_argv', record['argv']))
    # Replace lifecycle switches; never replay a destructive reset.
    tokens = iter(argv)
    argv = []
    for arg in tokens:
        if arg == '--':
            argv.extend((arg, *tokens))
            break
        if arg == '--add-session':
            next(tokens, None)
        elif kind in ('watch-view', 'watch-ssh') and arg == '--tasks':
            next(tokens, None)
        elif kind in ('watch-view', 'watch-ssh') and arg.startswith('--tasks='):
            continue
        elif kind != 'resume' and arg in ('--watch-ssh', '--watch-view'):
            next(tokens, None)
        elif kind != 'resume' and arg.startswith(('--watch-ssh=', '--watch-view=')):
            continue
        elif not arg.startswith('--add-session=') and arg not in (
                '--stop', '--cancel-stop', '--resume', '--reload', '--reset', '--start-fresh'):
            argv.append(arg)
    if kind in ('stop', 'cancel-stop', 'add-session') or test_controls or 'requested_argv' not in record:
        argv = ['--branch', branch, *argv]
    if kind == 'add-session':
        return ['--add-session', '5', *argv]
    if kind in ('watch-view', 'watch-ssh'):
        return [f'--{kind}', value, *argv]
    return [f'--{kind}', *argv]


class Viewer:
    def __init__(self, root):
        self.root = root
        self.discovery = Discovery(root)
        self.branches = ()
        self.roots = {root: root.name}
        self.ui = {}
        self.vms = {}
        self.configured = {}
        self.images = {}
        self.outputs = {}
        self.launcher_reader = JsonReader()
        self.status_cache = {}
        self.span_cache = {}
        self.sent_runs = {}
        self.sent_cases = {}
        self.launcher_logs = {}
        self.launcher_controls = {}
        self.sessions = {}
        self.resources = ResourceUsage()
        self.vm_memory = {}
        self.artifact_links = set()
        self.case_links = set()
        self.run_times = None
        self.run_times_scope = None
        self.run_times_at = 0
        self.timing_records = {}
        self.recorded_cases = {}
        self.watch_targets = {}

    def cached_spans(self, root, kind, lines, *, branches=()):
        """Reuse unchanged rows when a streaming update changes the text tail."""
        key = root, kind
        previous = self.span_cache.get(key, {})
        current, rows = {}, []
        for line in lines:
            if isinstance(line, str):
                line_key = line, branches
                spans = current.get(line_key, previous.get(line_key))
                if spans is None:
                    spans = status_spans([line], launcher=kind == 'launcher', branches=branches)
                current[line_key] = spans
            else:
                # Rich Text is mutable; never cache it by object identity.
                spans = status_spans([line])
            rows.extend(spans)
        # Drop rows that left this body's bounded transcript.
        self.span_cache[key] = current
        return rows

    def timing_vm(self, root, name):
        # VMs known only from a live controller may lack registry metadata.
        vm = self.configured.get(root, {}).get(name)
        host = getattr(vm, 'host', None)
        return dict(family=getattr(vm, 'family', None) or name,
                    host=host.name if host else None,
                    package_format=getattr(vm, 'package_format', None))

    def case_times(self, wanted):
        """Cache each running case's latest time per VM across checkouts."""
        wanted = {(category, identifier) for category, identifier, _family in wanted}
        self.recorded_cases = {key: value for key, value in self.recorded_cases.items() if key in wanted}
        started = wanted - self.recorded_cases.keys()
        if started:
            from vm_run_times import load
            self.recorded_cases.update({key: {} for key in started})
            for root in self.roots:
                try:
                    rows = load(root)
                except (OSError, ValueError):
                    continue  # Estimates are optional; Run Time reports the error.
                for row in rows:
                    key = row['category'], str(row['id'])
                    if key not in started:
                        continue
                    times = self.recorded_cases[key]
                    name = row['vm']
                    if name not in times or row['completed_at'] > times[name][0]:
                        times[name] = row['completed_at'], row['seconds'], root
        return [dict(category=category, id=identifier, seconds=seconds, completed_at=completed,
                     **self.timing_vm(root, name))
                for (category, identifier), times in self.recorded_cases.items()
                for name, (completed, seconds, root) in times.items()]

    def launcher_command(self, action):
        """Resolve only a displayed, unchanged run into its public invocation."""
        from watch_output import read_json, active_run
        try:
            output = self.outputs.get(Path(action['root']))
            if action['kind'] in ('watch-view', 'watch-ssh'):
                from types import SimpleNamespace
                target = self.watch_targets.get(action['root'])
                if target is not None:
                    output = SimpleNamespace(root=target['root'], run=target['run'], execution_plan=False)
            if output is None or output.run is None or str(output.run) != action['run']:
                raise ValueError('Launcher changed; refresh before trying again.')
            run = active_run(output.run.parent, workflow=output.run.parent.name not in (
                'sessions', 'sessions-host') and not output.run.parent.name.startswith('vm-'),
                include_idle=True)
            if run != output.run:
                raise ValueError('Launcher changed; refresh before trying again.')
            if action['kind'] == 'close':
                if (watch_closed(run) or any(candidate == run for candidate, _name in
                                             active_launchers(output.root, JsonReader()))):
                    raise ValueError('Launcher is running or already closed; refresh before trying again.')
                record = read_json(run.parent / 'current.json', 4096)
                return dict(ok=True, root=str(output.root), run=str(run),
                            launcher=record.get('launcher', 'launcher'), argv=[])
            if action['kind'] == 'kill' and not any(
                    candidate == run for candidate, _name in active_launchers(output.root, JsonReader())):
                raise ValueError('Launcher is no longer active; refresh before trying again.')
            record = read_json(run.parent / 'current.json')
            allowance_key = None
            if action['kind'] == 'add-session':
                from launcher_runtime import SessionAllowance
                allowance_key = SessionAllowance(run).read().get('key')
                if (not any(candidate == run for candidate, _name in active_launchers(output.root, JsonReader()))
                        or allowance_key is None):
                    raise ValueError('No active session allowance; refresh before trying again.')
            name, argv = record.get('launcher'), record.get('requested_argv', record.get('argv'))
            if action['kind'] in ('watch-view', 'watch-ssh'):
                from watch_control import read as watch_settings, target
                if (name not in ('run-tests', 'fix-tests') or not any(
                        candidate == run for candidate, _name in active_launchers(output.root, JsonReader()))):
                    raise ValueError('Watch controls require a running run-tests or fix-tests launcher.')
                watch_settings(run)  # Missing policies use defaults; invalid policies refuse.
                if action['value'] == 'off' and (target(run).parent / 'watch-recording').exists():
                    raise ValueError('--record requires --watch-ssh on and --watch-view on')
            if action['kind'] in ('stop', 'cancel-stop'):
                argv = record.get('stop_argv', argv)
            if (not isinstance(name, str) or not re.fullmatch(r'[\w.-]{1,100}', name)
                    or not isinstance(argv, list) or any(not isinstance(arg, str) or '\0' in arg for arg in argv)):
                raise ValueError('Restart this launcher normally to publish its command parameters.')
            command = output.root / 'tools' / name
            if command.is_symlink() or not command.is_file():
                raise ValueError('Public launcher is unavailable.')
            return dict(ok=True, root=str(output.root), run=str(run), launcher=name,
                        allowance_key=allowance_key,
                        argv=([] if action['kind'] == 'kill' else
                              launcher_arguments(record, action['kind'], branch=self.roots[output.root],
                                                 execution_plan=output.execution_plan,
                                                 value=action.get('value'))))
        except (OSError, ValueError, KeyError, TypeError) as error:
            return dict(ok=False, error=str(error))

    def delete_run_times(self, tokens):
        from vm_run_times import delete
        try:
            if not tokens or any(token not in self.timing_records for token in tokens):
                raise ValueError('Run times are no longer published; refresh before deleting.')
            for token in dict.fromkeys(tokens):
                root, record = self.timing_records[token]
                if root not in self.roots:
                    raise ValueError('Checkout is no longer available.')
                delete(root, record)
            return dict(ok=True)
        except (OSError, ValueError, KeyError, TypeError) as error:
            return dict(ok=False, error=str(error))
        finally:
            self.run_times = None
            self.timing_records.clear()

    def launcher_queues(self):
        from launcher_queue import tickets
        rows, errors = [], []
        for root, branch in self.roots.items():
            checkout_errors = []
            try:
                rows.extend(dict(row, root=str(root), branch=branch)
                            for row in tickets(root, on_error=checkout_errors.append))
            except (OSError, ValueError, TypeError) as error:
                checkout_errors.append(str(error))
            errors.extend(f'{branch}: {error}' for error in checkout_errors)
        return rows, errors

    def cancel_ticket(self, action):
        from launcher_queue import cancel
        try:
            root = Path(action['root'])
            if root not in self.roots:
                raise ValueError('Checkout is no longer available.')
            cancel(root, action['ticket'], wait=False)
            return dict(ok=True)
        except (OSError, ValueError, TypeError) as error:
            return dict(ok=False, error=str(error))

    def artifact(self, request):
        """Serve only artifacts published by this reader, never arbitrary paths."""
        from watch_output import open_private
        uri = request['uri']
        try:
            parsed = urlsplit(uri)
            remote_recording = parsed.scheme == 'onpc-recording'
            if uri not in self.artifact_links and not remote_recording:
                raise ValueError('Artifact is no longer published by this reader.')
            task = re.fullmatch(rf'task=({TASK_ID})', parsed.fragment) if parsed.scheme == 'file' else None
            if ((parsed.scheme not in ('', 'file') and not remote_recording)
                    or (parsed.netloc and not remote_recording) or parsed.query
                    or (parsed.fragment and not task)):
                raise ValueError('Invalid artifact URI.')
            path = Path(unquote(parsed.path))
            if not path.is_absolute() or '..' in path.parts:
                raise ValueError('Invalid artifact path.')
            if remote_recording:
                from host_dispatch import tool_host
                for root in self.roots:
                    # Unrelated worktrees may retain an older registry schema.
                    # Only consult host metadata for a possible storage root.
                    if path.is_relative_to(root) and parsed.netloc == tool_host(root).name:
                        return recording_artifact(uri, root, parsed.netloc, inline=request['inline'])
                return remote_recording_artifact(uri)
            if uri in self.case_links or path.suffix == '.md':
                # Run Time case files and the Markdown linked by plan launchers.
                if not any(path.resolve().is_relative_to(root.resolve()) for root in self.roots):
                    raise ValueError('File outside checkout.')
                if task:
                    if path.suffix != '.md':
                        raise ValueError('Task queue must be a Markdown file.')
                    return task_queue_artifact(path, task[1], inline=request['inline'])
                if request['inline']:
                    if path.stat().st_size > TEXT_LIMIT:
                        raise ValueError('File exceeds inline limit.')
                    return dict(kind='text', text=path.read_text())
                return dict(kind='file', uri=path.as_uri(), media_type='text/plain')
            video = path.suffix == '.webm' and any(
                path.parent == root / 'output/test-runs/recordings' for root in self.roots)
            if not video:
                raise ValueError('Unsupported artifact.')
            with open_private(path) as stream:
                if not request['inline']:
                    return dict(kind='file', uri=path.as_uri(), media_type='video/webm')
                return inline_video(stream)
        except (OSError, ValueError) as error:
            return dict(error=str(error))

    def plan_queue_uri(self, output):
        from execution_plan import local_file
        from launcher_view import observed_plan
        try:
            try:
                projection = output.reader.read(output.run / 'plan-view.json')
            except FileNotFoundError:
                state = output.reader.read(output.run / 'checkpoint.json', limit=2 * 1024 * 1024)
                queue = state['plan_queue']
            else:
                queue = observed_plan(output.root, projection).queue
            return local_file(output.root, queue).as_uri()
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def run_status(self, session_root=None, session_roots=()):
        from launcher_render import clean
        from launcher_display import launcher_status_color, launcher_status_line
        branches = self.discovery.poll_branches()
        if branches is not None:
            self.branches = branches
        session_roots = set(session_roots)
        if session_root:
            session_roots.add(session_root)
        sections = []
        self.watch_targets = {}
        visible_bases = set()
        workflow_roots = {run: root for root in self.roots
                          for run, _name in active_launchers(root, self.launcher_reader,
                              include_idle=True, workflows_only=True, watch_visible_only=True)}
        workflow_bases = {run.parent: run for run in workflow_roots}

        def supervisor(run):
            if run is None:
                return None
            try:
                record = self.launcher_reader.read(run.parent / 'current.json', 4096)
                observer = Path(record['observer'])
                if record['run'] == run.name:
                    if re.fullmatch('[0-9a-f]{32}', observer.name):
                        # A newer parent run can precede its replacement child.
                        return workflow_bases.get(observer.parent)
            except (OSError, ValueError, KeyError, TypeError):
                pass
            return None

        def observe(root, run):
            owner = supervisor(run)
            if owner is not None:
                root, run = workflow_roots[owner], owner
            if run.parent not in self.outputs:
                self.outputs[run.parent] = Output(root, launcher_base=run.parent)

        for checkout_root in self.roots:
            # Child runners can be dispatched into another worktree. Their
            # progress already appears in the controlling workflow's section.
            candidates = list(active_launchers(checkout_root, self.launcher_reader,
                                               include_idle=True, watch_visible_only=True))
            visible_bases.update(run.parent for run, _name in candidates)
            from watch_control import read as watch_settings
            for run, name in active_launchers(checkout_root, self.launcher_reader):
                if name not in ('run-tests', 'fix-tests'):
                    continue
                target = dict(root=checkout_root, run=run, launcher=name, watch_controls=False)
                try:
                    target.update(watch_settings(run), watch_controls=True)
                except (OSError, ValueError, TypeError):
                    pass  # Publish unusable controls so global requests fail before dispatch.
                self.watch_targets[str(run.parent)] = target
            for run, _name in candidates:
                observe(checkout_root, run)
        # Discovery may learn a child's checkout before its parent's checkout.
        for output in tuple(self.outputs.values()):
            if output.run is not None:
                observe(output.root, output.run)
        for root, output in self.outputs.items():
            branch = self.roots[output.root]
            label, active, reset, data = output.poll()
            if root not in visible_bases:
                continue
            if reset or root not in self.launcher_logs:
                self.launcher_logs[root] = ''
                self.launcher_controls[root] = TerminalControls()
            if data:
                text = output.decoder.decode(self.launcher_controls[root].feed(data))
                self.launcher_logs[root] = (self.launcher_logs[root] + text)[-TAIL_BYTES:]
            if root not in self.sessions:
                self.sessions[root] = SessionOutput(output)
            session = self.sessions[root]
            session.poll()
            # Session discovery can observe a newly admitted owner after the
            # output poll. Do not publish the previous outcome beside live work.
            active = active or session.active
            repair_launcher = output.repair
            repair_session = session.active and repair_launcher
            closed = (output.run is not None and not active and not session.active
                      and watch_closed(output.run))
            if supervisor(output.run) is not None:
                continue
            status = '' if active else output.completion_status()
            if active and output.run is not None:
                try:
                    requested = self.launcher_reader.read(output.run / 'reload.json', 4096)
                    try:
                        accepted = self.launcher_reader.read(output.run / 'reload-accepted.json', 4096)
                    except FileNotFoundError:
                        accepted = None
                    if isinstance(requested, str) and requested != accepted:
                        status = 'Reload Requested'
                except (OSError, ValueError, TypeError):
                    pass
            if active and output.run is not None and any(
                    (output.run / marker).exists() for marker in ('stop', 'cancel')):
                status = 'Stop Requested'
                record = self.launcher_reader.read(output.run.parent / 'current.json', 4096)
                if (not record.get('cancel_stop') or any(
                        (output.run / marker).exists() for marker in ('stopping', 'cancel'))):
                    status = 'Stopping'
            lines = []
            error_lines = []
            summary = []
            status_index = 0
            steps = []
            status_available = True
            if output.run is not None:
                try:
                    steps, details = output.status(active)
                    if not status and repair_session:
                        status = 'Repairing'
                    if active and not status and output.closing_task(steps, session_inactive=not session.active):
                        status = 'Closing Task'
                    summary = output.task_summary(active)
                    lines = [*summary, *(['─'] if summary else [])]
                    lines.extend(line for step in steps
                                 for line in step['lines'] if not clean(line).startswith('Status: '))
                    status_index = len(summary) if summary else len(lines)
                    if details:
                        if lines:
                            lines.append('─')
                        lines.extend(details)
                except (OSError, ValueError, KeyError, TypeError):
                    lines = ['Run status unavailable']
                    error_lines = ['Error status unavailable']
                    status_available = False
            session_run = session.run if session.active else None
            session_number = None
            session_allowance = None
            # Retain the attempt number through verification, but mark the
            # transcript inactive when its agent and pending questions finish.
            session_inactive = not session.active
            if output.execution_plan:
                try:
                    state = output.reader.read(output.run / 'checkpoint.json', limit=2 * 1024 * 1024)
                    number = state.get('task_sessions')
                    if state.get('phase') != 'complete' and type(number) is int and number > 0:
                        session_number = number
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            try:
                allowance = output.reader.read(output.run / 'session-allowance.json')
                if (allowance.get('key') is not None
                        and type(allowance.get('used')) is int and type(allowance.get('limit')) is int):
                    session_number, session_allowance = allowance['used'], allowance['limit']
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
            question = session.panel.question if session.panel and session.panel.question else None
            waiting = bool(session.active and (question or session.panel.chat_state.get('status') in ('waiting', 'blocked')))
            deadline = question.get('deadline') if question else None
            if waiting and not any(re.fullmatch(r'Paused\s*[—-]\s*waiting for your answer',
                                               clean(line).strip())
                                   for line in lines):
                lines.append('Paused - waiting for your answer')
            # A new question replaces the old clock, even within the same session.
            prompt_id = question.get('id') if question else None
            status_value = status or ('Running' if active else output.completion_status() or 'Idle')
            status_color = launcher_status_color(status_value)
            status_detail = status_value
            if waiting:
                status_detail = 'Waiting for your answer'
            content_status = launcher_status_line(status_detail, status_color)
            if status_available and output.run is not None:
                try:
                    error_lines = output.error_status(steps,
                        status_override=(None if session.active and not waiting
                                         and status_value in ('Running', 'Repairing') else status_detail),
                        status_color=status_color)
                    content_status = error_lines[-1]
                except (OSError, ValueError, KeyError, TypeError):
                    error_lines = ['Error status unavailable']
            if status_available:
                if output.repair and any(clean(line).startswith('Repairing ') for step in steps
                                         for line in step['lines']):
                    # During repair, the failed runner's frame is stale. Show
                    # the same retained diagnostics as the Error tab instead.
                    lines = [*summary, *(['─'] if summary else []),
                             *(line for step in steps for line in step['lines']),
                             '─', *error_lines]
                else:
                    # The summary remains fixed above the scrolling test history.
                    lines.insert(status_index, content_status)
            signature = output.run, lines, session_run, waiting, deadline, prompt_id
            if self.status_cache.get(root, (None,))[0] != signature:
                task_queue = self.plan_queue_uri(output) if output.execution_plan else None
                self.status_cache[root] = signature, status_spans(
                    lines, session_waiting=waiting, task_queue=task_queue)
            session_view = None
            if str(root) in session_roots and session.panel:
                session_view = session.panel.webview()
                transcript = session_view.pop('lines')
                session_view['rows'] = self.cached_spans(root, 'session', transcript)
                session_view['input_enabled'] = session.input_enabled
                chat = session.panel.chat_state
                if session.panel.input_mode == 'chat' and chat.get('status') in ('running', 'waiting'):
                    if chat.get('model_session') == session.identity:
                        session_view['model_selection'] = dict(model=chat['model'], effort=chat['effort'],
                                                               options=chat.get('model_options', []))
                    if chat.get('skill_session') == session.identity:
                        session_view['skill_options'] = chat['skill_options']
            sections.append(dict(id=str(root), checkout=str(output.root), label=f'[{branch}]' +
                (f' {label}' + (f' ({status})' if status else '') if label else ''),
                active=active or session.active, closed=closed, status=status, rows=self.status_cache[root][1],
                status_color=status_color,
                run=str(output.run) if output.run is not None else None,
                launcher_output=self.launcher_logs[root],
                launcher_rows=self.cached_spans(root, 'launcher', self.launcher_logs[root].split('\n'),
                                                branches=self.branches),
                error_rows=self.cached_spans(root, 'error', error_lines),
                session=session.identity,
                session_active=session.active, repair_launcher=repair_launcher, repair_session=repair_session,
                session_number=session_number, session_inactive=session_inactive,
                session_allowance=session_allowance,
                session_waiting=waiting, session_deadline=deadline, session_question=prompt_id,
                session_view=session_view))
            sections[-1]['launcher_close'] = bool(output.run is not None and not active and not session.active)
            try:
                record = self.launcher_reader.read(output.run.parent / 'current.json') if output.run else {}
                sections[-1]['launcher_controls'] = record.get('run') == output.run.name and isinstance(record.get('argv'), list)
                name, argv = record.get('launcher'), record.get('requested_argv', record.get('argv'))
                policy = self.watch_targets.get(str(output.run.parent)) if active else None
                sections[-1]['watch_controls'] = bool(policy and policy['run'] == output.run
                                                     and policy['watch_controls'])
                if sections[-1]['watch_controls']:
                    sections[-1].update(watch_ssh=policy['ssh'], watch_view=policy['view'])
                if (sections[-1]['launcher_controls'] and isinstance(name, str)
                        and isinstance(argv, list) and all(isinstance(arg, str) for arg in argv)):
                    sections[-1]['launcher_command'] = shlex.join([f'tools/{name}',
                        *([] if 'requested_argv' in record else ['--branch', branch]), *argv])
                    kind = 'cancel-stop' if status == 'Stop Requested' else 'stop' if active or session.active else 'resume'
                    sections[-1]['launcher_action_command'] = shlex.join([f'tools/{name}',
                        *launcher_arguments(record, kind, branch=branch, execution_plan=output.execution_plan)])
                    sections[-1]['launcher_reload_command'] = shlex.join([f'tools/{name}',
                        *launcher_arguments(record, 'reload', branch=branch, execution_plan=output.execution_plan)])
                    sections[-1]['launcher_kill'] = active
                    if active and session_allowance is not None and status not in ('Stopping', 'Stop Requested'):
                        sections[-1]['launcher_add_session_command'] = shlex.join([f'tools/{name}',
                            *launcher_arguments(record, 'add-session', branch=branch, execution_plan=output.execution_plan)])
            except (OSError, ValueError, AttributeError, TypeError):
                sections[-1]['launcher_controls'] = False
        # VM selections have independent publications, but finished results
        # occupy one tile per launcher and branch. Use start time, not directory
        # mtime: a late-finishing older run must not replace a newer invocation.
        retained = [section for section in sections if section['run'] or section['session']]
        latest = {}
        identities = {}
        for section in retained:
            output = self.outputs[Path(section['id'])]
            try:
                record = self.launcher_reader.read(output.run.parent / 'current.json', 4096)
                if record.get('run') != output.run.name:
                    continue
                name = record.get('launcher') or output.label
                started = record.get('started_at')
                if not isinstance(started, (int, float)):
                    started = output.run.stat().st_mtime
                key = self.roots[output.root], name
                rank = started, section['id']
                identities[section['id']] = key, rank
                latest[key] = max(latest.get(key, rank), rank)
            except (OSError, ValueError, AttributeError, TypeError):
                continue
        return [section for section in retained if not section.pop('closed') and (section['active']
                or section['id'] not in identities
                or identities[section['id']][1] == latest[identities[section['id']][0]])]

    def close(self):
        self.discovery.close()
        for feeds in self.ui.values():
            feeds.close()
        for feed, _meta in self.vms.values():
            feed.close()

    def screen(self, entry, frame, visible, *, updates=False):
        if (not visible or frame == 'waiting' or (frame is not None
                and (frame[1]['state'] != 'live' or frame[1].get('watch_view') is False))):
            self.images.pop(entry, None)
            return {'screen': None}
        if frame is None or not frame[2]:
            return {}
        _sequence, meta, pixels, cursor = frame
        signature = (meta['width'], meta['height'], meta['stride'], meta['format'],
                     zlib.crc32(pixels), zlib.crc32(cursor),
                     *(meta[key] for key in ('cursor_on', 'cursor_x', 'cursor_y', 'hot_x', 'hot_y',
                                            'cursor_width', 'cursor_height')))
        previous = self.images.get(entry)
        if previous is not None and previous[0] == signature:
            return {}
        # Cursor movement must not re-encode an unchanged full-size desktop.
        encoded = (previous[1] if previous is not None and previous[0][:5] == signature[:5]
                   else png(pixels, meta['width'], meta['height'], meta['stride'],
                            red_first=meta['format'] in (0x20030888, 0x20038888)))
        self.images[entry] = signature, encoded
        image = dict(width=meta['width'], height=meta['height'])
        if not updates or previous is None or previous[0][:5] != signature[:5]:
            image['image'] = encoded
        if cursor and meta['cursor_on']:
            image['cursor'] = dict(image=png(cursor, meta['cursor_width'], meta['cursor_height'],
                meta['cursor_width'] * 4, rgba=True), x=meta['cursor_x'] - meta['hot_x'],
                y=meta['cursor_y'] - meta['hot_y'], width=meta['cursor_width'], height=meta['cursor_height'])
        return {'screen': image}

    def file_search(self, search):
        root = search['root']
        paths = []
        try:
            published = self.sent_runs.get(root)
            session = self.sessions.get(Path(root))
            if (published and published['session'] == search['session']
                    and published['session_view'] and published['session_view']['input_enabled']
                    and session and session.identity == search['session'] and session.panel
                    and session.panel.input_mode == 'chat' and session.current()):
                matches = matching_files(session.output.root, search['query'])
                if session.current():
                    paths = matches
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        return dict(id=search['id'], paths=paths)

    def snapshot(self, request):
        # A partial first inventory would remove retained panels after reconnect.
        # Leave time within the bridge's ten-second request deadline for rendering.
        if not self.discovery.ready.wait(timeout=5):
            raise TimeoutError('watch: initial checkout discovery timed out')
        result = None
        action = request.get('session_action')
        if action:
            try:
                session = self.sessions.get(Path(action['root']))
                if (session is None or session.panel is None
                        or session.identity != action['session']):
                    raise ValueError('Session changed; review the current session before sending.')
                question = session.panel.question
                if (action['kind'] != 'simplified' and action['question'] !=
                        (question['id'] if question else '')):
                    raise ValueError('Question changed; review the current session before sending.')
                if action['kind'] == 'simplified':
                    # This changes only the observer's presentation, including
                    # the retained transcript after its launcher has exited.
                    session.panel.simplified = not session.panel.simplified
                elif not session.current():
                    raise ValueError('Session changed; review the current session before sending.')
                elif action['kind'] == 'send':
                    if not session.input_enabled:
                        raise ValueError('This session is not accepting input.')
                    session.send(action['text'])
                elif action['kind'] == 'extend':
                    session.extend_deadline(action['text'])
                result = dict(id=action['id'], ok=True)
            except (OSError, ValueError) as error:
                result = dict(id=action['id'], ok=False, error=str(error))
        if request.get('reset'):
            self.images.clear()
        search = request.get('file_search')
        file_suggestions = self.file_search(search) if search else None
        discovered = self.discovery.poll() or {}
        if discovered.keys() - self.roots.keys():
            # A running case may have history only in a newly discovered checkout.
            self.recorded_cases.clear()
        self.roots.update(discovered)
        changed = self.discovery.poll_vms()
        if changed is not None:
            self.configured = changed
        for root in self.roots:
            if root not in self.ui:
                self.ui[root] = Feeds(root=root)
        wanted = [(root, name) for root, configured in self.configured.items() for name in configured]
        for entry in tuple(self.vms):
            if entry not in wanted:
                self.vms.pop(entry)[0].close()
                self.vm_memory.pop(entry, None)
        for entry in wanted:
            if entry not in self.vms:
                self.vms[entry] = [AsyncFeed(Feed(entry[1], root=entry[0])), {}]

        runs = self.run_status(request.get('session_root'), request.get('session_roots', ()))
        # A disabled controller can be waiting for its first VM frame. Do not
        # scan transcript sockets just because there is no header yet.
        controlled_ssh = [not target['watch_controls'] or target['ssh']
                          for target in self.watch_targets.values()]
        for feed, _meta in self.vms.values():
            feed.feed.default_watch_ssh = any(controlled_ssh) if controlled_ssh else True

        scope = request.get('scope', 'all')
        if scope not in ('all', *(str(root) for root in self.roots)):
            scope = 'all'
        selected = request.get('selected', 'all')
        entries, ids, frames_by_entry = {}, {}, {}

        def entry_id(root, key):
            # A global VM tab keeps its identity as its controller moves worktrees.
            return key if key.startswith('vm-') else identity(root) + '-' + key

        def visible(root, key):
            return scope in ('all', str(root)) and selected in ('all', entry_id(root, key))

        for root, feeds in self.ui.items():
            prefix = identity(root) + '-ui-'
            ui_selected = selected[len(prefix):] if selected.startswith(prefix) else None
            pixels = scope in ('all', str(root)) and (selected == 'all' or ui_selected is not None)
            frames = feeds.poll(pixels=pixels, selected=ui_selected)
            for run, frame in sorted(frames.items(), key=lambda item: label(item[1][1].get('branch', ''))):
                key, meta = 'ui-' + run, frame[1]
                entry = str(root), key
                view = dict(kind='ui', heading=label(meta.get('test', '')) or 'Preparing UI worker',
                    step='', status=f"{label(meta.get('phase', ''), 32)} · " +
                    ('Live' if meta['state'] == 'live' else label(meta.get('detail', 'Waiting for frames'))) +
                    ' · View only', activity='')
                frames_by_entry[entry] = frame
                entries[entry] = view, f'[{self.roots[root]}] UI - ' + label(meta.get('branch', ''), 120), True, True

        for (root, name), state in self.vms.items():
            feed, meta = state
            key = 'vm-' + name.encode('ascii').hex()
            entry = str(root), key
            frame = feed.poll(pixels=visible(root, key))
            if frame == 'waiting':
                meta = state[1] = {}
            elif frame is not None:
                meta = state[1] = frame[1]
            progress, activity = feed.progress(), feed.activity()
            active = bool(meta or progress or (activity and activity.get('operation_active')))
            locked = bool(progress or (activity and activity.get('operation_active')) or
                          (meta and meta.get('lease_locked', True)))
            case = display_progress(meta, progress)
            title, step, operation = progress_text(dict(meta, progress=case))
            if case:
                title = f"[{case['case_id']}] {case['title']}"
            view = dict(kind='vm', heading=title, description=(case or {}).get('description', ''), step=step,
                memory=self.vm_memory.setdefault((root, name), VMMemory()).chart(meta),
                status=activity_text(activity, case) or operation or
                    ('VM running · Waiting for the next operation' if meta.get('state') == 'live' else
                     CONNECTED if locked else WAITING),
                activity=(activity or {}).get('text', ''))
            if case and 'case_started_ns' in case:
                # Elapsed, not a start time: monotonic clocks differ across SSH hosts.
                view['case_run'] = dict(category=case.get('suite'), id=case['case_id'],
                    **self.timing_vm(root, name),
                    seconds=max(0, (time.monotonic_ns() - case['case_started_ns']) // 1_000_000_000))
            view['status'] = re.sub(r' - (\([^()]+\))$', r' \1',
                                   re.sub(r'\bsnapshot "([^"]+)"', r'snapshot \1', view['status']))
            frames_by_entry[entry] = frame
            branch = ((progress or {}).get('branch') or
                      (activity and activity.get('operation_active') and activity.get('branch')) or
                      meta.get('branch'))
            branch = label(branch, 120) if isinstance(branch, str) else self.roots[root]
            entries[entry] = view, f'[{branch}] {name}', active, locked
            ids[entry] = self.configured[root][name].id

        scoped = viewer_entries(entries, scope=scope, vm_ids=ids,
                                current_vms={'vm-' + name.encode('ascii').hex()
                                             for name in self.configured.get(self.root, {})})
        valid_ids = {entry_id(Path(root), key) for root, key in scoped}
        if selected not in valid_ids and selected != 'run-time':
            selected = 'all'
        # Follow the displayed terminal sections, including changes on refresh.
        # Checkouts without a displayed run follow in discovery order.
        ordered_roots = dict.fromkeys([section['checkout'] for section in runs] +
                                     [str(root) for root in self.roots])
        root_order = {root: index for index, root in enumerate(ordered_roots)}
        values, shown = [], set()
        for (root, key), (view, title_label, active, locked) in sorted(
                scoped.items(), key=lambda item: root_order[item[0][0]]):
            identifier = entry_id(Path(root), key)
            entry = root, key
            render = active if selected == 'all' else selected == identifier
            if render:
                shown.add(entry)
            view.update(self.screen(entry, frames_by_entry[entry], render,
                                    updates=request.get('updates', False)))
            values.append(dict(view, id=identifier, source=identity(Path(root)),
                label=title_label, active=active, locked=locked))
        self.images = {entry: value for entry, value in self.images.items() if entry in shown}
        self.artifact_links = {part['link'] for run in runs
            for row in [*run['rows'], *run['error_rows'], *run['launcher_rows'],
                        *((run.get('session_view') or {}).get('rows', []))]
            for part in row if part.get('link')}
        run_times = []
        self.case_links = set()
        if selected == 'run-time':
            from vm_run_times import load
            selection = tuple(root for root in self.roots if scope in ('all', str(root)))
            now = time.monotonic()
            if self.run_times is None or selection != self.run_times_scope or now - self.run_times_at >= 60:
                self.run_times = []
                self.timing_records.clear()
                for root in selection:
                    for row in load(root):
                        token = hashlib.sha256(json.dumps([str(root), row['category'], row['id'],
                            row['vm'], row['completed_at']]).encode()).hexdigest()
                        self.timing_records[token] = root, dict(row)
                        self.run_times.append(dict(row, delete_token=token))
                self.run_times_scope, self.run_times_at = selection, now
            run_times = self.run_times
            for row in run_times:
                self.case_links.add(row['case_link'])
                self.artifact_links.update(link for link in (row['case_link'], row['recording']) if link)
        else:
            self.run_times = None
            self.run_times_scope = None
            self.timing_records.clear()
        # Controlled launchers can be waiting for a VM, or executing on a
        # transferred checkout. Read both live controls and VM heartbeats.
        policies = [meta.get('watch_ssh', True) for _feed, meta in self.vms.values() if meta]
        policies.extend(controlled_ssh)
        watch_ssh = any(policies) if policies else True
        launcher_queue, queue_errors = self.launcher_queues()
        response = dict(protocol=1, capabilities=dict(sessions=True, session_roots=True, updates=True,
                    case_updates=True, case_times=True,
                    artifacts=True, delete_run_times=True, file_search=True, launcher_queue=True),
                    scope=scope, selected=selected, entries=values,
                    run_times=run_times, launcher_queue=launcher_queue, queue_errors=queue_errors,
                    runs=runs, session_result=result,
                    watch_launchers=[dict(id=key, run=str(target['run']), launcher=target['launcher'],
                        watch_controls=target['watch_controls'],
                        **(dict(watch_ssh=target['ssh'], watch_view=target['view'])
                           if target['watch_controls'] else {}))
                        for key, target in self.watch_targets.items()],
                    checkouts=[dict(id=str(root), label=branch) for root, branch in self.roots.items()],
                    watch_ssh=watch_ssh,
                    resources=self.resources.text(enabled=request.get('resources', True)),
                    resource_sample=self.resources.last,
                    resource_charts=self.resources.charts, vms_running=self.resources.vms_running)
        if file_suggestions is not None:
            response['file_suggestions'] = file_suggestions
        # Also without running cases, so a later rerun looks up its latest time.
        response['case_times'] = self.case_times(request.get('case_times', []))
        # Keep full state internally for input/artifact guards. Only the wire
        # representation omits unchanged bodies, and only after negotiation.
        previous_runs = self.sent_runs if not request.get('reset') else {}
        self.sent_runs = {run['id']: run for run in runs}
        previous_cases = self.sent_cases if not request.get('reset') else {}
        self.sent_cases = {}
        if request.get('case_updates'):
            for entry in values:
                if entry['kind'] != 'vm':
                    continue
                key = entry['id'], entry['source']
                case = self.sent_cases[key] = {field: entry[field] for field in CASE_FIELDS}
                previous = previous_cases.get(key, {})
                for field in CASE_FIELDS:
                    if case[field] == previous.get(field):
                        del entry[field]
        if request.get('updates'):
            response['updates'] = True
            response['runs'] = []
            for run in runs:
                previous = previous_runs.get(run['id'])
                update = dict(run)
                if previous and (previous['run'], previous['session']) == (run['run'], run['session']):
                    for field in ('rows', 'error_rows', 'launcher_output', 'launcher_rows'):
                        if run.get(field) == previous.get(field):
                            update.pop(field, None)
                    if run['session_view'] and previous['session_view'] and (
                            run['session_view']['rows'] == previous['session_view']['rows']):
                        update['session_view'] = {key: value for key, value in run['session_view'].items()
                                                  if key != 'rows'}
                response['runs'].append(update)
        return response


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--snapshot', action='store_true', help='Print one read-only snapshot and exit')
    parser.add_argument('--recording', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.recording:
        from vm_selection import vm_config
        origin = vm_config.remote_origin()
        if origin is None or args.snapshot:
            raise ValueError('Recording read requires transferred controller source.')
        try:
            result = recording_artifact(args.recording, origin['storage_root'], origin['host'])
        except (OSError, ValueError) as error:
            result = dict(error=str(error))
        print(json.dumps(result, separators=(',', ':')), flush=True)
        return
    viewer = Viewer(checkout(args.root))
    try:
        if args.snapshot:
            print(json.dumps(viewer.snapshot({})), flush=True)
            return
        while line := sys.stdin.buffer.readline(512 * 1024 + 1):
            if len(line) > 512 * 1024:
                raise ValueError('watch: request too large')
            request = json.loads(line)
            if type(request) is not dict or request.get('protocol', 1) != 1:
                raise ValueError('watch: incompatible bridge protocol')
            if 'delete_run_times' in request:
                tokens = request['delete_run_times']
                if (set(request) - {'protocol', 'delete_run_times'} or type(tokens) is not list
                        or not 0 < len(tokens) <= 4096 or any(type(token) is not str
                            or not re.fullmatch(r'[a-f0-9]{64}', token) for token in tokens)):
                    raise ValueError('watch: invalid timing deletion request')
                print(json.dumps(dict(protocol=1, delete_result=viewer.delete_run_times(tokens))), flush=True)
                continue
            if 'launcher_action' in request:
                action = request['launcher_action']
                if (set(request) - {'protocol', 'launcher_action'} or type(action) is not dict
                        or set(action) != ({'root', 'run', 'kind', 'value'} if
                            action.get('kind') in ('watch-view', 'watch-ssh') else {'root', 'run', 'kind'})
                        or any(type(value) is not str for value in action.values())
                        or action['kind'] not in ('stop', 'cancel-stop', 'resume', 'reload', 'kill', 'add-session', 'close',
                                                  'watch-view', 'watch-ssh')
                        or 'value' in action and action['value'] not in ('on', 'off')):
                    raise ValueError('watch: invalid launcher action')
                print(json.dumps(dict(protocol=1, launcher_result=viewer.launcher_command(action))), flush=True)
                continue
            if 'cancel_ticket' in request:
                action = request['cancel_ticket']
                if (set(request) - {'protocol', 'cancel_ticket'} or type(action) is not dict
                        or set(action) != {'root', 'ticket'} or type(action['root']) is not str
                        or type(action['ticket']) is not str
                        or not re.fullmatch(r'[a-f0-9]{32}', action['ticket'])):
                    raise ValueError('watch: invalid queue removal request')
                print(json.dumps(dict(protocol=1, queue_result=viewer.cancel_ticket(action))), flush=True)
                continue
            if 'artifact' in request:
                artifact = request['artifact']
                if (set(request) - {'protocol', 'artifact'} or type(artifact) is not dict
                        or set(artifact) != {'uri', 'inline'} or type(artifact['uri']) is not str
                        or len(artifact['uri']) > 8192 or type(artifact['inline']) is not bool):
                    raise ValueError('watch: invalid artifact request')
                # Dispatch helpers can print admission/transfer diagnostics.
                # Stdout belongs exclusively to the bridge's JSON responses.
                with redirect_stdout(sys.stderr):
                    result = viewer.artifact(artifact)
                print(json.dumps(dict(protocol=1, artifact_result=result),
                                 separators=(',', ':')), flush=True)
                continue
            if (set(request) - {'protocol', 'scope', 'selected', 'reset', 'updates', 'case_updates', 'resources',
                                'session_root', 'session_roots', 'session_action', 'file_search', 'case_times'} or
                    any(type(request.get(key, 'all')) is not str for key in ('scope', 'selected')) or
                    type(request.get('session_root', '')) is not str or
                    type(request.get('session_roots', [])) is not list or
                    any(type(root) is not str or not 0 < len(root) <= 4096
                        for root in request.get('session_roots', [])) or
                    type(request.get('case_times', [])) is not list or
                    len(request.get('case_times', [])) > 256 or
                    any(type(case) is not list or len(case) != 3 or any(type(value) is not str for value in case)
                        for case in request.get('case_times', [])) or
                    type(request.get('reset', False)) is not bool or
                    type(request.get('resources', True)) is not bool or
                    type(request.get('updates', False)) is not bool or
                    type(request.get('case_updates', False)) is not bool or
                    (request.get('case_updates') and not request.get('updates'))):
                raise ValueError('watch: invalid request')
            action = request.get('session_action')
            if action is not None and (type(action) is not dict
                    or set(action) != {'root', 'session', 'question', 'kind', 'text', 'id'}
                    or any(type(value) is not str for value in action.values())
                    or not 0 < len(action['id']) <= 128
                    or action['kind'] not in ('send', 'simplified', 'extend')
                    or len(action['text'].encode('utf-8')) > 65536):
                raise ValueError('watch: invalid session action')
            search = request.get('file_search')
            if search is not None and (type(search) is not dict
                    or set(search) != {'root', 'session', 'query', 'id'}
                    or any(type(value) is not str for value in search.values())
                    or any(not 0 < len(search[key]) <= 4096 for key in ('root', 'session'))
                    or not 0 < len(search['id']) <= 128 or len(search['query']) > 512
                    or re.search(r'[\x00-\x1f\x7f\ud800-\udfff]', search['query'])):
                raise ValueError('watch: invalid file search')
            print(json.dumps(viewer.snapshot(request), separators=(',', ':')), flush=True)
    except BrokenPipeError:
        pass
    finally:
        viewer.close()


if __name__ == '__main__':
    main()
