"""Run the compiled session gate against a stand-in limit check."""

import os
import subprocess

import pytest

from tests.support.paths import ROOT
from tools.test_storage import scratch_descriptors


@pytest.fixture(scope="module")
def gate(tmp_path_factory):
    directory = tmp_path_factory.mktemp("onpc-session-gate")
    check = directory / "session-limit-check"
    check.write_text(f'''#!/bin/sh
printf '%s\\n' "$*" > '{directory}/arguments'
env > '{directory}/environment'
read status < '{directory}/status'
exit "$status"
''')
    check.chmod(0o700)
    program = directory / "gate"
    subprocess.run(
        # The stand-in interpreter receives "-I <check> --session-gate".
        ["cc", "-Wall", "-Wextra", "-Werror", f'-DPYTHON_PATH="{check}"',
         '-DSESSION_LIMIT_CHECK_PATH="/usr/libexec/oh-no-parent-control-session-limit-check"',
         "-o", str(program), str(ROOT / "tools/session_gate.c")],
        check=True, capture_output=True, text=True, timeout=30, pass_fds=scratch_descriptors(),
    )
    return program, directory


def run_gate(gate, status):
    program, directory = gate
    (directory / "status").write_text(f"{status}\n")
    started = directory / "started"
    started.unlink(missing_ok=True)
    result = subprocess.run(
        [str(program), "/bin/sh", "-c", f'printf "%s" "$ONPC_DESKTOP_VALUE" > "{started}"'],
        env={**os.environ, "ONPC_DESKTOP_VALUE": "kept", "PYTHONPATH": "/injected"},
        capture_output=True, text=True, timeout=30, pass_fds=scratch_descriptors(),
    )
    environment = dict(line.split("=", 1) for line in
                       (directory / "environment").read_text().splitlines() if "=" in line)
    return result.returncode, started.read_text() if started.exists() else None, environment


def test_account_without_limits_starts_the_desktop_unchanged(gate):
    returncode, started, environment = run_gate(gate, 0)
    assert (returncode, started) == (0, "kept")
    assert (gate[1] / "arguments").read_text() == (
        "-I /usr/libexec/oh-no-parent-control-session-limit-check --session-gate\n")
    # The check never sees the account's own environment.
    assert "ONPC_DESKTOP_VALUE" not in environment and "PYTHONPATH" not in environment
    assert environment["PAM_SERVICE"] == "oh-no-parent-control-session-gate"
    assert environment["PAM_USER"]


@pytest.mark.parametrize("status", [1, 2, 127])
def test_limited_or_unconfirmed_account_returns_to_the_login_screen(gate, status):
    returncode, started, _environment = run_gate(gate, status)
    assert returncode == 1
    assert started is None
