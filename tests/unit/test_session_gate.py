"""Run the compiled session gate with controlled NSS results and launch targets."""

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
    kiosk = directory / "kiosk-entry"
    kiosk.write_text(f'''#!/bin/sh
printf '%s' "$#" > '{directory}/kiosk-argc'
''')
    kiosk.chmod(0o700)
    nss = directory / "nss.c"
    nss.write_text(r'''
#include <errno.h>
#include <pwd.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int mode(const char *expected)
{
    const char *actual = getenv("ONPC_TEST_NSS");
    return actual != NULL && strcmp(actual, expected) == 0;
}

uid_t __wrap_getuid(void)
{
    return 1001;
}

struct passwd *__wrap_getpwnam(const char *name)
{
    static struct passwd station = {.pw_name = "oh-no-parent-control"};
    if (strcmp(name, station.pw_name) != 0 || mode("absent") || mode("inconsistent"))
        return NULL;
    if (mode("lookup-error")) {
        errno = EIO;
        return NULL;
    }
    station.pw_uid = mode("station") ? 1001 : 991;
    return &station;
}

struct passwd *__wrap_getpwuid(uid_t uid)
{
    static struct passwd current = {.pw_uid = 1001};
    if (uid != current.pw_uid || mode("unidentified"))
        return NULL;
    current.pw_name = mode("inconsistent") ? "oh-no-parent-control" : "ordinary";
    return &current;
}
''')
    program = directory / "gate"
    subprocess.run(
        # The stand-in interpreter receives "-I <check> --session-gate".
        ["cc", "-Wall", "-Wextra", "-Werror", f'-DPYTHON_PATH="{check}"',
         '-DSESSION_LIMIT_CHECK_PATH="/usr/libexec/oh-no-parent-control-session-limit-check"',
         f'-DKIOSK_ENTRY_PATH="{kiosk}"', "-Wl,--wrap=getuid,--wrap=getpwnam,--wrap=getpwuid",
         "-o", str(program), str(ROOT / "tools/session_gate.c"), str(nss)],
        check=True, capture_output=True, text=True, timeout=30, pass_fds=scratch_descriptors(),
    )
    return program, directory


def run_gate(gate, status, *, identity="ordinary"):
    program, directory = gate
    (directory / "status").write_text(f"{status}\n")
    started = directory / "started"
    checked = directory / "environment"
    for path in (started, checked, directory / "kiosk-argc"):
        path.unlink(missing_ok=True)
    result = subprocess.run(
        [str(program), "/bin/sh", "-c", f'printf "%s" "$ONPC_DESKTOP_VALUE" > "{started}"'],
        env={**os.environ, "ONPC_DESKTOP_VALUE": "kept", "PYTHONPATH": "/injected", "ONPC_TEST_NSS": identity},
        capture_output=True, text=True, timeout=30, pass_fds=scratch_descriptors(),
    )
    environment = dict(line.split("=", 1) for line in checked.read_text().splitlines()
                       if "=" in line) if checked.exists() else {}
    return result.returncode, started.read_text() if started.exists() else None, environment


@pytest.mark.parametrize("identity", ["ordinary", "absent"])
def test_account_without_limits_starts_the_desktop_unchanged(gate, identity):
    returncode, started, environment = run_gate(gate, 0, identity=identity)
    assert (returncode, started) == (0, "kept")
    assert (gate[1] / "arguments").read_text() == (
        "-I /usr/libexec/oh-no-parent-control-session-limit-check --session-gate\n")
    # The check never sees the account's own environment.
    assert "ONPC_DESKTOP_VALUE" not in environment and "PYTHONPATH" not in environment
    assert environment["PAM_SERVICE"] == "oh-no-parent-control-session-gate"
    assert environment["PAM_USER"] == "ordinary"


@pytest.mark.parametrize("status", [1, 2, 127])
def test_limited_or_unconfirmed_account_returns_to_the_login_screen(gate, status):
    returncode, started, _environment = run_gate(gate, status)
    assert returncode == 1
    assert started is None


def test_station_uid_starts_only_the_fixed_form(gate):
    assert run_gate(gate, 2, identity="station") == (0, None, {})
    assert (gate[1] / "kiosk-argc").read_text() == "0"


@pytest.mark.parametrize("identity", ["lookup-error", "unidentified", "inconsistent"])
def test_uncertain_identity_starts_neither_command(gate, identity):
    assert run_gate(gate, 0, identity=identity) == (1, None, {})
    assert not (gate[1] / "kiosk-argc").exists()
