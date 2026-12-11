"""Exercise the compiled module through real libpam with private configuration."""

import ctypes
import subprocess

import pytest

from tests.support.paths import ROOT
from tests.support.pam import load_private_pam
from tools.test_storage import scratch_descriptors


class EntryCheck:
    """Stand in for the session-limit helper that the module runs."""

    def __init__(self, directory):
        self.path, self.calls_path = directory / "session-limit-check", directory / "calls"
        self.status, self.entry_status = directory / "status", directory / "entry-status"
        self.path.write_text(f'''#!/bin/sh
printf '%s %s %s\\n' "$*" "$PAM_SERVICE" "$PAM_USER" >> '{self.calls_path}'
if [ "$1" = --enter ]; then read status < '{self.entry_status}'; else read status < '{self.status}'; fi
exit "$status"
''')
        self.path.chmod(0o700)
        self.allow()

    def allow(self, status=0, entry=0):
        self.calls_path.write_text("")
        self.status.write_text(f"{status}\n")
        self.entry_status.write_text(f"{entry}\n")

    @property
    def calls(self):
        return self.calls_path.read_text().splitlines()


@pytest.fixture(scope="module")
def entry_check(tmp_path_factory):
    return EntryCheck(tmp_path_factory.mktemp("onpc-pam-entry"))


@pytest.fixture(autouse=True)
def allowed_entry(entry_check):
    entry_check.allow()


@pytest.fixture(scope="module")
def pam_modules(tmp_path_factory, entry_check):
    build = tmp_path_factory.mktemp("onpc-pam-runtime")
    modules = []
    for source in ("tools/pam_oh_no_parent_control.c",
                   "tests/support/pam_runtime_fixture.c"):
        output = build / (source.rsplit("/", 1)[-1] + ".so")
        subprocess.run(
            ["cc", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror",
             f'-DSESSION_LIMIT_CHECK_PATH="{entry_check.path}"',
             "-o", str(output), str(ROOT / source), "-lpam"],
            check=True, capture_output=True, text=True, timeout=30,
            pass_fds=scratch_descriptors(),
        )
        modules.append(output)
    return modules


def run_pam(confdir, service="gdm-password", session_type=None, *, open_session=True):
    """Load only our two test-local modules; never open a real login session."""
    pam = load_private_pam(confdir)

    class Conversation(ctypes.Structure):
        _fields_ = [("conv", ctypes.c_void_p), ("appdata_ptr", ctypes.c_void_p)]

    pam.pam_start_confdir.argtypes = [ctypes.c_char_p, ctypes.c_char_p,
                                    ctypes.POINTER(Conversation), ctypes.c_char_p,
                                    ctypes.POINTER(ctypes.c_void_p)]
    for name in ("pam_acct_mgmt", "pam_open_session", "pam_close_session", "pam_end"):
        getattr(pam, name).argtypes = [ctypes.c_void_p, ctypes.c_int]
    pam.pam_putenv.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    handle = ctypes.c_void_p()
    conversation = Conversation()
    assert pam.pam_start_confdir(service.encode(), b"private-account-canary",
                                ctypes.byref(conversation), str(confdir).encode(),
                                ctypes.byref(handle)) == 0
    try:
        if session_type is not None:
            # GDM sets the session type before it opens the session.
            assert pam.pam_putenv(handle, f"XDG_SESSION_TYPE={session_type}".encode()) == 0
        account_result = pam.pam_acct_mgmt(handle, 0)
        session_result = None
        if account_result == 0 and open_session:
            session_result = pam.pam_open_session(handle, 0)
            if session_result == 0:
                assert pam.pam_close_session(handle, 0) == 0
        return account_result, session_result
    finally:
        assert pam.pam_end(handle, 0) == 0


# The module keeps no list of login managers: the helper admits each service.
@pytest.mark.parametrize("service", [
    "gdm-password", "gdm-autologin", "gdm-fingerprint", "gdm-smartcard", "sddm",
])
@pytest.mark.parametrize("remaining", ["1", "120", "infinity", None])
def test_runtime_cap_is_removed_before_session_creation(
        pam_modules, entry_check, tmp_path, remaining, service):
    product, fixture = pam_modules
    seed = f" seed={remaining}" if remaining is not None else ""
    expected = "infinity" if remaining is not None else "absent"
    (tmp_path / service).write_text(
        f"account required {fixture} memory{seed}\n"
        f"account required {product}\n"
        # Repeating account reconciliation must remain harmless.
        f"account required {product}\n"
        f"session required {fixture} {expected}\n"
    )
    assert run_pam(tmp_path, service) == (0, 0)
    # Only a limited child, marked by the cap, has a time policy to check.
    assert entry_check.calls == [f"--account {service} private-account-canary"] * 2 * (remaining is not None)


@pytest.mark.parametrize("status,expected", [(1, 13), (2, 4), (127, 4)])
def test_account_check_refuses_the_desktop(pam_modules, entry_check, tmp_path, status, expected):
    """1 means no time is left. GDM has its own message for an expired account."""
    product, fixture = pam_modules
    entry_check.allow(status)
    (tmp_path / "gdm-password").write_text(
        f"account required {fixture} memory seed=1\n"
        f"account required {product}\n"
    )
    assert run_pam(tmp_path) == (expected, None)
    assert entry_check.calls == ["--account gdm-password private-account-canary"]


def test_retained_entry_admits_in_the_account_step(pam_modules, entry_check, tmp_path):
    product, fixture = pam_modules
    (tmp_path / "gdm-password").write_text(
        f"account required {fixture} memory seed=1\n"
        f"account required {product}\n"
        f"session required {product} kiosk\n"
    )
    # A return to an existing desktop reaches pam_acct_mgmt without pam_open_session.
    assert run_pam(tmp_path, open_session=False) == (0, None)
    assert entry_check.calls == ["--account gdm-password private-account-canary"]


PAM_PERM_DENIED, PAM_SESSION_ERR = 6, 14


@pytest.mark.parametrize("service", ["login", "sshd", "sudo", "su-l", "cron", "lightdm", "sddm"])
def test_limited_child_signs_in_only_through_a_paired_manager(pam_modules, entry_check, tmp_path, service):
    """pam_malcontent's runtime data marks an account with session limits."""
    product, fixture = pam_modules
    entry_check.allow(3)  # The helper finds no paired login manager.
    (tmp_path / service).write_text(
        f"account required {fixture} memory seed=1\n"
        f"account required {product}\n"
    )
    assert run_pam(tmp_path, service) == (PAM_PERM_DENIED, None)
    assert entry_check.calls == [f"--account {service} private-account-canary"]


@pytest.mark.parametrize("service", ["login", "sshd", "sudo", "gdm-password"])
def test_accounts_without_limits_keep_every_route(pam_modules, entry_check, tmp_path, service):
    """Root and unlimited accounts never carry pam_malcontent's runtime data."""
    product, fixture = pam_modules
    (tmp_path / service).write_text(
        f"account required {fixture} memory\n"
        f"account required {product}\n"
        f"session required {fixture} absent\n"
    )
    assert run_pam(tmp_path, service) == (0, 0)
    assert entry_check.calls == []


def test_polkit_keeps_the_limited_child_runtime_cap(pam_modules, entry_check, tmp_path):
    """The station's Pause timer and the child's own prompts authenticate in a session."""
    product, fixture = pam_modules
    (tmp_path / "polkit-1").write_text(
        f"account required {fixture} memory seed=1\n"
        f"account required {product}\n"
        f"session required {fixture} 1\n"
    )
    assert run_pam(tmp_path, "polkit-1") == (0, 0)
    assert entry_check.calls == []


@pytest.mark.parametrize("seed,session_type,expected,steps", [
    ("seed=1", "x11", PAM_SESSION_ERR, ["--account"]),
    ("seed=1", "wayland", 0, ["--account", "--enter"]),
    ("seed=1", None, PAM_SESSION_ERR, ["--account"]),
    ("seed=1", "", PAM_SESSION_ERR, ["--account"]),
    ("seed=1", "unknown", PAM_SESSION_ERR, ["--account"]),
    ("seed=1", "tty", PAM_SESSION_ERR, ["--account"]),
    ("", "x11", 0, []),
    ("", None, 0, []),
    ("", "unknown", 0, []),
])
def test_fresh_session_requires_wayland_only_for_limited_children(
        pam_modules, entry_check, tmp_path, seed, session_type, expected, steps):
    """A refused session type never reaches the session step's entry helper."""
    product, fixture = pam_modules
    (tmp_path / "gdm-password").write_text(
        f"account required {fixture} memory {seed}\n"
        f"account required {product}\n"
        f"session required {product} kiosk\n"
    )
    assert run_pam(tmp_path, session_type=session_type) == (0, expected)
    assert entry_check.calls == [f"{step} gdm-password private-account-canary" for step in steps]


@pytest.mark.parametrize("entry", [1, 2, 127])
def test_failed_entry_refuses_the_fresh_session(pam_modules, entry_check, tmp_path, entry):
    product, fixture = pam_modules
    entry_check.allow(entry=entry)
    (tmp_path / "gdm-password").write_text(
        f"account required {fixture} memory seed=1\n"
        f"account required {product}\n"
        f"session required {product} kiosk\n"
    )
    assert run_pam(tmp_path, session_type="wayland") == (0, PAM_SESSION_ERR)
    assert [call.split()[0] for call in entry_check.calls] == ["--account", "--enter"]


@pytest.mark.parametrize("policy", ["expired", "error"])
def test_removing_cap_does_not_override_an_account_denial(pam_modules, tmp_path, policy):
    product, fixture = pam_modules
    (tmp_path / "gdm-password").write_text(
        f"account required {fixture} memory seed=1 {policy}\n"
        f"account required {product}\n"
        f"session required {fixture} infinity\n"
    )
    account_result, session_result = run_pam(tmp_path)
    assert account_result != 0
    assert session_result is None


def test_without_account_hook_one_second_cap_reaches_session(pam_modules, tmp_path):
    _product, fixture = pam_modules
    (tmp_path / "gdm-password").write_text(
        f"account required {fixture} memory seed=1\n"
        f"session required {fixture} infinity\n"
    )
    account_result, session_result = run_pam(tmp_path)
    assert account_result == 0
    assert session_result != 0


@pytest.mark.parametrize("bypass", [None, 0, 1, 2, 3])
def test_packaged_account_stack_scopes_cap_and_entry_to_malcontent_accounts(
        pam_modules, entry_check, tmp_path, bypass):
    product, fixture = pam_modules
    profile = (ROOT / "data/pam-configs/oh-no-parent-control-session-limits").read_text()
    account = profile.split("\nAccount:\n", 1)[1].split("\nSession", 1)[0]
    lines = [f"account required {fixture} memory seed=37"]
    gates = 0
    for line in account.splitlines():
        if not line.strip():
            continue
        if "pam_succeed_if.so" in line or "pam_exec.so" in line:
            control = line[:line.index("]") + 1].strip()
            result = "success" if gates == bypass else "ignore"
            lines.append(f"account {control} {fixture} {result}")
            gates += 1
        elif "pam_malcontent.so" in line:
            # Unexpected calls on bypass paths fail the real PAM transaction.
            operation = "seed=1" if bypass is None else "error"
            lines.append(f"account required {fixture} {operation}")
        elif "pam_oh_no_parent_control.so" in line:
            lines.append(f"account required {product}")
        else:
            pytest.fail("unhandled packaged PAM entry")
    assert gates == 4
    expected = "infinity" if bypass is None else "37"
    lines.append(f"session required {fixture} {expected}")
    (tmp_path / "gdm-password").write_text("\n".join(lines) + "\n")
    assert run_pam(tmp_path) == (0, 0)
    assert len(entry_check.calls) == (bypass is None)
