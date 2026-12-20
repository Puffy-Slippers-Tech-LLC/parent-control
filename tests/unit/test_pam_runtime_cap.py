"""Exercise the compiled module through real libpam with private configuration."""

import ctypes
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
import pwd
import socket
import subprocess
import threading

import pytest

from tests.support.paths import ROOT
from tests.support.pam import fedora_machine, load_private_pam, plasma_vendor
from tools.test_storage import scratch_descriptors


class EntryCheck:
    """Stand in for the session-limit helper that the module runs."""

    def __init__(self, directory):
        self.path, self.calls_path = directory / "session-limit-check", directory / "calls"
        self.status, self.entry_status = directory / "status", directory / "entry-status"
        self.auth_status = directory / "auth-status"
        self.session_inputs = directory / "session-inputs"
        self.checked_uids = directory / "checked-uids"
        self.path.write_text(f'''#!/bin/sh
operation="$*"
if [ -z "$operation" ]; then operation=unrestricted; fi
case "$PAM_SERVICE" in
    sddm|plasmalogin) [ "$ONPC_PAM_PID" = "$PPID" ] || exit 127 ;;
esac
printf '%s %s %s\\n' "$operation" "$PAM_SERVICE" "$PAM_USER" >> '{self.calls_path}'
if [ -n "$ONPC_PAM_UID" ]; then
    printf '%s %s\\n' "$operation" "$ONPC_PAM_UID" >> '{self.checked_uids}'
fi
if [ "$1" = --enter ]; then
    printf '%s/%s/%s\\n' "$DESKTOP_SESSION" "$XDG_SESSION_TYPE" "$ONPC_TEST_UNTRUSTED" >> '{self.session_inputs}'
    read status < '{self.entry_status}'
elif [ "$1" = --authenticate ]; then
    read status < '{self.auth_status}'
else
    read status < '{self.status}'
fi
exit "$status"
''')
        self.path.chmod(0o700)
        self.allow()

    def allow(self, status=0, entry=0, auth=0):
        self.calls_path.write_text("")
        self.session_inputs.write_text("")
        self.checked_uids.write_text("")
        self.status.write_text(f"{status}\n")
        self.entry_status.write_text(f"{entry}\n")
        self.auth_status.write_text(f"{auth}\n")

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
             f'-DSESSION_LIMIT_CHECK_PATH="{entry_check.path}"', '-Dpam_syslog=onpc_test_pam_syslog',
             "-o", str(output), str(ROOT / source), "-lpam"],
            check=True, timeout=30,
            pass_fds=scratch_descriptors(),
        )
        modules.append(output)
    return modules


def display_name(username):
    return pwd.getpwnam(username).pw_gecos.split(",")[0] or username


# Plasma entry binds the account UID. Prefer a name distinct from the username.
PLASMA_USERNAME = next((account.pw_name for account in pwd.getpwall() if account.pw_uid != 0
                        and display_name(account.pw_name) != account.pw_name), "nobody")


def pam_username(service):
    return PLASMA_USERNAME if service in ("sddm", "plasmalogin") else "private-account-canary"


@contextmanager
def pam_transaction(confdir, service, *, messages=None, username=None, password=None, on_prompt=None):
    """Dispatch a private stack without opening a real login session."""
    pam = load_private_pam(confdir)

    class Message(ctypes.Structure):
        _fields_ = [("style", ctypes.c_int), ("text", ctypes.c_char_p)]

    class Response(ctypes.Structure):
        _fields_ = [("text", ctypes.c_void_p), ("retcode", ctypes.c_int)]

    libc = ctypes.CDLL(None)
    libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
    libc.calloc.restype = ctypes.c_void_p
    libc.strdup.argtypes = [ctypes.c_char_p]
    libc.strdup.restype = ctypes.c_void_p

    @ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.POINTER(Message)),
                      ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p)
    def converse(count, entries, response, data):
        response[0] = None
        if messages is not None:
            messages.extend((entries[i].contents.style, entries[i].contents.text.decode())
                            for i in range(count))
        if count == 1 and entries[0].contents.style == 1:
            if on_prompt is not None:
                on_prompt()
            if password is None:
                return 19  # PAM_CONV_ERR, the native locker's cancellation result.
            response[0] = libc.calloc(count, ctypes.sizeof(Response))
            ctypes.cast(response[0], ctypes.POINTER(Response))[0].text = libc.strdup(password)
        return 0

    class Conversation(ctypes.Structure):
        _fields_ = [("conv", ctypes.c_void_p), ("appdata_ptr", ctypes.c_void_p)]

    pam.pam_start_confdir.argtypes = [ctypes.c_char_p, ctypes.c_char_p,
                                    ctypes.POINTER(Conversation), ctypes.c_char_p,
                                    ctypes.POINTER(ctypes.c_void_p)]
    for name in ("pam_authenticate", "pam_acct_mgmt", "pam_open_session",
                 "pam_close_session", "pam_chauthtok", "pam_end"):
        getattr(pam, name).argtypes = [ctypes.c_void_p, ctypes.c_int]
    pam.pam_putenv.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    pam.pam_getenv.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    pam.pam_getenv.restype = ctypes.c_char_p
    handle = ctypes.c_void_p()
    conversation = Conversation(ctypes.cast(converse, ctypes.c_void_p), None)
    assert pam.pam_start_confdir(service.encode(), (username or pam_username(service)).encode(),
                                ctypes.byref(conversation), str(confdir).encode(),
                                ctypes.byref(handle)) == 0
    try:
        yield pam, handle
    finally:
        assert pam.pam_end(handle, 0) == 0


def run_pam(confdir, service="gdm-password", session_type=None, *, open_session=True,
            authenticate=False, desktop_entry=None, messages=None):
    with pam_transaction(confdir, service, messages=messages) as (pam, handle):
        if authenticate:
            authentication = pam.pam_authenticate(handle, 0)
            if authentication != 0:
                return authentication, None
        account_result = pam.pam_acct_mgmt(handle, 0)
        session_result = None
        if account_result == 0 and open_session:
            if session_type is not None:
                assert pam.pam_putenv(handle, f"XDG_SESSION_TYPE={session_type}".encode()) == 0
            if desktop_entry is not None:
                assert pam.pam_putenv(handle, f"DESKTOP_SESSION={desktop_entry}".encode()) == 0
                assert pam.pam_putenv(handle, b"ONPC_TEST_UNTRUSTED=private-canary") == 0
            session_result = pam.pam_open_session(handle, 0)
            if session_result == 0:
                assert pam.pam_close_session(handle, 0) == 0
        return account_result, session_result


# The module keeps no list of login managers: the helper admits each service.
@pytest.mark.parametrize("service", [
    "gdm-password", "gdm-fingerprint", "gdm-smartcard", "sddm",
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
    assert entry_check.calls == [f"--account {service} {pam_username(service)}"] * 2 * (remaining is not None)


@pytest.mark.parametrize("status,expected", [(6, 13), (1, 4), (2, 4), (127, 4)])
def test_account_check_refuses_the_desktop(pam_modules, entry_check, tmp_path, status, expected):
    """Confirmed exhaustion returns an expired account for GDM's own message."""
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
PAM_AUTH_ERR, PAM_NEW_AUTHTOK_REQD, PAM_ACCT_EXPIRED = 7, 12, 13
PAM_CHANGE_EXPIRED_AUTHTOK = 0x0020
PAM_TEXT_INFO = 4


def profile_entries(kind, product, *, name=None):
    if name is None:
        name = "kiosk-only" if kind == "session" else "sddm"
    profile = (ROOT / f"data/pam-configs/oh-no-parent-control-{name}").read_text()
    lines = profile.split(f"\n{kind.capitalize()}:\n", 1)[1].splitlines()
    entries = []
    for line in lines:
        if not line.startswith(" "):
            break
        entries.append(f"{kind} {line.strip().replace('pam_oh_no_parent_control.so', str(product))}\n")
    return "".join(entries)


@pytest.mark.parametrize("auth,unix_account,helper_status,expected,checks", [
    ("success", "success", 0, 0, ["--authenticate", "--account"]),
    ("success", "success", 6, PAM_ACCT_EXPIRED, ["--authenticate", "--account"]),
    ("invalid", "success", 0, PAM_AUTH_ERR, []),
    ("success", "expired", 0, PAM_AUTH_ERR, ["--authenticate"]),
])
def test_sddm_retained_check_runs_after_native_validation_before_early_success(
        pam_modules, entry_check, tmp_path, auth, unix_account, helper_status, expected, checks):
    product, fixture = pam_modules
    # The native auth fixture stands in for common-auth. It must succeed
    # before SDDM calls account. The account type has the stock Ubuntu
    # order: Unix, deny, permit, product profile, then localuser sufficient.
    (tmp_path / "sddm").write_text(
        f"auth requisite {fixture} {auth}\n"
        f"auth required {product}\n"
        "account include common-account\n"
        "account requisite pam_deny.so\n"
    )
    (tmp_path / "common-account").write_text(
        profile_entries("account", product)
        + f"account [success=1 new_authtok_reqd=done default=ignore] {fixture} {unix_account}\n"
        "account requisite pam_deny.so\n"
        "account required pam_permit.so\n"
        f"account required {fixture} seed=120\n"
        f"account required {product}\n"
        f"account sufficient {fixture} success\n"
    )
    # Use a post-authentication time refusal to exercise the conversation
    # without intercepting native authentication or opening a session.
    entry_check.allow(helper_status)
    messages = []
    assert run_pam(tmp_path, "sddm", authenticate=True, open_session=False,
                   messages=messages) == (expected, None)
    assert entry_check.calls == [f"{check} sddm {pam_username('sddm')}" for check in checks]
    if expected == PAM_ACCT_EXPIRED:
        [(style, explanation)] = messages
        assert style == PAM_TEXT_INFO and f"‘{display_name(pam_username('sddm'))}’" in explanation
    else:
        assert messages == []


@pytest.mark.parametrize("account_status,entry_status,expected", [
    (4, 0, 0), (4, 2, PAM_SESSION_ERR), (0, 0, PAM_SESSION_ERR),
])
def test_sddm_fresh_session_checks_the_native_selection_before_environment_changes(
        pam_modules, entry_check, tmp_path, account_status, entry_status, expected):
    product, fixture = pam_modules
    entry_check.allow(status=account_status, entry=entry_status)
    (tmp_path / "sddm").write_text(
        f"account required {fixture} seed=120\n"
        f"account required {product}\n"
        + profile_entries("session", product)
        + f"session required {fixture} replace-desktop\n"
    )
    assert run_pam(tmp_path, "sddm", "wayland", desktop_entry="plasma") == (0, expected)
    checks = ["--account", "--enter"] if account_status == 4 else ["--account"]
    username = pam_username("sddm")
    assert entry_check.calls == [f"{step} sddm {username}" for step in checks]
    uid = pwd.getpwnam(username).pw_uid
    assert entry_check.checked_uids.read_text().splitlines() == [f"{step} {uid}" for step in checks]
    assert entry_check.session_inputs.read_text() == ("plasma/wayland/\n" if account_status == 4 else "")


@pytest.fixture
def fedora_stack(tmp_path, monkeypatch, pam_modules):
    """Use the rendered adapters and selected profile, doubling only external modules."""
    product, fixture = pam_modules
    helper, current, _commands = fedora_machine(tmp_path, monkeypatch)
    current[:] = ["local", "with-silent-lastlog", "with-mdns4"]
    plasma_vendor(helper)
    for name, contents in helper.configure("install", plasma=True).items():
        (helper.PAM_DIR / name).write_text(contents)
    automatic = "plasmalogin-autologin"
    (helper.PAM_DIR / automatic).write_bytes((helper.VENDOR_PAM / automatic).read_bytes())
    replacements = {
        "pam_oh_no_parent_control.so": product,
        "pam_selinux_permit.so": "pam_permit.so",
        "pam_nologin.so": f"{fixture} nologin",
        "pam_selinux.so open": "pam_permit.so",
        "pam_exec.so quiet quiet_log /usr/libexec/oh-no-parent-control-session-limit-check": f"{fixture} ignore",
        "pam_malcontent.so": f"{fixture} limits seed=120 memory",
        "pam_unix.so nullok": f"{fixture} locker-password",
        "pam_unix.so": f"{fixture} unix",
        "pam_systemd.so": f"{fixture} register\nsession required {fixture} infinity",
    }
    for path in (*helper.PAM_DIR.iterdir(), *helper.VENDOR_PAM.iterdir(), *helper.PROFILE_DIR.glob("locker-*")):
        contents = path.read_text()
        for module, private in replacements.items():
            contents = contents.replace(module, str(private))
        path.write_text(contents)
    return helper.PAM_DIR


@pytest.mark.parametrize("status,expected", [(0, 0), (6, PAM_ACCT_EXPIRED), (1, 4), (2, 4)])
def test_plasma_early_authentication_success_still_checks_the_account(
        fedora_stack, entry_check, status, expected, capfd):
    entry_check.allow(status=status)
    messages = []
    with pam_transaction(fedora_stack, "plasmalogin", messages=messages) as (pam, handle):
        assert pam.pam_authenticate(handle, 0) == 0
        assert entry_check.calls == []
        assert pam.pam_acct_mgmt(handle, 0) == expected
        assert pam.pam_getenv(handle, b"ONPC_TEST_UNIX") == b"yes"
    assert entry_check.calls == [f"--account plasmalogin {PLASMA_USERNAME}"]
    if expected == PAM_ACCT_EXPIRED:
        [(style, explanation)] = messages
        assert style == PAM_TEXT_INFO and f"‘{display_name(PLASMA_USERNAME)}’" in explanation
    else:
        assert messages == []
    if status == 1:
        assert capfd.readouterr().err.splitlines() == [
            "onpc.pam diagnostic stage=session-helper reason=unexpected-exit code=1",
            "onpc.pam limited sign-in outcome=denied route=helper-failed",
        ]


def test_plasmalogin_passes_the_selected_path_only_with_current_account_proof(fedora_stack, entry_check):
    service = "plasmalogin"
    desktop = "/usr/local/share/wayland-sessions/plasma.desktop"
    entry_check.allow(status=4)
    assert run_pam(fedora_stack, service, "wayland", desktop_entry=desktop) == (0, 0)
    uid = pwd.getpwnam(PLASMA_USERNAME).pw_uid
    assert entry_check.checked_uids.read_text().splitlines() == [f"--account {uid}", f"--enter {uid}"]
    assert entry_check.session_inputs.read_text() == f"{desktop}/wayland/\n"

    # Another account check on this handle identified a return, not a fresh start.
    with pam_transaction(fedora_stack, service) as (pam, handle):
        assert pam.pam_acct_mgmt(handle, 0) == 0
        entry_check.allow(status=0)
        assert pam.pam_acct_mgmt(handle, 0) == 0
        assert pam.pam_putenv(handle, b"XDG_SESSION_TYPE=wayland") == 0
        assert pam.pam_putenv(handle, f"DESKTOP_SESSION={desktop}".encode()) == 0
        assert pam.pam_open_session(handle, 0) == PAM_SESSION_ERR
        assert pam.pam_getenv(handle, b"ONPC_TEST_REGISTERED") is None
        assert entry_check.calls == [f"--account {service} {PLASMA_USERNAME}"]


def test_fresh_entry_refusal_precedes_registration_and_consumes_proof(fedora_stack, entry_check, capfd):
    entry_check.allow(status=4, entry=2)
    with pam_transaction(fedora_stack, "plasmalogin") as (pam, handle):
        assert pam.pam_acct_mgmt(handle, 0) == 0
        assert pam.pam_putenv(handle, b"XDG_SESSION_TYPE=wayland") == 0
        assert pam.pam_open_session(handle, 0) == PAM_SESSION_ERR
        assert pam.pam_getenv(handle, b"ONPC_TEST_REGISTERED") is None
        entry_check.allow()
        capfd.readouterr()
        assert pam.pam_open_session(handle, 0) == PAM_SESSION_ERR
        assert pam.pam_getenv(handle, b"ONPC_TEST_REGISTERED") is None
        assert entry_check.calls == []
        assert capfd.readouterr().err.strip() == "onpc.pam diagnostic stage=fresh-account reason=missing code=14"


def test_session_reports_a_lost_account_without_disclosing_it(fedora_stack, entry_check, capfd):
    entry_check.allow(status=4)
    with pam_transaction(fedora_stack, "plasmalogin") as (pam, handle):
        assert pam.pam_acct_mgmt(handle, 0) == 0
        assert pam.pam_putenv(handle, b"XDG_SESSION_TYPE=wayland") == 0
        pam.pam_set_item.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p]
        assert pam.pam_set_item(handle, 2, b"") == 0  # PAM_USER
        capfd.readouterr()
        assert pam.pam_open_session(handle, 0) == PAM_SESSION_ERR
        assert pam.pam_getenv(handle, b"ONPC_TEST_REGISTERED") is None
        assert entry_check.calls == [f"--account plasmalogin {PLASMA_USERNAME}"]
        assert capfd.readouterr().err.strip() == "onpc.pam diagnostic stage=identity reason=user-unavailable code=10"


@pytest.mark.parametrize("password,expected", [(b"private-fixture-token", 0), (b"wrong", PAM_AUTH_ERR)])
def test_fedora_password_auth_keeps_gdm_native_prompt(fedora_stack, entry_check, password, expected):
    (fedora_stack / "gdm-password").write_text("auth substack password-auth\n")
    messages = []
    with pam_transaction(fedora_stack, "gdm-password", username=PLASMA_USERNAME,
                         password=password, messages=messages) as (pam, handle):
        assert pam.pam_authenticate(handle, 0) == expected
    assert [text for _, text in messages] == ["locker-password"]
    assert entry_check.calls == [f"--authenticate gdm-password {PLASMA_USERNAME}"]


def test_fedora_password_auth_keeps_gdm_account_policy(fedora_stack, entry_check):
    (fedora_stack / "gdm-password").write_text("account include password-auth\nsession include password-auth\n")
    with pam_transaction(fedora_stack, "gdm-password", username=PLASMA_USERNAME) as (pam, handle):
        assert pam.pam_acct_mgmt(handle, 0) == 0
        assert pam.pam_getenv(handle, b"ONPC_TEST_UNIX") == b"yes"
        assert entry_check.calls == [f"--account gdm-password {PLASMA_USERNAME}"]
        assert pam.pam_putenv(handle, b"ONPC_TEST_FAILURE=unix") == 0
        assert pam.pam_acct_mgmt(handle, 0) == PAM_ACCT_EXPIRED


@pytest.mark.parametrize("failure,expected", [
    ("nologin", PAM_ACCT_EXPIRED), ("unix", PAM_ACCT_EXPIRED), ("renew", PAM_NEW_AUTHTOK_REQD), ("limits", 4),
])
def test_native_refusal_invalidates_previous_fresh_proof(fedora_stack, entry_check, failure, expected):
    entry_check.allow(status=4)
    messages = []
    with pam_transaction(fedora_stack, "plasmalogin", messages=messages) as (pam, handle):
        assert pam.pam_acct_mgmt(handle, 0) == 0
        entry_check.allow(status=1)
        assert pam.pam_putenv(handle, f"ONPC_TEST_FAILURE={failure}".encode()) == 0
        assert pam.pam_acct_mgmt(handle, 0) == expected
        assert entry_check.calls == []
        if failure == "renew":
            assert pam.pam_chauthtok(handle, PAM_CHANGE_EXPIRED_AUTHTOK) == PAM_PERM_DENIED
            assert pam.pam_getenv(handle, b"ONPC_TEST_PASSWORD_CHANGED") == b"yes"
            assert entry_check.calls == [f"unrestricted plasmalogin {PLASMA_USERNAME}"]
        assert pam.pam_putenv(handle, b"XDG_SESSION_TYPE=wayland") == 0
        assert pam.pam_open_session(handle, 0) == PAM_SESSION_ERR
        assert pam.pam_getenv(handle, b"ONPC_TEST_REGISTERED") is None
        assert not entry_check.session_inputs.read_text()
    assert messages == []


def test_fedora_automatic_login_cannot_skip_the_account_decision(fedora_stack, entry_check):
    entry_check.allow(status=5)
    service = "plasmalogin-autologin"
    with pam_transaction(fedora_stack, service, username=PLASMA_USERNAME) as (pam, handle):
        assert pam.pam_authenticate(handle, 0) == 0
        assert pam.pam_acct_mgmt(handle, 0) == PAM_PERM_DENIED
    assert entry_check.calls == [f"--account {service} {PLASMA_USERNAME}"]


@pytest.mark.parametrize("username", ["root", PLASMA_USERNAME])
def test_fedora_password_renewal_preserves_exempt_accounts(fedora_stack, entry_check, username):
    with pam_transaction(fedora_stack, "plasmalogin", username=username) as (pam, handle):
        assert pam.pam_putenv(handle, b"ONPC_TEST_FAILURE=renew") == 0
        assert pam.pam_acct_mgmt(handle, 0) == PAM_NEW_AUTHTOK_REQD
        assert pam.pam_chauthtok(handle, PAM_CHANGE_EXPIRED_AUTHTOK) == 0
        assert pam.pam_getenv(handle, b"ONPC_TEST_PASSWORD_CHANGED") == b"yes"
    assert entry_check.calls == ([] if username == "root" else [f"unrestricted plasmalogin {username}"])


@pytest.mark.parametrize("service,limited,expected", [
    ("sddm", True, PAM_PERM_DENIED),
    ("sddm", False, 0),
    ("gdm-password", True, 0),
])
@pytest.mark.parametrize("fallback", [False, True], ids=["unix", "sss"])
def test_sddm_expired_password_change_requires_new_sign_in_only_for_limited_children(
        pam_modules, entry_check, tmp_path, service, limited, expected, fallback):
    product, fixture = pam_modules
    entry_check.allow(status=int(limited))
    # Unix success jumps over the fallback. If Unix fails, a sufficient
    # directory password change would otherwise bypass the additional guard.
    unix = "pam_deny.so" if fallback else fixture
    (tmp_path / service).write_text(
        f"auth required {fixture} success\n"
        f"account [new_authtok_reqd=done default=die] {fixture} change-password\n"
        f"account required {product}\n"
        f"password [success=6 default=ignore] {unix}\n"
        + profile_entries("password", product, name="sddm-fallback")
        + f"password sufficient {fixture}\n"
        "password requisite pam_deny.so\n"
        "password required pam_permit.so\n"
        + profile_entries("password", product)
    )
    with pam_transaction(tmp_path, service) as (pam, handle):
        assert pam.pam_authenticate(handle, 0) == 0
        assert pam.pam_acct_mgmt(handle, 0) == PAM_NEW_AUTHTOK_REQD
        assert pam.pam_chauthtok(handle, PAM_CHANGE_EXPIRED_AUTHTOK) == expected
        changed = pam.pam_getenv(handle, b"ONPC_TEST_PASSWORD_CHANGED")
        assert changed == (None if fallback and expected == PAM_PERM_DENIED else b"yes")
    assert entry_check.calls == ([f"unrestricted sddm {pam_username('sddm')}"] if service == "sddm" else [])


@pytest.mark.parametrize("service", ["login", "sshd", "sudo", "su-l", "cron", "lightdm", "sddm"])
def test_limited_child_signs_in_only_through_a_paired_manager(pam_modules, entry_check, tmp_path, service, capfd):
    """pam_malcontent's runtime data marks an account with session limits."""
    product, fixture = pam_modules
    entry_check.allow(3)  # The helper finds no paired login manager.
    (tmp_path / service).write_text(
        f"account required {fixture} memory seed=1\n"
        f"account required {product}\n"
    )
    assert run_pam(tmp_path, service) == (PAM_PERM_DENIED, None)
    assert entry_check.calls == [f"--account {service} {pam_username(service)}"]
    assert capfd.readouterr().err.strip() == f"onpc.pam limited sign-in outcome=denied route=non-gdm service={service}"


@pytest.mark.parametrize("service", ["gdm-autologin", "sddm-autologin"])
@pytest.mark.parametrize("authenticate", [True, False], ids=["auth-hook", "account-hook"])
def test_pam_refuses_limited_automatic_sign_in(pam_modules, entry_check, tmp_path, service, authenticate):
    product, fixture = pam_modules
    entry_check.allow(status=5, auth=5)
    (tmp_path / service).write_text(
        "auth required pam_permit.so\n"
        f"auth required {product}\n"
        f"account required {fixture} memory seed=120\n"
        f"account required {product}\n"
    )
    assert run_pam(tmp_path, service, authenticate=authenticate) == (PAM_PERM_DENIED, None)
    operation = "--authenticate" if authenticate else "--account"
    assert entry_check.calls == [f"{operation} {service} {pam_username(service)}"]


@pytest.mark.parametrize("service", [
    "login", "sshd", "sudo", "gdm-password", "gdm-autologin", "sddm-autologin",
])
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


@pytest.mark.parametrize("bypass", [None, 0, 1, 2, 3, 4])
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
        if any(module in line for module in ("pam_succeed_if.so", "pam_exec.so", "locker-inner")):
            control = line[:line.index("]") + 1].strip()
            result = "success" if gates == bypass else "ignore"
            lines.append(f"account {control} {fixture} {result}")
            gates += 1
        elif "pam_malcontent.so" in line:
            # Unexpected calls on bypass paths fail the real PAM transaction.
            operation = "seed=1" if bypass is None else "error"
            lines.append(f"account {line.strip().replace('pam_malcontent.so', str(fixture))} {operation}")
        elif "pam_oh_no_parent_control.so" in line:
            lines.append(f"account required {product}")
        else:
            pytest.fail("unhandled packaged PAM entry")
    assert gates == 5
    expected = "infinity" if bypass is None else "37"
    lines.append(f"session required {fixture} {expected}")
    (tmp_path / "gdm-password").write_text("\n".join(lines) + "\n")
    assert run_pam(tmp_path) == (0, 0)
    assert len(entry_check.calls) == (bypass is None)


@pytest.fixture
def locker_route(tmp_path, short_runtime, entry_check, pam_modules):
    uid = os.getuid()
    if uid == 0:
        pytest.skip("the private locker fixture needs an unprivileged test account")
    socket_path = short_runtime / "locker"
    product, daemon = tmp_path / "locker.so", tmp_path / "locker-auth"
    policy, mode = tmp_path / "policy", tmp_path / "mode"
    finished_auth = tmp_path / "finished-auth"
    policy.write_text(f'''#!/usr/bin/python3 -I
import os
from pathlib import Path
import sys
import time

assert sys.argv[1:3] == [{str(uid)!r}, {str(os.getpid())!r}]
result = Path({str(mode)!r}).read_text()
if result == 'hang':
    time.sleep(30)
if result != 'stale':
    os.write(1, b'R')
    if os.read(0, 1) == b'P':
        Path({str(finished_auth)!r}).write_text(sys.argv[3])
        if result != 'unavailable':
            os.write(1, b'D' if result == 'zero' else b'A')
''')
    policy.chmod(0o700)
    mode.write_text("allow")
    entry_check.allow(status=1)
    build_flags = ["-Wall", "-Wextra", "-Werror", f"-DLOCKER_AUTHORITY_UID={uid}"]
    for command in (
        ["-shared", "-fPIC", f'-DLOCKER_SOCKET_PATH="{socket_path}"',
         "-Dpam_syslog=onpc_test_pam_syslog",
         f'-DSESSION_LIMIT_CHECK_PATH="{entry_check.path}"', '-DLOCKER_ADMIN_GROUP="onpc-fixture-missing"',
         "-o", str(product), str(ROOT / "tools/pam_oh_no_parent_control.c")],
        [f'-DLOCKER_POLICY_CHECK_PATH="{policy}"', f'-DLOCKER_PAM_CONF_DIR="{tmp_path}"',
         "-DLOCKER_CHECK_TIMEOUT_MS=5000",
         "-Wl,--export-dynamic", "-o", str(daemon), str(ROOT / "tools/plasma_locker_auth.c"),
         str(ROOT / "tests/support/pam_audit_fixture.c")],
    ):
        subprocess.run(["cc", *build_flags, *command, "-lpam"], check=True, capture_output=True,
                       text=True, timeout=30, pass_fds=scratch_descriptors())
    hook = (ROOT / "data/pam-configs/oh-no-parent-control-plasma-locker").read_text().replace(
        "pam_oh_no_parent_control.so", str(product))
    for service, factor in (("kde", "password"), ("kde-fingerprint", "fingerprint"),
                            ("kde-smartcard", "smartcard"), ("kde-face", "fingerprint"), ("kde-u2f", "smartcard")):
        native = f"onpc-native-{service}"
        (tmp_path / service).write_text(hook.replace("@NATIVE_SERVICE@", native))
        (tmp_path / native).write_text(
            f"auth required {product}\n"
            f"auth sufficient {pam_modules[1]} locker-{factor}\n"
            "auth requisite pam_deny.so\n"
            f"account requisite {pam_modules[1]} success\n"
            f"account [success=1 default=ignore] {product} locker-inner\n"
            f"account requisite {pam_modules[1]} error\n"
        )
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(str(socket_path))
        listener.listen()
        listener.settimeout(5)

        def serve(stop=None):
            accepted, _ = listener.accept()
            with accepted, subprocess.Popen([str(daemon)], stdin=accepted, stdout=subprocess.DEVNULL,
                                            pass_fds=scratch_descriptors()) as worker:
                if stop is not None:
                    assert stop.wait(10)
                    worker.kill()
                else:
                    assert worker.wait(15) == 0

        yield serve, mode, finished_auth


@pytest.mark.parametrize("service,mode,password,expected,finished,prompts", [
    ("kde", "allow", b"private-fixture-token", 0, True, ["locker-password"]),
    ("kde-fingerprint", "allow", None, 0, True, ["Private fingerprint notice"]),
    ("kde-smartcard", "allow", b"private-fixture-token", 0, True, ["locker-smartcard"]),
    ("kde-face", "allow", None, 0, True, ["Private fingerprint notice"]),
    ("kde-u2f", "allow", b"private-fixture-token", 0, True, ["locker-smartcard"]),
    ("kde", "allow", b"wrong", PAM_AUTH_ERR, False, ["locker-password"]),
    ("kde", "allow", None, 19, False, ["locker-password"]),
    ("kde", "account-expired", b"private-fixture-token", PAM_ACCT_EXPIRED, False, ["locker-password"]),
    ("kde", "stale", b"private-fixture-token", 4, False, []),
    # A check that never answers refuses after its bound instead of holding the lock screen.
    ("kde", "hang", b"private-fixture-token", 4, False, []),
    ("kde", "unavailable", b"private-fixture-token", PAM_PERM_DENIED, True, ["locker-password"]),
    ("kde", "zero", b"private-fixture-token", PAM_ACCT_EXPIRED, True, ["locker-password"]),
])
def test_locker_authenticates_the_native_factor_before_policy(
        locker_route, pam_modules, tmp_path, service, mode, password, expected, finished, prompts):
    serve, policy_mode, finished_auth = locker_route
    policy_mode.write_text(mode)
    if mode == "account-expired":
        stack = tmp_path / f"onpc-native-{service}"
        stack.write_text(stack.read_text().replace(f"account requisite {pam_modules[1]} success",
                                                  f"account requisite {pam_modules[1]} expired"))
    messages = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(serve)
        with pam_transaction(tmp_path, service, username=pwd.getpwuid(os.getuid()).pw_name,
                             password=password, messages=messages) as (pam, handle):
            # KScreenLocker admits on pam_authenticate alone.
            assert pam.pam_authenticate(handle, 0) == expected
        worker.result()
    assert finished_auth.exists() is finished
    if finished:
        assert finished_auth.read_text() == service
    if mode == "zero":
        style, explanation = messages.pop()
        username = pwd.getpwuid(os.getuid()).pw_name
        assert style == PAM_TEXT_INFO and f"‘{display_name(username)}’" in explanation
    assert [message for _, message in messages] == prompts


def test_confirmed_unrestricted_locker_keeps_native_auth_without_policy_socket(
        locker_route, entry_check, tmp_path):
    _, _, finished_auth = locker_route
    entry_check.allow()
    username = pwd.getpwuid(os.getuid()).pw_name
    with pam_transaction(tmp_path, "kde", username=username, password=b"private-fixture-token") as (pam, handle):
        assert pam.pam_authenticate(handle, 0) == 0
    assert entry_check.calls == [f"unrestricted kde {username}"] * 2
    assert not finished_auth.exists()


def test_unwrapped_locker_requires_a_confirmed_exemption(locker_route, entry_check, tmp_path):
    user = pwd.getpwuid(os.getuid()).pw_name
    (tmp_path / "kde").write_bytes((tmp_path / "onpc-native-kde").read_bytes())
    for status, expected in ((1, PAM_PERM_DENIED), (2, PAM_PERM_DENIED), (0, 0)):
        entry_check.allow(status=status)
        with pam_transaction(tmp_path, "kde", username=user, password=b"private-fixture-token") as (pam, handle):
            assert pam.pam_authenticate(handle, 0) == expected
        assert entry_check.calls == [f"unrestricted kde {user}"]


def test_fedora_wrapper_delegates_to_native_auth_and_account_once(
        fedora_stack, locker_route, pam_modules, entry_check, tmp_path):
    serve, _, finished_auth = locker_route
    common = (fedora_stack / "system-auth").read_text()
    (tmp_path / "system-auth").write_text(common.replace(str(pam_modules[0]), str(tmp_path / "locker.so"))
                                         .replace("ingroup wheel", "ingroup onpc-fixture-missing"))
    (tmp_path / "onpc-native-kde").write_text("auth include system-auth\naccount include system-auth\n")
    username = pwd.getpwuid(os.getuid()).pw_name
    messages = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(serve)
        with pam_transaction(tmp_path, "kde", username=username, password=b"private-fixture-token",
                             messages=messages) as (pam, handle):
            assert pam.pam_authenticate(handle, 0) == 0
        worker.result()
    assert [text for _, text in messages] == ["locker-password"]
    assert finished_auth.read_text() == "kde"
    assert entry_check.calls == [f"unrestricted kde {username}"]


@pytest.mark.parametrize("limited,password,expected", [
    (False, b"private-fixture-token", 0), (True, b"private-fixture-token", PAM_PERM_DENIED),
    (False, b"wrong", PAM_AUTH_ERR),
])
def test_unwrapped_fedora_locker_rechecks_limits_when_the_prompt_finishes(
        fedora_stack, locker_route, pam_modules, entry_check, tmp_path, limited, password, expected, capfd):
    common = fedora_stack / "system-auth"
    # The private locker module uses a known absent admin group.
    common.write_text(common.read_text().replace(str(pam_modules[0]), str(tmp_path / "locker.so"))
                      .replace("ingroup wheel", "ingroup onpc-fixture-missing"))
    (fedora_stack / "kde").write_text("auth include system-auth\n")
    username = pwd.getpwuid(os.getuid()).pw_name
    entry_check.allow()
    messages = []

    def change_limits():
        if limited:
            entry_check.status.write_text("1\n")

    with pam_transaction(fedora_stack, "kde", username=username, password=password,
                         messages=messages, on_prompt=change_limits) as (pam, handle):
        assert pam.pam_authenticate(handle, 0) == expected
    assert [text for _, text in messages] == ["locker-password"]
    assert entry_check.calls == [f"unrestricted kde {username}"] * 2
    if limited:
        assert capfd.readouterr().err.strip() == (
            "onpc.pam diagnostic stage=locker-common reason=exemption-unconfirmed code=6")


def test_limits_enabled_during_the_native_password_prompt_refuse_unlock(locker_route, entry_check, tmp_path, capfd):
    _, _, finished_auth = locker_route
    entry_check.allow()
    username = pwd.getpwuid(os.getuid()).pw_name

    def enable_limits():
        entry_check.status.write_text("1\n")

    # The native module succeeds via a sufficient rule. It must still reach
    # the verified exemption after the prompt, without sending the password
    # to a different authentication attempt.
    with pam_transaction(tmp_path, "kde", username=username, password=b"private-fixture-token",
                         on_prompt=enable_limits) as (pam, handle):
        assert pam.pam_authenticate(handle, 0) == PAM_PERM_DENIED
    assert entry_check.calls == [f"unrestricted kde {username}"] * 2
    assert not finished_auth.exists()
    assert capfd.readouterr().err.strip() == (
        "onpc.pam diagnostic stage=locker-finish reason=exemption-unconfirmed code=6")


def test_locker_prompt_has_no_time_limit():
    # KScreenLocker keeps its password box open until the child answers, even
    # hours later. A shorter attempt would refuse that correct password.
    unit = (ROOT / "data/systemd/oh-no-parent-control-plasma-locker@.service").read_text()
    assert "RuntimeMaxSec" not in unit and "TimeoutStartSec" not in unit


def test_locker_password_reply_after_its_worker_stopped_is_refused(locker_route, tmp_path):
    serve, _, finished_auth = locker_route
    messages, stop = [], threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(serve, stop)

        def stop_worker():
            stop.set()
            worker.result(10)

        with pam_transaction(tmp_path, "kde", username=pwd.getpwuid(os.getuid()).pw_name,
                             password=b"private-fixture-token", messages=messages,
                             on_prompt=stop_worker) as (pam, handle):
            assert pam.pam_authenticate(handle, 0) == 4  # PAM_SYSTEM_ERR
    assert [message for _, message in messages] == ["locker-password"]
    assert not finished_auth.exists()


def test_locker_does_not_accept_a_foreign_account(locker_route, entry_check, tmp_path):
    with pam_transaction(tmp_path, "kde", username="root") as (pam, handle):
        assert pam.pam_authenticate(handle, 0) == 10  # PAM_USER_UNKNOWN
    assert entry_check.calls == []
