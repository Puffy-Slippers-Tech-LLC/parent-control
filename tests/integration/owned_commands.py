#!/usr/bin/python3
"""Bounded commands; cleanup signals only a pidfd opened for the spawned child."""

import json
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from functools import wraps
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import termios
import time

_command_observer = ContextVar('owned_command_observer', default=None)
_cancellation = ContextVar('owned_guest_cancellation', default=None)
CANCELLATION_CODES = frozenset(('execution:interrupted', 'worker-interrupted',
    'e2e:worker-interrupted', 'scenario-interrupted', 'scenario-step-interrupted'))


class GuestCancellation:
    """Latch controller signals during VM operations; interrupt guest steps only."""

    def __init__(self):
        self.requested = False
        self.delivered = False
        self.active = 0
        self.cleaning = False
        self.cleanup_verified = False
        self.failed = False

    def check(self):
        if self.requested and not self.delivered and not self.cleaning:
            self.delivered = True
            raise KeyboardInterrupt

    def signal(self, *_):
        self.requested = True
        if self.active:
            self.check()


def cancellable(function):
    """Keep the VM owner alive until its existing finally/restore path finishes."""
    @wraps(function)
    def invoke(*args, **kwargs):
        cancellation = GuestCancellation()
        token = _cancellation.set(cancellation)
        previous = {sig: signal.signal(sig, cancellation.signal)
                    for sig in (signal.SIGINT, signal.SIGTERM)}
        try:
            return function(*args, **kwargs)
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
            _cancellation.reset(token)
    return invoke


def cancellation_requested():
    cancellation = _cancellation.get()
    return cancellation is not None and cancellation.requested


def cancellation_delivered():
    cancellation = _cancellation.get()
    return cancellation is not None and cancellation.delivered


def check_cancellation():
    """Deliver a latched request between owned worker callbacks/VM operations."""
    cancellation = _cancellation.get()
    if cancellation is not None:
        cancellation.check()


def record_vm_cleanup(passed):
    cancellation = _cancellation.get()
    if cancellation is not None:
        cancellation.cleanup_verified = passed


def record_vm_failure():
    cancellation = _cancellation.get()
    if cancellation is not None:
        cancellation.failed = True


def cancellation_failed():
    cancellation = _cancellation.get()
    return cancellation is not None and cancellation.failed


def vm_cleanup_verified():
    cancellation = _cancellation.get()
    return cancellation is not None and cancellation.cleanup_verified


@contextmanager
def cancellation_cleanup():
    """Diagnostic guest calls and finalizers must not interrupt owned cleanup."""
    cancellation = _cancellation.get()
    previous = cancellation.cleaning if cancellation is not None else False
    if cancellation is not None:
        cancellation.cleaning = True
    try:
        yield
    finally:
        if cancellation is not None:
            cancellation.cleaning = previous


@contextmanager
def vm_operation():
    """Protect host VM mutations invoked by a guest command's progress callback."""
    cancellation = _cancellation.get()
    active = cancellation.active if cancellation is not None else 0
    if cancellation is not None:
        cancellation.active = 0
    try:
        yield
    finally:
        if cancellation is not None:
            cancellation.active = active
    if active:
        cancellation.check()


@contextmanager
def guest_step():
    """Only guest execution is disposable; host guards and VM mutations are not."""
    cancellation = _cancellation.get()
    if cancellation is None:
        yield
        return
    cancellation.active += 1
    try:
        cancellation.check()
        yield
    finally:
        cancellation.active -= 1


@contextmanager
def observe_commands(callback):
    """Observe invocation metadata only; input and output stay private."""
    token = _command_observer.set(callback)
    try:
        yield
    finally:
        _command_observer.reset(token)


class CommandError(RuntimeError):
    """Command failure with a redacted category only."""


def require(condition, category):
    if not condition:
        raise CommandError(category)


class Commands:
    """Keep a pidfd for each directly spawned command, including on interruption."""

    def __init__(self):
        self.lock_fd = None
        self.controller_fds = ()
        self.directory = None
        self.sequence = 0
        self.last_returncode = None
        self.progress = None
        self.watch_command = None

    def run(self, args, *, timeout=120, check=True, input=None, merge_stderr=True,
            on_output=None, on_tick=None, terminal=False, diagnostic_stdout=None, pass_fds=()):
        """Run one owned command. on_tick runs on every poll, also while the command is silent."""
        # The guest payload also uses this module without host spectator code.
        try:
            import watch_activity
        except ModuleNotFoundError:
            watch_activity = None
        watch = watch_activity.command(args, self.watch_command) if watch_activity else None
        self.last_returncode = None
        observer = _command_observer.get()
        record = dict(argv=[str(value) for value in args], timeout=timeout,
                      check=check, command_sequence=self.sequence + 1)
        error = None
        try:
            if observer is not None:
                observer(dict(record, phase='start', exit_status=None))
            return self._run(args, timeout=timeout, check=check, input=input,
                             merge_stderr=merge_stderr, on_output=on_output, on_tick=on_tick,
                             terminal=terminal, watch=watch,
                             diagnostic_stdout=diagnostic_stdout, pass_fds=pass_fds)
        except BaseException as caught:
            error = caught
            raise
        finally:
            try:
                if observer is not None:
                    observer(dict(record, phase='end', exit_status=self.last_returncode))
            except BaseException as observed_error:
                if error is None:
                    raise
                error.add_note('command:invocation-ledger-failed:' + type(observed_error).__name__)
            finally:
                if watch is not None:
                    watch.finish(self.last_returncode)

    def _run(self, args, *, timeout, check, input, merge_stderr, on_output, on_tick, terminal, watch,
             diagnostic_stdout, pass_fds):
        # Guest payloads have no host queue. Host children retain and borrow
        # their controller's admitted slot through the existing owned command.
        try:
            from tools import host_disk
        except ModuleNotFoundError:
            host_disk = None
        disk_fds = host_disk.descriptors() if host_disk is not None else ()
        environment = host_disk.environment() if disk_fds else None
        if terminal:
            environment = {**(os.environ if environment is None else environment), 'TERM': 'xterm-256color'}
        require(not terminal or input is None, 'command:terminal-input-unsupported')
        self.sequence += 1
        sequence = self.sequence
        output_failed = False
        failure_kind = None
        guest_failure = None

        def forward(data, stream):
            nonlocal output_failed
            if watch is not None:
                watch.output(data, stream)
            if data and on_output is not None and not output_failed:
                try:
                    on_output(data, stream)
                except BaseException:
                    output_failed = True
                    raise

        # Command diagnostics stay private; only fixed categories reach the console.
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors, ExitStack() as stack:
            master = slave = None
            if terminal:
                master, slave = os.openpty()
                stack.callback(os.close, master)
                stack.callback(os.close, slave)
                os.set_blocking(master, False)
                termios.tcsetwinsize(slave, (24, 100))

            def drain_terminal():
                if master is not None:
                    # Bound each drain so a continuously writing child cannot
                    # prevent deadline/ownership processing. Retain raw bytes.
                    for _ in range(16):
                        try:
                            data = os.read(master, 65536)
                        except BlockingIOError:
                            break
                        if not data:
                            break
                        output.write(data)
                    output.flush()

            child = subprocess.Popen(args, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                                     stdout=slave if terminal else output,
                                     stderr=slave if terminal else subprocess.STDOUT if merge_stderr else errors,
                                     pass_fds=tuple(dict.fromkeys((*pass_fds, *disk_fds, *self.controller_fds,
                                         *(() if self.lock_fd is None else (self.lock_fd,))))),
                                     **({'env': environment} if environment is not None else {}))
            try:
                pidfd = os.pidfd_open(child.pid)
            except BaseException as error:
                # This is still our unreaped direct Popen child. Popen.kill()
                # checks/reaps exit under its wait lock before signalling, so
                # it cannot signal a recycled PID. No inferred descendant or
                # later PID fallback is permitted after a pidfd was acquired.
                cleanup_failed = False
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
                except BaseException:
                    cleanup_failed = True
                try:
                    child.wait(timeout=10)
                except BaseException:
                    cleanup_failed = True
                if cleanup_failed:
                    error.add_note('command:spawned-child-cleanup-failed')
                raise
            offset = 0
            error_offset = 0
            progress_failed = False
            try:
                try:
                    if (self.progress is None and watch is None and on_output is None and on_tick is None
                            and not terminal):
                        child.communicate(input=input, timeout=timeout)
                    else:
                        # Keep raw command diagnostics private. The caller's
                        # narrow parser forwards only registered test events.
                        started = time.monotonic()
                        while True:
                            try:
                                child.communicate(input=input, timeout=min(0.1, max(0.001,
                                    timeout - (time.monotonic() - started))))
                                complete = True
                            except subprocess.TimeoutExpired:
                                complete = False
                            input = None
                            drain_terminal()
                            data = os.pread(output.fileno(), os.fstat(output.fileno()).st_size - offset, offset)
                            offset += len(data)
                            if watch is not None or on_output is not None:
                                forward(data, 'stdout')
                                error_data = os.pread(errors.fileno(),
                                    os.fstat(errors.fileno()).st_size - error_offset, error_offset)
                                error_offset += len(error_data)
                                forward(error_data, 'stderr')
                            if on_tick is not None:
                                on_tick()
                            if data and self.progress is not None:
                                try:
                                    self.progress(data)
                                except BaseException:
                                    progress_failed = True
                                    raise
                            if complete:
                                break
                            if time.monotonic() - started >= timeout:
                                raise subprocess.TimeoutExpired(args, timeout)
                except BaseException as error:
                    failure_kind = ('controller-timeout' if isinstance(error, subprocess.TimeoutExpired)
                                    and error.cmd == args else
                                    'interrupted' if isinstance(error, KeyboardInterrupt) else
                                    'observer-failed')
                    # SIGINT gives the directly spawned command a chance to close normally.
                    # Never enumerate or signal inferred descendants.
                    cancellation = _cancellation.get()
                    signals = (((signal.SIGKILL, 10),) if cancellation is not None
                               and cancellation.active and cancellation.delivered else
                               ((signal.SIGINT, 30), (signal.SIGTERM, 10), (signal.SIGKILL, 10)))
                    for sig, deadline in signals:
                        try:
                            signal.pidfd_send_signal(pidfd, sig)
                        except ProcessLookupError:
                            break
                        try:
                            child.wait(timeout=deadline)
                            break
                        except subprocess.TimeoutExpired:
                            continue
                    raise
            finally:
                os.close(pidfd)
                drain_terminal()
                output.seek(0)
                raw = output.read()
                errors.seek(0)
                error_bytes = errors.read()
                if self.directory:
                    path = self.directory / f'command-{sequence:04d}.txt'
                    with path.open('xb') as stream:
                        # A narrow probe may retain only relevant diagnostic
                        # rows. Its return value and live output remain complete;
                        # stderr and command failure handling are unchanged.
                        stream.write(raw if diagnostic_stdout is None else diagnostic_stdout(raw))
                    path.chmod(0o600)
                    if error_bytes:
                        path = self.directory / f'command-{sequence:04d}-stderr.txt'
                        with path.open('xb') as stream:
                            stream.write(error_bytes)
                        path.chmod(0o600)
                self.last_returncode = child.returncode
                if Path(args[0]).name == 'ssh' and (failure_kind or child.returncode != 0):
                    # OpenSSH returns the remote exit status, or 255 for an SSH
                    # error (which can also be a remote exit). Never call every
                    # nonzero exit a connection failure or infer a timeout from
                    # elapsed time. Raw output/tracebacks remain private.
                    kind = failure_kind or ('ssh-or-remote-error' if child.returncode == 255 else
                                            'remote-exit' if child.returncode is not None
                                            and child.returncode > 0 else 'ssh-signal')
                    if kind == 'remote-exit':
                        # GuestError's contract permits fixed categories only.
                        # Accept only its terminal exception line, not arbitrary
                        # stderr, tracebacks, command arguments or product data.
                        diagnostic = raw if merge_stderr or terminal else error_bytes
                        lines = diagnostic[-4096:].splitlines()
                        match = re.fullmatch(rb'(?:system_guest\.)?GuestError: '
                                             rb'([a-z][a-z0-9:-]{0,159})',
                                             lines[-1] if lines else b'')
                        if match:
                            guest_failure = match[1].decode('ascii')
                    detail = dict(sequence=sequence, kind=kind, exit_status=child.returncode,
                                  timeout_seconds=timeout, guest_failure=guest_failure)
                    if self.directory:
                        detail['stdout_artifact'] = str(self.directory / f'command-{sequence:04d}.txt')
                        if error_bytes:
                            detail['stderr_artifact'] = str(self.directory / f'command-{sequence:04d}-stderr.txt')
                    print('ssh-command-failure: ' + json.dumps(detail, sort_keys=True),
                          file=sys.stderr, flush=True)
                # Record the command's result before callbacks can fail while
                # consuming its final output. Their errors remain independent.
                forward(raw[offset:], 'stdout')
                forward(error_bytes[error_offset:], 'stderr')
                if self.progress is not None and not progress_failed and len(raw) > offset:
                    self.progress(raw[offset:])
            self.last_returncode = child.returncode
            require(not check or child.returncode == 0,
                    'command:remote-failed:' + guest_failure if guest_failure else
                    'command:failed:' + Path(args[0]).name)
            return raw

    def info(self, path, active=False):
        return json.loads(self.run(['qemu-img', 'info', '--output=json', '-f', 'qcow2',
                                              *(['-U'] if active else []), str(path)]))
