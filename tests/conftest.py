"""Shared pytest classification for the host-safe test suite."""
from tests.support.vm_registry import vm_name

import os
from pathlib import Path
import warnings

from hypothesis import settings
import pytest
import vm_config

# Host-safe VM adapters use an explicit fixture selection; product launchers
# never infer a default from this fixture or from registry order.
# Keep collection-time adapter imports isolated as well as individual tests.
_host_identity = pytest.MonkeyPatch()
_host_identity.setattr(vm_config, 'installed_host', lambda: None)
vm_config.select(vm_name())


def pytest_unconfigure(config):
    _host_identity.undo()


@pytest.fixture
def unpaced_journals():
    """Opt out only when qualifying the journal pacer itself."""


@pytest.fixture(autouse=True)
def paced_host_journals(request, monkeypatch):
    """Keep parallel host fixtures from saturating the disk with tiny syncs."""
    if (request.node.path.parent.name not in ('unit', 'component', 'ui', 'fixtures')
            or 'unpaced_journals' in request.fixturenames):
        yield
        return
    import test_io
    with test_io.low_io(minimum_interval=0):
        sync = os.fsync
        # Cover every host-test path at the OS boundary, including helpers that
        # do not call test_io themselves. Keep the actual OS call and failures.
        monkeypatch.setattr(os, 'fsync', lambda fd: test_io.sync(fd, sync))
        yield


@pytest.fixture(autouse=True)
def configured_vm_fixture(monkeypatch):
    monkeypatch.delenv('ONPC_TEST_VM_BATCH', raising=False)
    monkeypatch.delenv('ONPC_TEST_VM_WORKER', raising=False)
    monkeypatch.setenv(vm_config.VARIABLE, vm_name())
    vm_config.select(vm_name())
    yield
    monkeypatch.undo()
    vm_config.select(vm_name())


@pytest.fixture(autouse=True)
def isolated_vm_pool(request, monkeypatch):
    """Host doubles never touch the VM host's real checkout bookkeeper."""
    if request.node.path.parent != Path(__file__).parent / 'unit':
        return
    tmp_path = request.getfixturevalue('tmp_path')
    import host_compute
    import vm_pool
    from tools import host_disk
    monkeypatch.setattr(vm_pool, 'RUNTIME', tmp_path / 'vm-pool')
    monkeypatch.setattr(host_disk.vm_pool, 'RUNTIME', tmp_path / 'vm-pool')
    monkeypatch.delenv(vm_pool.VARIABLE, raising=False)
    monkeypatch.delenv(host_disk.VARIABLE, raising=False)
    # Nor may a launcher's own VM reservation select or admit their VMs.
    for name in (host_compute.VARIABLE, host_compute.TOKENS):
        monkeypatch.delenv(name, raising=False)
    # Exercise the real FIFO algorithm privately, without privileged helpers.
    monkeypatch.setattr(host_disk, '_reserve', host_disk._host)

from tools.regression_events import (pytest_collection_finish, pytest_collectreport,
                                     pytest_runtest_logreport, pytest_sessionfinish,
                                     pytest_collection_modifyitems as resume_collection)

# Generated broker tests must be reproducible in CI and on a developer's
# machine. Keep the profile bounded because installed-system behavior belongs
# to later plan stages; this stage exercises host-safe policy transactions.
settings.register_profile(
    "onpc",
    settings(
        database=None,
        deadline=None,
        derandomize=True,
        max_examples=80,
        stateful_step_count=30,
    ),
)
settings.load_profile("onpc")


@pytest.fixture
def short_runtime():
    """Short, promptly removed socket paths within Linux's AF_UNIX limit."""
    from tools.test_storage import runtime_directory

    with runtime_directory() as path:
        # Refusal tests may chmod or replace their working directory. Keep the
        # recorded allocation root private and stable for identity-based cleanup.
        working = path / 'case'
        working.mkdir(mode=0o700)
        yield working


@pytest.fixture
def plasma_hooks(tmp_path, monkeypatch):
    """Keep both Plasma managers independent of hooks installed on the host."""
    from dataclasses import replace
    from oh_no_parent_control import desktops

    sddm = replace(desktops.SDDM, hooks=tmp_path / 'sddm-hooks')
    plasmalogin = replace(desktops.PLASMA_LOGIN, hooks=tmp_path / 'plasmalogin-hooks')
    monkeypatch.setattr(desktops, 'LOGIN_MANAGERS', (desktops.GDM, sddm, plasmalogin))
    return sddm, plasmalogin


@pytest.fixture
def sddm_hooks(plasma_hooks, monkeypatch):
    from oh_no_parent_control import desktops

    monkeypatch.setattr(desktops, '_read_os_release', lambda: "ID=ubuntu\n")
    return plasma_hooks[0].hooks


@pytest.fixture
def plasmalogin_hooks(plasma_hooks, monkeypatch):
    from oh_no_parent_control import desktops

    monkeypatch.setattr(desktops, '_read_os_release', lambda: "ID=fedora\n")
    return plasma_hooks[1].hooks


@pytest.fixture
def render_artifacts(request):
    """Allocate images whose lifetime includes test and fixture teardown."""
    from tests.support.ui_artifacts import RenderArtifacts

    attempts = []
    request.node._render_artifacts = attempts

    def allocate(prefix, **options):
        attempt = RenderArtifacts(prefix, **options)
        attempts.append(attempt)
        return attempt.path

    return allocate


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    report = (yield).get_result()
    if not hasattr(item, '_render_artifacts'):
        return
    reports = getattr(item, '_artifact_reports', {})
    reports[report.when] = report.passed
    item._artifact_reports = reports
    if report.when == 'teardown':
        passed = all(reports.get(phase, False) for phase in ('setup', 'call', 'teardown'))
        for attempt in item._render_artifacts:
            try:
                attempt.finish(passed)
            except (OSError, ValueError):
                warnings.warn(f'UI artifact cleanup refused; retained: {attempt.path}',
                              RuntimeWarning)


# These tests protect source/configuration interfaces.  They remain valuable,
# but are deliberately distinct from runtime acceptance tests in traceability.
CONTRACT_MODULES = frozenset(
    {
        "test_child_preview.py",
        "test_installer.py",
        "test_kiosk_rendering.py",
        "test_package_activation.py",
        "test_service_contract.py",
        "test_systemd_unit.py",
    }
)


@pytest.hookimpl(hookwrapper=True)
def pytest_collection_modifyitems(session, config, items):
    """Give every collected test one explicit, understandable test layer."""

    for item in items:
        path = Path(str(item.path))
        layer = path.relative_to(Path(__file__).parent).parts[0]
        if layer == "unit":
            item.add_marker("contract" if path.name in CONTRACT_MODULES else "unit")
        elif layer in {"component", "ui", "system", "e2e"}:
            item.add_marker(layer)
        elif layer == "fixtures":
            item.add_marker("fixture")
    # Count retained passes only after pytest applies -k/-m and other selectors.
    yield
    resume_collection(session, config, items)
