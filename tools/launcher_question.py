"""Persist a workflow decision independently of any attached terminal."""

from contextlib import closing, contextmanager
import fcntl
import json
import re
import sys
import time
import uuid

import detached_launcher as launcher


BLOCKER_INSTRUCTIONS = """Reserve blocked for a decision or action that actually requires the developer:
unresolved product behavior/expectations, missing authority, or a prerequisite
that cannot be repaired within existing authorization and maintained routes.
Routine implementation choices and proven mechanical test, fixture, harness or
input-preparation defects do not require a developer decision. Repair them
automatically while preserving assertions and evidence, within this launcher's
execution boundary. Unresolved preparation diagnosis is not an external action
merely because the normal recovery failed or the cause is still uncertain.
Use the launcher's authorized diagnostic continuation when useful probes remain;
identify the concrete missing authority, resource or decision before asking for
external maintenance. Do not ask whether to perform an already-authorized repair
or offer rebuilding versus restoring generated inputs as a developer choice.
Never infer permission to bypass a denied grant or overwrite unrelated inputs.
Supply explanation, question and options. The reader should be able to answer
without knowing how the launcher, tests or Linux work.
Use everyday language and short sentences in ALL three fields, including options.
Explain the immediate problem and its effect first, then why you cannot finish
the repair yourself and the specific decision or action needed from the user.
Mention completed work only when it helps that decision. Aim for 3-5 sentences
and at most 120 words (hard limit 2000 characters). Distinguish test/tooling
failures from established product defects; do not guess the cause.
Translate terms into their practical meaning: 'private SSH worker log' becomes
'the test's error log'; 'live qualification' becomes 'the test in the test VM';
'host execution context' becomes 'how the launcher runs commands on this computer'.
Keep commands, paths, error codes, identifiers such as failure_locations, and
terms such as setuid, pkexec and sandbox in the technical handoff only. If a
technical term is essential to the decision, explain it immediately in plain words.
Never ask the user to diagnose the system or 'restore an authorized context'.
Before asking about access, compare the exact command with the maintained grant,
including option order. A setuid error inside a sandbox does not establish broken
host permissions. Repair proven command/rule mismatches through authorized setup;
do not suggest administrator repair without evidence it is needed.
Ask one concrete question (under 240 characters) that resolves the blocker.
Provide 2 or 3 genuinely different choices (under 300 characters each), with the
recommended action first. Each choice must say who does what and what happens
next, in one short sentence. Do not offer two phrasings of the same repair or
ask the user to choose between internal implementation details. When an external
action is required, identify the exact action and offer waiting or stopping as
honest alternatives; never imply you can perform a repair you cannot access.
For example, after a verified external restriction: 'The test stopped, and I
cannot read its error log because this session blocks the approved log reader.
I cannot change that restriction here. Your computer administrator needs to
restore access before I can find out why the test failed.' Ask 'Should I wait
while your administrator restores access, or stop here?' Choices: 'Wait; I will
ask my administrator to restore access, then you can continue.' / 'Stop here
and keep the test results so we can return later.' Use this only when established
by evidence, not as a diagnosis template. For a product mismatch, describe the
user action, expected result and observed result before asking which is intended.
The launcher adds the
recommended label and an editable Other option; do not include those yourself.
Never propose bypassing a denied grant or weakening acceptance to make it pass.
Do not repeat the question in prose; the launcher displays it and waits for the answer.
"""

QUESTION_TOOL = 'ask_developer'
QUESTION_MARKER = 'LAUNCHER_QUESTION '
QUESTION_FIELDS = {
    'explanation': {'type': 'string'},
    'question': {'type': 'string'},
    'options': {'type': 'array', 'items': {'type': 'string'}},
}
CODEX_QUESTION_TOOL = dict(type='function', name=QUESTION_TOOL,
    description='Pause work to get one required decision from the developer in ONPC Watch.',
    inputSchema=dict(type='object', properties=QUESTION_FIELDS,
                     required=list(QUESTION_FIELDS), additionalProperties=False))
CODEX_QUESTION_INSTRUCTIONS = ('\nUse ask_developer when only the developer can unblock work. '
                              'Wait for its answer and continue the same assignment.\n' + BLOCKER_INSTRUCTIONS)
CLAUDE_QUESTION_INSTRUCTIONS = (f'\nWhen a decision blocks work, emit one standalone line beginning '
    f'{QUESTION_MARKER.strip()} followed by a JSON object with explanation, question and options. '
    'Emit it as assistant text, then end the turn without further work. If a final result is '
    'required, supply the schema\'s failure result for that turn. The launcher keeps the '
    'conversation open and sends the answer in a follow-up turn.\n' + BLOCKER_INSTRUCTIONS)


def validate_blocker(blocker):
    if (not isinstance(blocker, dict)
            or any(not isinstance(blocker.get(key), str) or not blocker[key].strip()
                   or len(blocker[key]) > limit
                   for key, limit in (('explanation', 2000), ('question', 240)))
            or not isinstance(blocker.get('options'), list)
            or not 2 <= len(blocker['options']) <= 3
            or any(not isinstance(option, str) or not option.strip() or len(option) > 300
                   for option in blocker['options'])
            or len(set(blocker['options'])) != len(blocker['options'])):
        raise ValueError('blocked result needs a concise explanation, question and 2–3 distinct suggestions')


def question_from_text(text):
    """Separate the question record from any prose in the same coordinator message.

    Return the question and the remaining prose, or None and the unchanged text.
    """
    marker = re.search(rf'(?m)^[ \t]*{QUESTION_MARKER.strip()}\s*', text)
    if marker is None:
        return None, text
    try:
        blocker, end = json.JSONDecoder().raw_decode(text, marker.end())
        validate_blocker(blocker)
    except ValueError:
        return None, text
    return blocker, (text[:marker.start()] + text[end:]).strip()


def show_question(renderer, blocker):
    options = '\n'.join(f'{index}. {option}' for index, option in enumerate(blocker['options'], 1))
    renderer.message(f"{blocker['explanation']}\n\n{blocker['question']}\n{options}"
                     '\n\nOther: type your answer in ONPC Watch.')


@contextmanager
def question_gate(run):
    with launcher.lock(run / 'question-gate') as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        yield run / 'question.json'


class SessionQuestion:
    """An untimed Watch question belonging to one live conversation."""

    def __init__(self, run, renderer):
        self.run, self.renderer = run, renderer
        self.identity = self.deliver = None

    @property
    def waiting(self):
        return self.identity is not None

    def ask(self, blocker, deliver):
        if self.waiting:
            raise ValueError('another developer question is already pending')
        validate_blocker(blocker)
        identity = uuid.uuid4().hex
        with question_gate(self.run) as path:
            launcher.atomic(path, dict(blocker, id=identity, answer=None, intervention=False))
        self.identity, self.deliver = identity, deliver
        show_question(self.renderer, blocker)

    def ask_native(self, data, *, on_answer=lambda: None):
        reply = data['reply']
        if self.waiting:
            reply('A question is already waiting for the developer.', success=False)
            return

        def deliver(answer):
            on_answer()
            reply(answer)

        self.ask(data['blocker'], deliver)

    def poll(self):
        if not self.waiting:
            return
        record = json.loads((self.run / 'question.json').read_text())
        if record['id'] != self.identity:
            raise ValueError('the pending developer question changed')
        if record['answer'] is not None:
            deliver = self.deliver
            self.identity = self.deliver = None
            self.renderer.message(record['answer'], 'You')
            deliver(record['answer'])

    def close(self):
        if not self.waiting:
            return
        with question_gate(self.run) as path:
            record = json.loads(path.read_text())
            if record['id'] == self.identity and record['answer'] is None:
                launcher.atomic(path, dict(record, expired=True))
        self.identity = self.deliver = None


def developer_timeout():
    """Use the development computer's local daytime/nighttime waiting policy."""
    return (30 if 8 <= time.localtime().tm_hour < 23 else 10) * 60


def allowance_blocker(subject, recordings='', *, stop_option):
    """One concise intervention prompt for repair and implementation launchers."""
    explanation = (f'{subject} still needs work after the allowed sessions. '
                   'The previous session has ended. I am waiting for your instructions.')
    for receipt in recordings.strip().split('\n\n'):
        if receipt and len(explanation) + len(receipt) + 2 <= 2000:
            explanation += '\n\n' + receipt
    return dict(
        explanation=explanation,
        question='How should I proceed?',
        options=['Continue for up to five more sessions.', stop_option])


def wait_for_intervention(*args, **kwargs):
    """Shared fresh session, local deadline, extensions and observer status."""
    return wait_for_answer(*args, **kwargs, timeout=developer_timeout(), intervention=True)


def wait_for_answer(run, blocker, identity, progress_key, *, label, heading,
                    on_wait=lambda: None, on_poll=lambda: None, timeout=None,
                    intervention=False, allowance=None):
    """Wait for an explicit answer, preserving the shared, extendable deadline."""
    from launcher_progress import publish_progress
    from launcher_render import AgentRenderer, SessionTranscript
    validate_blocker(blocker)
    question = dict(blocker, id=identity, answer=None, intervention=intervention)
    with question_gate(run) as path:
        previous = json.loads(path.read_text()) if path.exists() else None
        if previous is None or previous['id'] != identity:
            if timeout is not None:
                question['deadline'] = time.time() + timeout
            launcher.atomic(path, question)
        elif timeout is not None and 'deadline' not in previous:
            launcher.atomic(path, dict(previous, deadline=time.time() + timeout))
    view_path = run / 'session-view.json'
    # A resumed plan may reach its unanswered blocker before any agent starts.
    # Publish the same session surface so every observer can route the answer.
    if intervention or not view_path.exists():
        view = json.loads(view_path.read_text()) if view_path.exists() else {}
        if view.get('session') != identity:
            launcher.atomic(view_path, dict(view, session=identity, status='finished',
                                            interactive=False, started_at=time.time()))
    on_wait()
    publish_progress(run, progress_key, [heading, 'Paused — waiting for your answer'])
    with closing(SessionTranscript(sys.stdout, run)) as transcript:
        renderer = AgentRenderer(transcript,
            on_description=launcher.descriptive_output(run) if intervention else None)
        show_question(renderer, blocker)
        print((f'Waiting up to {timeout // 60} minutes.' if timeout is not None else 'No timeout.')
              + ' Open ONPC: Watch to answer at any time.',
              file=transcript, flush=True)
        while True:
            if (run / 'cancel').exists():
                raise launcher.Stopped()
            if launcher.accept_stop(run):
                return None
            on_poll()
            if intervention and allowance is not None:
                available = allowance.read()
                if available.get('key') is not None and available['used'] < available['limit']:
                    with question_gate(run):
                        saved = json.loads(path.read_text())
                        if saved['answer'] is None:
                            launcher.atomic(path, dict(saved, answer='Session allowance increased.',
                                                      choice=None, allowance_added=True))
            question = json.loads(path.read_text())
            if question['answer'] is not None:
                renderer.message(question['answer'], 'You')
                return {'question': question['question'], 'answer': question['answer'],
                        **({'allowance_added': True} if question.get('allowance_added') else {})}
            if timeout is not None and time.time() >= question['deadline']:
                with question_gate(run):
                    question = json.loads(path.read_text())
                    if question['answer'] is not None or time.time() < question['deadline']:
                        continue
                    launcher.atomic(path, dict(question, expired=True))
                raise TimeoutError('waiting for input: developer prompt timed out')
            time.sleep(.1)


def pending(run):
    path = run / 'question.json'
    question = json.loads(path.read_text()) if path.exists() else None
    return question if question and question.get('answer') is None and not question.get('expired') else None


def submit(run, identity, choice, instructions=''):
    """Accept exactly one answer to this question, even with multiple observers."""
    with question_gate(run) as path:
        question = pending(run)
        if question is None or question['id'] != identity:
            return False
        options = question['options']
        if type(choice) is not int or not 0 <= choice <= len(options):
            raise ValueError('invalid question choice')
        if choice == len(options):
            if not isinstance(instructions, str) or not instructions.strip() or len(instructions) > 8000:
                raise ValueError('Other needs instructions (up to 8000 characters)')
            answer = instructions.strip()
        else:
            answer = options[choice]
        launcher.atomic(path, dict(question, answer=answer, choice=choice))
        return True


def extend_deadline(run, identity):
    """Add ten minutes to the still-pending question under its shared gate."""
    with question_gate(run) as path:
        question = pending(run)
        if (question is None or question['id'] != identity
                or question.get('deadline') is None or time.time() >= question['deadline']):
            raise ValueError('This question is no longer accepting extra time.')
        launcher.atomic(path, dict(question, deadline=question['deadline'] + 600))
