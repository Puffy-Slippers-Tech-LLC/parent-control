"""Schedule retained tests without splitting module fixtures.

Retained modules use private pytest files, locks and process-local doubles.
Owned children are bounded and reaped; no live VM, service, display or shared
cache is acquired. Deleting tests adds no resource owner or overlap requirement.
Unknown modules remain exclusive pending review.

grant_store writes only tiny records beneath its pytest temporary directory and
starts no child process, bus or service; it is compatible with unit overlap and
has no cleanup or UI inventory membership.

Native PAM checks in prepared_kiosk_pam, pam_runtime_cap and package_configuration
compile one small audit-transport double in pytest scratch, with a bounded,
waited compiler child forwarding scratch leases. Its symbols remain local to
that pytest process; real libpam dispatch and module results are retained, with
no host audit socket, service, account or shared mutable state. Existing unit
overlap remains safe; these modules have no cleanup or UI inventory membership.
The Ubuntu upgrade check runs bounded pam-auth-update children with a private
root, profiles and debconf databases. The SDDM configuration, ownership and
helper checks also stay in pytest scratch and share no mutable host files.
The locker checks use private PAM stacks, a short-lived private Unix socket
and bounded, reaped helper children. They touch no host PAM files or live bus.
The Plasma adapter checks use private socket pairs and descriptors for the
test process, with stand-ins for the desktop and seat. They remain safe to
overlap and have no cleanup or UI inventory membership.

Host-dispatch matrix checks use tiny pytest-private registries and process-local
SSH/controller doubles. Source capture owns tiny private Git/Make trees and
bounded, waited children; its ignored large input is sparse and never read.
No live VM, network, helper, account, bus, display or shared cache is accessed.
The module is unit-only, compatible with overlap, and has no cleanup/UI entry.
Artifact inspection extends that same controller/host matrix using doubled
SSH only, including stale source labels; no live helper or network is accessed.
Recording publication guards add only tiny private media/manifests and file
locks beneath pytest storage; they start no renderer or encoder. Snap admission
checks use process-local command, activity and source-lease doubles, with no VM,
package operation or Store connection. Existing overlap remains safe.

Pass coordination checks use pytest-private checkpoint/source locks and
process-local VM/controller doubles. Ready-executor checks use joined threads,
private Events and reservation doubles; no live VM or shared checkout is used.
Subcategory routing uses process-local inventory and worker doubles only;
simulated dispatch drops inherited live reservation metadata within each test.
The existing unit classifications remain compatible, with no cleanup/UI entry.
Repair preemption reuses two bounded, joined threads and a private barrier in
that check. Guest cancellation reuses an owned, reaped pytest-private child and
process-local signal handlers; it acquires no VM, service, display or shared state.
The existing unit/cleanup classifications remain compatible; no UI case is added.
Startup interruption uses the launcher's existing private request/checkpoint and
mocked recovery owner. Executor receipt checks reuse its joined threads and
private reservation doubles; they add no VM, subprocess or shared resource.

Build-matrix checks use private source/output trees and joined backend threads;
all native/container commands are doubled there. Publishing matrix checks use
process-local API responses and private SCM contexts. They add no shared cache,
network, VM, bus or cleanup owner; existing unit classifications remain valid.
Installer target lookup runs in private checkouts with local platform doubles;
historical DEB image checks also double every Podman command. Neither acquires
host package state, shared images or new cleanup resources.

Core deadline/order checks add one bounded, joined thread with private Events
and recording adapters per case; no bus, process, shared path or VM is acquired.
Recovery contention checks use that same private thread/lock pattern; the core
module remains compatible with unit overlap and has no cleanup or UI entry.
Production-clock cases read the immutable public OS timezone file and patch only
process-local clock/file bindings; they mutate no host timezone or shared state.

Suspend ownership checks in vm_control_cleanup_safety use only process-local
domain, SSH and clock doubles; no new resources or cleanup lifetime are added.
The offline-stop extension uses the same private checkout locks and a local
capacity-admission double; it opens no live pool or libvirt connection.

The extension-manager transport cases own private Unix socketpairs/pipes and
GLib sources. Offline command capture runs bounded, reaped Python children
with mocked credential changes. Every descriptor and source is released within
its case; no live bus, account or shared path is used.
Version-check reload cases dispatch private GLib sources with a mocked child
connection and settings commands; subscription and close ownership stay local.
Plasma activation and shutdown use private session and transport doubles.
The test releases stalled lookups and joins its worker and shutdown threads. The desktop
switch uses a pytest-private service link, with no host settings or live bus.
These remain compatible unit cases with no UI or cleanup inventory entry.

Translation's native admission check sources one pytest-private NVM stub in a
bounded, waited Bash child. Its PATH and shell-startup canary stay private; no
real coding CLI, account configuration, network or shared cache is accessed.

Kiosk approval safety uses process-local clocks/observation doubles and bounded,
reaped Perl children with captured pipes. Credential-reader checks use tiny
pytest-private canary files and process-local caller doubles, never real host
configuration. No bus, display, VM or shared cache is opened; unit overlap is safe.
Reminder input refusals use only process-local account, draft and transport
doubles in that same safety module; they add no resources or cleanup lifetime.
Pending-approval Switch User guards use those same bounded Perl children and
process-local observation doubles, without a new resource or cleanup owner.
Pending-overlay close guards reuse those private doubles and waited Perl
children; no bus, display, VM, shared path or additional cleanup owner is opened.

Native copy safety uses real descriptor operations only in private pytest paths,
with process-local account/root bindings. It owns no children, bus, display,
shared cache or VM and is compatible with ordinary unit overlap.
The desktop-entry binding uses the same private descriptors and a process-local
metadata double; it adds no GVfs/session-bus or display access.
Work-document guards use the same private files, descriptor pins and local
account doubles; they add no process, display, service or shared storage owner.

Privileged-runner source captures use tiny pytest-private checkout/scratch trees
in the existing bounded, waited child processes. No live VM, service or shared
snapshot cache is opened; the module remains compatible with unit overlap.
The attachment source-drift check adds only a process-local failing double to
vm_control_cleanup_safety; its existing unit/cleanup classifications still apply.

RPM dependency checks build empty noarch fixtures serially with private topdirs,
temporary paths and databases. Bounded, waited RPM children forward scratch
leases; transactions use --test and acquire no host RPM database, network or
service. The PAM file triggers run in bounded shells with relocated private
paths and a helper double. fedora_pam uses private RPM headers, locks and
receipts. Both modules remain compatible with unit overlap.

VM provenance retirement checks use only pytest-private state and checkout
locks, plus process-local registry doubles. They never open libvirt or host
provenance; vm_pool remains compatible with ordinary unit overlap. It is not
a cleanup or UI inventory module.

Baseline queue draining and cancellation in test_launchers use the real executor with
process-local reservation, source and command doubles, private Events and pytest-private logs.
Workers are joined before checking helper refresh; no VM, subprocess, live
helper, shared cache or external service is acquired. Existing overlap applies.
Shared executor admission checks add bounded, joined worker threads with local
Events, anonymous stderr descriptors and reservation/source-reader doubles.
They use no live pool, VM, source lease, subprocess, service, cache, socket, bus
or display. Their private state and CPU demand preserve vm_pool's classification.
Its compute admission race uses two joined threads, private kernel tickets and
process-local registry/libvirt census doubles. No live libvirt connection, VM,
host runtime, external service, socket or display is accessed; compatible overlap
and the existing cleanup/UI exclusion remain valid.
Public artifact/resume/attachment checks in that module use private session
metadata and locked owner descriptors with a mocked child spawn. Descriptors
close in a finally block; no worker, live helper or shared runtime is started.

Checkout source-lease checks in test_launchers use private pytest lock files
and bounded, waited Python children.
Forwarding checks use two joined threads and a bounded barrier on those same
private locks; startup cleanup uses private descriptors.
Privileged source borrowing duplicates an owned child's real open description
through pidfd_getfd, then forwards it to one bounded descendant; all children
are reaped. It changes no credentials or ptrace policy.
Repair-session and logical-task checks use private JSON results and process-local
command/session doubles; they start no agent, VM or external service.
Checkpoint checks retain clear terminal outcomes and ignore abandoned claims
using private JSON records. Private checkout fixtures in test_launchers, unit_test_launcher and
privileged_test_runner exclude the outer runner's source lease without closing
its descriptor; the latter copies the new source module with its existing helpers.
These modules acquire no live VMs, services, displays or shared caches; they
retain their compatible unit classification and add no cleanup/UI entry.
Public startup synchronization in unit_test_launcher uses private local Git
origins and bounded, waited Git/controller children. Updated workflow sentinels
prevent agent, UI, translation or VM execution. Owner-lock refusals use private
descriptors; all paths stay in pytest scratch. CPU and I/O remain bounded, with
no external network, credentials, sockets or shared mutable state. Compatible
unit overlap remains valid; cleanup and UI inventory membership is unchanged.
Shared close-out review checks in test_launchers add tiny private Git repositories
and bounded, waited Git children. They change no real checkout, credentials or
remote refs; commit execution is doubled at the controller boundary. Existing
unit overlap remains safe, with no cleanup or UI inventory membership.

Kiosk display checks parse fixed XML and JSON with process-local display
state and read only pytest-private home trees. The login checks compile and
run the kiosk entry in the existing private native fixture with bounded, waited
children and intercepted account and exec calls. Neither needs a live account,
bus, display or login manager. Both remain compatible with unit overlap and
have no cleanup or UI inventory membership.

Session gate checks compile one small program with a bounded, waited compiler
child. They intercept account lookups and use only pytest-private stand-ins
for the limit check and kiosk entry. As in pam_runtime_cap, only refusal
messages reach the host journal. Session gate sync
checks use pytest-private session directories and a syslog double. Neither
acquires a service, display or shared path; compatible unit overlap applies.
"""

from pathlib import PurePosixPath
from regression_cleanup import ESTIMATES as CLEANUP_ESTIMATES, work_units
from regression_ui import Bucket


REVIEWED = frozenset("""
host_dispatch
system_first_configure
system_removal_faults
build_package
build_test_artifacts
publish
publishing_tests
ppa_build
sync_whatsnew
about_dialog
baseline_snap_safety
baseline_flatpak_safety
adapters
app_policy
app_termination
apt_removal_notice
broker_properties
broker_state_machine
catalog
catalog_scope
child_preview
config
core
data_migration
diagnostic_export
diagnostic_privacy
diagnostic_report
diagnostics
error_reporting
execution_policy
execution_policy_ready
execution_probe_cleanup_safety
extension_manager
fedora_execution_policy
fedora_pam
feedback_collection
feedback_transport
floating_islands
grant_store
graphical_lease
installer
kiosk_confinement
kiosk_approval_safety
kiosk_display_config
kiosk_login
kiosk_model
kiosk_rendering
licensing
lightning
localization
logs
package_activation
package_configuration
package_command_safety
package_content
package_inputs
package_os_gate
package_payload
package_purge_cleanup_safety
package_removal
package_transaction_notice
pam_runtime_cap
parent_client
parent_main
parent_native_surface
native_copy_cleanup_safety
preferences
prepared_kiosk_pam
privileged_test_runner
probe_bus_client_cleanup_safety
probe_channel_cleanup_safety
probe_generation_cleanup_safety
publish_source_integrity
regression
regression_cleanup_safety
release_signing
request_selections
request_time_estimate
rpm_packaging
service_contract
session_limit_check
session_gate
session_gate_sync
system_guest
system_info
systemd_unit
test_checkpoint
test_launchers
test_runner_policy
thunder
uninstall
unit_test_launcher
usage_query_retry
vm_backup_cleanup_safety
vm_control_cleanup_safety
vm_pool
whats_new
""".split())

TARGET_BATCH_SECONDS = 90

# vm_control_cleanup_safety retains module-local guest doubles and private lease
# files. Its live-probe check uses a unique abstract socket and drains its thread
# before releasing the lease; no libvirt or shared endpoint is accessed.
# regression/vm_pool repair-concurrency checks use private source gates and
# joined in-process workers. host_dispatch freezes private Git repositories and
# runs bounded local bootstrap preflights; none accesses VMs, shared sockets or
# mutable host caches. Their existing compatible classifications still apply.
# usage_query_retry launches the fixed helper with no target, so it exits
# before bus access. The bounded subprocess owns its environment and pipes.

ESTIMATES = {
    **CLEANUP_ESTIMATES,
    'test_test_launchers.py': 6,
    'test_regression.py': 30,
    'test_broker_properties.py': 20,
    'test_broker_state_machine.py': 20,
    'test_package_payload.py': 15,
}


def buckets(nodeids, max_workers):
    if not nodeids or len(set(nodeids)) != len(nodeids):
        raise ValueError('Unit inventory is empty or contains duplicate test IDs')
    files = {}
    for nodeid in nodeids:
        filename, separator, case = nodeid.partition('::')
        path = PurePosixPath(filename)
        if (not separator or not case or path.parts[:2] != ('tests', 'unit')
                or '..' in path.parts or filename != path.as_posix()
                or not path.name.startswith('test_') or path.suffix != '.py'):
            raise ValueError('Unit inventory contains an invalid test path')
        files.setdefault(filename, []).append(nodeid)
    modules, exclusive = [], []
    for path, ids in sorted(files.items()):
        filename = PurePosixPath(path).name
        reviewed = (len(PurePosixPath(path).parts) == 3
                    and filename.removeprefix('test_').removesuffix('.py') in REVIEWED)
        bucket = Bucket('Unit — ' + path.removeprefix('tests/unit/'), (path,), tuple(ids),
                        'unit' if reviewed else 'unit-exclusive',
                        ESTIMATES.get(filename, .3 + len(ids) * (
                            .02 if filename.endswith('_cleanup_safety.py') else .05)))
        if reviewed:
            modules.extend(work_units(path, ids, bucket.kind, bucket.estimate))
        else:
            exclusive.append(bucket)
    groups = [[] for _ in range(min(max_workers, len(modules)))]
    estimates = [0.0] * len(groups)
    for module in sorted(modules, key=lambda item: (-item.estimate, item.name)):
        index = min(range(len(groups)), key=lambda index: estimates[index])
        # Queue short batches so free workers can pick up more work when
        # estimates differ from actual runtimes. Keep oversized modules intact.
        if groups[index] and estimates[index] + module.estimate > TARGET_BATCH_SECONDS:
            index = len(groups)
            groups.append([])
            estimates.append(0.0)
        groups[index].append(module)
        estimates[index] += module.estimate
    result = [Bucket(f'Unit — Bucket {index + 1}',
                     tuple(path for module in group for path in module.paths),
                     tuple(node for module in group for node in module.nodeids),
                     'unit', estimates[index]) for index, group in enumerate(groups)]
    return result + exclusive
