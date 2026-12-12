"""Forward guest pytest counts/failures without exporting raw guest output."""

import json
import sys
import time
from contextlib import contextmanager

from tools.e2e_progress import Progress as WatchProgress
from tools.regression_events import PREFIX, write_event
from system_case_ids import identity_for_event


class SystemWatchProgress(WatchProgress):
    """Reuse the E2E display protocol with exact system execution identities."""

    def __init__(self, executions):
        cases = []
        for item in executions:
            nodeid = item.phase + '::' + item.case_id
            identity = identity_for_event(nodeid)
            cases.append(dict(case_id=nodeid, coverage_id=identity.numeric_id,
                              title=identity.title))
        super().__init__(cases, suite='system')
        self.attempt_final = None
        self.pending_finish = None
        self.continuous_attempt = False

    def prepare_attempt(self, executions):
        """Keep the last case's recording open through owned attempt cleanup."""
        final = executions[-1]
        self.attempt_final = final.phase + '::' + final.case_id
        self.pending_finish = None
        self.continuous_attempt = len({item.case_id for item in executions}) == 1
        self.prepare_execution(executions[0])
        write_event(sys.stdout, kind='prepared',
                    nodeid=executions[0].phase + '::' + executions[0].case_id,
                    envelope=self.continuous_attempt)

    def defer_finished(self, event):
        if event['nodeid'] != self.attempt_final:
            if self.continuous_attempt:
                # Checkpoints still receive phase completion. Recording and
                # timing stay open across the owning history's reboot gaps.
                event['envelope_pending'] = True
            return False
        # The guest clock stops before collection/restoration. Omitting its
        # timestamp makes the timing owner use its existing host start instead.
        self.pending_finish = {key: value for key, value in event.items()
                               if key != 'monotonic_ns'}
        return True

    def complete_attempt(self):
        """Called only after successful restoration, release and final audits."""
        if self.pending_finish is not None:
            write_event(sys.stdout, **self.pending_finish)
            self.pending_finish = None

    def prepare_execution(self, item):
        self.prepare(item.phase + '::' + item.case_id)
        self.step('Preparing system check: ' + self.cases[self.value['current'] - 1]['title']
                  + '. System phase: ' + item.phase + '.')
        with self.lock:
            self.preparing = True

    def started(self, nodeid):
        self.case(nodeid)
        identity = identity_for_event(nodeid)
        self.step(identity.title + '. System phase: ' + nodeid.partition('::')[0] + '.')

    def finished(self):
        self.step('Collecting results and preparing the next system check or VM cleanup.')


@contextmanager
def watching(executions, lease):
    """Publish through the shared heartbeat and lease-owned display collector."""
    if not executions:
        yield None
        return
    import system_runner as system
    from e2e_watch import ProgressPublication
    progress = SystemWatchProgress(executions)
    if system.selection_started_ns is not None:
        # Staging and VM acquisition already count toward the first case.
        progress.started_ns = system.selection_started_ns
    previous = system.watch_progress
    previous_lease = getattr(lease, 'watch_progress', None)
    progress.prepare_execution(executions[0])
    publication = ProgressPublication(progress)
    system.watch_progress = lease.watch_progress = progress
    try:
        yield progress
    finally:
        system.watch_progress = previous
        lease.watch_progress = previous_lease
        publication.close()


class Progress:
    def __init__(self, phase, executions, *, failures, watch=None, observation_sources=None,
                 hold=()):
        self.phase = phase
        self.expected = {item.case_id for item in executions}
        self.pending = b''
        self.operation = None
        self.watch = watch
        self.active = False
        self.timing = None
        self.observation_sources = observation_sources
        self.observations = {}
        self.completed = set()
        self.blocked = None
        self.hold = set(hold)
        self.held = []
        self.failures = failures

    def publish_finished(self, event):
        if self.watch is None or not self.watch.defer_finished(event):
            write_event(sys.stdout, **event)

    def release_finished(self):
        for event in self.held:
            self.publish_finished(event)
        self.held.clear()

    def close(self, *, finished=False):
        if self.timing is not None:
            case_id, started = self.timing
            self.timing = None
            elapsed = time.monotonic() - started
            state = 'finished' if finished else 'incomplete'
            print(f'system-case-timing: case_id={case_id} phase={self.phase} '
                  f'state={state} duration_seconds={elapsed:.3f}',
                  file=sys.stderr, flush=True)
        if self.operation is not None:
            self.operation.__exit__(None, None, None)
            self.operation = None
        if self.active:
            self.active = False
            if self.watch is not None:
                self.watch.finished()

    def __call__(self, data):
        self.pending += data
        while b'\n' in self.pending:
            raw, self.pending = self.pending.split(b'\n', 1)
            if not raw.startswith(PREFIX.encode()):
                continue
            try:
                event = json.loads(raw[len(PREFIX):])
                kind = event.get('kind')
                raw_nodeid = event.get('nodeid', '')
                source, _, nodeid = raw_nodeid.partition('::')
                if nodeid not in self.expected:
                    continue
                if (self.observation_sources is not None
                        and source != self.observation_sources.get(nodeid)):
                    continue
                if kind == 'product-observation' and self.observation_sources is not None:
                    if nodeid in self.completed:
                        continue
                    outcome, complete, unexpected = (event.get(key) for key in
                                                       ('outcome', 'complete', 'unexpected'))
                    if (nodeid in self.observations or type(complete) is not bool
                            or type(unexpected) is not int or unexpected < 0
                            or outcome not in ('pass', 'fail', 'blocked')
                            or (outcome == 'pass' and (not complete or unexpected))
                            or (outcome == 'blocked' and (complete or unexpected))):
                        self.observations[nodeid] = None
                    else:
                        self.observations[nodeid] = outcome
                    continue
                if kind not in ('started', 'finished', 'failure'):
                    continue
                result = dict(kind=kind, nodeid=self.phase + '::' + nodeid)
                if type(event.get('monotonic_ns')) is int and event['monotonic_ns'] >= 0:
                    result['monotonic_ns'] = event['monotonic_ns']
                identity = identity_for_event(result['nodeid'])
                if identity is not None:
                    result.update(case_id=identity.numeric_id, title=identity.title)
                    if kind == 'started':
                        from watch_activity import operation
                        self.close()
                        self.timing = (identity.numeric_id, time.monotonic())
                        if self.watch is not None:
                            self.watch.started(result['nodeid'])
                        self.active = True
                        self.operation = operation(f'System case [{identity.numeric_id}]: {identity.title}')
                        self.operation.__enter__()
                    elif kind == 'finished':
                        self.close(finished=True)
                        self.completed.add(nodeid)
                        if result['nodeid'] in self.failures:
                            continue
                        if (self.observation_sources is not None and
                                self.observations.get(nodeid) in (None, 'blocked')):
                            self.blocked = self.blocked or nodeid
                            continue
                        if nodeid in self.hold:
                            self.held.append(result)
                        else:
                            self.publish_finished(result)
                        continue
                if kind == 'failure':
                    result['detail'] = ('Installed test failed; traceback is flushed in '
                                        'guest results/regression-failures.jsonl and collected '
                                        'in this attempt’s private guest-results directory.')
                    if (self.phase == 'reinstalled-rebooted'
                            and nodeid == 'test_remove_reboot_reinstall'):
                        # Forward only bounded static sites from this case's
                        # diagnostic experiment, never guest messages or values.
                        locations = event.get('failure_locations')
                        if isinstance(locations, list):
                            result['failure_locations'] = [
                                dict(file=site['file'], line=site['line'])
                                for site in locations[:12]
                                if isinstance(site, dict)
                                and site.get('file') in (
                                    'test_removal.py', 'system_removal.py', 'system_guest.py',
                                    'system_assertions.py', 'system_enforcement.py', 'owned_commands.py')
                                and type(site.get('line')) is int
                                and 0 < site['line'] <= 1000000]
                    self.failures.setdefault(result['nodeid'], result)
                else:
                    write_event(sys.stdout, **result)
            except (ValueError, TypeError, AttributeError):
                continue
        # An unrelated malformed diagnostic cannot accumulate unbounded memory.
        if len(self.pending) > 1024 * 1024:
            self.pending = b''
