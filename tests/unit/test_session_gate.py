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
    station = directory / "gnome-session"
    station.write_text(f'''#!/bin/sh
printf '%s\\n' "$@" > '{directory}/station-arguments'
printf 'station:%s' "${{DISPLAY-unset}}"
''')
    station.chmod(0o700)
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
         f'-DGNOME_SESSION_PATH="{station}"', "-Wl,--wrap=getuid,--wrap=getpwnam,--wrap=getpwuid",
         "-o", str(program), str(ROOT / "tools/session_gate.c"), str(nss)],
        check=True, capture_output=True, text=True, timeout=30, pass_fds=scratch_descriptors(),
    )
    return program, directory


def run_gate(gate, status, *, identity="ordinary", desktop=True):
    """Run the gate as a wrapped desktop entry does, or bare as the station's own entry does."""
    program, directory = gate
    (directory / "status").write_text(f"{status}\n")
    started = directory / "started"
    checked = directory / "environment"
    for path in (started, checked, directory / "station-arguments"):
        path.unlink(missing_ok=True)
    command = ["/bin/sh", "-c", f'printf "%s" "$ONPC_DESKTOP_VALUE" > "{started}"'] if desktop else []
    result = subprocess.run(
        [str(program), *command],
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


@pytest.mark.parametrize("identity,desktop,kind,seat,expected", [
    ("ordinary", "plasma", "wayland", True, "unset"),
    ("ordinary", "plasma", "wayland", False, ":0"),
    ("ordinary", "plasma", "x11", True, ":0"),
    ("ordinary", "ubuntu", "wayland", True, ":0"),
    # PAM replaces the selected desktop name before the station gate runs.
    ("station", "oh-no-parent-control", "wayland", True, "station:unset"),
    ("station", "oh-no-parent-control", "wayland", False, "station::0"),
])
def test_sddm_plasma_retry_drops_the_greeters_x11_display(gate, identity, desktop, kind, seat, expected):
    program, directory = gate
    (directory / "status").write_text("0\n")
    env = {"ONPC_TEST_NSS": identity, "DESKTOP_SESSION": desktop, "XDG_SESSION_TYPE": kind, "DISPLAY": ":0"}
    if seat:
        env["XDG_SEAT_PATH"] = "/org/freedesktop/DisplayManager/Seat0"
    result = subprocess.run(
        [program, "/bin/sh", "-c", 'printf %s "${DISPLAY-unset}"'],
        env=env, check=True, capture_output=True, text=True, timeout=30, pass_fds=scratch_descriptors(),
    )
    assert result.stdout == expected


@pytest.mark.parametrize("status", [1, 2, 127])
def test_limited_or_unconfirmed_account_returns_to_the_login_screen(gate, status):
    returncode, started, _environment = run_gate(gate, status)
    # Never 1: after it SDDM and Plasma Login Manager show no new login screen.
    assert returncode == 2
    assert started is None


@pytest.mark.parametrize("desktop", [False, True])
def test_station_uid_starts_only_the_fixed_form(gate, desktop):
    assert run_gate(gate, 2, identity="station", desktop=desktop) == (0, None, {})
    assert (gate[1] / "station-arguments").read_text() == "--session\noh-no-parent-control\n"


@pytest.mark.parametrize("identity", ["ordinary", "station"])
def test_failed_session_exec_returns_127(gate, identity):
    program, directory = gate
    (directory / "status").write_text("0\n")
    # Use the same non-executable target for the selected and fixed commands.
    target = directory / "gnome-session"
    target.chmod(0o600)
    try:
        result = subprocess.run([program, target], env={**os.environ, "ONPC_TEST_NSS": identity},
                                capture_output=True, timeout=30, pass_fds=scratch_descriptors())
        assert result.returncode == 127
    finally:
        target.chmod(0o700)


@pytest.mark.parametrize("identity", ["ordinary", "absent"])
def test_ordinary_account_choosing_the_station_entry_returns_to_the_login_screen(gate, identity):
    assert run_gate(gate, 0, identity=identity, desktop=False) == (2, None, {})
    assert not (gate[1] / "station-arguments").exists()


@pytest.mark.parametrize("identity", ["lookup-error", "unidentified", "inconsistent"])
@pytest.mark.parametrize("desktop", [False, True])
def test_uncertain_identity_starts_neither_command(gate, identity, desktop):
    assert run_gate(gate, 0, identity=identity, desktop=desktop) == (2, None, {})
    assert not (gate[1] / "station-arguments").exists()
