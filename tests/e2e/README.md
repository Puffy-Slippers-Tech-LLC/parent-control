# E2E inventory and runner contract

## Functional GUI acceptance

Apply the [UI mandate](../../docs/Mandates/UI-Automation-Mandate.MD) before
choosing an input route. Use the
[Application UI API](../../docs/TestAutomation/Application-UI-API.md) for tested
product controls and qualified provider input for graphical authentication.
Supporting Shell/GDM, package, file, account, clock,
network and lifecycle work belongs in shared command/shortcut helpers.

Follow [functional validation](../../docs/TestAutomation/E2E-Building-Blocks.md#functional-validation)
for all new and migrated customer cases. Cosmetic defects (including alignment,
size, color, font, resolution and scale changes) pass while the customer can
complete the action and obtain its expected result. Resolve repository-owned
targets by scoped Application UI API IDs and external targets through qualified
provider adapters; names/roles/states verify meaning afterward. Use canonical
setters, ordinary actions and fresh independent results. Fail wrong targets/results and unavailable
required information. Keep backend probes out of customer acceptance.

Customer `JourneyPlan` stages accept only `ui:`, `command:` or `system:`
observations. Image/geometry stages refuse when the plan is constructed, before
guest setup or input. The shared `matched_screens` reconciler retains its name
for compatibility but consumes ordered semantic results, never needle scores
or screenshot files. Optional recordings and diagnostic images supply no pass
and cannot substitute for a missing product observation. Authentication harness
recipient/capture safeguards remain under their separate contracts below.

Apply the mandate's
[result-oriented scope](../../docs/Mandates/UI-Automation-Mandate.MD#result-oriented-test-scope)
to both completed implementations and planned cases. Start with the customer's
goal and assert meaningful product outcomes. UI interactions are the means of
exercising the journey; isolated widget behavior belongs in UI tests. Use only
the actions needed to reach and independently observe the customer result,
without repeated dialog visits, unchanged readbacks or a sequence of popup,
focus, typing and dismissal assertions. Shared navigation and input-safety
guards remain where necessary. Preserve distinct policy transitions,
persistence, rejection and recovery; do not import a capability's qualification
matrix into each customer case.

Customer E2E does not test the desktop environment, fixture presentation or
runner UI. Native desktop launches use the system desktop-entry API; icon
extensions, icon selection and trust badges are incidental. Chinese setup
checks a usable locale for product defaults and authentication, not font tables
or Shell translations. E2E-001 is retired from ordinary E2E scheduling because
it exercises only product-free runner transport. Its stable ID and diagnostic
implementation remain; existing focused infrastructure safety tests retain
credential, selection/verdict and destructive-cleanup coverage.

The [documentation map](../../docs/TestAutomation/README.md) owns status terms;
the [UI mandate](../../docs/Mandates/UI-Automation-Mandate.MD) owns selector policy,
including the external-provider exception. Retained ready bindings do not prove
current provider qualification. Legacy pixel routes described below are migration
references, not executable exemptions. `ui:` stages retain public observations
as screen evidence; worker markers alone cannot pass.

The host [automation facade](../support/automation.py) and installed
[observer](accessible_ui.py) share [application_ui.py](../support/application_ui.py)
for product endpoint binding, scoped inventory, canonical values and operation
dispatch. The same product `UIClient` pins each application's unique owner/PID;
normal operations specify the current surface and reconstruct the client
deliberately after restart. Reads/actions retain current ownership, logical
visibility, sensitivity, modal and uncertain-input guards. Dialog discovery,
selector values, editor operations and normal close requests use this route
without keyboard, popup or AT-SPI product input. Cases retain their independent
saved-policy, draft, validation and session-result assertions.

External provider surfaces use [public_atspi.py](public_atspi.py) on the public
accessibility D-Bus. Their snapshot reuse ends before input, retry, client reset
or the outer operation's return; partial trees never seed observations.
Each provider traversal requests fresh bulk structural facts with `Cache.GetItems`;
unsupported or legacy caches use live queries. Provider children use counted
live enumeration: GTK can retain a hidden cache object at the same index as an
unrealized replacement, or report zero children before a popup's controls enter
the cache. The desktop registry supplies its full application list in one call.
The reader checks that list against current unique owners on the same bus, so
a stale registration for a departed provider cannot interrupt the scan. If an
enumerated top-level app loses its unique owner during traversal, discard that
read and reacquire the desktop once. Failed reads of live or embedded providers
still make the observation incomplete.
Fresh identity and child queries for up to 32 already discovered nodes are
pipelined through Gio's public asynchronous D-Bus API, with at most 64 calls
outstanding. A private main context drains the replies without dispatching
application callbacks. Read-only calls and batches use the enclosing observation
deadline when available, including the time spent obtaining the bus address.
Breadth-first discovery batches independent branches;
the consumer's traversal order stays unchanged. The same exclusion predicate gates both
batched and ordinary child reads; password and protected text descendants are
never prefetched. Incomplete counts, null/duplicate children and read failures
still refuse. Batched identities expire with the traversal; text, ownership and
input states remain live. Input invalidates
even a suspended bulk traversal; nested scopes cannot restore invalidated facts.
Node wrappers have weak lifetime tracking so closed controls do not accumulate.
Named bus references are resolved to their current unique owner before object
identity or duplicate checks. Embedded WebKit cache records may name the owning
GTK application on a different bus; the reader independently confirms that
reference with `Accessible.GetApplication`. Foreign object records and mismatched
application references still refuse. A traversal interrupted by input or reset
cannot publish a mixture of facts from before and after that boundary. Host
fixtures close their private reader connection at teardown.
Passing an existing public-bus facade to another reader preserves that facade
and its node identities; it must not create a second connection when a scoped
node is shared between the host and installed-reader interfaces.

Native fixture Close resolves the button on the same owned window and snapshot
used to check prompts and verify the submitted draft. The worker invokes that
button once, and the following journey step independently observes closure.

An empty provider tree after a desktop/greeter handoff can come from a closed
accessibility-bus connection. Inspect the existing query error and connection
lifetime before changing readiness waits. `PublicAtspi.call` discards a closed
connection and its cached identities, then raises the original error; only the
next bounded read may reconnect. Never replay input. Maintenance greeter reads now use
the same `UiObservations` reader without source-rewriting trace instrumentation;
normal query notes, operation timings and retained command errors remain.

Journey UI observations also carry the kernel boot digest on the same guarded
transport call. The guest checks continuity before connecting to the UI or
delivering input; the controller validates the returned proof before its durable
acknowledgement. System/command stages retain their separate boot observation.

Each installed observer retains one `ui-operation-timing` record in its existing
private command stderr. It reports the guest monotonic start, operation duration,
reader traversal time/count, node count and up to 64 public action
dispatch offsets. It contains no observed UI text. These are diagnostics, not
acceptance: reader time excludes transport/controller work, and action timestamps
do not establish compositor presentation latency. Use the existing worker log
and recording to assess the gaps between visible customer actions; keep those
measurements separate from reader cost. Host callers can inject the same timing
callback without changing their input or result guards.

The shared request-form observer reads the complete tree and fetches external
labels on demand for prompt classification. The same observation supplies the
public form IDs, ownership and visibility checks. `kiosk-form-observation`
records the elapsed time and node count for this path.

### Shared system and account entry helpers

[`session_control.py`](session_control.py) owns fixed fixture lock, switch-user
and logout operations through the attempt's guarded SSH transport. It validates
the sole active local fixture session and owned user bus before input, submits
the selected command once, and independently reads the destination through logind.
Submission, post-submit logind scans and any native ScreenSaver read share one
monotonic deadline, with SSH time reserved beyond it for delivery. A destination
must be confirmed before that deadline to pass.
Switching locks first and invokes GDM's public API through the desktop user's
service manager; logout invokes `gnome-session-quit --logout --no-prompt`.
The `return-greeter` binding instead requires an already locked active fixture
session and invokes the same GDM API without another Lock or an unlock. It
rechecks that source before input and requires it retained and locked after the
transition. The caller observes any tested lock/denial before leaving it.
`child-enter-locked` enters the sole inactive locked child from the active
greeter with one public `loginctl activate` operation. It rechecks identity and
lock state before input and independently requires the same active locked
session afterward, preserving other desktops. It never authenticates, unlocks
or relocks. `child-retained-locked` independently reads a sanitized logind
session identity from GDM; the denial journey compares it before and after the
two restriction/return routes. Both bindings are qualified for configured-zero
Ubuntu/Fedora entry; see the [exact scope](../../docs/TestAutomation/E2E-Building-Blocks.md#retained-child-time-restriction-and-greeter-return-qualification).
`InstalledJourney` records these as `system:` stages. A subsequent GDM/app
observation supplies the required public result. No Quick Settings, confirmation
dialog or fallback after uncertain submission is involved.

For logout followed by fresh sign-in, reuse `session_control.sessions()` rather
than treating every listed logind record as a retained desktop. The reader
requires matching complete scans before excluding `State=closing` records:
the child has logged out even if GDM or another process keeps that record alive.
An `opening` session cannot authorize input or establish a ready greeter.
Inspect lifecycle `State` separately from foreground `Active` when diagnosing
these transitions; opening and closing records can have either active value.
Keep this interpretation in the shared reader, with fresh source/recipient
checks at input, rather than adding case-specific filters or longer waits for
the record to disappear.

After a successful `desktop` or `fresh-parent-desktop` observation and boot
continuity check, `InstalledJourney` automatically verifies the fixture Parent
for continuous application UI operations through `session_control`'s
`parent-continuous-activity` binding. This covers fresh, reopened and post-reboot
entry without a case-specific stage. The helper validates the active unlocked
Parent, drops privileges and independently reads that user's GNOME `idle-delay`
twice, requiring the zero value prepared by baseline. Application UI API actions do
not reset the hardware idle timer. The envelope records readiness before
acknowledging the desktop; stale configuration stops the attempt with baseline
refresh required. There is no runtime settings write. Child desktop idle/expiry
policy and explicit locking retain their scenario assertions. A case that needs
GNOME to become idle declares `child-idle-delay`, which sets a four-minute delay
on the child's own unlocked desktop. The attempt reset restores the baseline.

[`journey_blocks.py`](journey_blocks.py) and the shared `onpc_parent::sign_in` /
`onpc_gdm::enter_station` workers go straight to the intended account. Customer
entry never visits an unrelated account or exercises a keyring prompt first.
Unavoidable password input retains fresh recipient and capture guards. Harness
negative-recipient qualification is separate. The changed entry/session
compositions require live qualification before any new readiness claim.

## Customer scope and runtime transition — 2026-09-14

The [current customer contract](../../docs/TestAutomation/E2E-Building-Blocks.md)
requires real customer actions and visible observations only, across all app
surfaces. Internal product probes, transaction witnesses and induced backend
faults are outside customer acceptance. Completed unit/component/system and
harness tests remain unchanged. Mechanical package/system tests retain necessary
internal installation, migration, removal and recovery checks as separate
package/system qualification.

The runtime schema now permits customer families to omit backend and unrelated-
user assertions when those are not visible parts of the journey. E2E-003 and
E2E-030 have reconciled declarations. A customer family cannot become runnable while it
still declares backend product evidence. Other-user customer assertions remain
optional, but when present their assertion evidence must include a screen from
the real other-user surface. Source/package identity, secret protection, VM
ownership, safe evidence and cleanup remain mandatory harness evidence. Pending
legacy declarations are retained and reconciled with their first consumer; do
not fabricate backend fields, rewrite unrelated tests or build a replacement
evidence framework. Pending selectors still provide no customer coverage.

### Parent consumer composition limits

The [building-block guide](../../docs/TestAutomation/E2E-Building-Blocks.md) owns
the reusable APIs, composition recipe and lessons: installed setup and graphical
reattachment, recipient qualification, Parent navigation, durable acknowledgements,
phase timing and ordered screen
reconciliation. Start there when adding a customer scenario or repairing one of
these boundaries. The thin About worker is
[onpc_parent_about.pm](../integration/graphical_smoke/lib/onpc_parent_about.pm).

A customer family's `installed-digest-verified-product` prerequisite selects
verified package setup before its journey. Mechanical startup/fault assertions
remain separate. On each restored installed snapshot, setup refreshes the
digest-verified helper payload before acknowledging customer input. The package,
helpers and selected-input document must match the current attempt's bootstrap
marker even when the snapshot was created by an earlier run; refreshing this
payload does not reinstall the product or reboot the guest. Offline bootstrap
first moves any old payload to a run-specific sibling directory, preserving it
for diagnosis while keeping removed helpers and cached modules out of the new
input tree. New and changed files come from the full current manifest.
E2E-003/existing-and-new uses a durable controller action to
create one eligible local account only after the existing child is visible.
E2E-003/none uses a bounded action after the administrator finds the launchable
Parent result through normal app search
but before Parent launches to make the two canonical child fixtures ineligible.
It requires that exact eligible set before any mutation, refusing missing,
substituted or additional standard accounts while leaving the package request station
unchanged; outer baseline restoration owns reversal. Its customer uses the
shared direct GDM entry and two fresh intended-recipient checks before secret
input. Wrong-account visits are isolated harness safety checks. Enter launches Parent only after fixture preparation
is durably recorded. `ui:parent-empty` independently requires the showing empty
explanation and the child picker's `(None)` placeholder; appearance, resolution
and scale do not gate acceptance. Fixture role/collision checks are setup
evidence; only the public UI supplies customer assertions. No time policy is
changed or child-session enforcement claimed. The existing qualification's review
mode acquires only nonsecret observations and never awards coverage or bypasses
mandatory input matches.

## Current implementation inventory

Host-only regressions reuse the [shared support library](../support/README.md)
for evidence, provenance, recording, credentials and private metadata fixtures.
Those synthetic fixtures are separate from the live helpers described below.

The shared worker has guarded live evidence for graphical input, fixture
credentials, asset transfer, GDM authentication and a real serial command.
Standalone qualification reports retain their diagnostic scope. Public ready
Python callbacks use the same worker through `ScenarioRecorder`, the existing
lease bridge and the `EvidenceContract` gate. Listing and pending-case refusal
remain host-safe; a listing is never an execution pass.

## Inspect scope on the host

### Optional live viewing

Open **ONPC: Watch** in VS Code to observe registered test VMs during E2E or
other VM work. Tests remain headless: the runner never opens the tab.
Select an individual VM or the All grid. Hidden tabs stop requesting frames;
closing the tab leaves tests running. Run Status follows related worktrees,
and each VM view includes progress and filtered command output. The reader
resumes when displays return after shutdown, restoration or cleanup.
See the [extension guide](../../vscode/onpc-watch/README.md) for setup and controls.

The same viewer follows guarded VM experiments and integration qualifications:
the existing display collector supplies the guest screen, and the command pane
shows SSH activity independently of a scenario recorder. Public UI observations
announce their fixed operation and result; validated kiosk diagnostic phases
stream into that pane even if the observation later times out. Observer source,
stdin and raw private replies remain hidden. New experiments must reuse these
channels rather than add another viewer or terminal connection.

Display attachment belongs to `system_runner.Lease.start`, so system tests,
app-snapshot setup, graphical qualifications and maintenance all receive it
automatically. Callers must not attach a second collector. Maintenance hands the
same collector/watchdog to a keeper when `test-vm start` returns. It retains no
VM lease or input channel and checks the exact domain instance and configuration
through read-only libvirt calls. It exits on shutdown or identity change, so
separate reboot/input/status commands and a viewer opened between commands see
the same running guest. All display attachments share a configuration fingerprint
that excludes only the numeric
[`currentMemory` runtime allocation](https://libvirt.org/formatdomain.html#memory-allocation),
which changes during boot; memory configuration, devices, disks and ownership
remain checked. Explicit baseline preparation installs the same private
D-Bus endpoint and uses the shared display adapter for its preparation boot;
ordinary tests never rebuild the baseline for observation.

Every operation publishes nonsecret intention **before** work through
[`watch_activity.operation` / `observed`](../integration/watch_activity.py).
The shared command runner supplies a guarded command label for otherwise unnamed
work. Explicit scopes retain useful intent during internal ownership probes and
blocking waits, and nested scopes restore their parent's label even on failure.
Explicit intent takes precedence over generic commands from child publishers
and remains visible when an older parent scope resumes. Completed event messages
remain in the transcript without posing as a currently running operation.
The footer renders this intent and elapsed time without requiring an E2E recorder;
between operations on a running VM it says that it is waiting for the next one.
Each controller/transport publishes independently through the same authenticated
transcript protocol. The viewer merges their bounded output, so subprocesses and
concurrent readers cannot overwrite another publisher's registration. Private
programs, stdin, credentials and binary/private replies keep the existing filters.
The [VM mandate](../../docs/Mandates/VM-Mandate.MD) applies to every
future consumer, including experiments written during development.

The title is `[current/total] [ID]: Title`, using the selected invocation's case
count (including the case in progress), numeric coverage ID and inventory title.
The top reserves three lines for the current inventory step description; the
bottom reserves one line for the operation about to run. Long text is ellipsized.
System tests use the same progress feed: the title shows the permanent system
case ID and selected execution count, and the top describes the current check
and lifecycle phase. Prerequisites and repeated lifecycle phases each count as
an execution. Descriptions come from the host registry, never raw guest output;
completion or transport interruption replaces the running description with
result collection/cleanup status.
Recorder phase changes clear the previous operation, and disconnected feeds
clear the previous case. Progress is optional display metadata, never acceptance
evidence. Case/step messages are also logged by the recorder, and fixed worker
operation messages remain in the private worker log.

The window is output only. Mouse, keyboard, scrolling, clipboard and window
resizing have no route into the guest, including while the pointer is over the
window. You can continue working on the host. The guest cursor is drawn from
display updates; existing automated pointer jumps and hidden cursors remain
visible as those actions actually happen. Serial-console and SSH setup work
does not become a graphical interaction merely because the viewer is open.

The runner retains its private VNC connection. A separate, lease-owned collector
uses QEMU's public [D-Bus display listener](https://www.qemu.org/docs/master/interop/dbus-display.html)
through libvirt's public graphics FD API, with no host display listener and GL
disabled. It attaches before test input begins and remains attached regardless
of viewer activity. Viewers receive only a sealed, read-only memory copy through
an invoking-user-authenticated local socket under `/run/onpc-e2e-watch`; they
never receive a QEMU/libvirt connection. There is no input or frame-request
protocol. A slow reader cannot build a frame queue or block the writer. The
collector does not advertise GPU/shared-map acknowledgement extensions.

The feed coalesces updates at approximately 30 Hz, with a fixed 2048×2048 pixel
limit and 256×256 cursor limit. Unsupported frames disable viewing. A separate
watchdog revokes a stalled collector's own sockets after three seconds and reaps
only its pinned process. Initial attachment has a five-second deadline. Feed
failure disables viewing for that attempt; it does not fail the scenario or
automatically retry a QEMU attachment during input. The window remains open for
the next attempt. These are bounded failure paths, not a claim of zero CPU,
memory or scheduling overhead: the collector runs even with no open viewer,
and drawing consumes additional resources while viewing.

Host dependencies come from full `./setup.sh`, including
`qemu-system-modules-opengl` (the package containing `ui-dbus.so`), Python GI and
GTK4. Refresh test tools/rules through `./setup.sh --test-tools-only`.
This is development test infrastructure with package-update activation `none`;
it installs no product service, changes no guest saved data and requires no host
session renewal. Direct virt-manager/VNC viewing is outside this contract: its
connection and input behavior do not enforce these boundaries.

Qualification uses `tools/run-tests system --vm NAME check_e2e_watch` for repeated
client connections, premature closes, rejected input and collector stalls while
the automation VNC endpoint remains responsive. It also starts a lease without
an E2E recorder, hands off the maintenance collector, checks live screen/SSH and
footer intent through repeated reader connections, and verifies keeper shutdown.
The same check covers the system-test SPICE display through the shared collector.
The [test scope mandate](../../docs/Mandates/Test-Scope-Mandate.md) excludes
spectator-window UI tests. Core collector, credential, recording and cleanup
checks remain direct infrastructure coverage; product journeys do not require
a separate viewer acceptance run. Per-run results remain in runner artifacts.

### Listing and execution

Run `tools/generate_test_coverage.sh` to completely regenerate
[Test-Coverage.md](../../docs/Test-Coverage.md) from local test collection and
the runtime inventory. No Codex, network service or VM is needed; use the
development dependencies installed by `./setup.sh`.

Each documented number is one exact variant's persistent `coverage_id`:
`tools/run-tests e2e --list --id '1'` inspects it, and
`tools/run-tests e2e --id '1'` executes it with automatically prepared verified
package artifacts. Pending
cases still refuse execution. `--id 1,3,4` selects a comma-separated list of
one or more numeric IDs. Empty entries, malformed IDs and unknown IDs refuse
the entire selection; repeated IDs run once. `--id`, `--scenario` and `--ready`
are mutually exclusive. Refresh installed dispatchers with
`./setup.sh --test-tools-only` to support multiple IDs.

`tools/run-tests e2e` runs every runnable E2E case and reports pending exclusions.
Cases declare a subcategory. The runner uses its VM tag to choose eligible
workers and schedules each selected case once per admitted VM family. Scenario
environment labels distinguish Fedora KDE (`fedora-kde`) from Fedora Workstation
(`fedora`). Fedora KDE runs only cases with a ready KDE binding. Explicit
selections that include an unbound case are refused. Both Fedora editions use
the same release RPM and Fedora fixtures.
To narrow coverage to a release family, pass a selector such as `--vm f45`.

On Ubuntu and Kubuntu, `e2e` and `e2e-general` include
[system case 323](../integration/README.md#firefox-at-desktop-entry) with
`category: installed-system` in the listing. Use `--id 323` to select it alone.
The VM queue runs its existing installed check once and records its result under
`system`. Its real sign-in and app closure are engineering evidence, not customer
acceptance credit. Focused scenario
selections, GNOME Classic and `e2e-heavy` keep their own scope.

Execution without `--artifacts`
prepares the required package artifacts automatically, reusing matching verified
inputs or building on a miss; an explicit artifact directory uses the supplied
verified inputs. The guarded dispatcher's mandatory cleanup-safety qualification
still applies, with content-qualified reuse as described below. Explicit pending IDs refuse rather
than silently narrowing the requested list.

From the checkout, these commands only read declarations and print JSON. They
need no root, package artifacts, installed product, graphical tools or VM:

```sh
tools/run-tests e2e --list
tools/run-tests e2e --list --ready
tools/run-tests e2e --list --scenario E2E-023
tools/run-tests e2e --list --scenario E2E-023/fullscreen
make check-e2e LIST=1 SCENARIO=E2E-023/fullscreen
```

An omitted selector lists every category, family and variant, including pending
work. An exact family selects all its variants. An exact `E2E-NNN/variant`
selects one case and is partial, even if the family currently has one variant.
Any explicit selection is partial relative to the full inventory. Empty,
unknown, wildcard, prefix and comma-separated selectors fail with exit 2.
The lower-level `inventory.py --require-runnable` command also refuses any
selection containing a pending variant; it still only lists and never executes
anything. Pending cases are never silently filtered to obtain a successful selection.

`--ready` explicitly selects every ready variant, in inventory order, and cannot
be combined with `--scenario`. Its JSON reports `ready_only: true`, partial
scope and every omitted ID in `excluded_pending_cases`; `pending_cases` describes
the selected cases only. A list operation may report an empty ready selection;
execution refuses it before artifacts, privileges or VM access. Newly registered
ready cases are discovered automatically on the next invocation. The current
ready set is reported by `tools/run-tests e2e --list --ready`; external-provider
qualification gaps do not imply that the set is empty.

An explicit selector containing a pending variant fails with `selection:pending`
before artifact access, privilege checks, cleanup tests, worker imports or VM
operations. Omitting the selector lists the entire inventory in listing mode
and executes all ready cases in execution mode.
`LIST=1` rejects artifact arguments; other nonempty `LIST` values and
all nonempty `VM_IMAGE` values fail. Make forwards selector values through the
environment, so they cannot become recipe shell commands.

Both the unprivileged category launcher and installed dispatcher invoke the
same `runner.preflight`; refresh the latter with `./setup.sh --test-tools-only`
after dispatcher changes. Development activation is `none` (next invocation),
with no product or saved-data changes. Missing/unsafe inventory inputs fail
closed. A fully ready selection requires existing safe artifacts and Python
controller callbacks. The other 153 cases still refuse as pending.
There is no bypass, checkpoint or resume option. Listing
success is declaration inspection, never an E2E pass.

The JSON includes canonical case IDs, owner, status/reason, parameters,
environment, prerequisites, duration bound, ordered phases, assertions,
expected evidence and the SHA-256 of the exact inventory bytes read. This digest
identifies the declaration only. `provenance.VerifiedInputs` separately identifies
current source, requirement mappings, staged packages/assets and the verified
baseline's guest preparation. Execution dispatch must use that capture.

### Reusable startup preparation

Automatic preparation, `tools/run-tests artifacts prepare` and VM app-snapshot
preparation (`tools/newvm`, `tools/prepare-vm`, `tools/prepare-appsnapshot`) use
[the startup cache](../../tools/e2e_startup_cache.py), with separate package and
fixture keys owned by [build inputs](../../tools/artifact_inputs.py).
Product bytes/modes and package revision/build metadata invalidate the package;
the explicit fixture sources and copied Python/GTK runtime invalidate fixtures.
Both include their builder modules and only those modules' bytecode, interpreter
and standard-library bytes, relevant tools and installed Debian dependency
closures (including virtual providers). Package builds also include Essential
packages. A pending package transaction refuses preparation.
On the native Ubuntu 26.04 build host, packages built with Podman (Fedora RPM
and other Ubuntu DEB targets) also use this cache. Each build target has its own
receipt and lock, so VMs of one target prepared in parallel build its package
once. The container key also includes the Podman binary, exact builder image ID,
and that format's builder sources. Preparation uses the selected image by ID
throughout. A tag update changes the image selected by the next preparation.
Native and mock-backed RPM packages use the ordinary fresh builder and can
still reuse a verified fixture tree.
Cleanup code, retention code, scenario/test edits, fixture prose, unrelated
`tools/` bytecode, desktop settings, boot identity, installed test helpers and
unrelated installed packages do not invalidate artifacts. Build processes use
fixed locale/PATH and a private home; the coordinator and fixture builder disable
Python site initialization. Actual build code, required dependencies and copied
runtime resources still invalidate the affected component.

A package-only change reuses fixtures; a fixture-only change reuses the package.
Every hit hashes the complete stored
payload, including manifests and volatile Flatpak containers, checks its metadata,
copies it into the current run's private allocation and verifies that copy.
Inputs are captured again before publishing the result. Concurrent changes refuse
the preparation. When the retained bundle is missing or altered, its package is
rebuilt and a separate verified fixture copy can still be reused. That fixture
receipt also serves automatic upgrade and activation inputs with matching
fixture sources and host build inputs.
The log identifies each reused/rebuilt component, changed input groups and lookup
time. A post-build input refusal retains the changed groups' before/after values
and expected/actual manifest metadata in the launcher log, while leaving the
cache receipt invalid. Explicit `artifacts build` and reproducibility builds remain fresh.

Cleanup is serial operational work before parallel test scheduling. Standalone
cleanup, UI/E2E startup and foreground/unattended dispatch never run prerequisite
regression suites or inspect their qualification cache. They retain live activity
locks, recorded resource identities, VM recovery, retention and evidence checks.
Idle cleanup should take seconds or less without producing fresh test fixtures
that would themselves need cleanup. Required VM restoration and owned child
settlement still finish in full. Cleanup regressions remain in explicit unit,
host and all selections; package preparation keeps its separate verified cache.

The private test storage cache atomically replaces one receipt per supported
artifact target and one safety receipt per checkout and user. The cache stores
only receipts. Every prepared bundle, including a failed preparation, is
registered with ordinary test retention. Old bundles rotate normally. A receipt
pointing at removed storage is a cache miss. Preparation requires an active
retention session.

Cache receipts are coordination evidence within the trusted development checkout,
not privileged authorization. Each attempt still checks current VM ownership,
leases, snapshot identity, credentials, scenario selection and staged artifacts.
Changing executable inputs, dependencies or the boot identity requires qualification
again. No VM state, cleanup action or customer acceptance result is cached.
Cold runs still build and qualify their inputs; subsequent edits rebuild only
affected artifact components and independently requalify cleanup. Cache lookup, artifact
copying/verification and the live VM preparation remain in the startup time.
Refresh the installed dispatcher with `./setup.sh --test-tools-only` to activate
shared qualification for foreground VM commands. No product update is required.

## Run E2E scenarios

Clean Ubuntu installed preparation uses the
[qualified native fixture boundary](../integration/README.md#ubuntu-installed-e2e-preparation)
after app-snapshot restore and credential binding, before scenario input.
Other targets, product-free envelopes and unqualified fixture profiles retain
their migration gates. Preparation proof supplies no customer-scenario credit.

Runs automatically retain human-readable WebM clips of the shared multi-VM
watch layout under the [recording contract](../README.md#vm-watch-recordings).
The visible watcher is optional; recordings do not replace scenario assertions
or private evidence validation.

`tools/run-tests e2e` prepares verified package/fixture inputs automatically,
using the [startup cache](#reusable-startup-preparation). Fixed qualifications
such as `check_e2e_parent_save` similarly prepare their managed named input when
absent. For explicit input preparation, use `tools/run-tests artifacts prepare`
and pass its printed directory with `--artifacts`. Use the
[managed allocation route](../../docs/Approval-Tools.md#category-coverage-and-future-additions)
for a qualification requiring a named input; do not create new bulk inputs in
legacy `/tmp` locations. These test-only changes activate on invocation.

```sh
# All currently implemented E2E variants:
tools/run-tests e2e

# Only the heavy E2E subcategory on Fedora 45:
tools/run-tests e2e-heavy --vm f45

# Only the installed Parent About/license customer journey:
tools/run-tests e2e --id '151'

# Only dynamic Parent child discovery and selection:
tools/run-tests e2e --id '3'

# Only Parent's no-eligible-children explanation:
tools/run-tests e2e --id '4'

# Only standard-user denial through the normal app grid:
tools/run-tests e2e --id '5'

# The VM suite, including automatic Classic coverage on prepared families:
tools/run-tests vm --vm 'f44,f45,u26'
```

Standalone `tools/prepare-appsnapshot --vm NAME --y --overwrite true` always
prepares an online snapshot. Automation and agent sessions include `--y` and
explicitly choose `--overwrite true` or `--overwrite false`. Manual work omits
`--y` to retain confirmation. Selection, enabled defaults and queue concurrency
follow the [VM mandate](../../docs/Mandates/VM-Mandate.MD#target-selection).
All VM, lease, ownership and validation checks still apply.
The pinned baseline's verified OS metadata selects the registered release's
build target and native package format, DEB/APT on Ubuntu or RPM/DNF on Fedora.
Preparation builds that target from frozen package sources. Fedora SSH bootstrap
restores SELinux labels, and verification requires enforcing SELinux, exact RPM
identity and file verification, configured broker and execution-policy boot gate.
This prepares a development VM. Customer acceptance requires a live result for
the selected release.
The current-package installation boundary selects DEB/APT or RPM/DNF from
verified guest metadata, uses the platform administrator group and public
package queries, and requires the real completion and final reboot notice.
RPM uses DNF's documented quiet mode, reads the exact verified package's
`%posttrans` output, and independently verifies the installed epoch/version/release
and architecture. The notice must be the final nonempty product-scriptlet line;
DNF's `>>> ` framing and later transaction messages follow the
[Fedora output contract](../../docs/Fedora-Packaging.md#fedora-lifecycle).
Live Fedora qualification remains a separate acceptance step. Genuine upgrades
use the historical v1.2 DEB or v1.3 RPM. The legacy sudo-rs terminal
qualification exercises the Ubuntu package route.

[Case 139](removal_journey.py) declares one current-package install → ordinary
remove → reinstall → installed purge action → fresh install history on both
platforms. [PackageLifecycleJourney](package_lifecycle.py) freezes those five
operations, requires adjacent submitted/result receipts and exact native package
identity before each transaction, and independently checks identity, personal
accounts/settings and boot/session continuity afterward. Removal and installation
retain their literal final reboot-notice assertions, using the product `%postun`
or `%posttrans` output on Fedora. Purge invokes the installed
`/usr/bin/oh-no-parent-control-purge --yes` action and requires its real accepted
outcome, removal notice and package absence. Uncertain input is retained and never
replayed. Five declared customer reboot transitions require every predecessor's
changed boot to have been independently observed.

`record_lifecycle_journey` binds that shared journey to the existing recorder;
case 139 supplies its finite public comparisons through
[`journey_checks`](journey_checks.py), alongside its operation history and native
fixture actions. No case-local journey subclass or worker input helper owns the
comparisons or repeated entries. The [support guide](../support/README.md#extend-without-hiding-the-scenario)
owns the reusable declaration/execution pairs and capture rules.

The case saves four minutes and a Hard Blocked rule, checks blocked execution
and shared request choices through the child UI, then obtains the qualified
75-second grant immediately before Parent's positive-grant read and removal.
After removal/reboot it authenticates both personal accounts and uses the
formerly blocked app. Reinstall reads retained policy/choices and zero grant
before editing, then saves five minutes and observes Allowed → Hard Blocked
before checking denial again. Reinstall after purge requires fresh public policy
and shared request defaults while allowing documented personal selector retention.
Runnable inventory registration establishes implementation availability; live
qualification on each supported platform is still required and is not inherited
from historical Ubuntu receipts.
Online preparation installs the app, reboots, verifies the new boot and captures
disk plus memory. A fresh matching online snapshot is restored without building
or booting, leaving a running isolated guest under the shared VM-maintenance
ownership record. `tools/test-vm --vm NAME stop` stops that recorded guest. Offline mode
keeps the installation, verification, shutdown and disk-only snapshot sequence.
Online snapshot creation disconnects the owned guest's live network interface
before saving memory. Host DHCP leases are not restored with guest memory.
The carrier-down interval is ten seconds, exceeding
[NetworkManager's default six-second grace](https://www.networkmanager.dev/docs/api/latest/NetworkManager.conf.html),
and runs once during preparation. Restoring that snapshot immediately reconnects
the interface, then uses the existing bounded DHCP and authenticated SSH checks.
Older snapshots remain usable but pay the disconnect interval on each restore
until rebuilt. Link changes
use libvirt's live device API, preserve persistent configuration and recheck
ownership before each update, including interruption cleanup.
The maintenance viewer tolerates carrier up/down changes while continuing to
bind the interface identity, network and other device configuration; libvirt's
runtime network-port UUID is excluded from the viewer's configuration digest.
Baseline preparation enables CPU migration and masks `invtsc`, which otherwise
prevents QEMU from saving memory. App-snapshot preparation does not patch CPU
configuration. Restoring a retained snapshot also restores that snapshot's saved
CPU settings.

Standalone preparation defaults to `--overwrite true`, which always rebuilds.
Unattended callers explicitly select the overwrite value. With `--overwrite false`,
reuse checks the current version under the guarded VM lock; an offline snapshot,
or an online snapshot older than 24 hours, forces replacement even with
`--overwrite false`. Age uses libvirt's host UTC `creationTime`; missing, future
or invalid online timestamps also require replacement. The standalone reuse
probe does not compare source freshness. Exactly 24 hours remains reusable.
If an installed attempt then refuses with `package contents changed`, the reuse
probe has not established package equivalence. After that attempt finishes
cleanup, refresh through `tools/prepare-appsnapshot --vm NAME --y --overwrite true`
and release its maintenance guest with `tools/test-vm --vm NAME stop` before
the next affected attempt. Preserve the content guard and the failed result;
this is preparation recovery, not evidence of a product behavior failure.

Suite preparation defaults to online `onpc-v[version]` snapshots and reuses one only when its
recorded package-content fingerprint, baseline identity and installation recipe
match. The fingerprint covers both data and control archives: file bytes, paths,
types, permissions, ownership, links, package metadata and maintainer scripts.
Archive timestamps, compression and member ordering are ignored. Rebuilding
identical contents with `make build` or committing already-built changes therefore
does not require reinstalling. Exact `.deb` SHA-256 checks still protect artifact
provenance and transfers; they are separate from installed-content equivalence.
RPM snapshots conservatively use the exact archive digest as their content
fingerprint; a changed RPM requires refreshing the snapshot.
Legacy snapshot metadata is upgraded without installation when its exact archive,
baseline and recipe hashes match. Otherwise a missing fingerprint cannot prove
equivalence and requires one refresh. Missing or changed snapshots are installed,
verified after reboot and captured once. Shared suite internals retain offline
preparation for disk-only consumers; its next boot activates the package.
`--overwrite true` still forces replacement. Refresh messages identify the changed
input. Content comparison reads the host package only and needs no guest boot.
Test code, helper logging and transferred fixtures do not trigger snapshot refresh;
their independently verified payload is refreshed before each attempt. Local
Python helper dependencies are discovered automatically from declared entry points
and frozen for the invocation. Each installed-app case restores that
snapshot without installing; package-lifecycle cases and product-free harness
checks use baseline according to the enforced
[case entry declarations](../../docs/TestAutomation/E2E-Building-Blocks.md#add-a-consumer).
A missing version snapshot at a restore boundary fails without reinstalling.
For online cases the off callback restores the clean baseline; worker startup
then resumes the saved memory instead of booting. Each attempt stages a fresh
SSH key, replaces the saved guest marker and stale test payload over guarded SSH,
corrects the resumed realtime clock, and verifies fixture credentials before
graphical input. A small root-private record in shared test state binds the saved
transport credentials to the exact snapshot XML and survives evidence rotation.
One record per pinned VM bounds this storage; preparing a different version
replaces it, so an older version without its matching credentials must refresh.
Offline cases retain their direct restore. Final cleanup restores the
clean baseline and preserves the version snapshot, including on case failure.
The invocation stops after the first failed attempt, including evidence or cleanup
failure, and retains the expected case list and pending exclusions in its report.
An interrupted online restore with no recorded instance ID refuses ordinary
resume and stop. After inspection and explicit authorization of the observed
instance, `tools/test-vm --vm NAME recover-online ID` validates the maintenance journal,
baseline, saved snapshot credential binding, live run tag and isolation before
restoring the baseline. A changed instance or missing proof refuses recovery.
Validation refusals before restoration leave an idle VM available and preserve
an existing maintenance owner's journal; recovery is required once restoration
has been requested.
After an installed snapshot boots, SSH readiness does not imply greeter readiness:
GDM waits for enforcement startup. Public greeter discovery waits up to 300 seconds
for exactly one active local graphical greeter, then retains the owned session-bus
and accessibility checks. Ambiguous identities and failed reads stop immediately.
The controller allows 390 seconds for that observation, within the shared attempt
deadline; no input is replayed or product probe substituted.
The current ready set comes from `tools/run-tests e2e --list --ready` and
`scenarios.json`, with totals in [generated coverage](../../docs/Test-Coverage.md);
do not maintain a second list here. Retained bindings do not
qualify their provider routes or certify a current installed pass. Implement
work in the [implementation workflow](#verify-edits).

E2E-004/app-grid composes the shared installed setup, standard-user login,
app-grid search and ordered screen evidence. The
[administrator-only launcher](../../docs/SystemDesign/Broker.md#accounts-and-roles)
is absent for standard users: case 5 uses public accessibility to read the full
product query, and independently requires no Parent
launcher or management window over a bounded interval of fresh complete reads.
The `ui:standard-*` checkpoints connect only to the canonical other-child
desktop's owned session bus. Missing/stale UI cannot prove absence; cosmetics
do not gate acceptance. The shared functional GDM gate selects the intended account directly and
independently verifies its empty masked field and focus twice through ordered
standard-specific checkpoints before secret input. Wrong-recipient rejection
belongs to separate harness safety qualification. Search uses its qualified
Shell provider adapter; prepared keyring handling remains separate harness work.
Prefer direct public actions
and observed focus/results; geometry is permitted only within an explicitly
qualified external adapter when the mandate's conditions are met. The current
shared prompt middleware refuses prompts without cancelling keyring dialogs.
Unrelated search suggestions, their wording and their order do not gate the
product's launcher exclusion. The shared helper enters the whole query once;
first-character and split-query exercises belong to historical qualification.
Unknown prompts, uncertain input and replay refuse.
Legacy needles and their refusal regressions confer no input authorization.
Do not press Enter on an unrelated suggestion. No time policy is changed or
enforcement claimed.
Its stale private grant/policy and
other-user-state witnesses are outside customer scope; existing authorization
and isolation regressions retain those obligations. This declaration correction
earns no executed coverage. Case 5 now continues from search unavailability to
direct command denial in the same standard-user session. Case 6 keeps its stable
`terminal` variant ID as a nonexecutable historical selector pointing to case 5.
The combined `parent_access.PLAN` / `onpc_parent_access::run` reuses PARENT01
(`onpc_parent::launch`) to invoke the installed
`oh-no-parent-control-parent` command directly as the standard desktop user,
observes the specific administrator-access denial and absence of management
controls, then dismisses the denial normally. Search and direct denial retain
separate assertions. The shared command launcher closes Overview before input.
Ordinary Parent feature cases, including About, use this same block with the
management-window expectation. Only explicit app-grid discovery cases use
search and open, under the [launch mandate](../../docs/Mandates/UI-Automation-Mandate.MD).
Case 151 reads the installed product's About
information through the Application UI API and returns to unchanged
child/settings. It requires no external license viewer. Other entry
bindings and provider workflows retain their catalogue qualification limits.
E2E-042/command-help is implemented by `command_help.PLAN` and
`onpc_command_help::run`: as the administrator it reads bounded stdout from
both installed `--help` commands and both manuals through the guarded VM SSH
transport. Each command independently validates its own bounded output. One
final desktop observation completes the case; no per-command desktop roundtrip
or Terminal is needed. Changed compositions require their own affected live
qualification.
The public `tools/run-tests e2e` route selects the ready set; a ready-suite pass
is partial coverage while variants remain pending.

`make test-all VM=NAME` and `make test-all-verify VM=NAME` both discover every ready E2E variant
through the same selector, after required host/package and installed-system
prerequisites. No Makefile entry is needed for a newly ready scenario. Both stop
the VM sequence on a failed installed-system/E2E attempt. All VM entry points use
metadata-only verification. `test-all-verify` is a compatibility alias.
Ownership, provenance, evidence and cleanup checks remain active. These
aggregates also run the other established suites; use the commands above for
E2E-only execution.

### GNOME Classic coverage

`tools/run-tests` also runs selected cases 22 and 30 in GNOME Classic on VM
families whose baseline preparation includes it. `tools/fix-tests vm --vm
f44,f45,u26` uses the same queue. Case 30 exercises the panel request, approval,
and countdown. Case 22 exercises natural lock, retained recovery, and fresh
sign-in denial. The supplemental run reuses both cases and has its own resume
checkpoint and repair results. Targeted E2E runs add only the Classic cases
in their selection. The runner identifies capable families from the baseline's
guest dependency inventory, so new releases use the same cases.

Fedora Workstation baseline preparation supplies `gnome-classic-session`. Fedora
KDE does not participate in Classic coverage. The Classic run
requires the Classic Wayland session entry before it sets the fixture child's
session through AccountsService on the owned attempt. It verifies
the active Wayland session and Classic Shell units before acknowledging the
child desktop and compares the live session identity after recovery. The normal
attempt reset restores routing. The action trace and report record the verified
session. Use the standard guarded login, request and approval routes. The panel
API verifies functional activation and logical visibility. During initial live
qualification, also check that the control is reachable on the actual Classic
panel on each release. Classic live qualification is pending.

## Maintain declarations

Keep each variant's positive integer `coverage_id` unchanged across edits,
reordering and readiness changes. Allocate new numbers above the highest ever
assigned; never reuse retired IDs. Regenerate
[Test-Coverage.md](../../docs/Test-Coverage.md) after changing tests or scenario
titles, steps, variants or readiness. Edit the source inventory, not that document.

The [customer recipes](../../docs/TestAutomation/E2E-Scenario-Recipes.md) bind
all customer steps to public actions, finite matrices and independent setup.
The inventory has 197 cases: 196 customer cases and one harness case. Retired
E2E IDs 140–150 remain engineering system-test obligations outside this UI
inventory. Displaced backend assertions remain under the [engineering
reconciliation](../../docs/TestAutomation/E2E-Building-Blocks.md#inventory-reconciliation).

The retired E2E-001 diagnostic implementation reuses the serial worker and
records nine acknowledgments before the next guest action: readiness, initial
GDM, selected empty prompt, Escape return, serial password boundary,
authenticated serial session, command output, logout, and graphical return.
The fixed `boot` observation independently hashes the actual kernel boot
identity; all nine must agree. No session identity is fabricated.

E2E-001 retains its stable `step-1`/`step-2`/`step-3` IDs for graphical
readiness, serial interaction and final graphical evidence. Each observation
gets a durable recorder checkpoint even when several belong to one step.
After worker shutdown, the final step reconciles the ordered public UI
checkpoints, real command result and logout before the fresh graphical return.
Worker markers alone cannot pass, and an initial account-list observation cannot
prove the final return. Pixel matches supply no readiness or acceptance result.
Raw captures, terminal output and arbitrary module fields stay private;
post-password capture remains sealed.

This retained qualification is harness coverage, with no product requirement IDs
or customer acceptance claim. Host/source/baseline preservation and held-lease
terminal evidence remain the existing controller's responsibility. Test-tool
activation is `none` (next invocation); no setup or product data change is needed.
Before a scenario recorder exists, the invocation retains reviewed, fixed
provenance refusal codes and `baseline:preparation-outdated` through cleanup.
Unknown exception text is never exported and produces `execution:attempt-failed`;
bounded `failure_location` entries retain only existing checkout Python file
paths and line numbers, never source text, locals or exception messages.
A later cleanup failure cannot replace the first refusal. Checkout edits do
not invalidate an attempt. Diagnostic regressions use existing private recorder
fixtures and in-memory exceptions; the compatible unit and cleanup scheduler
classifications remain valid without new shared resources or build demand.
Before lease acquisition, the controller fsyncs a private
`input/selected-inputs.json` containing the source preflight identity, inventory
identity and exact case. The shared SSH bootstrap binds its guest observation
marker to that document's digest. This preparation input is required even for
a product-free case; `VerifiedInputs` still independently verifies the full
staged-package/baseline contract under the lease.

The shared bootstrap now requires the
[schema-2 prepared guest tools](../integration/Environment.md), with an
independent read-only key/marker verification after the offline edit. It no
longer installs OpenSSH at each attempt. This preparation change has host-safe
coverage; live SSH/graphical qualification on the new baseline remains pending.
Older runtime evidence retains its original baseline and source identity.

Schema version 1 has common family declarations inherited by each explicit
variant. Every variant has a stable ID and one canonical owner from the
family's related tasks. There is no runtime Cartesian expansion or duplicate
execution for related owners. Dimensions enumerate required values;
`full_combinations` names interacting groups whose entire product must appear
in explicit variants. Validation rejects missing values, missing combinations
and duplicate combinations. Independent sequential boundary checks belong in
the ordered steps and the matrix rationale. Owning tasks must audit and expand
this starting matrix before acceptance; declared matrix closure is not proof
that every product requirement or transition has been enumerated.

`pending` requires a reason and a null executable. `ready` requires no pending
reason or requirement gap and an existing `tests/e2e/*.py` or `*.pm` reference
(including subdirectories) plus its unique executable test ID. Validation never
imports or runs those files. Ready means registered for execution, **not passed**;
the controller reconciles actual scheduling and completed results
with the selected identities. References cannot traverse outside `tests/e2e`,
including through a symlink.

Each attempt has distinct setup, start, ordered steps, end and cleanup phases.
Provisioning belongs only in setup and the outer reset only in cleanup.
Customer steps use `ui` when any branch performs input or navigation, including
steps that also read results. This metadata label does not mandate GUI input:
supporting system actions always use shared shortcuts, SSH or commands, and a
mixed customer step may compose those helpers. Reserve `observe` for wholly read-only steps and
`wait` for real waits. Fault and
controlled-environment operations require the matching category and a declared
intervention with actor, step and expected evidence. Every family declares
visible assertions tied to actual journey steps. Runner, fault and environment
qualification also retains backend and other-user assertions. Customer families
may declare an other-user assertion only for an observed customer surface; its
evidence includes the corresponding screen. Pending legacy customer families
may retain backend fields until their first consumer, but the inventory refuses
to make such a family runnable. These typed declarations are not a sandbox for
test code: the launcher must enforce lifecycle, secret and observation boundaries.

## Minimum evidence declaration, version 1

The inventory pins required run and step field names. `evidence.py` now checks
runtime payloads against these declarations and `private_artifacts.py` verifies
collected copies. The former E2E-034 and E2E-001 transport qualifications provide
no customer coverage and are excluded from ordinary E2E scheduling.

| Fields | Required meaning for the collector |
| --- | --- |
| `run_id`, `scenario_id`, `variant_id` | One independent attempt and its exact selected identity; reruns have new attempt IDs. |
| `source_sha256`, `inventory_sha256`, `package_sha256`, `assets_sha256`, `environment_id`, `baseline_sha256` | Current input provenance. A smoke without package assets records an explicit null package identity, never an invented package digest. Transferred package bytes have their real digest even when not installed. |
| `started_at`, `ended_at`, `steps` | Actual attempt boundaries and ordered step records, including failure/interruption. |
| `artifacts` | Collected, validated private artifact references with content digests and redaction status; never credentials or arbitrary raw worker output. |
| `outcomes`, `first_failure`, `cleanup` | Separate product, infrastructure, collection and cleanup outcomes; preserve the first failure and record lease/host/baseline restoration. A passing diagnostic retry cannot replace it. |
| Step `step_id`, `phase`, `operation`, `outcome`, `monotonic_seconds` | Actual execution order, declared operation and bounded measured timing. |
| Step `boot_id`, `session_ids`, `assertion_ids`, `artifact_ids` | Real continuity, using safe identity aliases in exported evidence, and links to executed assertions and collected evidence. |

Expected evidence always includes action trace, screen, continuity, input
provenance, split outcomes and cleanup. Backend and other-user evidence is
required exactly when that assertion kind is declared; runnable customer
families cannot declare backend evidence, and customer other-user assertions
also require screen evidence. Declared faults require intervention evidence,
and external-delivery scenarios require delivery evidence. Missing, extra,
duplicate, skipped, failed or stale required results, unsafe artifacts and
failed cleanup prevent a runtime pass. Future evidence adapters extend this minimum contract
and connects evidence across all layers.

## Runtime gate and private collector

The guarded controller constructs `EvidenceContract` before executing a selection,
with a fresh `run_id`, the inventory path, selector and independently verified
input identities. Construction refuses pending cases and uses the controller's
already-resolved plan when supplied; later inventory edits do not replace it.
The contract freezes the plan and inputs; it never obtains expected provenance
from worker results. The source identity covers requirement mappings, test code
and uncommitted changes through `provenance.VerifiedInputs`. The execution
controller must check staged artifacts and baseline after execution. A null package digest is allowed
only when every selected case is a product-free runner smoke.

`validate(records, collector)` accepts one record per selected case in selection
order. Version 1 extends the minimum run fields with `schema_version`, exact
`executable` identity, executed `assertions`, and ordered `failures`. Each assertion
has `assertion_id`, `step_id`, `kind`, `outcome` and nonempty `artifact_ids`.
Visible/backend/other-user assertions require their corresponding evidence kind
on the declared step. Every artifact must be linked from a step, every declared
evidence kind must be present, and the records must exactly match the collector's
manifest. The collector rechecks permissions, directory identity and copy digests
at the gate. Unknown fields are refused, rather than silently discarded.

Step `monotonic_seconds` is elapsed time from the case's setup start, in
nondecreasing order, bounded by its declared duration and actual UTC boundaries
(one second of timestamp rounding tolerance). `boot-N` and `session-N` are
run-local continuity aliases; the controller maintains their mapping privately.
Recording an alias is not proof of a reboot or other-user isolation: the owning
assertion scripts must establish those facts. Customer operations must match the
inventory's exact phase and operation, including the sole outer cleanup reset.

The controller calls `record_failure(case_id, category, code, ...)` immediately
on observing a failure, using fixed safe codes, and obtains result fields from
`failure_state(case_id)`. Its append-only ledger prevents a worker payload from
removing or replacing the first failure. Product, infrastructure, collection
and cleanup remain independent outcomes. Any nonpassing outcome or step/assertion,
recorded failure, or incomplete cleanup refuses acceptance. Cleanup requires
`lease_phase=complete` plus true `owned_processes_stopped`, `vm_off`,
`baseline_restored`, `host_preserved` and `source_preserved` fields. The last field
records that the runner preserved the checkout; it does not prohibit concurrent edits.

`PrivateCollector(run_id=..., secrets=[...])` creates a new private
`/tmp/onpc-e2e-evidence-*` directory. Keep it open through validation. Register
all fixture secrets before capture. `add` accepts reviewed bytes; `copy` accepts
one filename in a private source directory. Both require `reviewed=True` from
the trusted controller. This flag attests prior producer review, **not automatic
redaction**. The collector does not OCR images, discover unknown PII, or establish
that screenshots are safe. Producers must exclude authentication captures, raw
worker vars/logs, account names and other PII before collection. Secret scanning
(literal, JSON/URL/base64 and UTF-16 representations) is defense in depth.
The worker integration exercises these boundaries; The canonical smoke exports only capture
metadata, with no new pixel/needle acceptance claim.

Files are bounded to 16 MiB, copied as 0600 into 0700 storage, and identified
by digest, size, kind, run and redaction policy. No path traversal, symlink,
hardlink, FIFO/device, public permission, recursive copy or overwrite is allowed.
Source logs are never modified. Changed files and unregistered directory entries
refuse acceptance. `save_report` retains a controller's redacted structured
diagnostic record once, including failed/interrupted attempts; it does not grant
a passing result. Preserve the original report and allocate a new run/collector
for a diagnostic retry. The launcher must persist failure history before risky
cleanup and retain the gate's fixed refusal code without raw exception output.

The gate returns `outcome=passed`, exact case IDs, inputs and full/partial scope
only after all checks pass. Partial selections remain partial. Host tests use
separate temporary ready inventories and synthetic reviewed payloads. They prove
the contract's acceptance/refusal behavior, not customer execution, screen
redaction, verified input capture, or VM restoration.

## Controller-owned provenance

Construct `VerifiedInputs(lease=lease, assets=staged_directory)` after the existing
`Lease.prepare` and `stage_assets`, before worker startup. The asset directory
must be caller-owned and mode 0700; the outer controller must set this after
staging, since `copytree` retains the builder directory's permissions. Omit
assets only for a product-free smoke. This API has no lifecycle operations and
must retain the existing held lease through its final check.

`inputs` returns copied expected identities; `source_files` supplies initial
source provenance for worker diagnostics. Source enumeration uses Git's tracked
and nonignored untracked paths and hashes current bytes and modes in the artifact
builder's format. Tracked deletions are omitted, matching the builder. Source
identity is informational: later edits, additions, removals, mode changes and
replacements do not invalidate the attempt. The selected acceptance plan remains
the one resolved before execution even if the inventory file changes.
Root controller reads scope Git's `safe.directory` to this invocation's
trusted checkout, without changing global configuration. Ignored build outputs
and the exact checked-in Claude commit-skill alias are excluded. The capture
rejects symlinks, hardlinks and special input files, pins parent directory opens
and checks file identity around each read. This provenance capture records initial identities;
it is separate from the dispatcher's disposable VM helper copy described below.
The worker stages validated distribution bytes separately and guards that
private copy throughout execution.

### Disposable VM controller sources

The installed dispatcher wraps `system` and `e2e` execution with
`tools/vm_source_snapshot.py`. Each controller invocation captures current
working files, including uncommitted changes, once before loading its helpers.
Recursive folder rules and suffix patterns in that module include new Python
helpers, inventories and graphical worker resources automatically. Ordinary
host tests and declaration listing keep reading the live checkout.

Captured Python imports retain their original filenames and package paths, so
configuration, VM leases, journals and output remain owned by the original
checkout. Inventory reads, embedded UI programs and worker distribution staging
also select captured inputs. Uncovered file reads or helper subprocesses may
still use current checkout files; this is deliberately not hermetic execution.
Checkout edits do not trigger source-equality failures during a history. Product
assertions, generated/staged payload integrity, recipient and VM ownership checks
remain active. Initial source provenance does not claim complete isolation.

There is one disposable copy per VM controller process, with no cross-invocation
cache, historical generations or change watcher. The next invocation captures
the latest working files automatically. A context-managed directory under the
shared disk scratch owner removes the copy after controller cleanup, including
normal failure and interruption. After abrupt process/host death, existing
scratch receipts and descendant leases permit reclamation once the owner is
idle. Parallel VM controllers each own a copy; the count is per controller,
not a checkout-wide two-copy limit. Copies are never retained with reports.

The [source-selection contract](../integration/README.md#package-and-fixture-inputs)
defines the shared exact-path exception for supervisor-owned operator output.
Both collectors exclude it before filesystem inspection; synthetic Git tests
prove no reads/copies and matching digests. Other documentation remains part of
initial source provenance, without a mid-run preservation requirement.

Staged package bytes and fixture manifests use the existing artifact verifier;
fixture payload bytes also use the fixture verifier. The package manifest's
source digest identifies the build's inputs, independently of later checkout edits. The exact
staged tree, including the Flatpak delivery container, is hashed and rechecked.
Baseline identity is independently derived from the held lease's durable state,
retained snapshot proof and verified guest preparation. `environment_id` combines
the verified guest release (for example `ubuntu26-04`, `fedora44` or `fedora45`)
with a digest of guest preparation. Qualification applies to the observed run
and its release. Raw baseline account records and exception text are never exported.

Use `contract(run_id=..., selector=...)` to create the expected evidence contract,
`recheck()` immediately before startup, and `validate(contract, records,
collector)` after outer cleanup but before releasing the lease. Validation
checks staged artifacts and baseline before and after the existing evidence gate
and rejects contracts created elsewhere. Any observed integrity failure is
latched: restoring artifact bytes or a
later successful worker result cannot clear it. The controller persists
failure with its other attempt outcomes. Checks detect changes at these
boundaries; they are not a filesystem monitor.

### Backing-file verification within an attempt

All VM operations check metadata only: baseline creation, app-snapshot
preparation/reuse, installed-system and E2E tests, graphical qualifications,
maintenance and interrupted-run recovery. Whole-image hashes and
`qemu-img check` structural scans are not used. `qemu-img info` reads format,
chain and internal-snapshot metadata. There is no full-scan mode or fallback.
`make test-all-verify VM=NAME` / `tools/run-tests all-verify --vm NAME` are compatibility aliases
for `all`; `--skip-backing-verification` is accepted as a compatibility no-op.

[VMOwnership](../integration/vm_ownership.py) checks the exact held controller-lock
descriptor, process, run, baseline state and disk path/device/inode identities.
It does not open backing files or acquire kernel read leases. Snapshot XML,
internal snapshot records, isolation, durable-state reconciliation, staged assets,
authorization and checks around acceptance-report writes remain active.
Observed metadata or ownership failures stay failed even if identities are
subsequently restored. Recovery and reopened maintenance reacquire and check
their own controller lock and recorded VM identity.

Existing schema-2 baseline journals remain unchanged on reuse, including their
legacy `source_digests` values. These values are never checked against disk bytes.
New baseline records retain the field as `null`, so neither a new schema nor
baseline recreation is required. Keeping existing journal bytes stable preserves
their digest references in attempt journals and retained app-snapshot metadata.
Package/recipe identities in app-snapshot descriptions still distinguish builds
with the same version. Targeted guest inspection and package/artifact hashing
remain; they do not hash the VM image or certify its storage integrity.

Recorded `cleanup-requested` recovery can audit a powered-off domain whose
inactive XML exactly matches the saved original configuration. It checks snapshot
metadata, targeted guest contents and configuration before completing the journal.
This branch never starts, stops, restores or redefines a domain, and leaves the
original attempt failed. Unproven off-state configurations still refuse recovery.
An off isolated attempt instead restores its recorded outer baseline after
proving its run tag and unchanged storage/snapshot identities. Interrupted online
startup with no recorded instance may retain the saved app snapshot's tag;
graphical cleanup requires the exact private snapshot record and safe isolation
through `online_snapshot.recover_identity` before restoration. It never starts
or adopts an unrecorded running guest. Shared SPICE/VNC/observer layouts select
the graphical recovery route; SPICE remains the read-only viewer endpoint.

The policy trusts accepted snapshot contents. Same-inode content corruption is
outside its assurance. Update activation is `none`: this test-only change takes
effect on the next controller invocation without replacing snapshots.

`baseline:verification` retains boundary, call count, mode, elapsed seconds and
outcome fields; `mode` is always `metadata-only` and `bytes_read` is zero for
image-content verification (not a measure of all QEMU/guest I/O). Totals remain
in installed and public E2E results.

### Earlier provenance qualifications

Host tests exercise actual Git trees, artifact/fixture verification and the real
private collector with synthetic scenario records. They do not establish live
VM provenance or customer behavior. The former E2E-001/E2E-034 live public
controller qualification remains diagnostic only.

## Verify edits

Implement a case or a related change in a normal coding session. Use
`tools/execute-plan PATH` with the [ordinary plan format](../../docs/Execution-Plans.md#plan-format)
for a substantial batch. Installed briefs declare `Acceptance: installed`,
canonical `Targets:` and exact selectors/results; host UI work declares
`Acceptance: host`. These choices do not change the acceptance rules below.

1. Identify the customer goal and finite inputs in the
   [recipe](../../docs/TestAutomation/E2E-Scenario-Recipes.md), existing inventory
   binding and [coverage allocation](../../docs/TestAutomation/UI-and-E2E-Coverage.md).
   Apply the [UI mandate](../../docs/Mandates/UI-Automation-Mandate.MD#result-oriented-test-scope)
   to prerequisites as well as case steps. Local widget matrices belong in host
   UI tests; fault injection and internal probes belong in engineering tests.
2. Inspect the [shared operations](../../docs/TestAutomation/E2E-Building-Blocks.md)
   and [support guide](../support/README.md). Cases own finite data, ordering and
   assertions; shared libraries own input, observation, transport and recovery.
   Reuse exact unchanged qualified bindings. Implement only the missing operation,
   provider or safety boundary needed by the named consumer; no qualification
   wrapper is required merely for a different composition of existing operations.
3. Before live execution, complete the changed boundary's
   [composition preflight](../../docs/TestAutomation/E2E-Building-Blocks.md#composition-preflight)
   and the lowest effective affected host checks under
   [test maintenance](../README.md#all-established-regressions). Existing shared
   safety regressions remain required when their protected boundary changes.
   Apply [parallelism review](../README.md#host-test-parallelism-review) to
   resource-affecting test changes and
   [slow-VM timing](../../docs/Mandates/VM-Mandate.MD#timing-and-slow-vm-resilience)
   to the complete preparation, interaction, observation and cleanup path.
4. Qualify new or changed provider/safety bindings in their fixed guarded live
   slice, including independent entry and owned cleanup. Keep dangerous-input
   refusal matrices in focused shared safety coverage. Qualification proves only
   its exact target, provider/version/locale, inputs and outcomes; host checks
   cannot qualify an installed binding, and a slice cannot pass a complete case.
5. Register a complete case in the existing inventory/worker path. Set its
   variant to `ready` with its executable binding and null `pending_reason`
   once it can run; registration itself supplies no acceptance. Run the exact
   `tools/run-tests e2e --id 'CASE'` on the required targets under
   [installed preparation](#run-e2e-scenarios) and the
   [VM mandate](../../docs/Mandates/VM-Mandate.MD). Use a family selector when
   narrowing to an affected distro. Fresh declared state, independent public
   results, reconciliation, collection and owned cleanup are all required.
6. For a failure, preserve expected versus actual behavior under
   [failure handling](../README.md#handling-test-failures). Repair proven
   mechanical defects without weakening assertions; use
   [live diagnosis](../README.md#live-diagnosis-before-another-repair-attempt)
   when the cause remains unclear. Internal probes and experiments never replace
   clean acceptance.
7. Update the changed recipe and catalogue's current callable, qualified scope
   and remaining limitation. Preserve scenario IDs and suite allocation.
   Run `tools/generate_test_coverage.sh` after every successfully implemented
   scenario and after inventory/collection changes. Check changed Markdown with
   `tools/read-only links` and inventory registration with
   `tools/run-tests e2e --list`. Report actual results and remaining limitations.

Use the existing guarded envelope and argument-free
`tests/integration/check_[a-z][a-z0-9_]*.py` route for a missing fixed
qualification, invoked as `tools/run-tests system --vm NAME CHECK`.
A building-block qualification is not automatically a standalone system-test
registration; apply the
[assertion ownership boundary](../../docs/TestAutomation/UI-and-E2E-Coverage.md#reuse-of-system-coverage).
Engineering obligations use their existing installed-system selectors and
fault/recovery assertions; local UI obligations use their existing host UI owners.
Neither supplies customer E2E acceptance.

Completion requires the current work's checks and owned cleanup. A completed
prerequisite needs no replay or archival proof. Shared changes receive affected
checks in the current work. Keep a short result/handoff; runner reports and
recordings remain bounded disposable diagnostics. Do not create task histories,
proof bundles or evidence-renewal work.

### Asset transfer qualification

The separate `tools/run-tests e2e --vm NAME --qualify-install --artifacts '<verified-build-directory>'`
route qualifies the fixed authenticated installation boundary. It provisions
verified assets and fixture credentials, then uses real serial login, fresh
sudo authentication, package-result verification, customer reboot and graphical return.
Each installation request pumps pending serial input before read-only probes;
safe observations are checkpointed before replies. Capture remains sealed after
authentication. No caller command, package path or scenario override is accepted.
The installation preflight records the guest's package-owned sudo-rs executable
and installed package version. The password-stage check independently verifies
the live recipient and disabled character echo before any secret input. The helper
supplies its own leading newline in sudo's supported custom prompt. The serial
matcher requires that newline, `ONPC-INSTALL-PASSWORD: ` and the complete fixed
`] Password: ` suffix at the buffer end. Command echo, a bare marker, incomplete
or private suffixes cannot authorize input. The independent argv proof requires
the actual newline too; do not depend on the wrapper's earlier framing. The
installation proof's `terminal_echo_disabled` means password-character echo is
off. Newline-only ECHONL is allowed: the password is printable ASCII and Enter
is sent separately. Recipient identity/continuity, prompt, private capture and
terminal failure/retry guards remain mandatory.

A failed login executable resolution also records fixed error, link/target,
selected-process start-time/ancestry, service-leader and probe-privilege categories.
These follow only the already-selected process and fixed login path. They are
observations after the failure: a successful reread cannot authorize password
input, clear the refusal or permit a retry. Raw paths and exception text stay private.

Successful installation additionally requires the exact bold-red reboot notice
immediately before the shell's split success marker. The private serial tail
retains ANSI bytes; no control stripping or arbitrary intervening output is
accepted. Only fixed text/color/final-position flags enter public evidence.
This proves emitted terminal output, not a graphical rendering or reboot.

The sibling `tools/run-tests e2e --vm NAME --qualify-install-refusal --artifacts '<verified-build-directory>'`
route deliberately submits one fixed non-secret,
incorrect password after the same recipient proof, choosing between two fixed
values so it cannot equal the configured shared password. It requires the first re-prompt,
cancels instead of sending a retry, and then follows only the proved getty/login
lineage to establish that the fixture shell has no installer child. A final
read-only probe also requires the package payload and reboot marker to remain
absent. Authentication capture stays sealed and no arbitrary denial value or
command is accepted.

The successful-install diagnostic requests a real reboot; the refusal route
logs out without reboot. Neither supplies complete E2E-002 customer acceptance.
Its current binding/status belongs to the [scenario inventory](scenarios.json),
and its complete journey to the [clean-install recipe](../../docs/TestAutomation/E2E-Scenario-Recipes.md#e2e-002).
Follow [one-time setup](../../docs/Approval-Tools.md#one-time-setup) when installed
dispatcher changes require a refresh.

`tools/run-tests e2e --vm NAME --qualify-transfer --artifacts '<verified-build-directory>'`
runs the existing guarded credential-free graphical worker with package delivery
on supported Ubuntu and Fedora targets. The launcher retains an immutable native
fixture selection before VM acquisition. The product-free baseline receives only
SSH prerequisites before boot. Smoke provisions the runtime after SSH readiness, then transfers
package-only assets and rechecks readiness before its first ready reply.
Build current package inputs with `tools/run-tests artifacts build` first.
The qualification rejects scenario/list selectors; all pending customer cases
stay closed. This is diagnostic runner evidence, with no product installation.
Refresh the installed dispatcher through `./setup.sh --test-tools-only` when
adding this option. Test-tool activation is `none` (next invocation), with no
product schema or package activation change.

Before acquiring a lease or connecting to libvirt, `preflight_source` records
checkout provenance and verifies the supplied artifact manifest and payloads.
It accepts artifacts built before later checkout edits. Unreadable or invalid
artifacts still refuse without VM preparation. Held-lease checks preserve the
private staged artifacts and baseline; they do not rescan checkout files.

The controller freezes artifacts with `stage_assets`, makes the staging root
0700, and binds it to `VerifiedInputs`. For the qualified standalone transfer,
`AssetTransfer.provision` validates that same held, isolated, never-started lease
and defers payload delivery without opening the guest disk. Its post-SSH
`provision_product_free` path separately delivers package-only assets to the fresh
fixed `/var/lib/onpc-e2e-assets` directory after shared native readiness.
The older offline libguestfs upload/checksum path remains gated on clean captures;
standalone serial/authenticated aliases await their own fixture qualification.
Package alias and exact transfer inventory must match controller-captured digests.
The manifest contains exactly one platform package alias, `package.deb` or
`package.rpm`, matching the prepared baseline and captured artifact digest.
Ambiguous aliases, cross-platform packages and an unsupported historical RPM
bundle refuse before transfer.
Files become root-owned 0644 and directories 0755 so the shared package command can read these nonsecret
assets. Existing destinations, stale inputs, special files, changed copied
bytes, extra entries and a second provisioning call refuse. No package is
installed, no product state is written and no host share is attached.

After boot, `AssetTransfer.observe` uses the guarded SSH transport for a fixed
read-only tree, ownership, mode and digest check. The tree check includes
unexpected empty directories; every directory must be an ancestor of a
transferred file. Only count/digest evidence
returns. A mismatch prevents the ready acknowledgement and latches failure;
later replies cannot clear it. Ordered checkpoints retain transfer start and
successful transfer verification. The outer lease owns all cleanup, including
partial transfer failure; the transfer helper never boots, stops or restores.
Authenticated secret/console transport uses the separate contracts below.

### Installation findings to carry forward

The missing customer-visible notice cannot be added as another match or capture
on the current installation console. `onpc_serial::run_install` selects the
pinned os-autoinst `virtio-terminal`; that console constructs a text-only
`serial_screen`, whose `current_screen` returns no image and whose screen-update
method is a no-op. The VNC `sut` surface remains at GDM during this serial flow,
so selecting it would capture the greeter rather than the package notice.
`onpc_install::run` also seals explicit capture before authentication, and the
controller rejects every screenshot field on install/reboot stages. These are
necessary privacy boundaries, not missing calls to `assert_screen`.

### Visible VT6 installation terminal

The VT6 authentication qualification now uses the Linux external-provider
adapter `onpc_vt6::authenticate_text`, with public VNC keyboard input and the
kernel's [logical console text interface](https://docs.kernel.org/admin-guide/devices.html).
The focused `check_graphical_vt6_authentication` check requires real fixture
authentication, an independently verified command, normal worker shutdown and
final preservation checks. A readable prompt or a retained maintenance scene
alone supplies no complete qualification. This is authentication-harness
qualification, separate from customer product acceptance.

The adapter reconnects the existing `sut` console after controller readiness,
before its first input or recipient proof. At `vt6-provider-inspected`, the
controller selects VT6 once with `vt6_authentication.select_console` through
the owned SSH transport and the public `chvt` command, then starts the stock
`getty@tty6.service`. If systemd maps the VT6 automatic console to KMSCON,
the controller masks that KMSCON instance and its `autovt@tty6.service` alias
for the test boot before selecting VT6. The alias can activate KMSCON and stop
the stock getty during login even when the canonical unit name is masked. Login
and the independently verified shell command use VNC keyboard input.
The rebind remains separate from HAR01's ordinary selection. Neither action
retries uncertain input or grants recipient authority. Getty executable
checks resolve both the running and expected paths, preserving exact identity
on Fedora's merged `/usr/sbin` layout. Advisory `ready` and
`vt6-provider-inspected` observations remain separate from input authority.
Before entering the fixed fixture name, the ordered recipient gate requires
the login prompt with no entered name, the foreground getty and its boot/process
identity. Two subsequent observations require the exact `onpc-parent-jamie`
login echo and `Password:` prompt, canonical no-echo input and the same root
login recipient. Each logical read checks the active VT and stable root-owned
Unicode device, takes two matching text snapshots and waits at most ten seconds
without input. Raw console text and cursor coordinates never leave the guest;
no pixels, geometry or cursor position identify a recipient.

The five receipts are `vt6-login-ready`, `vt6-password-ready`,
`vt6-password-text`, `vt6-shell` and `vt6-authenticated`. The first three add
`vt6_prompt_text_verified` to the existing process/continuity proofs;
`vt6-password-text` also requires `vt6_password_input_authorized`. All requests
refuse screenshots. The final recipient read follows the potentially slow
source/baseline recheck. The controller persists each proof and rechecks its
current owned worker before publication. Exact true booleans, same boot,
one-use stages and the shared attempt/failure latches remain mandatory.
`onpc_password::enter_vt6_password` consumes the final receipt before accessing
the private parent credential and types once; submission remains separate.
Recording seals and private automatic capture handling remain in force.
Session, shell-lineage and challenge-bound command completion use the unchanged
independent observers. GDM selection/dismissal image stages belong to separate
graphical-login modes and are not console authentication evidence.

For bounded diagnosis on an owned running maintenance guest, use
`tools/test-vm --vm NAME probe-vt6-input` for one nonsecret VNC chord,
`probe-vt6-reboot-input` to hold the worker connection across one guarded guest
reboot before the same probe, or `probe-vt6-authentication` for all five normal
authentication receipts and the independent command result. These routes reuse
the shared worker, watch, credential verification, provenance and retention.
They retain the live scene without granting customer acceptance; finish with
`tools/test-vm --vm NAME stop`. Start from the greeter for authentication, with
no existing fixture login on VT6. No probe retries uncertain input.

The image-based protocol below is historical. Its `authenticate`,
`inspect_prompt` and explicit capture entry points remain retired; the current
qualification does not use them or their pixel receipts.

Reuse the public os-autoinst VNC `sut` console and `send_key('ctrl-alt-f6')`,
then reviewed terminal-specific screen assertions and `type_password`. Keep
`NOVIDEO=1`, capture sealing and private automatic screenshots. `wait_serial`
does not observe this screen. The existing installation/reboot callbacks still
use serial input; they have **not** been switched to VT6 and no new password
surface or generic needle name is authorized by these probes.

[terminal_observations.py](terminal_observations.py) owns the two fixed terminal
contexts. `VT6_PASSWORD` in [guest_observations.py](guest_observations.py) and
`VT6_SUDO_PASSWORD` / `VT6_REBOOT_PASSWORD` in
[installation_observations.py](installation_observations.py) reuse the serial
login and sudo process/command proofs with `getty@tty6.service`, device 4:6 and
`/dev/tty6`. They additionally require the
[kernel's active-VT observation](https://github.com/torvalds/linux/blob/master/Documentation/ABI/testing/sysfs-tty)
to remain `tty6` at repeated checkpoints. Only the selected getty/login lineage
is followed; no process scan, guest write or signal is added. The shared
executable-resolution diagnostic now rechecks that same selected getty unit.
It never clears a refusal. Serial constants keep their existing output tokens.

**Cross-observation recipient gate — local regressions and live stage evidence:**
`VT6_GETTY_IDENTITY` and `VT6_PASSWORD_IDENTITY` in
[guest_observations.py](guest_observations.py) reuse those same getty/login
predicates. They bracket them with boot reads, then recheck the selected unit's
MainPID, executable, root credentials, process start time and active VT. They
export only an exact probe tag and two bounded digests. The recipient digest
binds boot, fixed unit, PID and start time; the boot digest uses the complete
kernel file including its newline, exactly like `BOOT_SHA256_PROBE`.
[agetty's exec of login](https://raw.githubusercontent.com/util-linux/util-linux/master/agetty-cmd/agetty.c)
preserves the process incarnation; phase-specific executable checks remain
separate from that digest. The
[kernel's proc identity fields](https://www.kernel.org/doc/html/latest/filesystems/proc.html)
provide the start-time and session/foreground observations. This is sequential
corroboration, not an atomic process-to-keyboard guarantee.

After an independent `read('boot')`, [ReadOnlyObservations](observation_transport.py)
accepts exactly `vt6-getty-identity` → `vt6-password-identity` →
`vt6-password-recheck`. The last two freshly execute the same fixed password
program; all three must agree with the initially pinned boot/recipient. The
reader keeps the recipient digest private and returns the existing fixed proofs,
adding `vt6_recipient_continuity_verified` only on the latter two reads. Changed
identity/boot, missing boot, reordered/repeated reads, malformed/private output,
ownership loss or transport failure latch refusal. A later boot read cannot
repin the original recipient. This sequence is single-use per observer. Its
fourth and final read is now `vt6-shell-identity`, described below; it compares
the detached login parent to the same pinned recipient and boot.

**Shell lineage — local regressions and live stage evidence:** `VT6_SHELL_IDENTITY`
in [guest_observations.py](guest_observations.py) now reuses the direct-child
semantics of [installation_observations.py](installation_observations.py).
[util-linux login's session fork](https://raw.githubusercontent.com/util-linux/util-linux/master/login-utils/login.c)
detaches the parent terminal and gives the shell a new session. The fixed probe
requires the selected unit's root login parent, its sole direct fixture-owned
`-bash` child in that new session, no shell children, three VT6 standard
descriptors and terminal foreground ownership. It brackets observation with
unit/process/start-time, executable/credentials, boot and active-VT rechecks;
opened terminal descriptors close on refusal as well as success. It follows
only that lineage and performs no guest write, input, signal or process scan.

The SSH observer does not own VT6 as its controlling terminal, so
[`tcgetpgrp`](https://man7.org/linux/man-pages/man3/tcgetpgrp.3.html) refuses its
descriptor with `ENOTTY`. The joined review reproduced this with a real local
PTY; the earlier probe doubles incorrectly returned success. Foreground checks
now reuse the repeated pinned shell's
[`/proc` terminal/session/process-group fields](https://www.kernel.org/doc/html/latest/filesystems/proc.html),
including `tpgid`, before and after the terminal open. No observer session or terminal
ownership is changed. Attempts 9/10 below now exercise this correction live;
their complete qualification remains failed.

The fourth ordered observer read compares the original login recipient digest
and returns only `vt6_login_continuity_verified`,
`vt6_foreground_shell_verified`, `active_vt6_verified` and the boot digest.
It also retains a private shell digest binding boot, terminal, parent and shell
PID/start times for the command round trip. It does **not** return
`vt6_shell_ready_verified` or session/input authorization.
`vt6-session` remains independently required. The probe is an immediate
observation, not a startup wait; an incomplete shell transition currently
refuses. A Bash executable, empty child list, foreground terminal or active
logind session cannot distinguish command parsing from startup scripts or a
builtin consuming input. A fixed nonsecret keyboard command round trip with
fresh boot/shell/attempt-bound completion evidence is the next readiness
boundary; [vt6_command.py](vt6_command.py) now has local regression coverage and
completed live stage evidence in attempt 10 below. Do not replace it with syscall/wait-channel
heuristics or synthesize readiness from the lineage booleans.

The joined authentication review found the capture reader's whole-stat defect
also in `vt6_command.READ_MARKER`. A delayed first read on `/tmp` reproduces a
false refusal locally. The guest's `marker_identity` now compares the stable
fields of `provenance.identity` plus UID/GID, excluding read-driven atime and
preserving nanosecond mtime/ctime.
This correction now has completed live command-stage evidence in attempt 10;
normal worker shutdown remains unqualified for that integrated route.

`onpc_vt6::authenticate(exchange)` implements the locally tested worker
side of one-shot parent login and command completion. `smoke.pm` selects it only
for the guarded VT6 authentication qualification; other modes retain their own
routes. The existing
credential-free inspector and this function share a single attempt latch.
Every exception seals explicit capture and returns a fixed error; neither
function can retry after either was attempted. The worker selects `sut`, enters
the fixed fixture name after getty proof, requires the maintained needle, then
takes one private capture through `onpc_password::capture_before_authentication`.
It seals capture before sending that image reference to the controller and
before any secret retrieval. Only the final authorization receipt permits
`type_password` with fixed options and a separate Enter. Console and `NOVIDEO`
checks run again before secret access, typing and submission; partial input
failure never retries. A separate session/lineage/command-preparation receipt
then permits the fixed nonsecret round trip above. The worker first requires
the password needle to reject the preceding login screen, providing a live
negative case when the first receipt is reached.

The authentication callback protocol is distinct from prompt inspection. Each
reply has exactly `stage`, a lowercase 64-hex `boot_sha256` (unchanged after the
first reply), and the following JSON **true booleans**; extra fields, missing
proofs, strings/numbers in place of booleans, reordered stages and changed boot
refuse. Only `vt6-password-screen` carries a screenshot request. The `vt6-shell`
reply additionally requires one lowercase 64-hex `command_challenge`, from which
the worker independently constructs the fixed command.

| Stage | Mandatory controller proofs |
| --- | --- |
| `vt6-login-ready` | `vt6_getty_verified`, `active_vt6_verified` |
| `vt6-password-ready` | `vt6_login_process_verified`, `terminal_echo_disabled`, `active_vt6_verified`, `vt6_recipient_continuity_verified` |
| `vt6-password-screen` | The four password-ready proofs plus `vt6_prompt_pixels_verified`, `vt6_password_input_authorized` |
| `vt6-shell` | `active_local_vt6_session`, `active_vt6_verified`, `vt6_login_continuity_verified`, `vt6_command_input_authorized`; plus the challenge above |
| `vt6-authenticated` | `active_local_vt6_session`, `active_vt6_verified`, `vt6_shell_ready_verified`, `vt6_login_continuity_verified` |

All five authentication acknowledgements have live stage evidence in attempt 10
below. The complete run still failed normal worker shutdown and is unaccepted.
[vt6_authentication.py](vt6_authentication.py) composes the
ordered identity/session/command observers and exact pixels with `VerifiedInputs`.
Before capture it records existing file names/inodes and creates a private
same-filesystem timestamp barrier. Python wall-clock comparison was found to
race filesystem timestamp granularity; the barrier avoids that false refusal.
Only a new regular caller-owned image in the pinned result directory, with
stable identity/content metadata and matching reviewed pixels, can advance. Earlier or renamed
images, links, directory replacement and changed boot/recipient refuse. The
reference pixels are captured when authentication starts and remain fixed for
that attempt despite later checkout edits.

`run_distribution` supplies the trusted `guarded_observe` hook with a guard
bound to its owned `Worker`, held lease and staged distribution bytes. `Smoke`
requires this guard and a durable progress callback for VT6 auth, persists
source/run/capture identities before publication and rechecks the worker after
the checkpoint. Existing replies and partial publication refuse. The observer,
controller and worker each latch failures. The private working directory and
verified ordered worker code provide input provenance; pixels/timestamps alone
do not prove the absence of invisible input or make observation/input atomic.
A same-stage, same-boot replay cannot be distinguished by the worker protocol
alone; the controller's one-use order and fresh current-attempt capture remain
mandatory.

Both `matches_pinned_recipient` Booleans in that run are **invalid**: the initial
parser compared a digest with the stored `(boot, recipient)` tuple. The corrected
parser compares with its recipient member; the digest already binds the boot.
The correction cannot qualify continuity retroactively. Attempt 6 below now
qualifies its matching branch live.
The old run's executable/configuration/timing fields are unaffected.
The [shared credential and execution boundaries](../../docs/Mandates/Test-Scope-Mandate.md)
own allowed direct safety coverage; diagnostic helpers do not gain a separate
unit matrix.

**Finite fixture login window — preparation and password readiness qualified:**
`fixture_credentials.provision_vt6_login_window` now reuses the existing
held-lease/offline `system_runner.mounted_guest` path for read-only verification
of `LOGIN_TIMEOUT=600`. Only `baseline_console.login_window(prepare=True)` changes
the stock 60 during baseline preparation; unchanged repeats perform no write.
Both routes validate root-owned, singly linked regular-file metadata and preserve
unrelated bytes and identity/mode. Missing, duplicate, malformed or unexpected
settings refuse; stale runtime state requires baseline refresh. `run_backend`
selects its existing finite 960-second
worker limit for VT6 auth; other modes are unchanged. No authentication, retry,
provenance, recipient or capture guard is relaxed. The
[login manual](https://raw.githubusercontent.com/util-linux/util-linux/v2.41/login-utils/login.1.adoc)
documents this configuration; the measured revalidation cost motivates it.

**Stable capture identity — corrected; live stage proof in attempts 9/10:**
The installed `basetest::_result_add_screenshot` calls tinycv's
`write_with_thumbnail`, which locally produces a fresh singly linked image.
A delayed first read on `/tmp` reproduces the original whole-stat refusal:
access time advances while identity/content metadata remains stable. Whole-stat
tuple equality uses integer-second timestamps, hiding the change in fast tests.
The separate `/tmp` tmpfs is not covered by the root filesystem's `noatime` flag.
The live run did not retain individual fields; this local reproduction supports
its atime diagnosis without retroactively claiming a live field measurement.

`Authentication._pixels` now reuses `provenance.identity` for both descriptor and
path, adding explicit UID/GID stability. Device/inode, mode, links, size and
nanosecond mtime/ctime remain invariant; read-driven atime is excluded. All
initial freshness, directory, reference/pixel, worker, staged-asset, boot and recipient
gates remain. A changed stable field retains its fixed descriptor/path predicate.
Attempts 9/10 below pass the corrected capture stage, and attempt 10 completes
the authenticated command stage. Attempt 11 below also passes normal worker
shutdown; complete qualification still requires final artifact and baseline checks.
Sudo/notice pixels remain unqualified; no new prompt collection is needed for
the corrected worker deadline.

The existing credential-free collection route is
`tools/run-tests system --vm NAME check_graphical_vt6_prompt`. It reuses
`onpc_vt6::inspect_prompt`, `Smoke.VT6_PROMPT_STAGES` and `VT6_GETTY`; it cannot
provision/read passwords or combine with authentication/installation. Boot and
independent recipient checks bracket the two private captures; capture seals
on completion/failure. It produced the retained reviewed pixels; no new
maintenance or collector is needed. The retained
prompt pass qualifies live collection, not secret input.

## Ordered controller records

`recording.ScenarioRecorder(contract, collector)` consumes the frozen plan and
inputs exposed as copies by `EvidenceContract`. Only ready declarations can
construct that contract. There is no pending-case override or worker-result
import. The current host tests use a separate temporary ready declaration;
the existing graphical feasibility smoke is still not E2E-001 execution.

`run_case(case_id, execute=..., cleanup=...)` invokes trusted controller
callbacks in selection order. Scenario callbacks enter `step(step_id)` at the
actual operation boundary. The recorder persists its start before yielding,
then records the measured result. `continuity(boot=..., sessions=...)` translates
private observed identities to run-local aliases; a reused session identifier
after a reboot receives a new alias. `artifact` accepts only reviewed bytes
through the private collector. `assertion` requires its declared step and
corresponding evidence kind; missing assertions fail at step completion.
Neither a returned worker success nor an omitted action creates passing records.

Use `json_artifact` for reviewed structured observations. It rejects secret
content before serialization padding and varies only trailing JSON whitespace
when a generated checksum happens to contain a registered secret. The bounded
retry changes no observed value and retains the full collector scan; never
exclude checksum fields or weaken secret detection to resolve that collision.
Keep spectator clock origins out of checkpoint evidence and use the recorder's
elapsed timings; qualification checkpoints use millisecond precision. Extra
clock digits add no result and can also collide with numeric fixture secrets.

Checkpoints are fsynced, uniquely numbered `event-NNNNNN.json` files. They retain
only the current case snapshot and fixed event names, including action start,
assertion, failure and `before-cleanup`. An uncatchable termination leaves the
last durable action start incomplete; it is not resumable or acceptable.
After a caught failure, only real executed records remain; outer cleanup may
run despite missing journey steps or an expired action deadline. Cleanup and
report errors are added without replacing the original exception or failure.
No raw exception message, account identity or authentication capture is exported.

`run_worker(verified, directory, lease, ledger, observe=..., validate=...)`
rechecks the independently owned contract and inputs before starting the
qualified worker. It forwards `source_files` and connects worker failures to
the recorder before worker cleanup. The trusted observation callback still
must record actual stages/assertions. Worker guard refusals are also retained;
a failed checkpoint cannot prevent worker or callback-server cleanup.
The optional `credentials=...` and `serial=True` use the same provisioned
`FixtureCredentials` instance as the worker. Before startup, the bridge checks
its same-lease provisioning and requires every worker secret in the scenario
collector's original registry. `PrivateCollector.require_secrets` only checks
that frozen registry; it cannot add a secret after earlier reports were written.
Unregistered, foreign, unprovisioned and invalid credentials refuse and latch
scenario failure before worker construction.

For the actual lease lifecycle, use
`leased_recording.LeasedScenario(recorder, verified, cleanup=...)` inside the
already prepared, held lease. Each independent attempt has one exact selected
case and one declared outer cleanup step. Construction refuses an existing
finalizer and stale inputs. `execute(callback)` records the scenario's actual
actions, persists `before-cleanup`, and starts the cleanup step before returning
to the owning lease context. It rechecks identity and provenance before calling
scenario code. A worker success alone supplies no steps or assertions.

`Lease.__exit__` remains the sole owner of `finish()` and release. Its finalizer
checks the original lease/run/domain identity, completed restoration, actual
off state and preserved inputs. It then calls the trusted, read-only `cleanup`
callback with `(recorder, lease)` to check host/source/worker preservation and
return the exact `CLEANUP_FIELDS`. The callback may copy reviewed cleanup
evidence through the active cleanup step; it must never restore or release.
The adapter ends that step and the case, then calls `recorder.validate(verified)`
while held. The gate uses `VerifiedInputs.validate` around the final report copy.
After leaving the lease context, call `attempt.result()`; it also refuses
release failures recorded in the original lease ledger. The outer controller
must still include connection-close failures in its final invocation outcome.
The existing synchronous `recorder.run_case` remains available for controllers
whose cleanup already completes before their callback returns.

Any `acceptance-rejected.json` is a terminal
failure, including if a late input/copy change follows an initial gate pass.
An `acceptance.json` file alone never establishes success. A failed report write
preserves earlier checkpoints and raises the original error; it cannot promise
new durable evidence when storage itself is unavailable.

### Public execution and terminal reporting

`runner.main` imports `execution` only after host-safe preflight selects entirely
ready cases. The installed category dispatcher still owns privilege checks and
isolated safety prerequisites. `execution.main` requires root and the pinned
checkout. Each selected case gets one new private raw directory, collector,
connection and complete lease attempt. Cases run serially; the first failure
stops further cases, leaving their expected identities visibly unexecuted.
All attempts must match the first attempt's full independently captured inputs.
One public libvirt event loop serves these separate connections for the process.

Raw attempts use `/tmp/onpc-graphical-smoke-<run>` with mode 0700, matching
the existing screenshot export helper's fixed scope regardless of `TMPDIR`.
After terminal cleanup, selected nonsecret `testresults/<image>.png` captures
can be inspected through `pkexec /usr/local/libexec/onpc-export-screenshot`
with a new `/tmp/onpc-<name>.png` destination. Remove review exports through
`tools/cleanup-screenshots`; retain private raw evidence. The helper's ownership,
path and file checks still apply. Older `onpc-e2e-attempt-*` captures remain
outside this export scope and must not be moved or aliased to bypass it.
This controller-only storage change activates on the next invocation (`none`);
it requires no installed-helper refresh or product data migration.

The controller stages and verifies artifacts before VM acquisition, prepares
the existing lease and observation bootstrap, then captures `VerifiedInputs`.
The inventory digest and exact case declaration come from the resolved preflight plan.
It registers fixture secrets before any reports, including preparation reports.
Failures before a recorder exists retain invocation diagnostics and use only
the entered lease's restoration/release. No synthetic scenario actions are
invented for failed preparation.

Every public E2E attempt applies the
[shared product-fault verdict](../support/README.md#product-failure-observation-in-vm-cases)
through its guarded SSH transport, including with Watch off. Fresh boots cover
startup. Resuming an installed memory snapshot uses a fresh fence before
fixture preparation or customer input. When the attempt creates a new installed
snapshot, its current-package installation and startup also enter the verdict.
Clean-install journeys open the interval while the guest is product-free,
before releasing any installation action. A customer reboot checkpoints the
old boot before submission. After the existing boot-change check, the observer
reads through the old boot's retained shutdown and opens the new boot at its
origin. The transport seals its last interval before the worker or lease
restores the guest.

An upgrade seals the product-free prefix before the earlier release installation.
Observation of the current build starts at verified automatic activation,
at the greeter after the old affected session ends, or at the verified new
boot after a reboot-required update. Preparing the release-notes upgrade
snapshot uses its established package and post-reboot verification. The attempt
report lists the reached boundaries and the count of verified spans. Earlier
versions and mixed-version transitions retain their original case assertions.

Cases 185, 186, 189 and 205 deliberately submit an unrelated wildcard. The
broker replies `InvalidRequest`, which the Parent UI presents as a report
without emitting a product-fault record. The observer remains active throughout
the Save, report, dismissal and restored-rule checks. The visible report and
exact restored rule remain required by their case assertions.

Unexpected faults enter the ordinary case failure path. An unavailable fault
observation preserves any independent case or cleanup failure. If it is the sole
issue, the terminal report identifies the affected case and observation boundary,
dispatch stops after owned cleanup and the invocation exits 79. The controller
withholds `finished` and `failure` for that case and keeps earlier terminal events.

A ready Python module defines `E2E_CASES = {'<test_id>': callback}`. The loader
loads current bytes from the selected safe path and rechecks artifact/baseline
integrity before calling `callback(recorder, context)`. Module code
is trusted checkout code; it is not a guest-supplied script or a CLI command.
The callback return value never supplies acceptance. Record actual ordered
actions, reviewed artifacts and assertions through the recorder. Use
`context.run_worker(observe=..., validate=..., authenticate=False, serial=False)`
once; its actual worker/transport/shutdown result supplies cleanup proof.
Callbacks may use the existing bounded asset and credential provisioners with
the context's verified inputs, guestfs, credentials, commands and lease, inside
their declared setup steps. Credential provisioning and serial-getty setup
must precede authenticated worker startup. The fixed worker distribution is
still the qualified smoke; the graphical runner owns screen matching and scenario execution.

## Shared guarded worker

`e2e_worker.run_distribution` now runs the qualified, fixed credential-free
distribution for `tests/integration/check_graphical_smoke.py`. Invoke the smoke
through `tools/run-tests system --vm NAME check_graphical_smoke`; the dispatcher invokes
the selected controller with the existing VM lease and ownership checks. This is
worker integration evidence, not an executed E2E-001 variant. The distribution's
Perl sources still live in `tests/integration/graphical_smoke`. Customer journeys
use the shared semantic stage contract above; legacy image/pointer entry points
refuse. The separate VT6 authentication harness retains its qualified pre-secret
recipient and capture gates.

The outer controller supplies its initial source map for diagnostics. The worker
validates current distribution bytes, rejects unsafe source entries and writes
those bytes into a fresh private distribution directory. Input guards use that
staged copy's digest map, independently of later checkout edits. The inventory
is bounded to 256 files, 1 MiB per file and 128 MiB in total; growth
in shared journey modules does not widen the former aggregate byte ceiling.
Its fixed generalhw variables and command expose no
caller-selected backend, schedule, checkpoint, guest command or password input.
`Adapter` must validate the prepared lease before callbacks or worker creation,
and revalidates its identity on every poll, including worker completion. The
trusted observation and validation callbacks remain in the outer controller;
worker exit zero cannot substitute for their stage/module assertions.

The fixed command preserves isotovideo's normal backend exit policy instead of
deriving exit status from module results. Any `base_state.json` entry rejects
success, including empty, malformed or non-file entries; its potentially private
message is neither parsed nor exported. After module/stage validation, the worker
requires a recorded power-on, subsequent power-off and later off observation,
adapter phase `stopped`, and a fresh `lease.guard(off=True)`. Reports retain only
fixed lifecycle events, backend exit status, fatal-artifact presence and shutdown
verification. These checks supplement the outer restoration/evidence gate.

At the end of a complete smoke, `console('sut')->disable()` closes VNC through
the public console API before `power('off')` delegates the guarded off-baseline
restore to the lease.
Require `check_shutdown(0)` to succeed; `assert_shutdown` also captures a screen.
Leaving VNC active after display revocation allows its background stall handler
to attempt reconnection to a stopped guest. Graphics ownership must still refuse
that request. Disabling the console ends observation; it does not change VM state.

`check_graphical_smoke.run_backend` now selects 1800 seconds for VT6 authentication:
1200 for the ten full rechecks plus the existing 600-second smoke allowance,
including synchronous `Lease.stop` and backend exit. Other selections retain
600/960 seconds. Case 139 selects 3600 seconds for its complete five-reboot
install/remove/reinstall/purge history. Case 266 selects 9000 seconds for the
game-time countdown and four natural reminder countdowns, settings, account
transitions and reboot. `run_distribution` accepts only finite
positive numeric budgets at most its named `MAX_TIMEOUT_SECONDS` (9000); other
callers retain their explicit budgets, and no callback renews the deadline.
The controller stages its absolute `CLOCK_MONOTONIC` deadline in the private
worker variables. The host worker retains the same clock across its network,
PID and mount namespaces and uses that deadline before requesting a stage,
while awaiting its guarded reply and before consuming the reply. There is no
shorter independent checkpoint timer to race a slow controller. Individual
operations and product observations retain their own finite bounds; controller
exit or cancellation closes the pinned worker and its descendants.
After `serve_once` returns, it
checks expiration before another observer dispatch. Owned off-state restoration completes
even if it crosses the deadline; expiration still fails and closes both resources.
All lifecycle, module, lease and final preservation checks remain required.

Invalid budgets refuse before resources.

Private `worker-before-cleanup.json` and `worker-result.json` reports contain
only fixed diagnostic fields, distribution digest, timing, failure history and
worker/callback cleanup status. The first is persisted before closing resources;
the worker closes before its callback server, and each close is attempted even
after another fails. Failure reports exclude raw exception text. Collection or
cleanup failure prevents return of success and preserves the original error.
The reports use `FailureLedger` and `PrivateCollector`; they are explicitly
credential-free worker diagnostics, **not** `EvidenceContract` scenario results
or proof of outer VM/host restoration. The outer smoke result owns those checks.
Raw vars/logs/screens stay private and are never copied as reviewed artifacts.
An empty secret registry is appropriate only when no fixture credentials are
provisioned. The credential qualification supplies the same frozen registry to
the outer collector, worker collector and variable staging.

### Credential staging and password capture boundary

`tools/test-vm --vm NAME reproduce-native-desktop-access` reuses case 233's
shared desktop/overlay journey through Jamie's first approval. It reads Jordan's
countdown once at `first-countdown`, before its comparison, closes the worker
and retains the same desktop for guarded `exec` probes. This diagnostic restarts
GDM after fixture setup to obtain a fresh greeter before the first login. Its
existing owned timer trace records calls and replies in `timer-trace.json`.
The shared fixture, entry, credential and maintenance guards remain active. Finish with
`tools/test-vm --vm NAME stop`; this diagnostic supplies no customer acceptance.

`tools/test-vm --vm NAME reproduce-native-temporary-access` reuses case 238's
shared command/station journey through Sam's approval and Jordan's retained
Allowed work. At `included-soft-command` it observes the same single Soft
launch, retaining bounded argument-admission diagnostics and the running scene.
The original observer admission and input guards remain active. This engineering
reproduction supplies no customer acceptance; inspect through guarded `exec`
and finish with `tools/test-vm --vm NAME stop`.
After a known successful Soft submission, `probe-native-temporary-access`
independently reads that work, closes it, then launches and uses Soft again with
the current boot identity bound to every observation. It refuses other starting
states and never retries uncertain input.

`tools/test-vm --vm NAME reproduce-kiosk-approval` reuses
`RequestFlowJourney` / `kiosk_approved_flow.PLAN` in the same owned maintenance
envelope. It completes the public Request action and real MATE prompt observation,
then retains `approval-qualified` before challenge qualification, rechecking or
password submission. The worker closes while the prompt and guest remain available
for guarded `exec` identity/mount probes. Finish with `tools/test-vm stop`;
this route supplies no authentication or customer-acceptance credit.
Only this fixed kiosk approval reproduction also retains the bounded native
journal evidence described below, including when its observer fails.

`tools/test-vm --vm NAME reproduce-baseline-auth-pause` uses the same owned
envelope with `BaselineAuthPauseJourney` / `baseline_auth_pause.PLAN`. It runs
the fixed zero-time Riley/Jamie request, guarded 45-second pause, fresh native
recipient checks and single password submission. After explicit approval and
automatic GDM return, it stops at `return-entry-guard` and records the shared
`parent-entry-retained` system observation in `boundary-observation.json`.
The worker and callbacks close while the owned scene remains available for
diagnosis. Finish with `tools/test-vm stop`; this route supplies no acceptance.

`tools/test-vm --vm NAME probe-kiosk-approval` opens one native prompt in an
already retained owned failed form. Its finite diagnostic leaf
`kiosk-diagnostic-retry-estimate` independently requires the exact prepared
choices and `Request denied` status, then changes the public custom entry from
`1.25` to equivalent `1.250` and back. Each edit has an independent exact owned
form readback; both values select 75 seconds through the ordinary product parser.
The ordinary changed handler refreshes the estimate. It then runs the unchanged
strict `kiosk-valid-fraction-soft-read` check and `kiosk-mate-open`, whose own
fresh checks repeat the exact prepared choices and reject an existing prompt
before invoking Request once. A failed precondition releases no Request input;
a failed opening is recorded and stops without replay. This diagnostic neither
provisions secrets nor qualifies or submits the challenge. Results remain in
the private owned probe allocation; finish the maintenance guest with `stop`.
The same allocation retains `native-log.json` and `native-log-result.json` from
fixed kiosk agent UID/unit and exact Glycin kernel/audit labels since probe start.
Each source is limited to 256 records, 1 MiB and a 30-second query. Capture makes
no image or prompt success claim; a capture failure preserves an earlier observer
failure and otherwise fails the probe. It never changes trace configuration.

The fixed `tools/test-vm --vm NAME reproduce-gdm-denial` diagnostic reuses
`FreshChildDeniedJourney` and the same sealed worker in an already owned online
maintenance snapshot. `FixtureCredentials.provision_online` reuses the snapshot's
live identity/hash verifier and binds secrets to that running lease; offline
acceptance credentials remain disjoint. Maintenance backend power callbacks
only detach/attach the worker's display. At the declared pre-result boundary,
the worker and callback close while the VM and shared watch remain owned for
`tools/test-vm exec` probes. Finish with `tools/test-vm stop`. Its
`scene-retained` result is diagnostic only, never successful shutdown or E2E
acceptance. Evidence uses the existing recovery-diagnostics retention journal.

`tools/test-vm --vm NAME reproduce-remove-selected` uses the same maintenance
envelope with `AccountChangeJourney` / `account_changes.PLAN`. It prepares the
registered spare children, replays their saved allowances and request choices,
and removes Jordan once through `SpareChildrenFixture`. It observes Parent's
Riley fallback once at the unanswered `parent-fallback` boundary, then closes
the worker and retains Parent for guarded `exec` inspection. The boundary result
is diagnostic only. Finish with `tools/test-vm --vm NAME stop`; clean case 180
acceptance remains separate.

`tools/test-vm --vm NAME reproduce-remove-last-child` uses the same envelope
with `account_changes.LAST_CHILD_PLAN` and the independent one-spare profile.
After observing exactly Jordan and removing that logged-out spare once, it
observes `spare-parent-empty` at the unanswered `parent-empty` boundary and
retains the same Parent window for guarded `exec` inspection. All original
empty-state assertions remain active; a refusal is retained without advancing
the boundary. Finish with `tools/test-vm --vm NAME stop`; this supplies no
case 181 acceptance credit.

`tools/test-vm --vm NAME reproduce-ineligible-approver` replays
`account_changes.APPROVER_PLAN` with fresh Sam preparation and retains the
reopened child overlay at `overlay-fallback`, after both remembered Sam
selections, form closures and the guarded role change. Its boundary result is
diagnostic only. `probe-ineligible-approver` remains the earlier station-only
probe: from a retained station it closes and reopens through the shared entry
helpers, then repeats the guarded Sam selection. Both routes retain the owned
guest for `exec` inspection and require `tools/test-vm --vm NAME stop`; neither
grants case 182 acceptance.

`tools/test-vm --vm NAME reproduce-lock-denial` uses that same envelope with
`RetainedDenialJourney` / `CHILD_DENIAL_PLAN`. It stops at the `time-denied`
request after the child's guarded curtain reveal, before native restriction
observation. This zero-time route has no password input; GNOME's parental-control
shield blocks authentication. Never activate Ignore: it requests a time extension.
The zero-time Parent setup and retained session
entry use the real shared journey; the running child's session remains available
for diagnostic probes until the owner calls `tools/test-vm stop`.

`tools/test-vm --vm NAME reproduce-pending-overlay-lock` reuses
`PendingOverlayLockJourney` through the real pending approval, child lock,
authenticated unlock and unchanged returned form, then stops before replying to
`cancel`. It records one shared request Cancel call while the owned maintenance
guest remains available for `exec`. `probe-pending-overlay-lock` retains its
earlier read-only child lock-screen probe; it requires a locked scene and does
not repeat Cancel. Both use the existing maintenance envelope and supply no acceptance
credit; finish with `tools/test-vm --vm NAME stop` before clean qualification.

`tools/test-vm --vm NAME reproduce-overlay-lock-case` retains case 171 at
`approved-balance`, recording one shared Parent balance read before the case's
comparison. It uses `OverlayLockCaseJourney` / `PLAN`, including the pending
approval cancellation, same-child return and fresh approval, with the same
verified fixture selection and setup as the case, including the fresh request
estimate's calculation bracket. Inspect the retained Parent and child sessions
through `exec`; this route
supplies no acceptance credit. Finish with the owned `stop` before clean case
acceptance.

`tools/test-vm --vm NAME reproduce-retained-entry` retains the
two-child activity and Parent return history at `riley-restricted-curtain`,
after the independently verified locked-child entry guard and before any
curtain observation or reveal. It uses `RetainedEntryJourney` / `PLAN` in the
same maintenance envelope and supplies no acceptance credit.
`tools/test-vm --vm NAME probe-lock-curtain` runs the current shared read-only
child curtain observer against that owned scene and retains its command evidence.
It cannot reveal, unlock, authenticate or supply acceptance credit.

`tools/test-vm --vm NAME reproduce-second-parent` replays
`SecondParentManagementJourney` through Jamie's saved allowance and retained
window, then Casey's fresh guarded login (the recipe's Sam binding). It runs
the shared read-only `second-parent-desktop` observer at `sam-fresh-desktop`
without acknowledging that boundary, closes the worker and retains both
desktops for guarded `exec` diagnosis. It supplies no acceptance credit; finish
with the owned `stop` before clean qualification.

`tools/test-vm --vm NAME reproduce-revoke-cancel` runs the shared real kiosk
grant and two Cancel entries, retaining `second-balances` before the controller
comparison. Its boundary observation retains the public balance read and host
read bracket. `probe-revoke-balances` uses the same maintained reader on that
Parent scene. Inspect the grant and session with guarded `exec`, then finish
with `tools/test-vm stop`; neither route supplies acceptance credit.

The following delayed-approval diagnostic routes are retained only for a
separately requested failed-save investigation. They are outside normal
E2E execution, regression selection and launcher handoffs. Do not run them or
resume their former probes without an explicit request for that investigation.
Cases 223/224/225/227/228/230 have no executable inventory bindings.

`tools/test-vm --vm NAME reproduce-delayed-approval` reuses former case 225's
`GrantDelayedApprovalJourney` / `GRANT_PLAN` through the delayed first approval,
Parent balances and second prompt qualification. It stops before replying to
`second-approval-rechecked`, retaining that prompt and a read-only recheck with
the original challenge identity and fresh-proof deadline in
`boundary-observation.json`. It releases no second password and supplies no
acceptance credit. Inspect the child's live session with guarded `exec`, then
finish with `tools/test-vm stop`.

`tools/test-vm --vm NAME reproduce-panel-language` reuses `PanelLanguageJourney`
and retains the child's desktop after Hebrew Save and normal overlay Cancel,
before `panel-after` assertions. Its public countdown is recorded in
`boundary-observation.json`. Inspect that same child's session with guarded
`exec`, then finish with `tools/test-vm stop`; this supplies no acceptance credit.

`tools/test-vm --vm NAME reproduce-overlay-return` reuses FLOW20's
`ApprovalReturnJourney` / `NEW_PLAN` through Riley/Jamie's prepared 30-second,
soft-excluded request and its public estimate. It stops at `countdown`,
after automatic desktop return and before the increment assertion, retaining the
verified prefix in `observations.jsonl` and an independent public balance in
`boundary-observation.json` for approval-calculation experiments.
The VM-bound activity fixtures, sealed worker, recipient guards and maintenance
envelope are unchanged. Missing package inputs print the exact maintained
artifact-preparation command before fixture construction. Inspect the same child
session through guarded `exec`, then finish with `tools/test-vm stop`; this route
supplies diagnostic evidence only.

`tools/test-vm --vm NAME reproduce-flatpak-temporary-access` reuses case 243's
shared grid/overlay history through Sam's successful approval and Jordan's
desktop return. It stops before the `included-countdown` comparison, retaining
the verified prefix and public countdown in `boundary-observation.json`.
The same VM-bound fixtures, input guards and maintenance envelope apply.
Its bounded passive timer-bus capture records usage calls, estimate reads and
their replies in `timer-trace.json`. The maintenance owner stops and joins the
reader before returning; the capture does not delay fresh credential proofs.
Inspect Jordan's actual session with guarded `exec`, then finish with
`tools/test-vm --vm NAME stop`; this supplies diagnostic evidence only.

`tools/test-vm --vm NAME reproduce-panel-request` reuses case 30's saved rules,
real combined-time preparation, Riley entry and usable soft activity. It stops
at `panel-ready`, records the original panel preflight in
`boundary-observation.json`, and retains Riley's session for guarded `exec`
probes. `probe-panel-request` repeats only the read-only panel preflight in that
retained session. The same VM-bound fixtures, recipient guards and maintenance ownership
apply; it supplies no acceptance credit. Finish with `tools/test-vm --vm NAME stop`.

`tools/test-vm --vm NAME reproduce-fullscreen-request` reuses
`fullscreen_request.PLAN` through Jordan's daily allowance, fresh child entry
and one real fullscreen game move. It stops before `first-request-panel`,
records the shared `overlay-panel-ready` read in `boundary-observation.json`
and retains that game for guarded `exec` probes. Start from a freshly prepared
online app-snapshot maintenance instance; this route rotates its connection
and cannot be repeated in that same instance. Finish with `tools/test-vm --vm NAME stop`
before a new preparation or clean acceptance. It supplies diagnostic evidence only.

`tools/test-vm --vm NAME reproduce-natural-access` retains case 22's prepared
Parent history at `switch-user`, immediately after the independently observed
usable Parent desktop and before switching to sign-in.
It reuses `NaturalAccessJourney` with four daily minutes and ten-minute
approved recovery, and the same selected activity fixtures, sealed worker and
maintenance envelope.
Inspect that live guest through guarded `exec`, then finish with `stop`;
the retained scene supplies diagnostic evidence only.

`tools/test-vm --vm NAME reproduce-pending-overlay-switch` replays the shared
`PendingOverlaySwitchJourney` through the child's fresh retained-GDM credential
proofs and submission. It stops at `interruption-desktop`, without replying
or advancing the journey, then closes
the worker and retains the owned child scene for guarded `exec` inspection.
`probe-pending-overlay-switch` independently reads that retained request through
the shared public form reader without input. The journey uses the public active,
unlocked session identity at return because the fullscreen form hides Shell's
Activities control; preserved choices and prompt absence remain separate reads.
It supplies diagnostic evidence only; finish with `tools/test-vm --vm NAME stop`.

`tools/test-vm --vm NAME reproduce-countdown-grant` retains case 28's original
ten-minute station approval, fresh child entry, original work, legitimate
unlock and bounded minute-edge progression. It records the guest observer's
minute-to-seconds transition, both exact-second decreases and natural lock in
`observations.jsonl`, then stops at `lock-input-ready` before input.
It uses `CountdownGrantJourney` / `PLAN`,
the same VM-bound activity fixtures and the existing maintenance envelope. Inspect the retained
guest through guarded `exec`, then finish with `tools/test-vm stop`. This supplies
diagnostic evidence only. Missing named package inputs use the printed
`tools/run-tests artifacts prepare --for-vm --vm NAME --output PATH` command.

`tools/test-vm --vm NAME reproduce-retained-app-visits` retains the
shared Parent activity capture and Riley login at `riley-activity-command`.
It exercises the current guarded native command once and retains its result
and private command evidence for probes in Riley's actual session. Verified
VM-bound fixture inputs and the same maintenance envelope apply. Finish with
`tools/test-vm stop`; this route supplies no acceptance credit.
`tools/test-vm --vm NAME probe-retained-app-launch` exercises the same single
guarded launch followed by independent window, Submit and submitted-draft
observations. A refusal stops the probe without retrying input. It requires the
fixture to be closed in the retained Riley desktop and supplies no acceptance credit.

`tools/test-vm --vm NAME reproduce-native-denial` reuses
`NativeDenialJourney` / `native_denial.PLAN`, including Parent's saved app rules
and Jordan's fresh sign-in. It retains `first-hard-command`, attempts the declared
blocked native command once and leaves that child session available for guarded
probes. It uses the selected native fixture closure
and the same owned maintenance envelope, with no acceptance credit. Finish with
`tools/test-vm --vm NAME stop` before clean qualification.

`tools/test-vm --vm NAME reproduce-native-desktop` reuses
`app_launch.DESKTOP_PLAN` through Parent's saved allowed policy and verified
placement. It stops at `jordan-use-launch`, attempts the shared desktop-entry
launch once and retains Jordan's desktop for guarded `exec` probes.
The case's qualified fixture profile, owned maintenance envelope and input guards stay
active. It supplies no acceptance credit; finish with
`tools/test-vm --vm NAME stop` before clean qualification.

`tools/test-vm --vm NAME reproduce-native-desktop-new-window` reuses
`native_desktop_new_window.PLAN` through its verified S placement and original
submitted draft. It stops at `first-second-launch`, attempts the declared
desktop-entry launch and retains Jordan's original S window for `exec` probes.
`probe-native-desktop-new-window` independently reads the secondary window and
unchanged original work without repeating the launch. These
diagnostics use the same maintenance envelope and supply no acceptance credit;
finish with `tools/test-vm --vm NAME stop` before clean qualification.

Snap enforcement diagnosis is deferred by developer decision on 2026-11-05.
The [Snap scope decision](../../docs/Snap_Limitation.md#e2e-scope-decision)
excludes this reproduction from ordinary E2E tasks and regression gates. Consult
[Snap limitations](../../docs/Snap_Limitation.md) instead of rediscovering the
known failure or requesting another product decision. Use this diagnostic only
when separate Snap remediation is explicitly requested.

`tools/test-vm --vm NAME reproduce-riley-native-grid` uses
`RileyNativeGridJourney` / `PLAN` with verified VM-bound fixture inputs and retains
the second search at `repeat-refusals`, after the first grid launch, draft
submission and normal close. Probe the retained Riley session with `exec`, then
finish with `tools/test-vm stop`; this route supplies no acceptance credit.
`tools/test-vm --vm NAME probe-riley-native-grid` runs the same guarded refusal
observer on that retained entry, without launching the fixture or advancing the
journey.

`tools/test-vm --vm NAME reproduce-app-rule-return` reuses case 16's
disabled/pattern history through Jordan's Switch User after disabling limits
and verifying the original activity. At
`soft-opening-disabled-parent-source-greeter`, it runs the original `gdm-returned`
observer with bounded private wait/query tracing before closing the worker,
then retains the guest and `boundary-observation.json` for session probes
through `exec`. `probe-app-rule-return` reuses that same traced observer against
the retained scene. Neither route changes its deadline or result checks.
The same VM-bound fixture selection, sealed worker,
recipient guards and maintenance cleanup apply; this supplies no acceptance.
Finish with `tools/test-vm --vm NAME stop` before clean case acceptance.

`tools/test-vm --vm NAME reproduce-match-editor` reuses case 185's
`AppPolicyJourney` / `match_editor_case.PLAN` through the saved wildcard and
Hard Blocked choice for Jordan. It attempts the next guarded `match-open`
once and retains the Parent scene at `rejected-open`, recording the result in
`boundary-observation.json`. Inspect it with guarded `exec` probes; finish with
`tools/test-vm --vm NAME stop` before clean acceptance. This route uses the
selected native fixture closure and supplies diagnostic evidence only.

`tools/test-vm --vm NAME reproduce-reboot-context` reuses case 120's complete
pre-reboot history and stops at `reboot-requested`, before reboot submission.
It records that stage's shared session check and retains the Parent desktop
for guarded guest probes. The same VM-bound fixture, credential, watch and
maintenance ownership guards apply. Finish with `tools/test-vm --vm NAME stop`;
this route supplies no customer acceptance credit.

`tools/test-vm --vm NAME reproduce-app-restart-choices` reuses case 116's
shared journey through Jordan's real approval, original native work capture and
overlay launch. It attempts `remembered-overlay-jordan-custom` once at
`jordan-custom`, closes the worker and retains the child session and boundary
observation for inspection. `probe-app-restart-choices` attempts that same guarded
choice once in the owned retained scene. Both use the shared maintenance envelope
and supply diagnostic evidence only. Finish with `tools/test-vm --vm NAME stop`
before clean acceptance.

`SecretVariables` freezes controller-supplied fixture passwords for the fixed
`parent`, `child`, `other-parent` and `other-child` roles. It accepts only 1–256
printable ASCII characters, rejecting control characters that could submit a
command or change fields. The mapping has a redacted representation. Supply its
`registered_secrets` to `PrivateCollector` **before** staging or starting a worker;
use that same frozen instance for `stage(directory, public_variables)`. No CLI,
environment or command argument carries the passwords. The worker accepts only
a successfully provisioned `FixtureCredentials` belonging to the same held,
isolated, never-booted lease; arbitrary password mappings are refused.

Staging creates `vars.json` once as 0600 beneath a descriptor-pinned, caller-owned
0700 directory, refuses symlinks/existing entries and caller-supplied secret
variable names, syncs the write, and checks directory identity afterward. A
failed/interrupted write stays private and cannot be retried over that file.
Every fixture password uses an `_SECRET_ONPC_*_PASSWORD` name. os-autoinst's
secret-filtered saves omit those names, but its initial vars and automatic
backend output can still contain secrets: **never export raw vars/logs/captures**.

Case 3 uses `enter_parent_gdm_password(journey)` from the same helper. Its fixed
controller stages go directly to the intended account and require two fresh
intended-account/empty-masked-field/focus observations. Wrong-account rejection
is exercised separately by harness safety qualification. The second
durable acknowledgement immediately precedes secret input; review mode, capture,
changed order, failed checks and replay refuse. Only the zero character count is
read from the password interface, never its contents. See the
[functional credential contract](../../docs/TestAutomation/E2E-Building-Blocks.md#functional-validation).

The retained `lib/onpc_password.pm::enter_password(role, surface)` entry point
refuses before input. Its former image/needle proofs cannot authorize graphical
secrets under the current mandate. New GDM, lock and Polkit bindings use the
qualified provider recipient proofs, two fresh same-challenge observations and
the unchanged sealed secret API. They preserve single-use delivery and the
terminal failure latch; submission and authentication-result observation remain
separate operations. Ordinary graphical roles/routes require their own live
qualification in the [provider catalogue](../../docs/TestAutomation/E2E-Building-Blocks.md#external-provider-qualification).

`capture_before_authentication()` also refuses. Automatic/raw worker captures
remain private and unapproved for export; explicit worker authentication captures
remain sealed and every cross-boundary error uses fixed codes. VM watch recordings
keep qualified masked GDM, lock and MATE/Shell Polkit authentication visible,
including rejected or failed results, under the
[recording contract](../README.md#vm-watch-recordings). Serial, VT6 and installation
authentication retain their recording seals. This distinction does not relax
recipient checks, single-use delivery, private staging or log filtering. This is
a trusted-helper contract, not a sandbox against arbitrary testapi calls.

`FixtureCredentials` reads the literal `TEST_ACCOUNT_PASSWORD` from the host
user's private mode-0600 `~/.onpc-config/.envrc`. All four canonical fixture roles share
that password, which also works for manual login. Execution preflight rejects
missing configuration before artifact builds, privilege checks or VM access;
there is no generated-password or environment-variable fallback.

On the exclusively held offline disk, credential verification checks the
fixture UIDs, homes and shells against accepted baseline records and verifies
the existing password hashes through libcrypt. This step opens the disk read-only:
it changes no account passwords, keyrings or other guest data. A mismatch
requires rerunning `tools/prepare-vm --vm NAME --mode auto --y` on the host
from launcher/session work, or `tools/prepare-vm --vm NAME --mode manual --y`
to prepare the current guest state with explicit developer authorization.
Manual work omits `--y` to retain the y/n confirmation; all safety checks still apply.
Both require the VM off and confirmation or `--y` before deleting all versioned app
snapshots and replacing the baseline; auto also restores the baseline and
updates Ubuntu. See [VM preparation modes](../integration/Environment.md).
Baseline preparation
preserves account UIDs/homes and backs up old keyrings before setting the
configured shared password; E2E never changes it.

Failures expose fixed codes, invalidate worker access, and leave restoration to
the outer lease. Passwords are registered for redaction before capture and
passed through the existing private worker secret interface, never command-line
arguments, public reports or logs.

Distribution staging still validates retained paired PNG/JSON needle assets,
fixed tags, bounds and source digests. Keep its malformed/escaping-asset and
secret-storage regressions. Those files and historical image results do not
qualify discovery, readiness, recipients or input. No new route may use generic
needle, coordinate or positional selectors. Any external-provider image route
requires the mandate's documented reason, explicit adapter and installed
qualification; repository-owned UI always requires public automation IDs.

### GDM readiness and graphical return

Case 1 retains its `AccessibleUI`/`UiObservations` checkpoints, intended-account
prompt, Escape return, real serial command/logout and fresh graphical return.
Ordinary GDM account/recipient resolution requires its own scoped qualification.
The ready inventory binding does not qualify provider discovery. Account selection uses the scoped GDM adapter with observed
focus/result, never list-position-derived key counts. No graphical password is
submitted by case 1.

Public logind metadata identifies the sole active local greeter; its owned
runtime/session socket is validated before public accessibility access. Missing,
ambiguous or wrong-owner connections refuse. Ordered checkpoints require fresh
controller observations and never reuse the initial account list as proof of
return. The real serial route retains its separate recipient, output, logout,
continuity and cleanup proofs.

The read-only return observer shares one deadline across discovery and readiness.
Startup can remain pending while the bus socket has no listener, the new
accessibility bus has no registry owner, or a complete read finds the greeter
is still loading. An accessibility query with no reply also leaves the result
pending and requires a fresh complete read. A failure consistent with losing
the bound greeter may be retried only after a fresh public binding check
observes its disappearance or replacement. Terminal failures stop the return
even if the binding changed.
Private command stderr retains the first pending observation, first failed
worker result and first observed binding change without session IDs.

Legacy `onpc_gdm::wait_list`, `select_parent`, `dismiss_prompt`,
`return_from_serial` and `return_after_reboot` refuse before image/input access.
Keep their refusal tests and retained pixel-asset checks; neither is an alternate
execution route. Provider adapters and customer reboot qualification are named
tasks in the single queue, not exemptions for older workers.

Host regressions execute the real Perl helper with stubbed public testapi calls,
and cover provisioning ownership, password verification, private storage,
secret-scanned evidence, needle inputs and interrupted staging/worker cleanup.
Historical GDM password results do not qualify current graphical adapters;
the real serial-command contract remains separate. Test-tool
activation is `none` (next invocation); product data and accepted baseline are
unchanged. `setup.sh` installs the pinned OpenSSL dependency on clean hosts.

### Kiosk transition timing

`tools/test-vm --vm NAME probe-kiosk-latency [SAMPLES [COLD]]` measures ten consecutive
entry/Cancel cycles in the owned online app-snapshot maintenance guest, starting
at the usable greeter. An optional count from one to ten allows a separate
first-entry-after-boot measurement. `COLD` is `0` (default, preserve the current
boot) or `1` (reboot through the shared guarded transport before every sample).
Cold mode verifies a changed boot before entry; it never restores a snapshot
between trials. Same-boot repetitions warm OS caches but do not guarantee that
logind retained the kiosk user manager. It reuses `kiosk_entry.enter_station` and the shared
Application UI form/Cancel and external greeter observers. Each Enter has a fresh
boot-bound focus proof; any uncertain input or observation refusal stops the
probe. Completed measurements remain in its recovery allocation's `timings.json`.
Use `tools/test-vm --vm NAME stop` when diagnosis ends.

Entry runs from the guarded Enter dispatch to the independently observed form;
Cancel runs from its public operation dispatch to the independently observed
usable greeter. Both include transport and observer overhead; report these
semantic-observation intervals separately from final-frame timestamps. Compare repeated before/after samples
on the same VM and host-load conditions. The probe clears no caches beyond the
explicitly selected cold reboot; report cold/warm history separately. First-run
language setup can also affect the first sample. No timing establishes customer
acceptance or a laptop performance guarantee.

`tools/test-vm --vm NAME probe-kiosk-prompt-latency [SAMPLES [COLD]]` prepares the shared
request-flow history up to `open-mate`, then repeats the existing guarded
`kiosk-mate-cancel` operation in one to ten fresh station sessions (default ten).
Each cycle measures entry to the prepared form, opens
one prompt, verifies its service ownership, cancels it and independently checks
prompt absence and unchanged form choices. The measured approval prompts receive
no password; preparation authenticates the fixture Parent account. Private
command stderr retains `mate-prompt-latency` from public Request invocation to
the qualified native prompt, including observer overhead but excluding form
preparation and transport. Public station Cancel and guarded re-entry separate
the samples, so an agent prepared by an earlier request cannot mask startup cost.
Form and ownership checks give speculative agent warmup time before Request;
these prepared-form samples do not establish immediate-click latency while
warmup is still pending. It also retains station Cancel-to-greeter timings for
the same samples, so all three transitions can be compared in one history.
Warm mode exits the setup form before sample one; every measured entry begins
at the independently observed usable greeter.
Each batch requires the shared setup history's initial state in a freshly
restored matching online app snapshot. Between batches, stop owned maintenance
with `tools/test-vm --vm NAME stop`, then restore through
`tools/prepare-appsnapshot --vm NAME --y --overwrite false`.
Restoration is outside the measured window. The setup's enable operation expects
a previously disabled switch; reusing a modified batch scene can refuse before
any trial. Warm setup leaves the fixture Parent desktop session running;
cold reboots end it. Compare baseline and candidate within each history.
Cold mode reboots before sample one and every later sample, after the setup
history, so each measured prompt is the first in that boot. Warm mode retains
the setup history's warmed state. Completed cycles remain in `observed.json`;
refusal stops without replay.

The combined probe also reads the installed app's read-only first-frame witness,
pinning its unique bus owner to the app service's current process, start identity
and boot. Five guarded guest-clock reads before and after entry retain the
narrowest round-trip offset bounds on each side. Their union retains observed
clock drift. Together with the host Enter-call interval, these produce lower,
upper, midpoint and uncertainty values without assuming equal clock origins.
The offset envelope assumes no unobserved intermediate clock excursion; both
calibrations remain in private evidence. An interval spanning zero retains its
raw bound and is marked as clipped to the nonnegative latency domain, rather
than failing a fast startup. Assess precision using interval widths and overlap;
a nonnegative lower bound alone does not establish a resolved improvement.
`presented` uses GDK presentation feedback; `painted` is an explicitly weaker
fallback. This engineering witness adds no UI action or acceptance assertion.
Use the identical instrumentation in baseline and candidate packages; original
uninstrumented observations cannot serve as a precise frame baseline.

Both probes retain guest `ui-operation-timing` records with their finite result
files. Product activation timestamps are taken after the existing input guards,
immediately before public API activation. When available, the Cancel report also
records that dispatch to the complete usable-greeter observation using only
the guest's monotonic clock. This excludes pre-input transport/target-discovery
work, but retains destination-observer startup and read overhead. Request reports
retain `mate-prompt-latency` separately. Neither interval is an exact frame
measurement. For ten-trial comparisons, remove the single fastest and slowest
sample for each metric and take the mean of the remaining eight; retain all raw
samples and failed attempts.
The combined probe additionally correlates the current boot's systemd journal
with that same Cancel input timestamp, retaining app and compositor stop
durations separately. Capture both live unit invocation identities before Cancel
and require matching journal invocation IDs and successful native stop-job records.
Missing/ambiguous records remain unavailable; optional journal failure preserves
the completed public measurements. These
engineering phases do not establish that GDM's account list has rendered.
The complete account-list observer proves usable sign-in controls, without a
GDM final-frame or opacity-animation completion witness. Existing watch-feed
timestamps may republish old pixels and cannot supply that missing endpoint.

The probe adds no VM or cleanup owner. Its existing recovery session owns private
command logs and finite result files; host regressions use only pytest-private
files and in-memory observers under the existing unit/cleanup classifications.

### Public serial console qualification

Run `tools/run-tests system --vm NAME check_graphical_serial` through the existing
guarded dispatcher. This fixed qualification takes no arguments. It reuses
fixture credentials and GDM checks, then performs serial login, a harmless
`printf`, real logout and public graphical-console selection. It never opens
pending customer scenario dispatch or claims full controller acceptance.

`graphical_serial.SerialConsole` connects the lease-validated running VM's
existing `serial0` through libvirt's public `openConsole` and a nonblocking
stream. `VIR_DOMAIN_CONSOLE_SAFE` requires exclusive attachment; no force flag
or direct host PTY access exists. The controller pumps bounded buffers through
two private, inode-checked FIFOs; the maintained public `virtio-terminal`
console uses these through `add_console`. The generalhw SOL grabber remains
disabled. Initial off-state assertions preserve prepared pipes; final restoration,
ownership loss and callback cleanup close the serial resources. No extra
process or host listener is introduced. Baseline preparation enables the stock
password-authenticated getty; attempts verify its exact link through a read-only
mount and refuse missing or changed configuration.

`onpc_serial::run` is currently a fixed qualification flow, not an arbitrary
command/password interface. It requires the selected fixture's exact terminal
echo followed by the password prompt. The read-only `serial-password` probe
independently verifies the standard login executable and argv without autologin,
process/session/terminal identity and start time, and canonical no-echo flags.
The standard login program wipes its username argument: do not recover account
selection from argv or loosen the terminal echo check. Match the public
`wait_serial` return normalization for getty's CRCRLF output. Diagnostic prompt
records contain only a match boolean and line-ending counts.

Only after those checks does public `type_password` receive the registered
fixture secret. The `serial-session` probe then verifies the real fixture UID
and sole active local `login` session on `ttyS0`. Wait for the shell prompt
before commands: logind activation can precede shell readiness. Split the
expected output marker across command arguments so echo cannot pass its
assertion; allow terminal controls preceding output and bounded CR/LF endings.
Controller observations pump pending serial input and defer while `pending_in`
is nonempty before blocking on SSH. The
[reboot boundary](#customer-reboot-observation-boundary) adds a durable drain
checkpoint and fixed command outcome; stream acceptance alone cannot prove
guest command execution.
All explicit post-authentication captures remain sealed and raw worker output
stays private. These helpers activate on invocation (`none`), with no product,
host setup or saved-data migration change.

### Startup enforcement observation

`ReadOnlyObservations.read('startup-enforcement')` uses the fixed
[startup probe](startup_observations.py) through the existing guarded transport.
It reads systemd's completed `ExecStartPost` result for the exact packaged
readiness helper, requiring its fixed argv, non-ignored normal exit zero and a
completed execution. Systemd provides execution and activation monotonic
timestamps through its [public D-Bus properties](https://raw.githubusercontent.com/systemd/systemd/main/man/org.freedesktop.systemd1.xml).
The probe requires policy start ≤ canary start ≤ canary completion ≤ policy
active ≤ display-manager start ≤ display-manager active. Journal receipt time
is unsuitable for this ordering because collection can lag activation.

Boot-file bytes, both unit invocations and the command result must agree across
the read. Both services must be active/running without automatic restarts.
Only the boot digest and six timestamps leave the guest; failure exports a fixed
stage. Canonical serialization, timestamp types/order and the observer's existing
failure latch reject malformed or premature evidence. Boot hashing includes the
kernel file's newline, matching `BOOT_SHA256_PROBE`.

### Broker startup observation

`ReadOnlyObservations.read('startup-broker')` reuses the fixed guarded observation
transport and [startup probe module](startup_observations.py). The broker's
[`Service`](../../broker/oh_no_parent_control/service.py) exposes the read-only,
role-checked `GetStartupTimings` method after successful object registration.
Real monotonic nanosecond timestamps bracket
registration after completed execution-policy and extension reconciliation and
attempted best-effort session-cap cleanup. Failed mandatory phases produce no
timings/object; failed cap cleanup is safely logged and does not prevent
registration. Diagnostic-write failure leaves readiness and this direct timing
observation unchanged. Automatic diagnostics contain only elapsed phase lengths.

The broker is a static D-Bus-activated service, so one normal read-only
`ListManagedUsers` request may activate it after GDM. This uses the permitted
product interface; the bus policy does not expose introspection. This tests broker
startup independently; it neither requires nor establishes broker readiness before GDM.
The probe then pins the current unique bus owner/PID and systemd invocation,
requires active/running state without automatic restarts, reads the six exact
timing fields, and repeats the typed management read against that unique owner
with autoactivation disabled. Account labels remain inside the guest.
Boot, owner and unit reads bracket collection. Phase timestamps must be ordered
inside the current process start/service activation bounds; systemd comparisons
use microsecond precision. Systemd defines the
[invocation ID](https://raw.githubusercontent.com/systemd/systemd/main/man/systemd.exec.xml)
as a distinct unit runtime cycle. Invocation/PID/bus identifiers remain in the
guest; only six timestamps, the canonical boot digest and a success flag leave.
Failure exports a fixed stage and latches the observer's failure.

The reader uses the current pinned service response without reading log files.
Missing, failed, extra-field, malformed or out-of-order evidence refuses instead
of inferring ordering from later availability. This is current-activation
evidence, not continuous history or proof against a privileged actor replacing
the service. It cannot replace the retired E2E-028 engineering faults. These guest-only
identity observations remain separate from automatic feedback diagnostics.
For authenticated installation, `gdm-return` now requires both startup probes
to match the actual customer reboot and fresh boot reads; pixels remain separate.

### Customer reboot observation boundary

`ReadOnlyObservations.wait_boot_change(previous_boot_sha256)` reuses
`vm_transport.Transport`'s pinned SSH connection settings, guest guard and
event-driven readiness loop. It requires a boot digest already obtained by this
observer. The fixed `BOOT_SHA256_PROBE`, also used by ordinary `read('boot')`,
hashes the complete kernel boot-id file in the guest; raw identity stays there.

The missing case was SSH answering from the old boot after customer input.
The new wait accepts neither initial SSH readiness nor an old boot as reboot
evidence. Old-boot responses and SSH status 255 share a 330-second deadline.
Malformed output, guest guard failure, ownership/configuration loss and
interruption stop the observation. Every probe checks ownership before and
after execution; reconnection cannot repin a key or adopt a replacement VM.
A fresh ordinary boot observation must agree with the changed readiness digest,
rejecting another boot change between those two observations. Failure latches
the observer against both subsequent reads and a second wait. Only fixed failure
codes and digest fields leave this capability.

The same held domain ID, serial stream and display remain subject to existing
lease guards; no reattachment, replacement adoption or in-journey restore was
added. The installation worker budget is 960 seconds: the existing 600 seconds
plus the 330-second boot wait and return allowance. Other workers retain 600.
The held serial stream returned a fresh login prompt live, and GDM appeared on
the held display. The corrected GDM match and backend return acknowledgement,
final preservation and product readiness still require a passing complete run.
`SerialConsole.step()` preserves partial sends and
backpressure; the existing controller returns to its event loop when input
remains buffered. Incomplete delivery
was a hypothesis, not a demonstrated defect. The new checkpoint records that
gate; it does not prove guest execution. Do not
clear an ordinary observation failure or recreate its observer to reconnect.
The retained serial qualification keeps its unchanged-boot assertion; the installed-system
`Transport.reboot()` route retains its existing behavior.

### Read-only observation capability

`ReadOnlyObservations.local_calendar(boundary_epoch_ns=None)` supplies TIME05
through fixed `guest_observations.LOCAL_CALENDAR` and
`LOCAL_CALENDAR_READBACK` programs. One locale-independent `date` projection
provides UTC nanoseconds, local date/time and numeric offset; `timedatectl show
--property=Timezone --value` supplies the named system property. Independent
Python clock/localtime readback must agree with that timezone and advance within
the controller's monotonic bracket (with 10 ms rate tolerance). The returned
local text has one-second precision. Both reads must belong to the same boot.
Each epoch read also has its own guest monotonic bracket. Calendar journeys
project same-boot countdown and lock timestamps through that bracket directly;
controller transport time and repeated uncertainty at a shared sample endpoint
must not become product lock latency.
Malformed, incomplete, stale or inconsistent output and transport/ownership
failures latch refusal. Only read pairs crossing local midnight, an offset or
timezone change, or the caller's declared UTC nanosecond boundary may repeat,
within the original 180-second deadline. No deliberate wait or clock/timezone
write occurs. The fixed `check_e2e_read_local_calendar_and_timezone` selector
uses the environment-only worker and normal collection/restoration; it provides
no calendar-window or product-countdown acceptance.

`tools/test-vm --vm NAME reproduce-rest-of-day` reuses case 197's real
parent approval and child activity through the midnight lock comparison, then
stops before the harmless input challenge. It uses the normal pre-input clock
fixture and retains the owned guest for guarded `exec` timing probes, including
when that comparison fails. This route supplies diagnostic evidence only;
finish with `tools/test-vm --vm NAME stop` before clean case acceptance.

The graphical controller keeps initial SSH readiness in its provisioning boundary,
then exposes `ReadOnlyObservations` to stage/asset observation code. `read()`
accepts the fixed asset, session, boot, installation-layout, password-recipient
and startup-readiness probes used by the maintained controller. The versioned programs in
`guest_observations.py` are fixed: scenarios cannot supply shell commands,
paths, stdin, timeout overrides, package operations, policy writes or resets.
Adding a probe requires maintained code, explicit output validation and tests;
there is no guest-selected helper or dynamic command registration.

Each read checks the pinned transport configuration and the existing lease
guard before execution and before accepting output. Asset output must be the
canonical count/digest receipt; greeter/session output must be its exact success marker.
The parent-session probe resolves the canonical fixture's real guest UID and
requires exactly one active local graphical `gdm-password` session. Wrong users,
inactive/remote/TTY sessions, duplicates and other user sessions cannot pass.
Only the root SSH observer session is exempted from the other-user gate.
Only validated fields return to the controller. Unknown probes, malformed output,
transport/ownership failures and interruption latch failure for that observer.
Public diagnostics contain fixed codes, never raw guest output or exception text.
Raw command diagnostics still belong to private controller storage, not reviewed
evidence. This is a capability boundary for trusted Python scenario code, not
a sandbox against code that deliberately imports the provisioning transport.

The existing GDM/serial and boot probes have retained guarded live evidence;
the customer reboot wait now also has live changed-boot evidence, with the later
graphical matching and final-preservation limits above. Host tests cover program
logic, routing, refusal, output and interruption behavior. This SSH observation
interface corroborates the public serial-command smoke; it does not establish full
scenario evidence/capture acceptance. The helpers are development-only,
activate on next invocation (`none`), and change no product data or setup policy.

The smoke's `Qualification` controller captures `VerifiedInputs` after offline
bootstrap, rechecks before worker startup, and supplies its `source_files` map.
It uses `recording.save_checkpoint`, the same fsynced snapshot envelope as
`ScenarioRecorder`, for actual stage starts/observations, worker failures, and
before/after outer cleanup. A stage observation must be durable before its
reply permits the next guest action. Screens are represented only by dimensions
and digests; raw captures remain private and unapproved for export.

Finalization checks staged artifacts/baseline and host preservation while the completed
lease is held, writes the diagnostic report, verifies its private copies and
rechecks provenance before release. A `finalization-rejected` event is terminal,
including after an earlier candidate pass. The final `result.json` also accounts
for release/connection errors. These reports have diagnostic qualification scope,
no scenario ID, no inventory override and no customer assertions. Pending cases
receive no credit from those diagnostics. The former E2E-001 recorder/terminal
qualification is also excluded from customer E2E scheduling; its implementation
remains available for diagnosis without product acceptance credit.
