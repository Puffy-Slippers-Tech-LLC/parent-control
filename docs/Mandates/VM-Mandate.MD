# VM mandate

This mandate owns VM target selection, observation, leases, preparation
lifetime and timing resilience for VM tests.
[Approval tools](../Approval-Tools.md) owns command grants;
[test maintenance](../../tests/README.md#all-established-regressions) owns runner
scheduling and [E2E execution](../../tests/e2e/README.md#verify-edits)
owns task acceptance. A documentation-only reconciliation performs no VM work
and supplies no live qualification.

## Authority and operation

Apply the repository-wide [approval contract](../Approval-Tools.md) to all VM
work. Run authorized work unattended through its existing grants and validated
tools. Reuse session and category-wide authorization; do not broaden libvirt
grants or bypass a missing prerequisite or grant.

### Target selection

Select from [the VM registry](../../config/environment.json) using the tool's supported
selector. A VM is eligible only when both its own `enabled` and its host's
`enabled` are the string `"true"`. Otherwise it is offline: every queue selector,
including explicit lists and `all`, skips it. An empty selection or direct
maintenance of one offline VM refuses before access.
Already-owned stop/recovery retains its guarded cleanup route after a flag is
disabled; it does not authorize starting new work on that VM.
The [host configuration](../../tests/integration/Environment.md#shared-vm-configuration)
owns transport availability and the tracked/private configuration boundary.

Each VM may specify `owning_branch`: omitted or `""` allows any branch; a nonempty
value reserves that VM for the exact Git branch name in the invoking checkout
(including linked worktrees). Automatic queues, family selectors and `all` omit branch mismatches;
explicit names/IDs refuse them before checkout. Detached HEAD or unavailable Git
can use only unrestricted VMs. Branch restrictions also apply to new shared-pool
reservations, regardless of `enabled`. Existing reservations may finish their
owned work and cleanup after a branch change; read-only registry discovery is
unfiltered. Direct maintenance also checks the branch before mutation, while
observations and owned `stop`/`recover-online` remain available for inspection
and cleanup.

| Tool | Explicit selector | When omitted | Scheduling |
| --- | --- | --- | --- |
| `tools/run-tests`, `tools/fix-tests` | VM name/ID, VM ID range, or family name/ID, comma-separated mixture, `all-enabled`, `all` | Enabled queue for VM work | Host compute cap |
| `tools/prepare-vm` | Same queue selectors | `all` online entries, in both modes | Host compute cap; isolated workers |
| `tools/installapps` | Same queue selectors | `all` online entries; skips VMs whose tags have no apps | Host compute cap; isolated workers |
| `tools/prepare-appsnapshot` | Same queue selectors | Enabled queue | Host compute cap; isolated workers |
| `tools/newvm` | Same queue selectors, to recreate registered VMs | Requires `--id` and `--vmconfig` | Concurrent batch; installation uses host compute admission |
| `tools/deletevm` | Same queue selectors | Refuses without `--vm` or `--orphans` | Serial; continues past a failed VM and reports failure |
| `tools/backupvm`, `tools/restorevm` | Same queue selectors | `all` online entries | Archive work is serial; preparation after restore uses host compute admission |
| `tools/cleanup-e2e` | Same queue selectors, or `--host-only` for no VM access | Enabled queue | Serial; stops on a cleanup failure |
| `tools/test-vm` maintenance | One registered name or ID | Refuses maintenance without an explicit target | One owned target |
| `tools/disable-extension` | One registered name or ID | Refuses without an explicit target | Existing owned running maintenance target; no restore |

Every tool accepting `--vm` also accepts optional `--vmhost NAME[,NAME...]` (or
`--vmhost=NAME[,NAME...]`) through the shared filter in
[`vm_config.py`](../../tests/integration/vm_config.py). The filter intersects the
VM selection with those exact configured hosts and forwards canonical VM names.
`--vmhost all` selects every registered host and applies the same intersection
as an explicit list of those hosts. The value `all` matches case-insensitively
and is reserved for host selection. `fix-tests` saves the expanded host list for
resume.
Controller placement follows `--branch` and the checkout configuration. Host
categories run on the controller. Queue tools may use `--vmhost` without
`--vm` to narrow their default queue. When `--vmhost` is omitted, the shared
default uses every host whose `default_host` is the string `"true"` in
`config/environment.json`. If none are marked, all hosts are eligible. An explicit
`--vmhost` overrides the defaults. For new VM work, omitted, family and
`all`/`all-enabled` VM selectors use the shared default. A selection consisting
solely of exact VM names, IDs, ID ranges or aliases pins those targets. An
[execution plan](../Execution-Plans.md#common-launcher-interface) reserves no VMs;
its `--vmhost` replaces the shared default for its tasks' commands. Bare test resume restores the
saved VM selection. Stop, reload
and Watch controls use the active run's VM selection. Standalone VM artifact
preparation uses its explicit VM target. Single-VM tools require `--vm` and
refuse an explicit host mismatch. Unknown hosts, duplicate/missing host values
and empty intersections refuse before VM work. `--vmhost` conflicts with
`cleanup-e2e --host-only`. Arguments after `--` belong to the invoked command and
are never interpreted as host or VM filters.
With `tools/newvm --id`, `--vmhost` is not a filter: it names the one host to create on.

Queue selectors expand each family name or ID to all its eligible VMs. VM IDs,
VM names, VM ID ranges and family selectors may be mixed in one comma-separated
`--vm` value. A range such as `301-303` selects registered VM IDs from 301 through
303 in ascending order, allowing gaps. Range endpoints are decimal integers
written with digits and a single hyphen, with the lower endpoint first. The
registry rejects VM names and aliases, family names, and family IDs that use
this syntax. Hyphens are allowed in names such as `onpc-Ubuntu26.04-301`.
Range members follow the same eligibility and branch rules as individual VM IDs.
Overlapping selectors execute each VM once, in first-selected order. Invalid
selectors fail before work starts. `--vm all` selects every registered family
in registry order and remains subject to the same host filter as a family list.
A VM's optional `aliases` array maps former names to that VM's canonical name.
VM IDs, names, aliases, and family IDs and
names share one unique case-insensitive namespace, including offline entries
and empty families. VM and family selectors cannot use the reserved values
`all` or `all-enabled`. Family IDs and names cannot
start with a hyphen or contain commas or surrounding whitespace.
Every `--vm` and Make `VM=` name/ID resolves from the current
JSON on invocation. All `--vm` values match case-insensitively; canonical configured
names are retained for execution. VM IDs are unique positive decimal
strings or integers. Renumbering requires no tools refresh or baseline replacement.
Controllers retain canonical names for leases, UUID pins and active-run ownership,
never a saved ID mapping. Queue selectors do not imply that every Make entry
point accepts a queue; use the public launcher's help.

The host's positive finite `max_compute_unit` caps reserved compute with or without
`--vm`. Families declare positive finite `compute_unit`; a VM may override it,
otherwise inheriting its family's value (legacy families default to 1). Both
fields accept decimals. The host-wide capacity authority atomically calculates
`available_compute = max_compute_unit - total_used_compute` across active
reservations, independently of repository, branch or initiating machine.
Test execution reserves capacity for each VM attempt. `run-tests` treats the
launcher's `--vm` selection as the allowed
superset, applies enabled/host/branch restrictions, then matches the group's
effective `vm_tags` against each VM's effective `vm_tags` before capacity admission.
Category/subcategory `vm_tags` holds one required routing token.
Subcategory `vm_tags` overrides category `vm_tags`; omission inherits the category,
whose default is `general`. Families require comma-separated `vm_tags`; an optional
VM value replaces the family's tags. Matching uses exact tokens. A required family
without a matching candidate refuses execution, never falls back or earns a pass.
The shared capacity scheduler receives eligible candidates only and owns no test
membership or tag inheritance. `fix-tests` passes its allowed pool through and
performs no separate VM scheduling. An explicit
[failed VM hold](../../tests/README.md#monitoring-and-holding-a-failed-vm)
keeps the failing owner's existing booking and compute charge through diagnosis
and joined cleanup. Companion bookings close before the hold is ready.

Each VM checkout charges its configured cost through prerequisite preparation,
execution and joined cleanup. Surviving owned commands retain the charge. The
original request remains attachment metadata. Resume selects currently eligible
workers within that pool and keeps clear completed cases in their family and
group. Each worker uses the existing VM-owned recovery checks on interruption
and before starting another attempt on that VM.
Temporary checkout or compute contention leaves work pending. Each required
group and family needs an eligible VM whose cost fits its host ceiling.

For operations that request a fixed subset, maximize family coverage first. Among
feasible allocations, minimize the squared distance of each covered family's
compute from an equal share of the available budget, capped by the smallest
covered family's attainable total, allowing indivisible-VM rounding. Balance
takes precedence over filling capacity; utilization breaks
equal-balance ties, then earlier configured families receive extra compute.
VMs are randomized within the chosen allocation. Omitted VMs remain untested
for that run. The scheduling policy only proposes a subset: an independent
host-side guard reloads canonical costs and validates unique membership and
the total before committing a reservation under the same host gate. Each VM
checkout independently validates its reservation membership and cost; standalone
VM work reserves through this same authority. There is no second uncharged
maintenance pool. A read-only libvirt census also charges running registered
guests without a live reservation, including guests left running by maintenance.
Admission transfers requested running guests into the new reservation without
double charging them. Capacity configuration changes require draining active work;
changing a file cannot retroactively reduce an existing guarantee. Manual
virt-manager operations remain outside participating-tool coordination.
Owned stop/recovery retains its UUID, journal and instance checks after VM/host
availability changes, without requesting new execution capacity. This exception
permits only the existing recovery path and grants no new guest execution.

Each test group has one pending case queue per eligible family. A single
dispatcher chooses the highest-priority eligible unclaimed work for each ready VM
under the [VM dispatch contract](../../tests/README.md#vm-dispatch-and-upstream-sync).
Cases from later groups can start while earlier assignments finish. Claims cannot
overlap on a case identity within a group and family;
failed or interrupted attempts retain their live owner until joined cleanup.
Historical claims are discarded; incomplete attempts return to pending.
Stateful histories and ordinary system area attempts remain indivisible for
scheduling. The repair launcher can retry an independent system area's cases
across eligible workers in the same family through the
[repair contract](../../tests/README.md#scripted-repair-loop). Guest steps
may be interrupted for repair, reload or cancellation.
Each VM runs one attempt at a time, retaining its own lease and journals.
Run independent installed checks concurrently on eligible VMs up to the
host's available compute capacity. When checks need separate exact-selector
invocations, use distinct eligible VMs so each invocation keeps independent
progress, retention and cleanup. Keep a history on one VM when its assertions
depend on shared guest state or a prior check's result.
`prepare-vm` and `prepare-appsnapshot` queue every eligible VM in the confirmed
selection through the shared preparation scheduler. Host queues run independently.
The scheduler retries the ordinary VM checkout when the VM or its compute is
temporarily unavailable. It probes one checkout at a time per host. Each
checkout uses the independent host capacity gate.
A VM whose cost exceeds the host maximum fails individually. Each completed
worker releases its reservation after owned cleanup, including on failure, so
other queued VMs can proceed. Baseline helper refresh runs once after a host's
preparation workers finish.
Both preparation launchers show one live status row per VM in an interactive
terminal and leave a complete final list of outcomes. When the terminal is too
short, active work and failures take precedence over queued and completed work.
The live log directory holds a transcript per VM and host diagnostics in
`hosts/`, including for work dispatched over SSH. Redirected output gives the
log location before work begins.
Ordinary tests, repairs and both preparation tools use the shared `vm_queue.py` executor,
including explicit single-VM selections. Each worker reserves only its canonical
target from the selected pool. Reservation waiters consume no execution capacity;
workers use the current execution's stable source snapshot. Test dispatch uses
each checkout result as it becomes available. A checkout with no remaining
eligible work closes without running a case. Reservation release follows joined
owned cleanup. On the first failed case, the repair
launcher stops admission, cancels and joins companions, and releases normal
bookings except an explicitly held failed VM. Clear terminal results remain.
Incomplete attempts return to pending.
One goal session can validate the identified case through ordinary booking and
lifecycle prerequisites. Enclosing operations return to the launcher under the
[repair contract](../../tests/README.md#scripted-repair-loop).
There are no repair source fences, impact
holds, borrowed writer leases or retained repair tickets. The
[repair contract](../../tests/README.md#scripted-repair-loop) owns that flow and
explicit rounds.
Cancellation stops queued work and waits for active cleanup; an active baseline
replacement finishes before returning cancellation because it has no cooperative
stop protocol. Multiple preparation selections are confirmed together before
workers start; apply the mode authorization and `--y` rules in
[baseline preparation](#vm-host-setup-and-baseline).
For either preparation tool, automation and agent sessions use `--y` only for
authorized preparation; interactive work omits it to retain confirmation.
App-snapshot preparation is always online and defaults to overwriting. Every
unattended invocation explicitly supplies `--overwrite true` or `--overwrite false`;
see [the preparation contract](../Approval-Tools.md#one-time-setup).

### Owned maintenance and execution

[`tools/newvm`](../../tools/newvm) supports
[unattended desktop installation and preparation](../../tests/integration/Environment.md#unattended-vm-provisioning)
and [blank creation](../../tests/integration/Environment.md#creating-a-blank-vm).
Both define a fresh powered-off VM and register it with the selected profile's
`enabled` setting. Blank creation leaves the guest off and creates no snapshots.
The invoking checkout owns registry publication. A remote create at the confirmed
destination provisions on that host with a private copy of the pending registry
and publishes the row on the client after the host work. Compute and disk
admission belong to the VM host for every request.
One explicit red confirmation per request, covering every selected VM, or `--y`
for explicitly authorized work, may
replace existing registry entries, recreate powered-off libvirt VMs and erase
confirmed disks without a domain. If an ID is reassigned to a different name
or host, the same confirmation covers removal of the old domain and disk.
Disk and internal snapshot erasure follow the creation contract's layout,
reference and recorded-state guards. Replacing a domain
holds the host's shared UUID checkout through the finite operation; the fixed
`pool-provision` helper grants only that checkout, with no guest execution or
lifecycle authority. Blank creation may target a disabled host or VM.
Unattended installation requires an online registered VM and takes its standard
UUID checkout and host compute reservation before booting. The host disk slot
covers installation and the guest's update boots, which use the update
routines shared with auto baseline preparation. Ubuntu, Kubuntu and Mint run kernel cleanup
after a fresh boot. Successful unattended boots require their guest
completion witness and an observed clean power-off.
The disk slot is released before entering the existing manual preparation route
under the same VM checkout. These stages require no GUI input.

[`tools/deletevm`](../../tools/deletevm) permanently
[deletes VMs and their files](../../tests/integration/Environment.md#deleting-vms)
under the same checkout, layout and reference guards as replacement. Use it
instead of deleting a VM in virt-manager. Sessions use `--y` only when deletion
of those VMs is explicitly authorized.

Operate the selected, individually pinned VM only through maintained
preparation/execution routes and `tools/test-vm` for maintenance. Do not bypass
ownership or create snapshots, overlays or clones outside those routes. Stop
maintenance before system/E2E tests; reset is not a customer journey step.

Request running-guest shutdown and reboot through the shared, owned SSH
transport. Never inject a virtual power-button request: an inactive desktop
can hold its handler and leave the VM running. Independently observe the exact
owned instance off or its changed boot before claiming success. Preserve
single-use input and uncertain-reply guards. Baseline maintenance stages
temporary SSH access through the existing offline bootstrap; initial baseline
guest preparation owns its local service's poweroff before SSH is available.
Before that transport exists, preserve the preparation journal on a host error
instead of injecting a power key. Snapshot restoration remains the existing
guarded reset/recovery operation, outside customer journeys.
If an interrupted controller has lost its SSH transport, recorded cleanup uses
that outer restoration for either SPICE or VNC only after verifying its journal,
exact running instance, isolation and baseline proof. It never starts a guest,
adopts another owner or substitutes this path for ordinary SSH shutdown.

Disaster recovery uses the scoped `tools/backupvm` and `tools/restorevm`
routes described in [the environment guide](../../tests/integration/Environment.md#vm-disaster-recovery).
Both retain exclusive per-VM leases and shared observation. Backup restores the
existing accepted baseline, deletes baseline and versioned app snapshots, then
archives that powered-off baseline guest under the same lease. It does not run
guest setup or updates. Archive work runs one VM at a time and stops on failure.
Restore verifies complete checksummed generations,
refuses active domains, held leases and foreign storage references, retains displaced files and definitions, and
reconciles filesystem identities with archived evidence. Archive restoration
does not boot a guest or substitute preparation for missing backup evidence.
After successful restoration of the selection, the launcher invokes
`tools/prepare-vm --mode auto --y`. For snapshot-free archives, that route first
reconciles the verified restored guest through the shared baseline implementation,
then performs automatic preparation and app capture, ending powered off.
An unfinished restore blocks ordinary preparation/execution and helper pinning
until restoration completes. Explicit restore treats the verified restored guest
as the authority for local bookkeeping: it preserves and retires stale controller
records and superseded/damaged restore journals rather than adopting their owners
or fabricating successful results. Matching interrupted transactions resume with
their recorded identities; ordinary controllers retain their existing refusals.

A request to take over, control or probe a registered VM authorizes everything
the task needs inside that guest. Act on the guest as it is, however it was
started. Never ask for it to be shut down, restored or restarted first: that
destroys the state under investigation.

| Need | `tools/test-vm --vm NAME` |
| --- | --- |
| Run anything as guest root | `exec -- COMMAND [ARG ...]` |
| See the display | `screenshot` |
| Type or wake the display | `send-key KEYCODE ...` |
| Start, resume or wake it in its current state | `boot` |

These work from any branch. In a maintenance instance they use its private SSH
identity, guarded transport, exclusive lease and observation. A held test can
serve `exec` over its guarded transport as described below. Otherwise
`exec` signs in as the prepared administrator with the
[fixture password](../../tests/README.md#controlling-a-manually-started-vm) and
the SSH host key recorded by `prepare-vm`. It takes no checkout and creates no
owner or cleanup duty, so it also works while a test holds the VM. Only read
during someone else's test run, because input or changes would alter its result.
`start` and `reset` restore the baseline and erase the current state.

For background progress, use `tools/run-tests --status`. To investigate and
try a correction on the failing guest, use
[`tools/run-tests --keep-failed-vm`](../../tests/README.md#monitoring-and-holding-a-failed-vm).
Wait for the live hold before experimenting on your failed attempt. Use
`exec` on the reported VM, then the owning runner's `--release` to restore it.
No extra checkout, maintenance start or repair session is needed.

During a failure hold the existing owner accepts `exec` from the authenticated
helper for the same caller. This uses the test's SSH identity even when the
test changed the administrator password. The separate local command socket
exists only during the hold. The owner checks guest identity and runs one
command at a time, with separate command state and the caller's open streams.
No SSH key or checkout receipt is handed off. A lost reply is an unknown
outcome. Never replay input automatically.

During a test, `tools/test-vm --vm NAME probe memory` or `probe cpu` requests a
fixed read-only sample from that VM's active owner. It acquires no checkout or controller lease,
opens no retention session and receives no SSH credentials or reservation receipt.
Only the installed authenticated helper for the owner's caller may request it.
For a remote VM, dispatch invokes that host's installed helper from its registered
checkout directly, like artifact inspection; it never captures or transfers the
repairing checkout's source. The SSH request has a 60-second deadline.
The owner serializes probes using separate command state and guarded SSH; returns
bounded counters with run, domain-instance and boot identity. It publishes the
result through shared Watch. The memory sample has instantaneous memory, swap,
page-fault, OOM and memory-pressure counters. It includes up to twenty current-boot
timestamps each for kernel OOM kills and systemd-oomd journal events. An empty list
means no matching entries were found, while null means the journal query was
unavailable. The sample excludes raw journal messages. The CPU sample measures a fixed
three-second interval of guest CPU ticks, CPU pressure and swap traffic. It lists
up to twelve kernel process names by CPU ticks, using processes present at both
ends of the interval with the same PID and start time. Aggregate ticks include
short-lived processes and remain the authority for total guest CPU.
Known lifecycle operations drain the probe before changing or releasing the VM.
Guest-initiated transitions can make a sample unavailable; successful samples
identify their observed boot and observation time. Missing owners/transports and probe failures refuse without
starting, restoring or repairing the guest or changing the test verdict.
Test cases, preparation, recovery and `exec` in a maintenance instance retain
exclusive access.

Probing every eligible registered VM has standing authorization. Offline entries
must first be enabled together with their host. Direct `tools/test-vm` guest commands, including guest shells
and interpreters, require no additional command approval or developer confirmation.
The installed helper's Polkit grant is automatic for the active local administrator
or the explicitly configured [headless automation account](../Approval-Tools.md#one-time-setup);
unavailable authorization fails without an authentication dialog. Retain all
identity, ownership, lease and observation checks.

Each VM has an exclusive preparation/execution lease and separate evidence journals.
New controllers also hold a shared legacy root lease, excluding older controllers
that still require it exclusively. Existing unfinished legacy journals refuse new
execution until recovered; evidence is never discarded to enable parallelism.

### Central VM checkout

The shared [VM pool](../../tools/vm_pool.py) is the bookkeeper for maintained VM
preparation, execution, maintenance and recovery. The VM host owns one kernel
checkout per domain UUID in `/run/onpc-vm-pool/`. Repository roots, branches,
worktrees, driver types and the machine initiating a request do not select a
different lock. Remote drivers submit through the VM host's maintained helper;
they must not substitute a lock on the driver machine.

This is advisory coordination for participating tools and drivers. Manual
virt-manager GUI use remains unrestricted and outside the pool. Do not patch or
intercept virt-manager, hook libvirt operations, or change access controls to
enforce checkout. The pool therefore does not promise exclusion against manual
GUI actions; existing driver identity and lifecycle guards still apply.

An occupied VM queues requests automatically until checkin. Other VM UUIDs
remain independent. The manager never expires or steals an occupied checkout.
Existing identity, provenance, unfinished-journal and recovery checks still run
after acquisition; waiting does not authorize taking over an unfinished guest.
Launcher shutdown uses a nonwaiting checkout for final recovery: an occupied
VM is left with its current owner and recovery is deferred to the next run.
Already owned nested work still finishes cleanup before the launcher exits.
Read-only watch observation remains independent and never holds a checkout.
Owner-serviced fixed diagnostics likewise grant no checkout or execution authority
to their requester; they run under the existing owner's lifetime.

A reservation covers a sequence of commands, including builds and investigation
after failure. Nested commands borrow it; their completion cannot check in the
enclosing driver. Single-VM test/repair and preparation owners retain it through
their workflow. Batch workers reserve independently; a batch controller reserves
no VMs itself. Each worker recovers its own VM before testing, under that same
reservation; one occupied VM must not delay admission of another free worker.
Other drivers and interactive investigation use the shared route:

```sh
tools/vm-pool --vm NAME -- COMMAND ARGUMENTS
```

The command runs as its original user. Its VM commands carry the checkout receipt
through maintained dispatchers. Keep this command/session alive while inspecting
the VM or preparing the next probe. Ending it checks in once its active borrowed
commands also finish. Kernel descriptor lifetime handles exit and crashes; no
stale-file deletion or PID-based lock stealing is needed.

The implementation uses ordinary file locks and a receipt, with no socket
protocol or service to operate. A short admission gate serializes new owners;
the reservation and its commands hold shared lifetime locks. A new owner waits
for exclusive lifetime ownership. Borrowing never takes the admission gate,
so nested commands can finish while the next owner waits.

A reserved driver may attach only to workflows started under its own receipt.
Joining another workflow could wait for a request queued behind that driver.
Such attachment refuses immediately; cancellation remains available so the
driver can stop the queued workflow without checking in first.

One request chain reserves one VM at a time. A nested request for another VM
refuses before waiting: check in first, or use independent workers. This removes
circular hold-and-wait between VMs. Trusted in-process lifecycle stages borrow
their enclosing controller descriptor. Ordering is VM checkout, checkout-local
activity, controller operation, then any archive lock. Package workers do not
reacquire the parent's activity lock. Never stop a foreign VM/process or clear
its journals/locks to make room. A self-conflicting controller refusal is an
infrastructure error to diagnose, never a product assertion or a reason to clear
ownership.

### Host disk queue

The shared [disk admission helper](../../tools/host_disk.py) throttles expensive
disk operations across all participating VMs, users and checkouts on the host.
Each physical host has its own FIFO queue and admits up to its host entry's
`disk_concurrency` operations at a time in `config/environment.json`. This must
be a positive integer and defaults to 1 when omitted, independently of VM
`max_compute_unit`. The executing host's identity selects the limit, including for
transferred SSH source.
Operations on different hosts proceed independently; the controller must not
reserve its own disk slot for work performed on an SSH host.
Actual snapshot creation/restoration, guest product package transactions,
publishing package validation and disaster-recovery file copies use this same
queue. Local and test package builds do not: their disk load is negligible. VM
reservations remain independent; other work on a reserved VM can proceed while
another VM owns the disk slot. Manual virt-manager actions remain outside this
advisory coordination.

Root-owned tickets under `/run/onpc-vm-pool/disk/` on each executing host establish
strict FIFO order at admission. Pending operations wait without expiring or
stealing a live ticket.
Kernel locks and inherited command descriptors retain the slot until its last
owned command finishes. Cancelled or crashed requests are retired only after
the kernel proves their ticket unowned. Queue records are ephemeral coordination;
the existing durable journals, recovery and identity guards remain authoritative.

Nonroot callers use the existing privileged test dispatcher as a lifetime
keeper; their commands still run as the original user. No separate service
or host product installation is involved. Setup refreshes that dispatcher through
`./setup.sh --test-tools-only`; missing admission infrastructure fails explicitly.

Acquire VM checkout, activity, controller and archive ownership before disk
admission. Hold the slot only across the finite disk operation, never while
requesting another VM or waiting for a child controller that needs those locks.
In-process nested work borrows its slot. Acquire admission on the machine doing
the disk work: host-side snapshot helpers use their own host's queue, and
publishing validation uses the host it runs on. Do not wrap remote helper dispatch in a
controller-local reservation. Descriptors cannot be inherited across SSH;
remote helpers acquire their own tickets. Spawned commands on the same host must inherit both
`host_disk.descriptors()` and `host_disk.environment()` so nested work borrows
the same lifetime instead of queuing behind its parent. Independent parallel
operations each request their own ticket; cancellation prevents pending ones
from entering. Keep existing command timeouts, private-input filtering and watch
observation, and revalidate ownership and operation inputs after queue admission.

Guest package operations retain admission through owned shutdown when SSH
completion is uncertain. Simultaneous abrupt controller and SSH death can still
leave guest work running after the host descriptor disappears; inherited host
descriptors do not prove remote completion. The recorded VM ownership and
recovery routes remain necessary in that case.

## Timing and slow-VM resilience

Design VM tests to tolerate a substantially slower guest or controller without
rushing input in the last seconds of a countdown. Apply this during planning,
implementation, qualification and repair, including engineering histories and
customer E2E. Use existing shared waits and observers; cases own their finite
inputs and assertions. Do not add a timing framework or a per-task copy of these
rules.

- **Prepare with ample headroom.** Complete fixture, application, session and
  observer readiness before starting a short measured interval wherever the
  required history permits. Use a comfortably long attempt-owned setup or
  recovery grant when its expiry is incidental. Authentication must have room
  for prompt discovery, a fresh recipient check, password delivery, submission
  and independent result observation. For example, a 20-minute kiosk grant with
  authentication begun about five minutes before expiry avoids the race through
  the last 30 seconds. These values illustrate margin, not required
  durations, waits or a literal slowdown multiplier. Do not wait for an
  incidental grant to expire; use the scenario's authorized next action or
  owned cleanup.
- **Separate measured behavior from test overhead.** Preserve the specified
  product response bound and its original trigger, grant or expiry. Give
  navigation, authentication, transport, retained-work checks and recovery
  their own ample finite budgets when they do not measure that bound. A timely
  lock observation and a later functional input challenge are different
  assertions; neither a late lock nor successful input proves timely locking.
  A history that enters an already locked session cannot prove natural lock
  onset. Keep genuinely timed expiry intervals short after preparation; do not
  extend the behavior under test to hide a slow test.
- **Control ordering instead of relying on speed.** For a required crossing
  such as expiry during authentication, establish the genuine challenge and
  ready the observation with comfortable lead time before the original
  boundary. Use supported public readiness/order gates where available. Do not
  assume a policy write is possible while authentication owns a transaction,
  or substitute an internal state injection in customer acceptance. If the
  available route cannot establish the required order reliably, report that
  concrete gap rather than accepting a lucky pass.
  Require an independently observed ready result before releasing the triggering
  input; starting an observer process alone does not establish readiness. Across
  login or reboot, coverage must survive the transition or be established before
  the first possible tested event. Reattachment that merely hopes to beat
  autostart cannot qualify a continuous interval.
- **Allow long load pauses.** A heavily loaded VM can stop responding for one
  or two minutes. Finish ordinary app input and recipient preparation with
  enough headroom for that pause; do not make successful input in a countdown's
  final seconds a prerequisite for observing expiry. Arm read-only observation
  early and leave transport/reply margin around the complete wait. When timing
  matters, retain same-boot guest observation times so a delayed reply does not
  become product latency. An unobserved interval cannot prove timely enforcement;
  preserve that uncertainty rather than infer a timely lock from a later state.
  For a calendar deadline, project the original guest observation bracket
  directly through the same-boot clock bracket. Combining an initial sample
  interval with an elapsed interval counts their shared endpoint's uncertainty
  twice. Keep the original product bound and measured uncertainty; do not widen
  the bound to compensate for that arithmetic.
- **Date the calculation, not its later read.** An asynchronous estimate may
  have been calculated before its label is read. Force a fresh calculation
  through the qualified public operation and use its same-boot calculation
  bracket when comparing changing balances. Include measured uncertainty and
  display precision, while keeping the required effect distinguishable from
  no change. If that cannot be proved, retain the observation gap; do not retry
  solely to obtain a faster, favorable schedule.
- **Wait for state and return promptly.** Replace arbitrary settling sleeps,
  repeated full discovery and unrelated checks with the required scoped
  observation. Retain every fresh input-recipient guard and independently
  observe the result under the [UI mandate](UI-Automation-Mandate.MD#input-and-independent-results).
  Evidence must remain tied to the original VM, boot, account, session,
  challenge and work as applicable. Increasing a failure timeout must add no
  normal-path delay; use bounded polling or the existing event observation and
  finish as soon as the result is established.
  Session numbers can repeat after reboot: compare them only within a verified
  boot. Across reboot, prove the changed boot and the required fresh usable
  desktop or app instead of requiring a different session number.
- **Budget the complete sequence.** Account for observation and transport
  costs, not just input time. Keep one monotonic deadline per bounded sequence;
  nested waits consume its remaining time and read-only retries cannot renew
  it. Leave transport margin around guest waits, including the worker's wait
  for a controller reply during natural expiry, and sufficient outer-worker
  time for the finite history and owned cleanup. A longer controller deadline
  alone cannot extend the worker's reply deadline. Do not stack fresh per-step
  timeouts, renew the measured grant, replay uncertain input or rerun until a
  favorable schedule passes. Diagnose which bound failed before changing it;
  preserve actual product timing failures under [failure handling](../../tests/README.md#handling-test-failures).

Choose and review margins from the complete history and observed slow stages,
not the last successful runtime alone. Use normal runner timings to report the
measured boundary and functional budget separately. A pass with only seconds
to spare is a reason to review the design, not evidence of resilience. Broad
headroom should keep ordinary execution fast; no artificial slow-VM matrix,
extra repeat runs, evidence archive or new tests of these policy rules are
required. Task-specific values and unavoidable boundary constraints belong in
the existing case or unfinished brief, linked here.

## VM observation mandate

- `run-tests` and `fix-tests` may explicitly disable their optional screen and
  SSH/intention observation under the [live Watch controls](../Execution-Plans.md#common-launcher-interface).
  Their new independent runs default to both off. This exception stops Watch
  screen and command collection. Case metadata and controller step changes
  still use the shared progress publication. The settings preserve
  execution/ownership and required diagnostics, and
  does not disable screenshots or observations required by a test assertion.
  Recordings require both feeds on. Standalone maintenance and preparation keep
  the observation requirements below.
- Every VM operation, experiment, qualification, setup, maintenance and test must
  use the shared `watch` infrastructure, regardless of its caller or whether it
  is E2E. Start display observation through the shared VM lease; route host/SSH
  commands through the guarded command transport and publish a nonsecret intention
  through `watch_activity.operation` (or its `observed` decorator) before performing
  work. Keep that intention in the viewer footer throughout the operation,
  including waits and cleanup; nested operations restore the enclosing intention
  when finished.
- Reuse the existing display collector, authenticated command transcript and
  progress interfaces. Do not add per-workflow viewers, SSH tails, capture loops
  or alternate intention channels. A missing integration must be fixed in this
  shared infrastructure before adding its consumer. Preserve private-input
  filtering and the existing VM ownership/identity checks.
- Runner-owned recordings reuse the same watch renderer and shared feeds under
  the [recording contract](../../tests/README.md#vm-watch-recordings). They have
  no input channel or VM lifecycle authority and work without a visible viewer.
- **ONPC: Watch** observes all registered VMs without selecting a mutation target.
  Its VM panels must remain read-only, live and interruption-free.
  The left runner terminal may request its displayed command's cooperative
  cancellation, including the owned cleanup of a VM test; it never sends direct
  input to the VM. Users can
  connect, disconnect and reconnect at any time, including between maintenance
  commands, without affecting VM operations. Viewer lifetime must never control
  the VM, its input, command execution or collector lifetime. Qualify new routes
  for intent-before-action, live screen/SSH visibility and independent viewing.

## VM-host setup and baseline

- All reusable, one-time environment prerequisites belong to `tools/prepare-vm`:
  dependencies and persistent harness
  settings. Runners, cases and app-snapshot preparation only verify them. Missing
  or stale prerequisites fail with baseline-refresh guidance; no on-the-fly
  installation, repair or alternate preparation route is permitted in tests.
  Attempt-specific SSH identities, evidence/transport state, product packages
  under test and deliberate scenario mutations remain attempt-owned. Do not
  preseed product policy, grants, usage or a scenario's expected result.
  Schema-4 baseline and app captures for Ubuntu and Fedora exclude movable
  fixture payloads, admissions and copied fixture sources. Their host-owned inputs
  use the [shared SSH provisioner](../../tests/support/README.md#attempt-owned-fixture-provisioning)
  only after target/envelope qualification; unqualified runners refuse clean
  captures before input. Reusable native, Snap, Flatpak and game
  dependencies remain environment-owned; pending capabilities still require
  shared preparation and read-only verification before use. A package
  change explicitly exercised by a catalogue/update/removal case remains a
  scenario mutation; it is not an on-the-fly prerequisite repair.
- Preparation is an idempotent reconciliation of a finite declared inventory.
  Reuse matching state without rewriting it, update only proven owned inputs,
  preserve unrelated files/accounts/settings, and safely resume partial work.
  Refuse links, foreign ownership, ambiguous state and unexpected collisions.
  The only developer filesystem export is the checkout of the VM host's
  `guestvm_mounted_branch`, read-only in both the VM definition and the guest.
  Preparation replaces the old `/Data` export and removes its known fstab entry. See the
  [developer share configuration](../../tests/integration/Environment.md#creating-a-blank-vm)
  for the mount and host requirements. Reuse matching guest configuration and
  refuse unexpected exports, conflicting mount records, unsafe paths and
  nonempty local mount points.
  Preparation may label the local mount point and fstab offline, never host
  contents. Shared contents and ownership remain outside the preparation inventory;
  tests never configure or require these mounts. Test inputs use the existing
  private staging and transfer routes instead.
  Existing VM isolation and snapshot provenance guards still detach or refuse
  host filesystem devices in disposable test configurations.
  Verify bytes, modes, owners and configuration before capture; bind environment,
  runtime dependency and shared lifecycle sources to baseline identity. Legacy
  captures additionally bind their embedded fixture sources. The shared
  [clean boundary](../../tests/integration/Environment.md#ubuntu-clean-snapshots),
  including [Fedora policy verification](../../tests/integration/Environment.md#fedora-clean-snapshots),
  preserves fixture-only independence, exact legacy retirement and old recovery.
  Keep first-run, repeat, update and interrupted-retry behavior safe. Existing
  coverage follows the [test scope mandate](Test-Scope-Mandate.md) at the shared
  dangerous reconciliation boundary.
  Auto mode still applies available system and app updates and replaces snapshots as
  documented; idempotence never weakens the lease, provenance or product-free gate.
- `./setup.sh` is the sole public VM-host setup entry point. Modes must be
  retryable, preserve unrelated configuration and fail on missing prerequisites.
  Tests and builds report missing prerequisites; they do not install them.
- Baseline preparation is an explicit destructive operation through
  `tools/prepare-vm --vm NAME --mode auto` (restore and update) or
  `tools/prepare-vm --vm NAME --mode manual` (prepare the current state). Auto-mode
  refresh is preapproved when needed for authorized development or testing,
  including deletion of all versioned app snapshots and replacement of
  `onpc_baseline`. Do not ask the developer for confirmation; launcher/session
  work uses `tools/prepare-vm --vm NAME --mode auto --y` to suppress the
  y/n prompt. Manual mode still requires explicit developer authorization;
  authorized launcher/session work uses `--mode manual --y`. Interactive invocation omits
  `--y` to retain confirmation. For both preparation tools, `--y` suppresses
  warnings and confirmation. Both baseline modes require the VM off and retain
  all tool safety checks; see
  [VM prerequisites](../../tests/integration/Environment.md).
  For product-free investigation, [`--baseline-only`](../../tests/integration/Environment.md#baseline-only-maintenance)
  stops after the powered-off baseline capture. Mode authorization is unchanged.
  By default both modes then prepare the current online app snapshot using the standalone
  app-snapshot implementation and restore the powered-off baseline. One exclusive
  VM lock covers baseline work, package building, app preparation and final restore;
  nested stages borrow that process's lock without releasing the enclosing lease.
  Each preparation worker captures the baseline source inputs once. Guest staging,
  baseline verification and app-snapshot acquisition use that same capture.
  Before a test attempt or standalone app-snapshot preparation, the worker
  checks the selected baseline under its VM reservation. When the read-only
  probe confirms stale preparation or missing enabled Snap capability, the
  worker runs the maintained auto-mode route before proceeding. The
  [Snap health setting](../../tests/integration/Environment.md#reusable-preparation-ownership)
  also controls Snap updates, fixture preparation and test dispatch. Test attempts use the prepared baseline.
  Baseline preparation and E2E require the literal `TEST_ACCOUNT_PASSWORD` in the
  host user's private `~/.onpc-config/.envrc`; E2E never changes passwords.
