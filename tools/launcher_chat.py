"""Private observer mailbox and shared interactive conversation for workflows.

The existing supervisor owns the process, logs and nested-test cleanup. This
module owns input/completion gates; adapters own native conversation protocols.
Observers never signal agent PIDs.
"""

import fcntl
import json
import re
import time

from agent_adapter import SessionEvent
import detached_launcher as launcher
from launcher_render import SCROLLBACK_CHARACTERS, STATUS_PREFIX, clean, status_records
from launcher_progress import read_progress
from launcher_question import QUESTION_MARKER, SessionQuestion
from launcher_runtime import AgentCapacityUnavailable

MAX_INPUT = 64 * 1024
MAX_QUEUE = 256 * 1024
MODEL_COMMAND = re.compile(r'\s*/model(?=\s|$)')
TASK_STATUSES = (
    'Investigating',
    'Root cause identified, fixing',
    'Testing fix, previous error point not reached yet',
    'Testing fix, previous error point passed',
    'Running',
    'Collecting diagnostic evidence',
    'Diagnostic case passed; awaiting interpretation',
)


def task_info(run, task):
    path = run / 'task-info.json'
    info = json.loads(path.read_text()) if path.exists() else {}
    if info.get('task_id') == task:
        return {key: value for key, value in info.items() if key != 'previous_tasks'}
    return info.get('previous_tasks', {}).get(task, {'task_id': task})


def update_task_info(run, task, value):
    """Retain task-local error and status clocks through retries/suspension."""
    path = run / 'task-info.json'
    previous = json.loads(path.read_text()) if path.exists() else {}
    history = previous.get('previous_tasks', {}).copy()
    if previous.get('task_id') not in (None, task):
        history[previous['task_id']] = {key: item for key, item in previous.items()
                                       if key != 'previous_tasks'}
    current = task_info(run, task)
    previous_status = current.get('status')
    current.update(value)
    if 'last_error' in value:
        current['last_error_at'] = time.time()
        current['status'] = value.get('status', TASK_STATUSES[0])
    if not current.get('last_error') or current['last_error'] == '-':
        current['status'] = 'Running'
    elif current.get('status') not in TASK_STATUSES or current['status'] == 'Running':
        current['status'] = TASK_STATUSES[0]
    if current['status'] != previous_status or 'status_at' not in current:
        current['status_at'] = time.time()
    history.pop(task, None)
    launcher.atomic(path, dict(current, previous_tasks=history))


def task_info_instructions(run, task):
    info = task_info(run, task)
    # Older sessions may retain this field; titles now come from the task queue.
    info.pop('explanation', None)
    return ("\nThe launcher displays the task's title directly from the execution plan. "
            "Do not send a separate task explanation. In your first commentary, "
            "send a single line beginning LAUNCHER_STATUS followed by a JSON object. "
            "Use everyday, non-technical language without commands, paths or error codes. "
            "Use status only with one of these exact values: " + json.dumps(TASK_STATUSES) + ". "
            "Use Running while there is no last error. Use Investigating when a new error occurs. "
            "Otherwise keep the retained "
            "status until the facts change. Report Root cause identified, fixing only after identifying "
            "the cause. Before launching a test or retry that will verify the fix at the previous "
            "error point, send a separate commentary line: "
            'LAUNCHER_STATUS {"status":"Testing fix, previous error point not reached yet"}. '
            "Do this before the verification tool call, not after its result; do not leave the "
            "panel on fixing while that verification runs. Keep this yellow status during setup, "
            "earlier steps and waiting for evidence that the previous error point passed. Report "
            "Testing fix, previous error point passed only after observing that evidence. Starting "
            "or completing unrelated tests does not prove it. If a changed fix needs fresh "
            "verification, report the yellow status again before its retry even if an earlier "
            "candidate passed that point. "
            "When an error occurs in this task, send last_error with a short plain-language summary "
            "and status Investigating. The launcher timestamps it. Report each new occurrence once, "
            "including a recurrence; do not repeat an old error on retries or reconnects. "
            "Omit last_error until an error occurs; never clear it or replace it with a dash after fixing it. "
            "Retained task information: " + json.dumps(info) + ". "
            "Update status when it changes. "
            "These fields are presentation only, never acceptance evidence, and are independent "
            "of your required final workflow JSON. Developer messages steer the current work; "
            "preserve the original task and acceptance requirements.\n")


def status_update(run, task, value):
    """Validate panel metadata identically for app-server and JSONL agents."""
    if value.pop('task_id', task) != task or set(value) - {'explanation', 'status', 'last_error'}:
        raise ValueError('invalid task update')
    if any(not isinstance(v, str) or not v.strip() or len(v) > 2000 for v in value.values()):
        raise ValueError('invalid task update')
    value = {k: clean(v).strip() for k, v in value.items()}
    if any(not v for v in value.values()) or ('status' in value and value['status'] not in TASK_STATUSES):
        raise ValueError('invalid task update')
    if value.get('last_error') == '-':
        raise ValueError('last error must describe a new occurrence')
    if 'last_error' in value:
        value.setdefault('status', TASK_STATUSES[0])
    update_task_info(run, task, value)


def task_message(run, task, text):
    """Consume valid status commentary wherever it appears, preserving prose."""
    parts = []
    cursor = 0
    for start, end, value in status_records(text):
        if value is not None:
            try:
                status_update(run, task, value)
            except (ValueError, TypeError):
                continue
        parts.append(text[cursor:start])
        cursor = end
    if not parts:
        return text
    parts.append(text[cursor:])
    return ''.join(parts).strip()


def read_state(run):
    try:
        return json.loads((run / 'chat-state.json').read_text())
    except FileNotFoundError:
        return {'session': None, 'status': 'starting'}


def send_input(run, kind, text='', *, cancel_waiting=True, expected_session=None, model_session=None):
    if kind not in ('message', 'interrupt', 'model') or len(text.encode('utf-8')) > MAX_INPUT:
        raise ValueError('chat message is too large or invalid')
    with launcher.lock(run / 'chat-gate') as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        state = read_state(run)
        if expected_session is not None and state.get('session') != expected_session:
            raise ValueError('Session changed; review the current session before sending.')
        if kind == 'model' and (model_session is None or state.get('model_session') != model_session
                                or state['status'] not in ('running', 'waiting')):
            raise ValueError('Model selection is unavailable for this session.')
        if kind == 'interrupt' and state['status'] in ('interrupting', 'cleaning'):
            # A second Ctrl+C cancels the workflow, even before turn cleanup
            # finishes. Repeated Escape only interrupts the current turn.
            if cancel_waiting:
                (run / 'cancel').touch(mode=0o600)
            return
        if kind == 'interrupt' and state['status'] in ('waiting', 'blocked', 'finished'):
            if cancel_waiting:
                (run / 'cancel').touch(mode=0o600)
            return
        path = run / 'chat-inbox.json'
        entries = json.loads(path.read_text()) if path.exists() else []
        if kind == 'interrupt' and any(entry['kind'] == 'interrupt'
                and entry['session'] == state['session'] for entry in entries):
            if cancel_waiting:
                (run / 'cancel').touch(mode=0o600)
            return
        entry = {'kind': kind, 'text': text, 'session': state['session'], 'cancel_waiting': cancel_waiting}
        if kind == 'message':
            entry['task_id'] = state.get('task_id')
        if kind == 'model':
            entry['model_session'] = model_session
        entries.append(entry)
        if len(json.dumps(entries).encode('utf-8')) > MAX_QUEUE:
            raise ValueError('chat queue is full; wait for the agent to read it')
        launcher.atomic(path, entries)


def take_input(run, *, models_only=False):
    with launcher.lock(run / 'chat-gate') as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        path = run / 'chat-inbox.json'
        entries = json.loads(path.read_text()) if path.exists() else []
        if models_only:
            models = [entry for entry in entries if entry['kind'] == 'model']
            if models:
                launcher.atomic(path, [entry for entry in entries if entry['kind'] != 'model'])
            return models
        if entries:
            launcher.atomic(path, [])
        return entries


def model_input(protocol, renderer, entry, session):
    if session is not None and entry.get('model_session') == session:
        try:
            if entry['text'].strip() == '/model':
                protocol.list_models()
            else:
                protocol.change_model(entry['text'])
        except ValueError as error:
            renderer.message(str(error), 'Session')


def model_notice(renderer, data):
    effort = f" with {data['effort']} reasoning" if data['effort'] else ''
    renderer.message(f"Model set to {data['model']}{effort} for subsequent turns.", 'Session')


def close_model_input(run, state):
    with launcher.lock(run / 'chat-gate') as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        launcher.atomic(run / 'chat-state.json', dict(state, status='finished'))
    return any(entry.get('model_session') == state['model_session'] and entry['text'].strip() != '/model'
               for entry in take_input(run, models_only=True))


def usage_limit_notice(renderer, failure):
    renderer.message(failure['message'] + '\n\nUsage limit reached. This session stays open with no '
                     'time limit. Send a message to continue once usage is available, or use /model '
                     'to choose another model first.', 'Session')


class AppSession:
    def __init__(self, root, run, command, renderer, *, view_identity, on_interrupted=None,
                 session_state=None, continue_result=None):
        self.root, self.run, self.renderer = root, run, renderer
        state = (session_state if session_state is not None else
                 json.loads((run / 'checkpoint.json').read_text()))
        self.session = state.get('total_sessions', state['task_sessions'])
        self.task_session = state['task_sessions']
        self.task = state['task_id']
        if self.task is not None:
            update_task_info(run, self.task, {})
        self.model = command.request.model
        self.effort = command.request.effort
        self.agent = command.adapter.name
        self.logical_tier = command.request.logical_tier
        self.continuation_key = command.request.continuation_key
        self.prompt = (run / 'prompt.txt').read_text()
        self.protocol = command.protocol
        if self.protocol is None:
            raise ValueError('interactive agent session requires a protocol handler')
        self.view_identity = view_identity
        self.model_session = view_identity if hasattr(self.protocol, 'list_models') else None
        self.model_options = []
        self.skill_options = None
        self.outgoing = self.protocol.outgoing
        self.messages = []
        self.recovered_input = None
        self.capacity_inputs = []
        self.final = None
        self.final_text = ''
        self.done = False
        self.completed = False
        self.interrupt_requested = False
        self.interrupting = False
        self.limited = False
        self.on_interrupted = on_interrupted
        self.question = SessionQuestion(run, renderer)
        self.continue_result = continue_result
        progress = read_progress(run)
        self.progress_key = progress[-1]['key'] if progress else None
        self.started_at = time.time()
        self.turn_started_at = None
        self.streaming_id = None
        self.streaming_text = ''
        self.streaming_dirty = False
        self.preview_at = 0
        self.publish('starting')
        self.protocol.start()

    @property
    def waiting(self):
        return self.question.waiting or self.limited

    def publish(self, status):
        with launcher.lock(self.run / 'chat-gate') as gate:
            fcntl.flock(gate, fcntl.LOCK_EX)
            self.publish_locked(status)

    def publish_locked(self, status):
        self.status = status
        state = {
            'session': self.session, 'task_session': self.task_session,
            'task_id': self.task, 'status': status, 'started_at': self.started_at,
            'model': self.model, 'effort': self.effort,
            'agent': self.agent, 'logical_tier': self.logical_tier,
            'progress_key': self.progress_key}
        if self.model_session is not None:
            state.update(model_session=self.model_session, model_options=self.model_options)
        if self.skill_options is not None:
            state.update(skill_session=self.view_identity, skill_options=self.skill_options)
        if status == 'running' and self.turn_started_at is not None:
            state['turn_started_at'] = self.turn_started_at
        if status == 'finished':
            state['finished_at'] = time.time()
        launcher.atomic(self.run / 'chat-state.json', state)

    def start_turn(self, text):
        self.begin_turn()
        self.protocol.start_turn(text)

    def begin_turn(self):
        self.final = None
        self.final_text = ''
        self.completed = False
        self.limited = False
        self.turn_started_at = time.time()
        self.publish('running')

    def preview(self, *, force=False):
        now = time.monotonic()
        if not self.streaming_dirty or (not force and now < self.preview_at):
            return
        self.preview_at = now + .1
        self.streaming_dirty = False
        text = self.streaming_text
        # Status metadata and workflow results are interpreted only after item
        # completion. Withhold incomplete status prefixes as well as payloads.
        if text.lstrip().startswith(('{', '```', QUESTION_MARKER)):
            text = ''
        else:
            text = text.split(STATUS_PREFIX, 1)[0]
            for size in range(len(STATUS_PREFIX) - 1, 0, -1):
                if text.endswith(STATUS_PREFIX[:size]):
                    text = text[:-size]
                    break
        self.renderer.preview_message(text)

    def clear_preview(self):
        if self.streaming_id is None and not self.streaming_dirty:
            return
        self.streaming_id = None
        self.streaming_text = ''
        self.streaming_dirty = True
        self.preview(force=True)

    def poll(self):
        if self.done:
            return
        notice = self.protocol.poll()
        if notice is not None:
            self.event(notice)
        if self.question.waiting:
            self.question.poll()
            return
        for entry in take_input(self.run):
            if entry['kind'] == 'model':
                model_input(self.protocol, self.renderer, entry, self.model_session)
                continue
            if entry['session'] not in (None, self.session):
                # Carry boundary messages only into another session of the same task.
                if entry['kind'] != 'message' or entry.get('task_id') != self.task:
                    continue
            if entry['kind'] == 'message':
                self.messages.append(entry['text'])
                self.capacity_inputs.append(entry['text'])
            elif self.interrupt_requested or self.interrupting:
                # The next key can arrive after take_input drains the inbox
                # but before the first interruption is published.
                if entry.get('cancel_waiting', True):
                    (self.run / 'cancel').touch(mode=0o600)
            else:
                self.interrupt_requested = True
        if self.interrupt_requested:
            self.recovered_input = None
            if self.protocol.active_turn and not self.interrupting:
                self.protocol.interrupt()
                self.interrupting = True
                self.publish('interrupting')
            elif not self.protocol.active_turn and not self.protocol.turn_requests_pending:
                # An interrupt can arrive after native cleanup but before a
                # queued continuation starts. There is no native turn to drain.
                self.completed = True
        elif self.recovered_input is not None:
            self.messages.insert(0, self.recovered_input)
            self.recovered_input = None
        # Complete interruption and owned cleanup before delivering a queued
        # continuation. Late acknowledgements still belong to the old turn.
        self.finish_turn()
        if (self.messages and self.protocol.ready and not self.interrupt_requested
                and not self.protocol.turn_requests_pending):
            text = '\n\n'.join(self.messages)
            self.messages.clear()
            self.renderer.message(text, 'You')
            if self.protocol.active_turn:
                self.protocol.steer(text)
            else:
                self.start_turn(text)
        # Publish at most ten times per second, even with a continuously ready
        # output pipe. Completed text still replaces the preview immediately.
        self.preview()

    def finish_turn(self):
        # Only poll() may accept a result: response handlers cannot know whether
        # the observer has queued new input since the previous mailbox read.
        if self.completed and not self.protocol.turn_requests_pending:
            if self.interrupt_requested:
                self.publish('cleaning')
                if self.on_interrupted:
                    self.on_interrupted()
                self.interrupt_requested = self.interrupting = False
                self.final = None
                self.publish('waiting')
                self.renderer.message('Interrupted. Send a message to continue, or press Ctrl+C again to exit.')
            elif self.messages:
                return
            else:
                continuation = None
                # Serialize the final mailbox check and acceptance against
                # send_input(), including input arriving after take_input().
                with launcher.lock(self.run / 'chat-gate') as gate:
                    fcntl.flock(gate, fcntl.LOCK_EX)
                    inbox = self.run / 'chat-inbox.json'
                    if inbox.exists() and json.loads(inbox.read_text()):
                        return
                    if self.continue_result is not None:
                        continuation = self.continue_result(self.final)
                    if continuation is not None and (self.run / 'stop').exists() and launcher.accept_stop(self.run):
                        continuation = None
                    if isinstance(continuation, dict):
                        self.question.ask(continuation, self.answer_question)
                        self.publish_locked('blocked')
                    elif continuation is None:
                        if self.final is not None:
                            launcher.atomic(self.run / 'agent-result.json', self.final)
                        else:
                            # Missing output belongs to the response-recovery gate.
                            (self.run / 'agent-result.json').write_text(self.final_text, encoding='utf-8')
                        self.publish_locked('finished')
                        self.done = True
                if isinstance(continuation, str):
                    self.start_turn(continuation)
            self.completed = False

    def answer_question(self, answer):
        self.start_turn('Reply to your developer question:\n' + answer)

    def feed(self, data):
        for event in self.protocol.feed(data):
            self.event(event)

    def fail(self, failure):
        """Retain the provider's reason before supervisor cleanup exits."""
        self.clear_preview()
        message = failure['message']
        self.final = None
        self.completed = False
        launcher.atomic(self.run / 'agent-error.json', {
            'message': message, 'context': failure['context'], 'capacity': failure['capacity'],
            **failure['details']})
        if self.task is not None:
            update_task_info(self.run, self.task, {'last_error': clean(failure['task_error'])})
        self.publish('finished')
        if failure['capacity']:
            failure = AgentCapacityUnavailable(message)
            failure.prompt = self.prompt
            if self.capacity_inputs:
                failure.prompt += '\n\nDeveloper messages received during this session:\n' + json.dumps(self.capacity_inputs)
            raise failure
        raise ValueError(message)

    def event(self, event):
        kind, data = event.kind, event.data
        if kind == 'ready':
            if self.continuation_key is not None:
                thread_id = data.get('thread_id')
                if not isinstance(thread_id, str) or not thread_id or len(thread_id) > 128:
                    raise ValueError('agent did not identify its resumable conversation')
                # Persist before starting work, so controller reload and capacity
                # recovery return to this exact conversation without transcript copying.
                launcher.atomic(self.run / 'agent-thread.json', dict(
                    key=self.continuation_key, thread_id=thread_id,
                    root=str(self.root.resolve()), agent=self.agent))
            self.start_turn(self.prompt)
            if self.model_session is not None:
                self.protocol.list_models()
        elif kind == 'model_options' and not self.done:
            self.model_options = data['options']
            self.publish(self.status)
        elif kind == 'skill_options' and not self.done:
            self.skill_options = data['options']
            self.publish(self.status)
        elif kind == 'model_changed' and not self.done:
            self.model, self.effort = data['model'], data['effort']
            self.publish(self.status)
            model_notice(self.renderer, data)
        elif kind == 'retry_input':
            if data.get('recovered'):
                # Check the observer mailbox before replaying recovered work;
                # Escape can arrive at the recovery-completion boundary.
                self.recovered_input = data['text']
            else:
                self.messages.insert(0, data['text'])
        elif kind == 'discard_result':
            self.final = None
        elif kind == 'text_delta':
            if data['id'] != self.streaming_id:
                self.streaming_id = data['id']
                self.streaming_text = ''
            self.streaming_text = (self.streaming_text + data['text'])[:SCROLLBACK_CHARACTERS]
            self.streaming_dirty = True
        elif kind == 'text':
            self.text(data)
        elif kind == 'question':
            self.clear_preview()
            self.question.ask_native(data, on_answer=self.begin_turn)
            self.publish('blocked')
        elif kind in ('item', 'diagnostic', 'command_output', 'usage', 'notice'):
            self.renderer.event(event)
        elif kind == 'turn_completed':
            self.clear_preview()
            self.question.close()
            if data['interrupted']:
                self.interrupt_requested = True
                self.final = None
                self.completed = True
                self.publish('interrupting')
            else:
                # Poll the mailbox before accepting the result, including text
                # submitted while the completion notification was in transit.
                self.completed = True
        elif kind == 'failure' and data['usage_limit']:
            self.clear_preview()
            self.question.close()
            self.final = None
            self.limited = True
            usage_limit_notice(self.renderer, data)
            self.publish('waiting')
        elif kind == 'failure':
            self.fail(data)

    def text(self, data):
        if not data['complete']:
            self.streaming_id = data['id']
            self.streaming_text = data['text'][:SCROLLBACK_CHARACTERS]
            self.streaming_dirty = True
            return
        # Completed text is authoritative; provisional output cannot be a result.
        self.clear_preview()
        text = data['text'] if self.task is None else task_message(self.run, self.task, data['text'])
        if not text:
            return
        value = self.protocol.finalize_result(text)
        self.final_text = text
        self.final = (value if self.task is None or (value is not None
                      and value.get('task_id') == self.task and 'status' in value) else None)
        self.renderer.event(SessionEvent('text', dict(data, text=text)))
