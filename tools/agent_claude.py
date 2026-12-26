"""Claude Code sessions beneath shared supervision, over `claude -p` stream-json.

Batch, interactive and plain goal sessions all run the CLI as the supervised
child; no SDK or bridge process is involved. The adapter renders the shared
permission, sandbox, instruction and role policy into native options. Workflow
acceptance, budgets and process ownership stay with the shared launchers.
"""

import ast
import itertools
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
import uuid

from agent_adapter import (BACKEND_REVIEW_INSTRUCTIONS, ROLES, SESSION_GOAL, AgentSelection,
                           ModelProfile, PreparedSession, SessionEvent, helper_profile,
                           model_choice, resolve_capacity_fallback, resolve_role_profile, run_cli_update)
from launcher_question import CLAUDE_QUESTION_INSTRUCTIONS, question_from_text


SANDBOX_TOOLS = ('bwrap', 'socat')
READ_TOOLS = ('Read', 'Glob', 'Grep')
WRITE_TOOLS = ('Edit', 'Write', 'Bash', 'TodoWrite')
NO_MCP = '{"mcpServers":{}}'
TEST_RUNNER = 'tools/run-tests'
TEST_RUNNER_GUIDANCE = (
    'Run `tools/run-tests` from the checkout root as a standalone Bash call. '
    'Use a separate `cd` call if needed and let Bash capture the output. '
    'Keep the requested category, selectors and timeout when retrying. '
    'If the standalone call reports a file restriction, report the original error and path.'
)
# Deny rules carry no reason in Claude, so state the costly ones up front.
WORKSPACE_GUIDANCE = (
    'Host interpreters and shell wrappers (`python3`, `python`, `bash`, `sh`, `env`) and '
    '`sed -i` are denied, including heredocs and inside compound commands; one denied part '
    'refuses the whole call. Make every file change with Edit or Write, never with a script, '
    'and use the direct project tools for checks. Guest commands after `tools/test-vm ... '
    'exec --` are not affected.\n\n' + TEST_RUNNER_GUIDANCE
)
GIT_REMOTE = ('git fetch', 'git pull', 'git push', 'git -C')
PROPAGATE = 'tools/propagate-commit'
GIT_REMOTE_GUIDANCE = (
    'Run `tools/propagate-commit`, `git fetch`, `git pull` and `git push` as standalone Bash calls without `git -C`: a '
    'compound, piped, redirected or `-C` call runs inside the sandbox, where the remote is '
    'unreachable. Use a separate `cd` call if needed. This refusal is a command-shape '
    'correction, not a permission denial: retry the bare command.'
)
# Upper bound a session may request for one waiting command; the default command
# timeout stays unchanged.
MAX_COMMAND_TIMEOUT_MS = 4 * 60 * 60 * 1000
# A command moved to the background keeps running up to this limit, so a test run
# of many E2E cases reaches its verdict. The CLI default would stop it after 30 minutes.
BACKGROUND_TIMEOUT_MS = 24 * 60 * 60 * 1000
# Claude's structured result repeatedly did not match the schema; the CLI stays usable.
REJECTED_RESULT = 'error_max_structured_output_retries'
# Claude answers a developer message through this tool of the launcher's own MCP
# server: notes written between tool calls may not reach Watch.
REPLY_SERVER = 'developer'
REPLY_TOOL = f'mcp__{REPLY_SERVER}__reply'
REPLY_REMINDER_SECONDS = 30
REPLY_REMINDER = (f'Answer each Watch message once with {REPLY_TOOL} and its message_id '
                  'before other work. For a test progress question, first check '
                  '`tools/run-tests --status`. Then continue the assignment.')
CHAT_GUIDANCE = (
    f'The developer can send a message during the work. {REPLY_REMINDER} The developer reads '
    'your reply exactly as written, while notes you write between tool calls may not reach '
    'them; use the tool only for these answers. So that the message reaches you, the '
    'launcher moves a running command or helper you are waiting for to the background; it '
    "keeps running and its completion, with a helper's report, starts your next turn. "
    'Do not start another copy. Unless asked to monitor or do other work, end your turn '
    'without polling, sleeping or editing. If a structured result is required while it runs, submit a '
    'placeholder with every required field (status `continue` where the schema has one); the launcher '
    "discards it and accepts only a result given after it finishes. Read a moved command's named output file "
    'only after the completion notice. When asked to monitor tests, you can start '
    '`tools/run-tests` with run_in_background=true. Check live steps at intervals with '
    '`tools/run-tests --status` in a separate Bash call. This also works for an already '
    'backgrounded run, independently of its output file.'
)
# Inherited identities and overrides would attach to, or reconfigure, another session.
INHERITED = ('CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_SESSION_ID',
             'CLAUDE_CODE_PARENT_SESSION_ID', 'CLAUDE_CODE_SSE_PORT', 'CLAUDE_CODE_EFFORT_LEVEL',
             'CLAUDE_CODE_SUBAGENT_MODEL', 'CLAUDE_CODE_SUBAGENT_MODEL_FORCE')


def own_command(mode):
    """This file serves its sessions' hooks and reply tool itself."""
    return sys.executable, '-EsB', str(Path(__file__).resolve()), mode


def standalone_hook():
    """Catch common forms that lose the launcher's native sandbox exclusion."""
    command = shlex.join(own_command('--standalone-hook'))
    return {'PreToolUse': [{'matcher': 'Bash', 'hooks': [
        {'type': 'command', 'if': f'Bash({prefix} *)', 'command': command}
        for prefix in (TEST_RUNNER, './' + TEST_RUNNER, PROPAGATE, './' + PROPAGATE, *GIT_REMOTE)]}]}


def standalone_hook_result(command):
    # Ignore literal arguments and comments. This catches common compound forms;
    # Claude still decides permissions and sandboxing.
    literals = r'''(?P<skip>\\\n|(?<!\S)\#[^\n]*)|'[^']*'|"(?:\\.|[^"\\])*"|\\.'''
    shell = re.sub(literals, lambda match: '' if match['skip'] else 'x', command.strip(), flags=re.S)
    compound = re.search(r'[;&|<>\n`]|\$\(', shell)
    for refused, commands, guidance in (
            (compound, rf'(?:\./)?{re.escape(TEST_RUNNER)}', TEST_RUNNER_GUIDANCE),
            (compound, rf'(?:git\s+(?:fetch|pull|push)|(?:\./)?{re.escape(PROPAGATE)})', GIT_REMOTE_GUIDANCE),
            # No grant covers `git -C`, even as a standalone call.
            (True, r'git\s+-C\s+\S+\s+(?:fetch|pull|push)', GIT_REMOTE_GUIDANCE)):
        if refused and re.search(rf'(?:^|[;&|\n(])\s*{commands}(?=\s|[;&|<>()]|$)', shell):
            return {'hookSpecificOutput': {
                'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                'permissionDecisionReason': guidance}}
    return {}


def interactive_hook():
    """Keep helpers and commands joined unless monitoring a test run."""
    command = shlex.join(own_command('--interactive-hook'))
    return {'matcher': 'Bash|Agent', 'hooks': [{'type': 'command', 'command': command}]}


def interactive_hook_result(event):
    value = event['tool_input']
    # Agent may default to background; Bash only on request.
    background = value.get('run_in_background', event['tool_name'] == 'Agent')
    runner = (event['tool_name'] == 'Bash' and
              re.match(rf'(?:\./)?{re.escape(TEST_RUNNER)}(?:\s|$)', value.get('command', '').lstrip()))
    changes = {'run_in_background': False} if background and not runner else {}
    if event['tool_name'] == 'Bash' and (value.get('timeout') or 0) > MAX_COMMAND_TIMEOUT_MS:
        changes['timeout'] = MAX_COMMAND_TIMEOUT_MS
    if not changes:
        return {}
    # Without a permission decision, the ordinary rules still decide.
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'updatedInput': value | changes}}


def reply_mcp():
    command, *arguments = own_command('--reply-server')
    return json.dumps({'mcpServers': {REPLY_SERVER: {'command': command, 'args': arguments}}})


def reply_server():
    """Offer the reply tool over stdio MCP; the launcher shows each call's message."""
    results = {
        'initialize': {'protocolVersion': '2025-06-18', 'capabilities': {'tools': {}},
                       'serverInfo': {'name': REPLY_SERVER, 'version': '1'}},
        'tools/list': {'tools': [{
            'name': 'reply',
            'description': 'Answer one Watch message. The developer sees your reply exactly as written.',
            'inputSchema': {'type': 'object', 'required': ['message_id', 'message'], 'properties': {
                'message_id': {'type': 'integer', 'description': 'The message_id supplied by Watch.'},
                'message': {'type': 'string', 'minLength': 1, 'description': 'Your reply to the developer.'}}}}]},
        'tools/call': {'content': [{'type': 'text', 'text': 'Reply submitted.'}]},
        'ping': {}}
    for line in sys.stdin:
        try:
            request = json.loads(line)
            identity, result = request['id'], results.get(request['method'])
        except (ValueError, KeyError, TypeError):
            continue  # Notifications carry no ID and need no answer.
        answer = ({'error': {'code': -32601, 'message': 'Method not found'}} if result is None else
                  {'result': result})
        print(json.dumps({'jsonrpc': '2.0', 'id': identity, **answer}), flush=True)


def host_policy(root):
    """Render the maintained Codex rules as Claude command patterns.

    Unattended, Codex allow rules run outside its sandbox and prompt/forbidden
    rules are refusals; the most restrictive rule wins in both agents. The
    machine-wide public-read curl grant lives outside this file.
    """
    from install_codex_rules import render
    allowed, denied = ['curl -fsSL *'], []
    for block in re.findall(r'prefix_rule\((.*?)\n\)', render(root), re.S):
        pattern = ast.literal_eval(re.search(r'pattern\s*=\s*(\[.*?\])\s*,\s*\n\s*decision',
                                             block, re.S).group(1))
        decision = re.search(r'decision\s*=\s*"(\w+)"', block).group(1)
        tokens = [token if isinstance(token, list) else [token] for token in pattern]
        (allowed if decision == 'allow' else denied).extend(
            ' '.join(command) + ' *' for command in itertools.product(*tokens))
    return allowed, denied


def settings(request, *, interactive=False):
    """Workspace sessions run other shell commands in a fail-closed OS sandbox."""
    if request.permissions == 'read_only':
        value = {'permissions': {'allow': list(READ_TOOLS)}, 'hooks': {'PreToolUse': []}}
    else:
        allowed, denied = host_policy(request.root)
        value = {
            'permissions': {'allow': [*READ_TOOLS, *(f'Bash({command})' for command in allowed)],
                            'deny': [f'Bash({command})' for command in denied]},
            'hooks': standalone_hook(),
            # Ubuntu's AppArmor bwrap profile strips the capability Claude's Unix
            # socket seccomp filter needs. Sockets stay open; files and network stay confined.
            'sandbox': {'enabled': True, 'failIfUnavailable': True, 'autoAllowBashIfSandboxed': True,
                        'allowUnsandboxedCommands': False, 'excludedCommands': allowed,
                        'network': {'allowAllUnixSockets': True}},
        }
    if interactive:
        value['permissions']['allow'].append(REPLY_TOOL)
        value['hooks']['PreToolUse'].append(interactive_hook())
    return value


def session_instructions(request, roles, *, interactive=False):
    text = (f'Repository objective for this session: {SESSION_GOAL}\n'
            'The launcher pins this objective in this session and in every helper; there is no '
            'native goal tool. Instructions to activate, keep or complete the repository '
            'simplicity goal (including $mygoal, get_goal or create_goal) refer to this objective: '
            'keep working until the bounded assignment is verified. Where instructions name '
            'native apply_patch, use the Edit and Write tools; for a $skill mention, read that '
            "skill's SKILL.md. Commands that are not granted fail without a prompt; report a "
            'needed grant as a blocker instead of working around it. A granted command runs '
            'outside the sandbox (with network access) only when the whole Bash command '
            'matches its grant: where instructions say to set the working directory, run '
            '`cd` as its own Bash call (the directory persists), then the bare command, never '
            '`cd DIR && command`.\n\n')
    if request.permissions == 'workspace':
        text += WORKSPACE_GUIDANCE + '\n\n'
    if interactive:
        text += CHAT_GUIDANCE + '\n\n'
    text += request.instructions
    if interactive:
        text += CLAUDE_QUESTION_INSTRUCTIONS
    if roles:
        text += (f'Delegate only to the configured {", ".join(sorted(roles))} agents, within '
                 "the launcher's existing delegation policy. Each helper starts with fresh "
                 'context: give it a self-contained assignment with its exact scope, paths, '
                 'relevant instructions, current evidence and disjoint write ownership. Wait for '
                 "each helper's report before relying on it.\n\n")
    return text + BACKEND_REVIEW_INSTRUCTIONS


def failure(category, message):
    return SessionEvent('failure', {
        'message': message, 'context': 'turn failed',
        'details': {'agent': 'claude', 'category': category},
        'task_error': message, 'capacity': category == 'capacity',
        'usage_limit': category == 'rate_limit'})


def result_event(packet, *, structured):
    """Return a failure, the structured candidate, or None for a plain success.

    A native success does not settle the workflow's own status, which remains
    the workflow validator's decision.
    """
    if packet.get('stop_reason') == 'refusal':
        return failure('refusal', 'Claude refused the assignment; no result accepted')
    if not structured and packet.get('subtype') == REJECTED_RESULT:
        return None  # Only the placeholder was rejected; the conversation continues.
    status = packet.get('api_error_status')
    if (packet.get('subtype') != 'success' or packet.get('is_error') is not False
            or packet.get('terminal_reason') not in (None, 'completed')
            or packet.get('errors') or status is not None):
        detail = '; '.join(map(str, packet.get('errors') or ())) or str(packet.get('result') or '')
        category = ('authentication' if status in (401, 403) else 'rate_limit' if status == 429 else
                    'capacity' if status == 529 or 'overloaded' in detail.lower() else
                    'rejected_result' if packet.get('subtype') == REJECTED_RESULT else 'process')
        return failure(category, f'Claude ended without a completed result ({category})'
                       + (f': {detail[:1000]}' if detail else ''))
    if not structured:
        return None
    value = packet.get('structured_output')
    if not isinstance(value, dict):
        return failure('malformed_result', 'Claude returned no structured coordinator result')
    return SessionEvent('text', {'id': 'result', 'text': json.dumps(value), 'complete': True})


def usage_event(packet):
    # The CLI's per-turn coordinator counters, as reported.
    return SessionEvent('usage', {'usage': packet.get('usage')})


class ClaudeAdapter:
    name = 'claude'

    def __init__(self, root=None):
        self.selection = AgentSelection(self.name, root or Path(__file__).resolve().parents[1])

    def setup(self, root, *, headless=False):
        """Nothing to install: each session receives its policy as native options."""

    def update(self, environment):
        root = self.selection.root
        environment = self.prepare_environment(root, environment)
        run_cli_update(self.executable(environment), root, environment)

    def prepare_environment(self, root, environment):
        # The native installer's user-local path; do not source shell rc files.
        environment = dict(environment)
        path, home = environment.get('PATH', ''), environment.get('HOME')
        if home and not shutil.which('claude', path=path):
            environment['PATH'] = str(Path(home) / '.local/bin') + (':' + path if path else '')
        return environment

    def executable(self, environment):
        executable = shutil.which('claude', path=environment.get('PATH', ''))
        if executable is None:
            raise ValueError('Claude CLI is missing; install and authenticate it before running this launcher')
        return executable

    def readiness(self, root, environment):
        environment = self.prepare_environment(root, environment)
        executable = self.executable(environment)
        try:
            response = subprocess.run([executable, 'auth', 'status'], cwd=root, env=environment,
                                      capture_output=True, text=True, timeout=15)
            logged_in = json.loads(response.stdout).get('loggedIn') is True
        except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
            logged_in = False
        if not logged_in:
            raise ValueError(f'Claude login is not ready for executing checkout {root}; '
                             'run claude auth login separately as this account, then rerun ./setup.sh')
        self.sandbox_ready(environment)
        return 'Claude login and sandbox prerequisites verified for this account; model access is checked before each workflow'

    def sandbox_ready(self, environment):
        missing = [tool for tool in SANDBOX_TOOLS if not shutil.which(tool, path=environment.get('PATH', ''))]
        if missing:
            raise ValueError(f'Claude sandbox prerequisites are missing ({", ".join(missing)}); '
                             'install them through ./setup.sh dependency setup')

    def resolve_profile(self, role, *, model=None, effort=None):
        return resolve_role_profile(role, selection=self.selection, model=model, effort=effort)

    def capacity_fallback(self, model):
        return resolve_capacity_fallback(model, selection=self.selection)

    def catalog(self, executable, root, environment):
        """Read the CLI's model list from its initialize handshake; no model request."""
        request = json.dumps({'type': 'control_request', 'request_id': 'catalog',
                              'request': {'subtype': 'initialize'}}) + '\n'
        try:
            response = subprocess.run([executable, '-p', '--verbose', '--input-format', 'stream-json',
                '--output-format', 'stream-json', '--no-session-persistence', '--setting-sources', '',
                '--strict-mcp-config', '--mcp-config', NO_MCP, '--tools', ''],
                input=request, cwd=root, env=environment, capture_output=True, text=True,
                check=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as error:
            reason = ('timed out after 30 seconds' if isinstance(error, subprocess.TimeoutExpired) else
                      f'exited {error.returncode}' if isinstance(error, subprocess.CalledProcessError) else
                      'could not execute the CLI')
            raise ValueError(f'Claude model preflight {reason}; check CLI readiness and authentication '
                             'separately before retrying this launcher') from error
        for line in response.stdout.splitlines():
            try:
                packet = json.loads(line)
                if packet['type'] == 'control_response' and packet['response']['request_id'] == 'catalog':
                    models = packet['response']['response']['models']
                    if isinstance(models, list):
                        return [entry for entry in models if isinstance(entry, dict)]
            except (ValueError, KeyError, TypeError):
                continue
        raise ValueError('Claude returned an invalid model catalog')

    def preflight(self, request, environment, profiles=()):
        """Check advertised model/effort support and sandbox prerequisites only."""
        self.validate(request)
        executable = self.executable(environment)
        if request.permissions == 'workspace':
            self.sandbox_ready(environment)
        entries = self.catalog(executable, request.root, environment)
        required = [ModelProfile(request.model, request.effort), *profiles]
        if request.delegation.enabled:
            required += [helper_profile(self, request, role) for role in request.delegation.roles]
        for model, effort in dict.fromkeys(required):
            if not any(model in (entry.get('value'), entry.get('resolvedModel'))
                       and effort in (entry.get('supportedEffortLevels') or ()) for entry in entries):
                raise ValueError(f'Claude model catalog has no {model} with {effort} effort; '
                                 'no fallback was selected')

    def validate(self, request):
        if request.permissions not in ('workspace', 'read_only'):
            raise ValueError('unsupported agent write boundary')
        if request.interactive and (request.run is None or request.schema is None):
            raise ValueError('interactive agent sessions require an owned run and schema')
        if request.continuation_key is not None or request.thread_id is not None:
            raise ValueError('Claude sessions always start fresh; conversation resume is unsupported')
        delegation = request.delegation
        if (type(delegation.max_concurrent) is not int or delegation.max_concurrent < 1
                or type(delegation.max_depth) is not int or delegation.max_depth < 1
                or any(role not in ROLES for role in delegation.roles)
                or (request.permissions == 'read_only' and delegation.enabled
                    and 'worker' in delegation.roles)):
            raise ValueError('unsupported agent delegation requirements')
        for name, _ in request.shell_environment:
            if not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', name):
                raise ValueError('invalid agent shell environment name')

    def agents(self, request):
        """Native roles: shared instructions, pinned profiles and enforced tool sets."""
        if not request.delegation.enabled:
            return {}
        shared = (f'Repository objective for this assignment: {SESSION_GOAL}\n'
                  "You are a fresh helper without the coordinator's conversation. Do not "
                  'delegate.\n\n' + request.instructions)
        roles = {}
        for role in request.delegation.roles:
            name, filename, description = ROLES[role]
            asset = tomllib.loads(Path(__file__).with_name(filename).read_text())
            profile = helper_profile(self, request, role)
            prompt = asset['developer_instructions'].strip() + '\n\n' + shared
            if role == 'worker':
                prompt += '\n\n' + WORKSPACE_GUIDANCE
            roles[name] = dict(description=description,
                               prompt=prompt,
                               tools=[*READ_TOOLS, *(WRITE_TOOLS if role == 'worker' else ())],
                               model=profile.model, effort=profile.effort)
        return roles

    def prepare_session(self, request, environment):
        self.validate(request)
        environment = self.prepare_environment(request.root, environment)
        executable = self.executable(environment)
        goal = request.run is not None and request.schema is None
        batch = not request.interactive and not goal
        workspace = request.permissions == 'workspace'
        roles = self.agents(request)
        tools = [*READ_TOOLS, *(WRITE_TOOLS if workspace else ()), *(('Agent',) if roles else ())]
        argv = [executable, '-p', '--verbose', '--output-format', 'stream-json',
                '--input-format', 'text' if batch else 'stream-json',
                '--model', request.model, '--effort', request.effort,
                '--no-session-persistence', '--setting-sources', 'project',
                '--strict-mcp-config', '--mcp-config', NO_MCP if batch else reply_mcp(), '--no-chrome',
                '--permission-mode', 'acceptEdits' if workspace else 'dontAsk',
                '--permission-prompts', 'none', '--tools', ','.join(tools),
                '--settings', json.dumps(settings(request, interactive=not batch)),
                '--append-system-prompt', session_instructions(request, roles, interactive=not batch)]
        if roles:
            argv += ['--agents', json.dumps(roles)]
        if request.schema is not None:
            schema = json.loads(request.schema.read_text())
            if not isinstance(schema, dict):
                raise ValueError('Claude result schema must be an object')
            argv += ['--json-schema', json.dumps(schema)]
        for directory in request.extra_directories:
            argv += ['--add-dir', str(directory)]
        child_environment = {name: value for name, value in environment.items() if name not in INHERITED}
        child_environment.update(request.shell_environment)
        child_environment.update(
            CLAUDE_CODE_DISABLE_AUTO_MEMORY='1', CLAUDE_CODE_RETRY_WATCHDOG='0',
            ENABLE_CLAUDEAI_MCP_SERVERS='false',
            # Only the configured roles and no forks.
            CLAUDE_AGENT_SDK_DISABLE_BUILTIN_AGENTS='1', CLAUDE_CODE_FORK_SUBAGENT='0',
            # Batch sessions receive no developer messages to move commands or helpers for.
            CLAUDE_CODE_DISABLE_BACKGROUND_TASKS='1' if batch else '0',
            # A moved test run must outlast idle waiting while VM guests use host memory.
            CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP='1',
            CLAUDE_CODE_EMIT_SESSION_STATE_EVENTS='1',
            BASH_MAX_TIMEOUT_MS=str(MAX_COMMAND_TIMEOUT_MS if batch else BACKGROUND_TIMEOUT_MS),
            BASH_DEFAULT_BACKGROUND_TIMEOUT_MS=str(BACKGROUND_TIMEOUT_MS),
            CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS=str(request.delegation.max_concurrent),
            CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=str(request.delegation.max_depth))
        protocol = (ClaudeGoalProtocol(request.model, request.effort) if goal else
                    ClaudeProtocol(request.model, request.effort) if request.interactive else None)
        return PreparedSession(self, request, tuple(argv), child_environment, request.root,
            protocol=protocol, presentation=None if protocol is not None else ClaudeBatchPresentation(
                request.run / 'agent-result.json' if request.run is not None else None))


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(block.get('text', '') for block in content
                         if isinstance(block, dict) and block.get('type') == 'text')
    return ''


def output_tail(path, size=30_000):
    """Show a finished background command's output as a foreground result would."""
    try:
        with open(path, 'rb') as output:
            output.seek(max(0, output.seek(0, 2) - size))
            return output.read().decode('utf-8', errors='replace')
    except (OSError, TypeError):
        return ''


def tool_item(block):
    """Map a coordinator tool call onto the shared renderer's item vocabulary."""
    name, value, identity = block.get('name'), block.get('input') or {}, block.get('id')
    if name == 'Bash':
        return {'id': identity, 'type': 'command_execution', 'command': str(value.get('command', '')),
                'status': 'in_progress'}
    if name in ('Edit', 'Write', 'NotebookEdit'):
        return {'id': identity, 'type': 'file_change', 'changes': [{
            'path': str(value.get('file_path') or value.get('notebook_path') or ''),
            'kind': 'write' if name == 'Write' else 'update'}]}
    if name in ('Agent', 'Task'):
        # Delegated instructions stay private; present only the short task title.
        return {'id': identity, 'type': 'sub_agent_activity', 'tool': 'spawn_agent',
                'agent': value.get('subagent_type'), 'description': value.get('description')}
    if name == 'SendMessage':
        return {'id': identity, 'type': 'sub_agent_activity', 'tool': 'send_message',
                'to': value.get('to')}
    if name == 'TodoWrite':
        return {'id': identity, 'type': 'todo_list', 'items': [
            {'text': str(task.get('content', '')), 'completed': task.get('status') == 'completed'}
            for task in value.get('todos') or () if isinstance(task, dict)]}
    return {'id': identity, 'type': 'mcp_tool_call', 'server': 'claude', 'tool': str(name),
            'arguments': value}


class ClaudeStream:
    """Coordinator stream-json decoding; helper internals and reasoning stay private."""

    def __init__(self):
        self.pending = b''
        self.tools = {}

    def feed(self, data):
        lines = (self.pending + data).split(b'\n')
        self.pending = lines.pop()
        for line in lines:
            if not line.strip():
                continue
            try:
                packet = json.loads(line)
            except ValueError:
                yield SessionEvent('diagnostic', {'text': line.decode('utf-8', errors='replace')})
                continue
            if isinstance(packet, dict):
                yield from self.packet(packet)

    def packet(self, packet):
        kind = packet.get('type')
        if kind == 'result':
            yield from self.result(packet)
        elif packet.get('parent_tool_use_id') is None and kind in ('assistant', 'user'):
            for index, block in enumerate((packet.get('message') or {}).get('content') or ()):
                if isinstance(block, dict):
                    yield from self.block(packet, index, block)
        # System, rate-limit and unknown packets are not presentation.

    def block(self, packet, index, block):
        kind = block.get('type')
        if kind == 'text' and packet['type'] == 'assistant' and block.get('text'):
            yield SessionEvent('text', {'id': f"{packet.get('uuid')}:{index}", 'text': block['text'],
                                        'complete': True})
        elif kind == 'tool_use' and block.get('name') != 'StructuredOutput':
            item = tool_item(block)
            if item['type'] != 'todo_list':
                self.tools[item['id']] = item
            yield SessionEvent('item', {'item': item, 'complete': item['type'] == 'todo_list'})
        elif kind == 'tool_result' and (item := self.tools.pop(block.get('tool_use_id'), None)):
            item = dict(item, status='failed' if block.get('is_error') is True else 'completed')
            if item['type'] == 'command_execution':
                item.update(aggregated_output=text_of(block.get('content')), exit_code=None)
            elif item['type'] == 'mcp_tool_call' and item['status'] == 'failed':
                item['error'] = text_of(block.get('content'))[:2000]
            yield SessionEvent('item', {'item': item, 'complete': True})


class ClaudeBatchPresentation(ClaudeStream):
    """Batch decoding; persists only a successful coordinator's structured result."""

    def __init__(self, result_path):
        super().__init__()
        self.result_path = result_path

    def finish(self):
        if self.pending.strip():
            yield from self.feed(b'\n')

    def result(self, packet):
        yield usage_event(packet)
        event = result_event(packet, structured=True)
        if event.kind == 'text' and self.result_path is not None:
            from detached_launcher import atomic
            atomic(self.result_path, json.loads(event.data['text']))
        yield event
        if event.kind != 'failure':
            yield SessionEvent('turn_completed', {'interrupted': False})


class ClaudeProtocol(ClaudeStream):
    """Interactive turns; the shared AppSession owns mailbox and acceptance gates.

    Claude reads input sent during a native turn after the running tool call, or
    starts another native turn when it arrives too late for that. Until Claude
    answers through the reply tool, shown as its text, the command or helper it
    waits for moves to the background, so input waits only for the response
    Claude is writing or a command in its first seconds; the moved task's
    completion also starts a turn. Each message gets at most one follow-up
    reminder, even if the turn stays busy.
    A result is therefore final only once the CLI is idle with every steered
    message read and no background task left. A usage limit waits for the same
    boundary and leaves the conversation open. An interrupt stops background
    tasks, withdraws unread messages, which return through retry_input after
    cleanup, and discards the candidate.
    Model choices come from the initialize catalog; changes apply to later turns.
    """

    structured = True

    def __init__(self, model, effort):
        super().__init__()
        self.model, self.effort = model, effort
        self.model_options = {}
        self.model_changes = {}
        self.outgoing = bytearray()
        self.ready = False
        self.active_turn = False
        self.turn_requests_pending = False
        self.interrupted = False
        self.unread = {}  # Steered message UUID to text (None for a reminder), until Claude reads it.
        self.message_ids = itertools.count(1)
        self.unanswered = {}  # Watch message number to reminder deadline, or None once reminded.
        self.withdrawals = {}
        self.withdrawn = {}
        self.background = {}  # Running background task ID to its displayed item, if any.
        self.idle = True
        self.candidate = None
        self.question = None
        self.requests = 0

    def send(self, packet):
        self.outgoing.extend((json.dumps(packet) + '\n').encode())

    def control_request(self, subtype, **fields):
        self.requests += 1
        request = f'{subtype}-{self.requests}'
        self.send({'type': 'control_request', 'request_id': request,
                   'request': {'subtype': subtype, **fields}})
        return request

    def user(self, text, *, developer=False):
        self.active_turn = True
        identity = str(uuid.uuid4())
        packet = {'type': 'user', 'message': {'role': 'user', 'content': text},
                  'parent_tool_use_id': None, 'session_id': '', 'uuid': identity}
        if developer:
            packet['origin'] = {'kind': 'human'}
        self.send(packet)
        return identity

    def start(self):
        self.control_request('initialize')

    def poll(self):
        if self.active_turn and self.unanswered:
            self.remind()

    def begin_turn(self):
        if self.active_turn or self.turn_requests_pending:
            raise ValueError('Claude previous turn has not drained')
        self.interrupted = False
        self.idle = False
        self.candidate = None

    def start_turn(self, text):
        self.begin_turn()
        self.user(text)

    def send_chat(self, messages):
        if not self.active_turn:
            self.begin_turn()
        deadline = time.monotonic() + REPLY_REMINDER_SECONDS
        for text in messages:
            # A native slash command takes the rest of the message as its arguments.
            message = text
            if not text.lstrip().startswith('/'):
                number = next(self.message_ids)
                message = f'{text}\n\nWatch message_id={number}. {REPLY_REMINDER}'
                self.unanswered[number] = deadline
            self.unread[self.user(message, developer=True)] = text
        self.move(*self.tools)

    def remind(self, *, turn_ended=False):
        if (self.interrupted or self.question is not None
                or (self.candidate is not None and self.candidate.kind == 'failure')):
            return
        now = time.monotonic()
        due = [number for number, deadline in self.unanswered.items()
               if deadline is not None and (turn_ended or now >= deadline)]
        if due:
            # Never replay the developer's instruction. An answer can cross this reminder.
            message = f'Check Watch message IDs {due}. {REPLY_REMINDER}'
            self.unread[self.user(message)] = None
            for number in due:
                self.unanswered[number] = None
            self.move(*self.tools)

    def move(self, *identities):
        # A running command or helper continues in the background, so Claude reads
        # the message without waiting for it. Other calls stay as they are.
        for identity in identities:
            # Let a single live progress read inform the outstanding reply.
            command = self.tools[identity].get('command', '').strip()
            if command in ('tools/run-tests --status', './tools/run-tests --status'):
                continue
            self.control_request('background_tasks', tool_use_id=identity)

    def list_models(self):
        pass  # The session's catalog is fixed and was published at initialization.

    def change_model(self, text):
        model, effort = model_choice(text, self.model_options, self.model)
        request = self.control_request('apply_flag_settings',
                                       settings={'model': model, 'effortLevel': effort})
        self.model_changes[request] = model, effort

    def publish_models(self, catalog):
        options = {}
        for entry in catalog.get('models') or ():
            if not isinstance(entry, dict) or entry.get('value') == 'default':
                continue  # The default alias repeats a listed model.
            model, efforts = entry.get('resolvedModel'), entry.get('supportedEffortLevels')
            # Models without effort levels cannot honor the session's pinned effort.
            if (not isinstance(model, str) or model in options or not model.isprintable()
                    or not re.fullmatch(r'[^\s-]\S{0,127}', model) or not isinstance(efforts, list)):
                continue
            efforts = [effort for effort in efforts if isinstance(effort, str) and effort.isidentifier()]
            if efforts:
                options[model] = dict(model=model, label=str(entry.get('displayName') or model),
                    description=str(entry.get('description') or ''), efforts=efforts,
                    default=self.effort if self.effort in efforts else efforts[0])
        self.model_options = options
        return SessionEvent('model_options', {'options': list(options.values())})

    def interrupt(self):
        self.interrupted = True
        self.turn_requests_pending = True
        self.unanswered.clear()
        # An unread message would start another turn before owned cleanup.
        # Preserve send order even if cancellation acknowledgements cross.
        self.withdrawn = dict.fromkeys(self.unread)
        for identity in self.unread:
            request = self.control_request('cancel_async_message', message_uuid=identity)
            self.withdrawals[request] = identity
        self.control_request('interrupt')
        self.stop(self.background)

    def stop(self, tasks):
        for task in tasks:
            self.control_request('stop_task', task_id=task)

    def packet(self, packet):
        if packet.get('type') == 'control_response':
            yield from self.control(packet.get('response') or {})
        elif packet.get('type') == 'command_lifecycle':
            if packet.get('state') in ('started', 'completed'):
                self.unread.pop(packet.get('command_uuid'), None)
        elif packet.get('type') == 'system':
            yield from self.system(packet)
        else:
            yield from super().packet(packet)

    def block(self, packet, index, block):
        if self.active_turn and packet['type'] == 'assistant' and block.get('type') == 'text':
            question, text = question_from_text(block.get('text', ''))
            if question is not None:
                self.question = question
                if not text:
                    return
                block = dict(block, text=text)
        elif block.get('type') == 'tool_use' and block.get('name') == REPLY_TOOL:
            value = block.get('input') or {}
            number, text = value.get('message_id'), value.get('message')
            if (type(number) is int and number in self.unanswered
                    and isinstance(text, str) and text.strip()):
                del self.unanswered[number]
                yield SessionEvent('text', {'id': block.get('id'), 'text': text, 'complete': True})
            return
        result = packet.get('tool_use_result')
        # A moved command names its task; a moved helper is the task.
        task = (result.get('backgroundTaskId') or result.get('agentId')
                if isinstance(result, dict) else None)
        if (block.get('type') == 'tool_result' and task in self.background
                and (item := self.tools.pop(block.get('tool_use_id'), None))):
            # Display a moved command or helper as running until its own completion.
            self.background[task] = item
        else:
            yield from super().block(packet, index, block)

    def system(self, packet):
        kind, task = packet.get('subtype'), packet.get('task_id')
        if kind == 'background_tasks_changed':
            known = self.background
            self.background = {entry['task_id']: known.get(entry['task_id'])
                               for entry in packet.get('tasks') or ()}
            if self.interrupted:
                # A task can reach the background just after the interrupt.
                self.stop(self.background.keys() - known.keys())
        elif (kind == 'task_started' and (self.unread or self.unanswered)
              and packet.get('tool_use_id') in self.tools):
            # It started before the answer, or too recently to be moved when the message was sent.
            self.move(packet['tool_use_id'])
        elif kind == 'task_notification' and (item := self.background.get(task)):
            self.background[task] = None
            item = dict(item, status='completed' if packet.get('status') == 'completed' else 'failed')
            if item['type'] == 'command_execution':
                item.update(exit_code=None, aggregated_output=output_tail(packet.get('output_file')))
            yield SessionEvent('item', {'complete': True, 'item': item})
        elif kind == 'session_state_changed':
            self.idle = packet.get('state') == 'idle'
            yield from self.settle_idle()

    def settle_idle(self):
        if self.active_turn and self.idle and not self.unread and not self.background:
            self.active_turn = False
            question, self.question = self.question, None
            if question is not None and not self.interrupted:
                yield SessionEvent('question', {'blocker': question, 'reply': self.answer_question})
                return
            yield from self.settle(None if self.interrupted else self.candidate)

    def answer_question(self, text, *, success=True):
        ClaudeProtocol.start_turn(self, 'Reply to your developer question:\n' + text)

    def control(self, response):
        request = str(response.get('request_id', ''))
        if request.startswith('interrupt-'):
            # Even a late interrupt is acknowledged; the result was discarded.
            self.turn_requests_pending = False
        elif request in self.withdrawals:
            identity = self.withdrawals.pop(request)
            if (response.get('response') or {}).get('cancelled') is True and identity in self.unread:
                self.withdrawn[identity] = self.unread.pop(identity)
                yield from self.settle_idle()
        elif request.startswith(('stop_task-', 'background_tasks-')):
            pass  # An error means the task had already finished.
        elif request in self.model_changes:
            model, effort = self.model_changes.pop(request)
            if response.get('subtype') == 'success':
                self.model, self.effort = model, effort
                yield SessionEvent('model_changed', {'model': model, 'effort': effort})
            else:
                yield SessionEvent('notice', {'text': 'Model change rejected by Claude. '
                                              + str(response.get('error', ''))[:500]})
        elif response.get('subtype') != 'success':
            yield failure('process', 'Claude rejected session initialization: '
                          + str(response.get('error', ''))[:500])
        elif not self.ready:
            self.ready = True
            yield SessionEvent('ready', {})
            yield self.publish_models(response.get('response') or {})

    def result(self, packet):
        if not self.active_turn:
            return  # Not attributable to a submitted coordinator turn.
        yield usage_event(packet)
        if self.interrupted:
            return
        if packet.get('num_turns') == 0 and packet.get('is_error') is False:
            # No model turn ran, as for each background completion answered together
            # with a later one: the answer comes with that later result.
            return
        # A turn that only waits for a background task has no result to give yet.
        self.candidate = result_event(packet, structured=self.structured and not self.background
                                      and self.question is None)
        if self.candidate is not None and self.candidate.kind == 'failure':
            # A usage limit can lift, and a task that finished during this turn can still
            # start another one after a rejected result: decide those once the CLI is idle.
            if self.candidate.data['details']['category'] not in ('rate_limit', 'rejected_result'):
                self.active_turn = False
                yield from self.settle(self.candidate)
        elif self.unanswered and not self.unread:
            self.remind(turn_ended=True)

    def settle(self, event):
        if event is not None:
            yield event
            if event.kind == 'failure':
                return
        if self.unanswered:
            count = len(self.unanswered)
            self.unanswered.clear()
            label = 'message' if count == 1 else 'messages'
            yield SessionEvent('notice', {'text': f'Claude ended this turn with {count} unanswered Watch {label}.'})
        yield SessionEvent('turn_completed', {'interrupted': self.interrupted})
        # AppSession prepends each retry to the mailbox after cleanup.
        for text in reversed(self.withdrawn.values()):
            if text:
                yield SessionEvent('retry_input', {'text': text})
        self.withdrawn.clear()

    def finalize_result(self, text):
        try:
            value = json.loads(text)
        except ValueError:
            return None
        return value if isinstance(value, dict) else None


class ClaudeGoalProtocol(ClaudeProtocol):
    """One fresh plain assignment, steered by developer input.

    The session ends when a successful turn leaves no unread input. A usage
    limit keeps it open for developer input. There is no output schema; the
    runner's own results decide what remains.
    """

    structured = False

    def __init__(self, model, effort):
        super().__init__(model, effort)
        self.started = self.done = False
        self.status = 1

    @property
    def chat_ready(self):
        return self.started and not self.done

    def start_turn(self, text):
        if self.started:
            raise ValueError('plain goal session already received its assignment')
        self.started = True
        super().start_turn(text)

    def settle(self, event):
        self.done = event is None or not event.data['usage_limit']
        self.status = 0 if event is None else 1
        yield from super().settle(event)


if __name__ == '__main__' and sys.argv[1:] == ['--reply-server']:
    reply_server()
elif __name__ == '__main__' and sys.argv[1:] in (['--standalone-hook'], ['--interactive-hook']):
    tool = json.load(sys.stdin)
    print(json.dumps(interactive_hook_result(tool) if sys.argv[1:] == ['--interactive-hook'] else
                     standalone_hook_result(tool['tool_input']['command'])))
