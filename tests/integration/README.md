# Installed-system runner

**Scope — 2026-09-14:** preserve established installed, unit/component and
runner regressions. Mechanical installation, upgrade, migration, removal and
startup recovery still require their internal checks in package/system qualification.
Customer E2E instead follows the
[surface-only contract](../../docs/TestAutomation/E2E-Building-Blocks.md) and is
prioritized in the [E2E building blocks](../../docs/TestAutomation/E2E-Building-Blocks.md).
Accepted installed setup can provision its prerequisites; internal product
assertions and the deferred policy probe are not customer dependencies.

Use the [E2E building blocks](../../docs/TestAutomation/E2E-Building-Blocks.md) for command scope and the
[test contributor guide](../README.md) for local layers and safety prerequisites.
This document retains the implemented runner and artifact contracts. Initial
setup tasks, historical test counts, and dated acceptance directories are not
instructions for a new run.

For host-only runner regressions, use the [shared fixture library](../support/README.md).
Installed areas share real broker calls and snapshots through
`system_assertions.py`, and guarded identity creation/deletion through
`system_accounts.py`. Keep their staging registrations in
`system_runner.AREA_SELECTED_HELPERS`; guest execution must never import host mocks.

## Environment and ownership

Installed-system tests use the real package and operating-system services on
the existing VM selected in [config/environment.json](../../config/environment.json).
They do not install the product or change
accounts, PAM, Polkit, services or policy on the development host. An existing
host product installation is preserved. Detailed identity, baseline and
recovery requirements are in [Environment.md](Environment.md).

The runner exclusively leases the VM, validates the finalized baseline and
recorded disk/domain identities, restores only outside a complete attempt,
detaches transfer channels before boot, and leaves the VM
off with its prior persistent domain configuration restored after cleanup.
It reuses a current E2E version snapshot, refreshing missing or stale inputs, and creates no
new VM, disk copy or overlay. A real reboot within an
attempt preserves guest state and must produce a new boot identity.

The host and guest tooling sources are `setup.sh`,
[../test-tools-ubuntu-26.04.txt](../test-tools-ubuntu-26.04.txt),
and the [prepared guest tool inventory](guest_test_dependencies.py). Record actual runtime
versions in each result; do not use a dated development-workstation package
table as evidence of the installed guest's environment.

For the translated overlay's original-activity boundary,
`tools/test-vm --vm NAME reproduce-overlay-activity` reuses the shared journey
and retains Riley's submitted activity before approval. `probe-overlay-activity`
reads that same activity through the maintained observer. These fixed
[maintenance routes](vm_probe.py) supply no acceptance credit; follow the
[live diagnosis and cleanup contract](../README.md#live-diagnosis-before-another-repair-attempt).

## Package and fixture inputs

`tools/build_test_artifacts.py` builds without installing the product on the
host. Its API and CLI require an explicit `deb` or `rpm` package format.
For VM qualifications, use the maintained runner, which derives that choice
from pinned baseline provenance and prepares the declared input automatically:

```sh
tools/run-tests --vm NAME system 'check_e2e_policy'
```

Replace `NAME` with the registered VM name or ID from
[config/environment.json](../../config/environment.json).

For an independent host build, `tools/run-tests artifacts build` explicitly
uses the Debian builder; `tools/run-tests artifacts prepare --for-vm --vm NAME`
selects the registered VM's required builder. Direct Make builds require
`PACKAGE_FORMAT=deb` or `PACKAGE_FORMAT=rpm` and a new registered test output.
See [qualification preparation](../README.md#scripted-repair-loop) for declaration
and cache validation rules. Output contains
`artifact-manifest.json`, the selected package in `package/`, and
deterministic native/Flatpak fixture assets in `fixtures/`. The manifest records
source revision/content digest, source date epoch, architecture, build inputs,
tool versions, and package/stable-fixture digests.

**Source selection (2026-09-13):** `build_test_artifacts._source_paths` and
`e2e.provenance.source_paths` bind all tracked/nonignored inputs, including
documentation, to current bytes/modes. Both readers use NUL-delimited paths
and the same Path ordering.

`tests/fixtures/build_test_applications.py` supplies real long-running native
executables, path/space/version-pattern variants, desktop entries and a minimal
Flatpak runtime/application bundle. `make check-test-fixtures` tests the builder
and identity-recorded processes with private temporary Flatpak state, never the
developer's actual installation. It runs isolated cleanup prerequisites first,
then the portable builder tests and `tests/fixtures/test_runtime.py` against an
owned private system bus. The runtime check requires unprivileged kernel
namespaces; it remains mandatory release acceptance on the prepared host, while
Launchpad's restricted build chroot runs bundle validation and native-launch
tests through `make check`. No runtime failure is skipped or treated as a pass.
`make build-test-fixtures OUTPUT_DIR=...`
retains a payload for focused fixture work. These are enforcement targets, not
proof of real-game behavior. Later Snap and game assets must use the same
verified input discipline.

`make verify-test-artifacts FIRST_OUTPUT=... SECOND_OUTPUT=...` performs two
isolated builds and compares package bytes, contents/metadata, recorded inputs
and the stable fixture payload. Both outputs must be new. Flatpak delivery
containers can carry host-clock metadata; their stable payload digest is
distinct from the exact-byte hashes verified during transfer. Do not claim
byte-identical delivery containers when only their payloads were compared.

The builder records `DEB_BUILD_OPTIONS=nocheck`: current controller tests require
the fixed development checkout and run through host checks separately. A
successful build alone therefore does not establish passing tests. Test the
current source/package inputs; previous acceptance artifacts are not defaults.
Future `test-system`/`test-e2e` prepare inputs automatically, and `test-all`
coordinates host results and VM artifacts for the same source content.

### Ubuntu product-free system preparation

On clean captures of supported Ubuntu and Fedora releases, `system_snapshots._run_attempts(installed=False)`
and `system_runner.installed_run(already_installed=False)` use the
[shared fixture provisioner](../support/README.md#attempt-owned-fixture-provisioning)
after guarded SSH readiness, before uploading installation inputs or running a
system phase. The launcher selects the execution-owned immutable input before
VM acquisition. The default provisions only `trusted-hard`. Ubuntu removal,
recovery and PAM installation histories instead provision only `command`,
including its desktop launcher. The command supplies the native readiness
witness and the histories' enforcement checks, avoiding an unused trusted
payload and its full trust-database update. Fedora retains its default
`trusted-hard` subset and adds `command` or `trusted-hard-launcher` where the
selected history requires them. Each history retains its
mechanical or authenticated `trusted-hard` comparison file for post-reboot policy
and enforcement checks. Other selections retain the default subset.
Readiness binds the selected
manifest, VM UUID, actual boot and unique attempt. Missing or incompatible
selections release no input. Other unmigrated
envelopes retain their refusal.

`check_parent_setup`, `check_parent_input` and `check_parent_standard_input`
use that same boundary after `Transport.probe_ready` and before
`InstalledSetup.run`. Their explicit package-only staging and provenance retain
the package, installation metadata and frozen helpers, without the legacy
fixture collection. `package-input.json` has its own schema and verifier;
it never claims to be a full artifact manifest. System histories retain only
their finite scenario comparison inputs: the mechanical file, or six files for
trusted histories. Each attempt drops comparison files needed only by other
histories. Exact package, prior-release, source, version and architecture checks,
first-configuration/PAM dispatch and `fresh_install` grouping remain enforced.
The mechanical comparison file comes from the authenticated execution-owned
runtime bundle, matching the bytes provisioned into the guest. It is frozen
before VM acquisition and included in the transfer digest inventory. The
independent package/fixture artifact build is not its byte-identity authority.

```sh
tools/run-tests system --vm 'onpc-Ubuntu26.04' check_fixture_system_product_free
tools/run-tests system --vm 'f44,f45' check_fixture_system_product_free
```

This engineering selector executes the actual product-free system preparation
twice, stopping before installation input or any phase. It independently reads
the single manifest member, runs the headless hard witness as Riley without a
desktop file, verifies no-write repeats, and rejects the prior restored
generation's readiness. Its host producer selects from a registered private
source checkout and edits that same checkout after selection; authenticated
source proof and runtime inputs stay pinned through VM cleanup. Both boots
preserve product absence, selected bytes and unrelated native policy. Watched
baseline restoration, producer and transport cleanup are required. This grants
no system-phase, customer or E2E acceptance.

### Fedora product-free system preparation

Fedora uses the same product-free boundary and engineering selector above.
Its selection must match the restored Fedora guest and RPM package format.
Independent readback additionally checks enforcing SELinux, exact labels and
unchanged native admission sources, compiled rules and public rule listing.

### Ubuntu installed-system preparation

On clean captures of supported Ubuntu and Fedora releases, `system_snapshots._run_attempts(installed=True)` explicitly
selects the offline app-snapshot mode through `Suite.prepare_case`. Creating a
new app capture installs, restarts, verifies and shuts down the guest before
taking its disk-only snapshot. Both capture modes keep post-restart package,
configuration and service verification. The restored
app is bootstrapped with fresh attempt credentials; an online resume cannot
qualify this branch. After SSH readiness and system startup completion,
`system_runner.installed_run` uses the
same immutable input and trusted-hard provisioner before uploading system input.
When the selected enforcement cases include `test_native_command_policy_is_uid_scoped`
or `test_native_future_pattern_is_uid_scoped`,
preparation also selects `command`, `whitespace` and `catalogue` for the command
group, or `pattern` for the future-pattern case. Each
subset supplies its executable and desktop
launcher through that same guarded provisioner before the case verifies their
bytes and metadata. The pattern subset includes the unrelated control; the future
version remains a scenario input created only after active rules are witnessed.
Installed-product verification and all system assertions remain in their
original order. A session reboot requires read-only readiness renewal for the
new boot after system startup completes, without replacing fixtures or resetting
scenario state. Startup waiting never restarts services; native checks still
require an active daemon and its current-boot initialization event.

```sh
tools/run-tests system --vm 'onpc-Ubuntu26.04' check_fixture_system_installed
tools/run-tests system --vm 'f44,f45' check_fixture_system_installed
```

This engineering selector exercises two actual offline app restores. It stops
before system input or product assertions, independently checks the selected
manifest bytes and Riley's headless runtime witness, and proves input refusals,
fresh readiness, no-write repeats and unchanged selection after producer-source
edits. Results retain package metadata and frozen helpers, without the complete
fixture collection. Watched baseline restoration and owned credential, staging,
input and transport cleanup remain required. Other unmigrated envelopes remain
gated. This supplies no customer or E2E acceptance.

### Fedora installed-system preparation

Fedora uses the same explicit offline app restore and installed-system
selector above. Independent readback also requires enforcing SELinux, exact
labels, finite native trust and unchanged native admission sources, compiled
rules and public rule listing. Read-only readiness renewal after a session
reboot preserves the selected bytes and scenario mutations.

### Ubuntu installed E2E preparation

Installed E2E attempts on supported Ubuntu and Fedora releases select their immutable runtime
input before VM acquisition. Unrelated callers retain the `native` closure.
`NamedAppSetQualification` binds `check_e2e_compose_a_named_app_rule_set`
to the existing `native`, `baseline-child` union so Riley's four catalogue
launchers are present and independently verified before Parent edits her rules.
This preparation needs no activity files or child app launches.
`BaselineJourneyQualification` and `ActiveGrantDisableQualification` bind
`check_e2e_baseline_journey` and `check_e2e_active_grant_disable`, respectively,
to the finite `native`, `activity` and `baseline-child` union. The last subset supplies
only Riley's four native catalogue launchers; Jordan retains the shared runtime
and existing native launchers. `BaselineAppEffectsQualification` binds
`check_e2e_baseline_app_effects` to the same qualified union so its policy edits
and grant/use/revocation history have Riley's A/H/S/N launchers before Parent opens.
`NaturalExpiryQualification` binds `check_e2e_natural_expiry` to the same union
so Riley's activity launch and use until natural lock receive the required
child catalogue and activity files, with shared independent readback before input.
`RetainedAppVisitsQualification` binds `check_e2e_retained_app_visits` to that
same union before journey construction so Jamie and Riley can capture and
resume their original activity windows after switching users. The fixed caller,
shared readiness checks and independent activity-file verification remain required.
`OverlayApprovedExitQualification` binds `check_e2e_overlay_approved_exit` to
the same union so automatic approval exit can verify and resume the original
child activity. Its immediate, translated and rejected/cancelled approval
variants retain their own fixed caller bindings to that union.
`ApprovalReturnNewQualification` / `ApprovalReturnOpenQualification` bind
`check_e2e_compose_approval_and_return_to_the_child` to that same union for
independent Riley/Jamie and Jordan/Casey entries. Their caller-owned request
binding follows the form, Shell recipient, original activity and public countdown.
`OverlayChoicesQualification` binds `check_e2e_overlay_choices` to the same union
before journey construction so its Cancel/Escape checks can compare the original
child activity, with shared readiness and independent fixture readback before input.
`E2E-015/child-overlay-approved` selects this same union under its fixed caller
identity before journey construction, so the original child activity can be
verified and resumed after Cancel, surface close and immediate approved exit in
one history. The former Cancel/Escape selectors remain nonexecutable historical
IDs pointing to this history. The executable retains
the shared readiness and activity-file verification before input; preparation
does not establish the case's customer result. `E2E-019/native-grid-allowed-enabled`
also selects this qualified union under its own fixed caller identity. Setup
independently verifies Riley's catalogue and shared runtime before input; its
native stage action verifies Jordan's catalogue. This replaces its unqualified
`riley-grid` preparation without changing either child's grid-use assertions.
After app-snapshot restoration, guarded
SSH readiness and fresh credential binding, `InstalledSetup.provision` uses the
[shared provisioner](../support/README.md#attempt-owned-fixture-provisioning)
before scenario asset transfer and input. `InstalledJourney` and the
installed qualification aliases share this boundary. Online resume and explicit
offline restore retain their own preparation proof; an online result alone
cannot qualify the offline branch.
The offline attachment requires the exact validated inactive domain settings in
its shut-off disk snapshot, then applies the lease's isolated settings before
boot. Online captures retain their private-console and sharing checks.

Active-grant disable keeps separate engineering and public attempts so injected
faults cannot supply customer acceptance state. Both use FLOW03's `setup=True`
policy edits: guarded search, match Save and access Save remain, while the later
`saved-policy` observation independently verifies the complete settings, exact
app rules, access choices and zero starting balances. Repeated intermediate
editor and row reads are unnecessary for this preparation. The public attempt
also compares the granted and disabled policies and verifies retained child work.

Installed journeys emit `e2e-timing:` lines in the normal run log. Each requested
stage logs `state=started`, then `state=finished` and monotonic `duration_seconds`
after its durable reply. Setup also times address discovery, SSH readiness,
fixture-input validation, helper validation/transfer, fixture provisioning,
child/activity verification and final readiness. Snapshot creation also times
guest startup and connection, installation, the separate offline reboot and
verification when applicable, and capture. Setup subphases emit
`state=failed` with elapsed time when they raise; an unfinished journey stage
retains its start line beside the normal failure diagnostics. Stage totals
include their nested setup phases; do not add parent and child durations.
Timing labels contain only declared stages and fixed phase names, never
credentials, command arguments, account names or observation contents.

Parent setup/journey qualifications also record their preparation and worker
execution in the existing `stage_durations_seconds` fields, including failures.
Preparation finishes before test timing begins. Test timing includes nested
worker cleanup, as in the base qualification; do not add that cleanup time to
the test total. Older qualification results omit these spans, even when other
preparation work was measured; their stage totals are not comparable.

System ledger timings log `state=started` and `state=finished` or `state=failed`
with monotonic elapsed time. Setup names snapshot readiness, bootstrap payload,
guest start, address discovery, SSH readiness, startup readiness, fixture
provisioning, input transfer and installed verification as separate operations.
These sequential spans accumulate into the existing stage totals; no extra
timing store is used. PAM histories retain the already downloaded pre-reboot
results locally rather than transferring the same guest tree twice.

All guarded VM categories also emit `vm-transport-timing:` for SSH exchanges
lasting at least one second and for failed exchanges. Each line separates the
host ownership guard from command execution, with total monotonic elapsed time
and the existing private command sequence when available. Use that sequence to
find the command artifact; no command arguments or replies enter the timing
line. These exchanges are nested within stage totals. Directory uploads prepare
their destination and extract the archive in one guarded SSH exchange, retaining
the transfer deadline and stopping before extraction if preparation fails.

For ordinary commands and readiness probes, the controller's command deadline
covers the SSH handshake and remote reply. Readiness retries consume the original
deadline. Reboot, shutdown and suspend requests use short SSH connection and
liveness limits so the controller can observe the transition after a disconnect.
Lifecycle inputs are submitted once, with the same host-key, guest and VM identity
guards as other commands.

The shared command layer emits `ssh-command-failure:` JSON for nonzero SSH
exits, controller deadlines and interrupted exchanges, including commands run
with `check=False`. It records the command sequence, exit status, configured
deadline and failure kind. A remote nonzero exit is distinct from a controller
timeout; status 255 remains ambiguous between an SSH error and a remote exit.
Recognized terminal `system_guest.GuestError` categories are included and
preserved in checked-command exceptions. Other stderr stays private, with the
existing stdout/stderr artifact paths included when retained. An elapsed time
or `command:failed:ssh` alone never proves a connection timeout.

```sh
tools/run-tests system check_fixture_e2e_installed --vm 'u26,f44,f45'
```

This check selects that baseline union through the same installed setup and
actual `NativeFixtures` activity and baseline-child profiles before product
input, using selected manifest hashes and current attempt readiness. It independently checks
selected manifest bytes and harmless native and activity use as Riley,
missing/incompatible refusal, fresh attempt readiness, no-write repeats and
unchanged selection after actual producer-source edits. The actual activity
consumer also refuses absent, incompatible and prior-generation readiness.
Both online and offline attachments use the same installed preparation and
actual consumer checks. Each attachment verifies its own restore and bootstrap
boundary and records its verified product fault intervals. The online route
starts observation on the authenticated restored boot and carries it through
credential rebinding. The offline route includes startup on the fresh boot.
The named-app set and child isolation E2E scenarios own public
catalogue policy saves and rereads.
Results retain package metadata and frozen helpers rather than the complete
fixture collection.
Scenario asset mutations remain separate. Watched baseline restoration and
owned credential, staging, input and transport cleanup are required.
Standalone transfer and serial retain their separately qualified preparation
boundaries. Unqualified fixture profiles remain gated.

### Fedora installed E2E preparation

Fedora uses the same installed boundary and selector above.
Its immutable input must match the selected VM and restored guest. Online
resume/rebind and explicit offline Kiosk attachment independently
verify the selected runtime and Riley launchers, enforcing SELinux, exact finite
admissions and labels.
Fresh attempt readiness, prior-generation refusal, unchanged selection after
producer-source edits and watched restoration remain required on both branches.

### Ubuntu product-free E2E preparation

Clean Ubuntu 26.04 product-free graphical attempts select their immutable `native`
input before VM acquisition. `InstalledJourney.product_free` and the asset-bearing
package/upgrade preparations share a post-SSH setup boundary: provision and verify
fixtures, then transfer package-only scenario inputs, then recheck readiness before
releasing customer input. No reusable payload or customer package is uploaded
before SSH readiness. Upgrade transfer keeps its current/previous package identity,
account/locale preservation and wrong-attempt, collision and replay refusals.
GDM-only entry selects an empty closure, requires no native input and transfers
no movable payload. Dormant install-current-package and Parent About/access smoke
guards remain unavailable. Scenario installation/update and all customer
checkpoints remain unchanged.

`E2E-027/continuous` selects the finite `native`, `baseline-child` union at
that same boundary. The lifecycle journey manages Riley, so it needs Riley's
four launcher files as well as the shared runtime and Jordan's launchers. The
extra subset is restricted to this product-free caller; preparation still
verifies the exact selected files before package transfer and customer input.
Its installed lifecycle acceptance belongs to that exact scenario.

```sh
tools/run-tests system check_fixture_e2e_product_free --vm u26
```

This preparation-only selector runs distinct entry, package, upgrade and empty
GDM histories through their actual context preparation. The native histories
independently read all 12 selected files, run A harmlessly as Riley, verify input
refusals, no-write repeats, fresh attempt/boot readiness and unchanged selection
after actual producer-source edits. Every history proves product absence and
stops before customer package input, worker input or product assertions. Ordered
host composition binds all 13 declared smoke exceptions to their real boundary.
Watched baseline restoration and owned producer, credential, staging, input and
transport cleanup remain required. Other envelopes retain their own gates.
This supplies no customer or E2E acceptance.

### Fedora product-free E2E preparation

Clean Fedora graphical attempts use the same
[product-free preparation boundary](#ubuntu-product-free-e2e-preparation),
including distinct entry, package, upgrade and empty GDM histories. The selected
VM must explicitly declare its package format in [the registry](../../config/environment.json);
Fedora declares `rpm`, with no default or fallback. Upgrade preparation verifies
the pinned earlier Fedora release and current RPM sources, versions, architecture
and exact bytes. Native provisioning preserves enforcing SELinux, exact finite
admissions and labels. GDM-only entry has no native input dependency or movable
payload. Dormant guards and customer checkpoints remain unchanged.

```sh
tools/run-tests system check_fixture_e2e_product_free --vm 'f44,f45'
```

The same independent readback/runtime, refusal, no-write repeat, fresh readiness,
source-edit immunity and product-absence checks apply. Stop before customer or
worker input and product assertions; finish watched baseline restoration and
owned cleanup. This supplies no customer or E2E acceptance.

### Ubuntu standalone transfer preparation

Standalone `runner --qualify-transfer` selects its immutable `native` input
before VM acquisition and uses the product-free baseline. Preboot work stages
only SSH transport prerequisites. `Qualification.execute` defers asset delivery;
Smoke provisions the selected runtime after guarded SSH readiness, transfers
package-only scenario assets separately, and rechecks readiness before its first
ready reply. Package/upgrade inventory, collision and replay guards remain owned
by `AssetTransfer`.

```sh
tools/run-tests system check_fixture_transfer --vm u26
```

This preparation-only selector exercises that real controller and Smoke boundary
once, independently reads the selected native files, runs A harmlessly as Riley,
and verifies product absence, no preboot payload, no-write repeats and current
attempt/boot readiness. Focused host checks protect input refusal, immutable
selection and ordering; unchanged shared uncertain-transfer/recovery proof is
reused. It stops before graphical or customer input. Watched baseline restoration
and owned staging, input and transport cleanup remain required. Fedora standalone
serial and all recorded serial aliases retain their separate gates. This
supplies no customer or E2E acceptance.

### Fedora standalone transfer preparation

Fedora uses the same standalone controller and Smoke readiness boundary,
with package-only RPM delivery after the selected native runtime is ready.

```sh
tools/run-tests system check_fixture_transfer --vm 'f44,f45'
```

The same independent 12-file readback, harmless Riley runtime, input refusals,
no-write repeats, product absence and no-preboot-payload checks apply. Fedora
also preserves enforcing SELinux, exact native admissions and labels. The check
stops before graphical or customer input and finishes watched baseline
restoration and owned cleanup. It supplies no customer or E2E acceptance.

### Ubuntu standalone serial preparation

`check_graphical_serial` and `runner --qualify-install` / `--qualify-install-refusal`
select the immutable native input before restoration. The real standalone
`Qualification.execute` retains credential verification and the stock serial
getty check before boot. It bootstraps SSH only, then reuses Smoke's shared
post-SSH native readiness step before the first reply. Package-bearing aliases
defer their separate package-only transfer until that runtime is ready; bare
serial needs no package input.

```sh
tools/run-tests system check_fixture_serial --vm u26
```

This preparation-only selector exercises one actual serial credential/getty
history, independently reads the native selection, runs A harmlessly as Riley,
and checks product absence, no preboot payload, no-write repeats and current
attempt/boot readiness. It stops before attaching a serial console or releasing
graphical, authentication, installation or worker input. Focused host checks bind
the aliases and retain recording seals, fresh secret recipients, single-use
input, successful-install reboot and refused-install logout/no-reboot assertions.
Watched restoration and owned credential/staging/input/transport cleanup remain
required. Recorded serial has a [separate Ubuntu qualification](#ubuntu-recorded-serial-preparation). This
supplies no customer or E2E acceptance.

### Fedora standalone serial preparation

The same standalone serial preparation and authenticated install/refusal
preparation aliases select Fedora's immutable native input before restoration.
Credential/getty preboot checks and the shared post-SSH Smoke readiness step
retain the Ubuntu ordering and input guards.

```sh
tools/run-tests system check_fixture_serial --vm 'f44,f45'
```

One real preparation history independently verifies native bytes, harmless Riley
runtime use, enforcing SELinux, exact native admissions/labels, input refusals,
no-write repeats and current attempt/boot readiness. It preserves product absence
and stops before console attachment, authentication, installation or worker input.
Host composition binds the aliases and preserves successful-install reboot versus
refused-install logout/no-reboot assertions; it grants no package/login acceptance.
Recorded serial has a [separate Fedora qualification](#fedora-recorded-serial-preparation).
Watched restoration and owned cleanup are required;
this supplies no customer or E2E acceptance.

### Ubuntu recorded serial preparation

`controller_qualification.E2E_CASES['gdm-observation']` uses
`serial_harness.record_serial_journey` under the real `execution.ScenarioContext`
and recorder. It selects Ubuntu's immutable native input before restoration,
preserves credential/getty setup before boot, and reuses Smoke's post-SSH
readiness before the first reply. Separate package-only delivery remains deferred
until native readiness. The recorder saves the selected input and its manifest,
VM, boot and attempt binding in a durable observation before acknowledging ready.

```sh
tools/run-tests system check_fixture_recorded_serial --vm u26
```

This preparation-only check runs the actual recorded caller once, independently
verifies the 12 native files and harmless Riley runtime use, and checks missing
or incompatible inputs, no-write repeats, product absence and fresh readiness.
It stops before starting a serial worker, attaching a console or releasing input.
The full scenario deliberately remains incomplete and rejected; no HAR09/HAR10,
login/logout, product or customer acceptance is claimed. Host checks preserve
those stage, private-seal, recipient, continuity and owned-shutdown guards.
The check requires recorder/collector closure and watched
baseline/credential/staging/input/transport cleanup. Its child owns the ordinary
result and command-log allocation; no proof archive is required.

### Fedora recorded serial preparation

The same recorder/`ScenarioContext` preparation selects Fedora's immutable native
input before restoration, preserves credential/getty setup before boot and binds
the input and fresh readiness durably before the ready reply.

```sh
tools/run-tests system check_fixture_recorded_serial --vm 'f44,f45'
```

One actual recorded preparation independently verifies the 12 native files,
harmless Riley runtime use, enforcing SELinux and exact native admissions/labels.
Input refusals, no-write repeats, product absence and current attempt/boot readiness
pass through the same shared helper. Recorder/collector closure and watched
baseline/credential/staging/input/transport cleanup are required.
The check stops before worker or serial input and deliberately rejects the
incomplete full scenario. It supplies no HAR09/HAR10, login/logout, product or
customer acceptance. Unchanged Ubuntu preparation and shared safety proof remain
applicable; host composition preserves the recorder's stage, seal and shutdown guards.

## Idle fixture maintenance refresh

Supported Ubuntu and Fedora releases provide a dedicated product-free maintenance
mode with the fixed `trusted-hard` subset. Select one registered VM:

```sh
tools/test-vm --vm NAME start --fixture-maintenance
tools/test-vm --vm NAME sync-fixtures
tools/test-vm --vm NAME stop
```

On Fedora, refresh preserves enforcing
SELinux, exact file labels and the finite native trust entries; vendor and product
policy remain unchanged.

The first sync builds and retains authenticated host input A. After fixture source
edits on the host, repeat sync to build and retain B in the same host owner,
verify A and B, and replace only the
same selected destinations and exact native entries. An unchanged selection
only verifies; it does not rewrite payloads or native policy. Refresh does not
rebuild product packages or snapshots.

The exclusive maintenance owner proves an idle login-session boundary before
fixture use. Only the greeter, root/greeter service managers and the owner's
root SSH observation are allowed; other or unknown sessions refuse. A bounded
wait permits prior owned root SSH sessions to close. Foreign owners and active
workers refuse. Arbitrary guest commands, probes, reboot or keyboard input retire
refresh eligibility before acting. Read-only status, screenshot and domain or
snapshot observations preserve it.

Readiness binds the exact VM UUID, boot, run, input and diagnostic generation.
The owner persists pending state before fixture use and publishes readiness only
after byte, native activation and runtime verification. Uncertainty makes the
maintenance generation unavailable until normal owned stop/recovery. Both inputs
remain retained through cleanup. Interrupted record cleanup after completed
recovery requires independent exact off-state, configuration, snapshot and guest
audits. This route does not refresh active scenarios, change subsets, promise
same-boot rollback.

`tools/run-tests system --vm 'u26,f44,f45' check_fixture_live_refresh`
selects this engineering boundary across the registered release families.
Its two phases use A before editing/building
B on the host, then independently verify/use B in the unchanged boot/domain,
preserve baseline/app snapshots and unrelated state, and repeat without writes.
A real staged lost reply on Ubuntu proves unavailable readiness and owned recovery.
Fedora reuses that unchanged failure/recovery proof and independently qualifies
its same-boot replacement, native activation, enforcing labels and no-write repeat.
Focused host checks cover busy/session/worker, foreign-owner, corrupt-input and
different-subset refusal before writes. The watch starts before each phase's
report owner so its retained storage cannot hold the next phase's report lock.
This supplies no customer or E2E acceptance credit.

## Retained-session native dependency update

Stable ID **289** is pending and has no executable binding for the rebuilt
session. Its old private-manager, generation and loader-refusal history is
retired. The required real dependency update, continued permitted use, normal
exit and fresh-entry outcome remains with C09c1 and final C10 mapping in the
[C04a dispositions](../../docs/SystemDesign/Kiosk-Confinement.md#c04a-installed-engineering-dispositions).
Historical receipts retain their original inputs and cleanup; they grant no
current-candidate qualification.

The [finite native input builders](Environment.md#verified-finite-native-transaction-inputs)
and independent integrity checks remain available. Preparing their package pair
does not make this pending selector runnable or provide an installed result.
The runner refuses the pending history before collecting cases or preparing
inputs. Renew the complete history through a registered current composition
before consuming it.

## Aggregate scheduling

Ordinary and repair VM work use the single
[pass coordinator](../README.md#vm-dispatch-and-upstream-sync). Ready equivalent
VMs take eligible work in dispatch order, including indivisible histories, area
attempts and standalone checks. For equally ranked work, admission balances
available families and rotates ties. Occupied families retain their full
coverage. Only the coordinator accepts attempt evidence after teardown and owned
cleanup. [Resume and recovery](../README.md#resuming-test-execution) preserve
original-VM uncertain ownership and independent family passing credit. Repair
adds bounded impact triage and serialized repairs through that same coordinator;
it owns no second family queue or VM dispatcher. Pending, shared or uncertain
impact holds new admission across participating checkout workflows. Every queued
repair interrupts its coordinator's admitted guest steps and waits for verified
cleanup before exclusive source edits; see the
[owned interruption contract](../README.md#scripted-repair-loop).
An evidenced isolated failure permits unrelated workflows to continue.
Each repair retains its own hold; one isolated
decision cannot clear another ticket's hold. See the
[repair loop](../README.md#scripted-repair-loop) for triage profiles, required-VM
verification and close-out. Rounds span all selected families and host work;
logical task charges do not multiply with the VM count.

`vm` and `all` include every runnable system and ready E2E case, for both
`tools/run-tests` and `tools/fix-tests`. System work comprises current-package
tests, three separate upgrade histories (287 policy preservation, 288 trusted
native fixtures and 320 saved time) and registered standalone checks. Bare
`system` schedules 287 and 288 for every eligible source release on each VM
family, and 320 from v2.0. `UPGRADE_HISTORIES` in the
[case registry](system_case_ids.py) owns both their omission from the
current-package suite and their separate scheduling. Selecting them by ID, as in
`tools/fix-tests system --id 320`, prepares the same inputs. Callers never supply a
source release. Each uses
the existing `--id N --upgrade-inputs` route and its independent preparation,
restore, failure reporting, resume prerequisites and cleanup. History 289 remains
pending and is never selected. Other pending/retired system IDs and pending E2E
variants remain excluded by their inventories; package-format-specific histories
retain their target filtering.

For a focused queue attempt, resume selection is applied before package input
preparation. A standalone check or upgrade history omits the unused
current-package suite's bundle and retains its own normal input preparation.

System standalone checks run through the guarded per-check launcher, including
named input preparation and fixture selection. The coordinator never calls
script bodies directly. The [binding inventory](system_checks.py) registers tests
positively; `tools/run-tests system --list` lists lifecycle selectors and standalone
registrations. `graphical-worker` and `package-notice`
are separate host categories and are excluded from system and VM selections.

E2E building blocks are not system tests, whether their complete consumers
are ready or pending. Language refresh, approvals, countdown/expiry, Parent
saves, catalogue operations, feedback, navigation and package lifecycle
qualifications retain their shared operations and guarded focused selectors.
Their presence as `check_*.py` files does not register them in system or VM
aggregates. The explicit `system CHECK` dispatcher can still launch a named
building-block qualification; that explicit route supplies no category membership
or complete customer acceptance. New wrappers likewise gain no registration.

VM-backed standalone checks join the [product fault verdict](../support/README.md#product-failure-observation-in-vm-cases)
through the same guarded launcher for explicit and aggregate execution. Each
owned guest contributes its current-build interval, including startup on a
fresh boot and clean installation when the check performs it. An upgrade
uses the existing current-build verification before opening that interval.
The runner collects before reboot and before shutdown or snapshot restoration.
Observation stays active with both Watch feeds off. Non-booting diagnostics,
operational recovery of earlier runs and probes confined to a verified
product-free baseline without the installed test transport have no current
product interval.

A standalone pass requires both the original checks and complete fault
observation after owned cleanup. Deliberate faults use allowances restricted to
the asserted action window and exact component and category. Unexpected faults
use the named check's ordinary failure path. Sole observation blockers retain
the check's pending status for resume and emit an observation-specific result
after verified cleanup. Independent assertion and cleanup failures keep their
original outcome and diagnostics.

Standalone registrations protect credential-recipient refusals, single-use
challenges, privileged worker containment, immutable fixture integrity, native
package-manager hooks, and engineering faults/confinement/recovery with internal
witnesses outside customer composition. A fault history retains its own normal
public recovery control. The active-grant disable check runs only its engineering
attempt; its separate public-only attempt belongs to E2E.

The same [assertion boundary](../../docs/TestAutomation/UI-and-E2E-Coverage.md#reuse-of-system-coverage)
applies to system tests. Their explicit persistent registrations retain direct
system-bus caller/role and authentication-authority checks, internal package
payload/reboot/PAM witnesses, native policy/UID isolation, lifecycle ownership
and injected-fault recovery. These are not public E2E building blocks simply
because a customer journey uses the same feature. Register no public-only
qualification in system, including while its E2E consumer is pending. Preserve
stable IDs for historical references when a binding is removed.

Operations and focused diagnostic routes retain their existing scope:

- `check_test_recovery`, `check_graphical_recovery`, `check_system_recovery`,
  `check_tmp_storage`, `check_tmp_storage_cleanup`, `check_storage_migration` and
  `check_retained_runs_cleanup` are operational recovery, inventory or maintenance
  commands. They stay explicitly callable without test registration. Required
  owned recovery still runs through the normal execution preflight.
- The host `package-notice` category requires host-native APT/dpkg (Ubuntu or
  Debian). Other hosts omit it from aggregates and refuse explicit execution.
- Standalone fixture provisioning, snapshots, live refresh, transfer, serial,
  recorded serial, system preparation and product-free E2E preparation
  qualifications are explicit engineering probes without system test
  registration. The graphics attachment API comparison/trace probe likewise
  remains diagnostic. Their guarded explicit selectors remain available when changing
  those mechanisms. Product journeys still exercise their normal preparation
  and shared runtime guards. `check_fixture_e2e_installed` checks immutable
  installed inputs and readiness across both restore routes. Credential, worker
  containment, ownership, recovery
  and verdict safety checks remain in their existing owners.
- Standalone graphics smoke, graphics transport, serial transport, credential-free
  VT6 fixture-prompt inspection (`check_graphical_vt6_prompt`), spectator
  (`check_e2e_watch`), upgrade-asset transfer and repeated-operation stage-label
  qualifications have no system registration. These qualify harness availability or
  presentation rather than product outcomes or a distinct essential safety
  boundary. Explicit engineering selectors remain available. Product journeys,
  including real upgrades and repeated operations, retain their preparation,
  credential-recipient, ownership, cleanup and verdict guards. Dedicated
  credential, VT6 authentication and worker-containment checks remain scheduled.
- `check_e2e_desktop_language` is a building-block product-free
  AccountsService fixture qualification. It sets a desktop language and checks
  fixture/provider preservation without exercising the product. Its explicit
  engineering selector and direct account/input safety regressions remain;
  installed product language and localization remain owned by E2E.
- `check_e2e_gdm_product_free` is a building-block product-free GDM
  navigation qualification. It repeats account focus, credential-prompt opening
  and return without installing or exercising the product or entering credentials.
  Its explicit engineering selector remains available; product lifecycle journeys
  and dedicated credential-recipient checks retain their shared guards.
- `check_e2e_app_row_observations` is a building block duplicating the complete
  App Limits row read in `check_e2e_native_fixtures`. Both use the shared
  `read_rows` composition, reject wrong-child/page observations and independently
  reread unchanged allowed rows. The native-catalogue building block additionally
  verifies the fixture catalogue. The explicit row-reader selector remains
  available for focused engineering diagnosis; customer journeys retain their
  own child discovery and catalogue assertions.

Dormant Parent About/access wrappers and duplicate MATE-prompt, toggle and
expanded-time wrappers have been removed. Their product coverage remains in
the customer cases and their shared building blocks; `check_e2e_auth_prompt`
retains its distinct credential-proof/refusal assertions in system.

Routine desktop navigation, synthetic-file operations, native fixture app use,
Chinese asset reads, observation traces and bounded waits no longer have
separate qualification entry points. Product journeys still use their shared
helpers and runtime guards. Historical qualification names in the
[catalogue](../../docs/TestAutomation/E2E-Building-Blocks.md) and completed queue
rows record past results, not commands to recreate or rerun. Regressions belong
to the affected product consumers or focused critical-boundary checks under the
[test scope mandate](../../docs/Mandates/Test-Scope-Mandate.md).

Standalone text replacement, single-bold formatting and Shell search-result
observation also have no separate entry points. Feedback journeys retain text
editing and full formatting coverage through `check_e2e_feedback_formats` and
the other feedback checks. `check_e2e_shell_search` retains both administrator
Parent search launch and standard-account unavailability, replacing the separate
Parent launch wrapper. Shared helpers and input guards remain available.

Retained non-product qualifications protect credential recipients, execution and
evidence integrity, resource ownership or concrete unsafe privileged changes.
Fixture refresh qualification
is a finite test of maintenance behavior; it is distinct from invoking a
maintenance operation. No excluded test-tool UI tests or task-history tests are
recreated. Integration passes are checkpointed per check only after successful
exit and cleanup; failures and interruptions replay that check, while completed
checks are retained. A failed guarded VM attempt stops subsequent attempts even
when independent host tests were allowed to continue after errors.

## Running the current installed suite

For fault-verdict engineering qualification, use these focused `system CHECK`
selectors through `tools/run-tests` with the selected Ubuntu test VM:

- `check_e2e_kiosk_feedback_confinement` exercises the allowed broker outage
  and verifies recovery through the installed report journey.
- `check_e2e_unexpected_product_report` keeps that journey and removes the
  kiosk dependency allowance so its otherwise passing assertions yield a fault
  verdict.
- `check_product_fault_log_only` waits for the broker's log-only reconciliation
  fault and verifies that its preference read recovers.
- `check_product_fault_expired_allowance` repeats the same broker failure
  after its allowed window has closed.
- `check_product_fault_reboot_departure` and
  `check_product_fault_reboot_startup` put one broker fault on the respective
  side of an owned reboot. The departure witness runs after the pre-reboot
  checkpoint. The startup witness runs before the SSH service can handle
  commands. Both cases require proof of the changed boot, the actual
  fault and recovered usability before the shared verdict runs.
- `check_product_fault_reboot_both_edges` combines the two witnesses in one
  owned reboot to verify that both records reach that case's verdict.

The negative selectors return ordinary failures after cleanup. Check the
passing case assertions and fault observation in the normal result. The
[shared observation contract](../support/README.md#product-failure-observation-in-vm-cases)
defines case attribution and incomplete observation. Use the public E2E case
`120` for the healthy reboot control.

Cases have permanent numeric IDs shown by `tools/run-tests system --list`.
Use `system --id N[,N...]` or the existing area/name selectors; combining the two
selector forms refuses. IDs cover parameter variants and remain the same across
lifecycle phases. VM watch recordings use these IDs under the
[shared recording contract](../README.md#vm-watch-recordings).

Authorization uses explicit equivalence-class inputs rather than a complete
method/identity matrix. Every currently covered method retains child, parent
and kiosk calls; targeted checks retain locked-administrator management,
ineligible callers/targets/approvers, both directions of child isolation and
component impersonation. Real authentication, live role changes, deleted and
remote accounts, disconnects and mid-prompt changes remain separate histories.
Removed combinations keep their numeric IDs reserved as retired; surviving
selectors and IDs do not change. Shared request and account-state helpers keep
observations fresh within each independently selectable case.
Agentless permission cases reuse guarded caller connections within the module;
authentication and disconnect histories retain their own callers. Denial groups
compare account state once after their rejected calls, with no intentional
mutation between the two observations. Mid-prompt target-role changes retain
both request routes; shared approver-role and preference revalidation use one
route each, inside the two surface-specific groups (IDs 257 and 258).

Short permission cells are combined into seven method families, plus focused
cross-child read/write, private-record/log, invalid-target, icon and role-change
groups. Each family retains every previously selected input and reports its
method/role or mutation boundary. Enforcement has three bounded groups for
kiosk integration, command/whitespace/catalogue policy and native-probe recovery;
future-pattern, missing-launcher and expiry histories remain independent.
Authorization and enforcement already share VM preparation within their area
attempts; their runtime savings come from reused caller processes and fresh
multi-account reads through one observer connection, not fewer VM restores.
The command/whitespace/catalogue group also shares one verified administrator
caller; each policy stage still restores its own state before the next stage.

`package` → `test_pam_environment_installation_variants` selects four independent
baseline histories (IDs 283–286): plain, distro profile, administrator override
and pending vendor replacement. Each keeps initial installation, reboot, saved
policy/reconfiguration, administrator-denial and restored-input retry, another
reboot with native enforcement, removal and the removal reboot together. The
controller collects each phase before reboot and restores only after the whole
history. Ubuntu's plain input disables only the optional LXC profile through
`pam-auth-update`. Fedora's plain input retains its baseline stack. The profile
input uses `authselect` to select the shipped SSSD profile for GDM or enable
password history in the shipped `local` profile for Plasma Login Manager.
Both inputs preserve baseline features and required modules. The history checks
the selected rules through reconfiguration and restores the original selection
and native rules after removal.
The administrator case records its original local `systemd-user` bytes for exact
removal restoration. Its temporary `gdm-password` authentication and account
denials remain authoritative; restoring the unchanged owned file permits a fresh
empty-token authentication/account call. The pending-vendor case preserves the
unused vendor candidate and the effective service files across successful
reconfiguration, then retries after removing only its own unchanged candidate.
Unselected valid vendor text does not veto configuration. Current finite distro
PAM readiness replaces private attestation, and removal uses the shared current
lifecycle restoration checks. These ported inputs still need installed
qualification; host composition and historical receipts do not qualify them.
These are engineering histories, not customer UI journeys.

```sh
tools/run-tests system --vm NAME --area package --test test_pam_environment_installation_variants
```

For implementation, use the [E2E building blocks](../../docs/TestAutomation/E2E-Building-Blocks.md).
The current controller executes the registered installed/reboot/removal/authorization/
enforcement/session scope when unselected. F1 can list the registered `package`, `removal`, `authorization`, `enforcement`, and `session`
cases and their explicit prerequisite closure without artifacts, root access,
or VM operations:

```sh
tools/run-tests system --vm NAME --list --area authorization
tools/run-tests system --vm NAME --list --area authorization --test 'test_real_selected_parent_authentication[child1]'
```

Bare `tools/run-tests system --vm NAME` builds its required package input automatically;
combinations including `host` reuse host's qualified input when its format matches
the verified VM baseline. Fedora selects RPM inputs; Ubuntu selects DEB inputs.
`tools/run-tests artifacts prepare --for-vm --vm NAME` prepares the same inputs
for focused `system --artifacts PATH --area AREA --test CASE` runs. Format
selection uses the pinned baseline's read-only probe; it never infers the OS
from the VM name. RPM preparation builds fresh; DEB retains verified cache reuse.

Installation/reboot package checks start from `onpc_baseline`. The controller
passes the explicit phase to the package check: before reboot, broker activation
must succeed while `ListManagedUsers` must return the exact `RebootRequired`
D-Bus error; after reboot, that method must succeed. A transport error or another
refusal never satisfies the reboot gate. Diagnostics-only activation must preserve
generated policy state before reboot; policy generation is required afterward.
Authorization,
enforcement and session checks restore the retained `onpc-v<release>` app snapshot
before each area, using the same shared preparation as
`tools/prepare-appsnapshot --vm NAME --y --overwrite false` and E2E. A missing version snapshot
is installed, rebooted and captured once. Existing snapshots are reused only when
their recorded package digest, baseline identity and installation recipe match;
otherwise shared preparation refreshes them automatically. Test-only edits do
not invalidate the installed snapshot. Guest Python dependencies are discovered
from imports and transferred in a fresh, verified payload for each attempt.
Each restored area refreshes its guarded helpers and verifies installed package
readiness before its tests, without reinstalling. Completed app snapshots remain
available after tests; final cleanup still audits and restores the outer baseline.
Partial post-install selections no longer run fresh-install assertions as
prerequisites. Full runs retain all explicit package lifecycle checks.

For kiosk-derived graphical qualifications, the per-check launcher prepares the
app snapshot from the same verified package bundle that the check will use.
Preparation reuses a matching online or offline snapshot for standard installs
and captures an online snapshot when one is missing or stale. Each check still
verifies the frozen package, baseline and installation recipe before restoring
the snapshot. Reports keep the saved snapshot identity separate from the
staged input archive identity. The kiosk
entry qualification retains bounded private login and MAC diagnostics on failure.
For live diagnosis before acceptance, `tools/test-vm --vm NAME reproduce-kiosk-entry`
uses the existing owned maintenance envelope and public station-entry mechanics,
stopping before request-form validation. Inspect that same running instance with
`exec`, then finish with `stop`; this route supplies no acceptance result.

`package` → `test_kiosk_account_classification_survives_reboot` keeps native
admission/confinement and real GDM entry in its fresh-install/reboot attempt.
Before the installed phase's deliberate metadata/fault fixtures, the shared
[`observe_activation`](../e2e/kiosk_entry.py) leaf focuses the exact station
through the public greeter adapter, freshly checks its keyboard recipient and
submits Enter once under the same VM lease and boot guard. Before reboot it
requires the owner-scoped restart modal with policy controls unavailable; after
the real reboot it requires the usable public request form and no restart modal.
The first entry renews the installation's existing product-free greeter in the
same boot, refusing renewal if a personal graphical session is present. The
rebooted entry follows the complete native matrix and retained-metadata checks.
Both phases census every kiosk process/thread with the full required role set,
then exit through public controls and independently observe usable sign-in.
The runner retains `gdm-installed.json` and `gdm-rebooted.json` beside the native
JUnits, binds the exact host observer/transport source hashes, and checks boot
and execution-rule continuity around entry. No app snapshot replaces either
phase. This system history supplies no general customer E2E completion.

`check_e2e_kiosk_configuration_recovery` selects one owned same-package
configuration interruption at the first-configuration owner's `pam-ready`
boundary. It retains native refusal and ordinary-account controls, restores the
exact command wrapper, and uses supported configuration retry. The same
installation then runs the short public entry, no-grant controls, genuine
approval with independent time readback, exit and fresh usable reentry. This
finite recovery binding is separate from the product-free multi-fault history
below; it does not resolve the documented concurrent administrator-expiry
provenance limitation. Ubuntu's expected APT failure report must be absent
before injection and match the exact package/version and injected exit 79 before
the recovered test marks only that pinned report seen, preserving its bytes.
Unrelated reports and unknown modal guards remain unchanged. Ubuntu 26.04 and
Fedora 44 passed the complete history and owned cleanup without product changes.

`check_e2e_kiosk_update_reentry` reuses the genuine prior/current package inputs,
guarded installation/reboot helpers and the same short public usability history.
It starts from the product-free baseline, installs and activates the prior
release, updates through `make install`, then observes the candidate's required
reboot before public approval/time readback and fresh entry. Ordinary fixture
account identities/groups remain unchanged. Both targets passed with owned
cleanup; see the [finite binding](../../docs/TestAutomation/E2E-Building-Blocks.md#entry-after-a-relevant-update).

`package` → `test_first_configuration_interruption_retry` starts from the
verified product-free baseline in its own attempt. Its `first-configure` phase
owns fresh installation, failures after visibility publication and after current
PAM activation but before configuration commit, the already-passwordless owned retry, and successful
configuration. Native account admission must remain denied while configuration
is incomplete; ordinary-account controls precede the denials. The controller
also verifies that successful retry clears the kiosk's failed user manager,
excludes it from native package-trigger enumeration and permits a kiosk-scoped
wildcard reload without starting a user manager or requiring its bus. The controller
then reboots normally and runs `first-configure-rebooted` against the same
identity, routing and enforcing execution boundary. Both phases retain exact
JUnit identities and raw diagnostics. An app snapshot or previous-version input
cannot supply this initial state; resume replays the whole unfinished history.
On Ubuntu the history now requires the baseline's real LXC `cgfs` session profile
in both shared session stacks before installation, after retry and after reboot.
Its fixed compatibility receipts prove that the optional module was active;
absence, comments, duplicate entries or changed controls/options cannot become
a compatibility pass. The earlier implementation's native mapping and confined
callback witnesses and its installed acceptance, including failed-manager
recovery, are historical under
[the accepted installation receipts](../README.md#core-installation-and-runtime-compatibility).
The port retains case 4 and the complete reboot endpoint; its changed inputs
still need installed qualification. Current fault inputs use owned wrappers
that refuse only the exact `install -o root -g root -m 0644` publication from
`/usr/share/oh-no-parent-control/99-oh-no-parent-control-allow.rules` to
`/etc/fapolicyd/rules.d/99-oh-no-parent-control-allow.rules`, and the exact
`systemd-sysusers malcontent-timer-extension-agent.conf malcontent-timerd.conf malcontent-webd.conf`
invocation after distro PAM activation. Neither command executes at its selected
pause. Private command witnesses prove the actual fault was reached; an unrelated
package failure or absent completion marker alone cannot count. Mount identity,
native empty-token authentication/account results and retained expiry are
independent observations. Ubuntu's vendor account stack maps expiry to its
requisite denial. After Fedora PAM activation, GDM and systemd-user reach vendor
expiry while login/sshd receive the shared service-boundary denial. The installed
lifecycle's read-only expiry reader keeps shadow credentials out of the recorder.
No product test hook or second installation route is used.
Ubuntu dependency configuration can enable newly unpacked default profiles
before the product's explicit activation. For the first interruption only, an
owned wrapper delegates those default updates to the real `pam-auth-update`
with public `--disable` flags for the two product profiles. The test verifies
their absence at the pause; the product's later explicit `--enable` call and
all final admission assertions remain intact. This engineering fixture ensures
the missing-shared-gate interval is actually exercised.
As in removal recovery, DEB retries finish the verified already-unpacked
configuration through native `dpkg --configure`; APT cannot reinstall its
half-configured same-version state. Payload installation and RPM retries use
the frozen checkout's `make install`. Both retain the original activation
comparison and require the restart request before the controller's real reboot.
Identity continuity reuses the existing fresh AccountsService startup oracle:
the native daemon makes a new cache private at startup while all cache bytes,
ownership and extended attributes remain exact. The broker's native private
state-directory group normalization likewise preserves the marker inode,
root ownership, private mode and bytes; every other identity field stays exact.
The reboot endpoint checks selected session/PAM composition and both ordinary
roles' real execution and scope controls with Fedora SELinux enforcement enabled.
It supplies no removed private-policy or execution-fence proof. Deliberate reachable
escape-route checks remain with their independently allocated histories.
On Kubuntu and Fedora KDE the history probes the `sddm` or `plasmalogin`
service in place of `gdm-password`. On Kubuntu its second fault refuses the exact
`systemd-tmpfiles --create /usr/lib/tmpfiles.d/oh-no-parent-control-plasma.conf`
that begins the owned SDDM/Plasma activation after distro PAM activation. At
that pause the gate wraps the Plasma entry, the SDDM drop-in is absent and
installed readiness refuses. On Fedora KDE it refuses the bus reload that ends
the activation: the PAM files are written, while the station's shell link and
the activation marker are absent. The station has a native empty password while
account expiry denies admission. After retry, a standalone account check of the
login manager must fail with the shared route's journal record because it has no
verified greeter request. After reboot, the controller opens
the station from its tile and exits to the account list through the
guarded request-station route.

`enforcement` → `test_kiosk_execution_confinement` includes checks of the installed
`gdm-password`, `login` and `sshd` account stacks through libpam's `pam_start`
and `pam_acct_mgmt`, with individually bounded workers and `pam_end` readbacks.
Ordinary-account controls and dedicated kiosk admission precede exact kiosk
permission denials. Public AccountsService changes exercise an installed
alternate session and invalid saved transport; each refused attempt must repair
the dedicated default and permit a fresh retry. Effective SSH configuration
must select PAM and the tested service. The test opens no session and changes
no authentication credentials or shell. It qualifies installed account/routing
admission, combined with the separate final-exec matrix; it does not establish
graphical login, session-stage transport checks or customer-journey acceptance.
Fedora's kiosk GDM workers reuse the final-exec matrix's private interpreter
fixture in the real `xdm_t` caller domain and verify that domain before libpam.
This preserves the native named transition for the admission lock after reboot;
an unconfined synthetic caller must not create that inode with a different type.
The fixture changes no policy or runtime-lock label and cleans up its own
interpreter after success or failure.

The [current engineering disposition map](../../docs/SystemDesign/Kiosk-Confinement.md#c04a-installed-engineering-dispositions)
owns cases 267–271 and 289–294. Only 267 (installed session composition),
268 (account/routing admission) and 271 (ordinary-role controls) retain assertions,
combined under runnable case 267; IDs 268/271 are retired and reserved.
Cases 269/289/290/291/293/294 are pending with explicit
surviving behavior and receiving tasks; 270/292 are retired private-mechanism
witnesses. Numeric IDs and original evidence remain reserved.

The shared census now observes session/service identity only and explicitly
reports that confinement is unqualified. Public form, approval, Preferences
and feedback results remain independent. Optional notification/agent services
do not veto the form. Private namespace, generation, retained-view, ambient-mask,
global material and continuous native-library assertions are removed together
with their workers and host doubles. Registration and host checks supply no
renewed installed qualification.

`test_kiosk_shared_integration_scope` retains both ordinary account roles,
finite current distro-PAM readiness, ordinary vendor processes/services and
usable shell/Python/GJS controls. It stops only its recorded manager invocation.
It does not authenticate graphical login or certify vendor/administrator denial
variants. Those installed histories remain separate obligations.

The `removal::test_remove_reboot_reinstall` selector starts product-free and
keeps installation, configuration,
refused removal of an edited owned integration, retry, erase, reboot, health
verification, reinstall, package-delivered purge and a fresh reinstall in one
guarded attempt on either distribution.
The same case executes across five explicit lifecycle phases; a failed phase
stops later transitions. Package checks are its installation prerequisites.
Desktop health waits for logind to leave its opening state within the existing
deadline before requiring an active scope and a responsive GNOME Shell.
Prerequisite-only installation phases check package readiness before and after
reboot, the initial reboot request and the changed boot with its cleared request.
Comprehensive kiosk classification, metadata and graphical-entry assertions run
when their package case is selected, rather than in every removal history.
System 5 is the single selected fresh-install/reboot history, including the
installed-component, initial restart-request and changed-boot assertions.
System 1 combines the lightweight package/reboot checks formerly selected as
systems 1–3; systems 2–3 remain reserved and retired. System 1 remains explicitly
selectable, but is omitted as a selected case whenever system 5 is selected.
Its prerequisite executions omit kiosk mutations and graphical activation, and
reconstructing a dependent history cannot pull in selected system-5 behavior.
The family queue therefore schedules one installation history while retaining
each dependent history's readiness. See the
[installed-package reboot observation](#installed-package-reboot-observation).
On Kubuntu and Fedora KDE the history captures and restores the login manager's
and native KScreenLocker PAM services and checks GNOME extension state only where
GNOME's schema exists.
Before removal, the active Plasma integration must be ready even when GNOME is
also installed. Clearing any recorded GNOME extension state remains a removal check.
Like a computer in use, the child first signs in to Plasma once at the greeter.
On Kubuntu the package is then installed with its recommendations, so both GNOME
Kiosk example sessions stay installed throughout. Fedora KDE may also have GNOME
installed; the package must add neither GDM nor GNOME Shell.
Removal must drop the owned SDDM drop-in or Plasma Login Manager adapters and
markers, the station's shell link, Plasma environment
scripts, locker socket and policy, and session-gate overrides. An administrator's
locker configuration and the distribution's Plasma files survive. Fedora also
requires no `onpc-*` SELinux module, the original authselect selection and the
restored policy's labels on the sign-in and Plasma files. An edited
`/etc/pam.d/kde` is the representative Plasma-owned conflict. Synthetic station
admission and the held lease use the shared `login` account gate, which takes
the same lease; the login manager's own account step must refuse without its
station authentication. The greeter still running after removal or purge may
show the station's tile, but pressing it must open nothing. After the reboot the
tile must be gone. The controller then signs the
child in with a password, with the session menu untouched. Plasma must
open rather than a now visible example, and the same desktop must lock and
unlock natively. Before the purge SDDM remembers the
gated copy, which removal points back to the original entry. Plasma Login Manager
remembers each account's desktop by file name. Desktop health then requires
Plasma's screen saver service in place of GDM automatic sign-in, GNOME Shell
and the separate password probe.
After removal the parent turns on Qt accessibility and signs in again. The
package is reinstalled from that open desktop, which must stay in front. Its
Plasma launcher then finds Parent as the top result and opens it once; Close
dismisses the restart notice. Before the reinstall reboot the child opens the
Child App: Close on the restart notice keeps the boot, and Reboot now from the
reopened app restarts to a usable greeter.
On DEB targets removal also seeds Hard for the Firefox Snap, as in
[system 323](#firefox-at-desktop-entry): the child's launch is denied and
another child's allowed. Removal must retire the kernel pins and per-account
markers and allow the child's launch again.
After the reinstall reboot each `/etc/pam.d/kde*`
wrapper must name its native rules. On Kubuntu the dpkg trigger must watch every
KScreenLocker service that Kubuntu's packages ship. The examples stay installed
and hidden from SDDM's menu, and the station tile is selected for the
Breeze-based theme.
The controller signs the child and parent into Plasma, locks both and returns
to the greeter. The child's live session has the distribution's look and feel, as
does a fresh account, while an explicit personal choice is kept. The parent's
sign-out brings the child's lock screen forward. Its password box stays open
for over five minutes, then a real password unlocks the same session. Parent
then names the system as experimental, or shows no platform notice once the
installed support map marks it as supported. The greeter still remembers
Plasma for each account. Only then is the paused balance with soft-app time
seeded, because a child's sign-in would start it. The station is then opened
from its tile, and its lease must be held. The same package is reinstalled.
Parent is still open on its locked desktop, so its background refresh may record
the broker's [pause for the package change](../../docs/SystemDesign/Frontends.md#main-flows).
Configuration must close the station and release the lease. logind must not
warn that the login manager changed terminal while the station's was being
reset, the [race behind a black screen](../../docs/SystemDesign/Lifecycle.md#startup-sign-in-and-update-lifecycle).
Both locked
desktops must be retained, and the greeter must be reachable. The login manager may hand
the seat to a retained desktop, whose lock screen returns to the greeter.
Saved choices and the exact balance must be unchanged before a fresh station
entry. Cancel must return directly to the account list. The station's user
manager then stops before the purge.
After the purge reinstall on Kubuntu an administrator's `/etc/sddm.conf` theme must
survive a further reinstall and removal, with no station tile selected.

`removal::test_aborted_cleanup_rollback_retry` is the focused aborted-cleanup
rollback and owned-retry history. List it with
`tools/run-tests system --area removal --test test_aborted_cleanup_rollback_retry --list`,
then execute that same selection with `--vm NAME` and without `--list`.
It starts from the accepted product-free baseline, installs and reboots in one
guarded attempt, and preserves the independently measured original PAM oracle
in `before.json`. It has two package prerequisite executions and two recovery
executions. The logical phases `rollback-installed`, `rollback-rebooted`,
`rollback` and `rollback-rearmed-rebooted` keep progress, JUnit and result
identities distinct; package assertions
receive the established `installed` and `rebooted` semantics.
After native rearming, a real reboot retires cached native PAM workers before
the same history verifies restored protection and finalizes removal.
This focused route accepts the current package only; combining it (including
unfiltered removal/system selection) with `--previous-artifacts` refuses before
VM acquisition because upgrade does not preserve its independent original PAM
oracle.
An unfiltered removal/system run gives this history its own baseline attempt,
so earlier erase/purge phases cannot supply its initial state. Failure stops
later phases and uses the shared lease cleanup and evidence collection.
`tools/run-tests --resume` preserves the original selector and replays the whole
unfinished focused history, including its installation/reboot prerequisites;
completed independent histories retain their passes. App-snapshot bootstrap
retires its old payload, including `before.json`, so this original-PAM history
does not start from an app snapshot.

`removal::test_interrupted_finalization_retry[denial-publication]` and
`[account-finalization]` are separate continuous focused
histories with the same baseline and two package prerequisites. Each uses its
variant name for the first recovery phase and `<variant>-retry-rebooted` for
the second; package phases are `<variant>-installed` and `<variant>-rebooted`.
Selection, frozen inputs, JUnit identities, failure stopping and complete replay
use the same controller metadata as rollback. Quote the full parametrized case
when selecting it. Previous-package and app-snapshot starts refuse.
The historical `denial-publication` label now interrupts the exact native
account-expiry command after the current lifecycle saves its quarantine journal.
The second history interrupts native account finalization after real payload
erasure. Owned mount identities and exact native-command witnesses must match;
unrelated command failures supply no interruption proof. The surviving-account
interval requires native account-expiry denial through both service stacks,
successful ordinary-account controls, unchanged vendor service files and the
exact UID-bound recovery journal. Fresh installations publish no private MAC
policy or service-level removal denial. Case 10 (`mac-unload`) is retired and
reserved; its surviving quarantine/finalization outcomes remain in cases 9/11.
Legacy migration and its standalone PAM barriers remain covered separately by
the package configuration/removal and embedded-finalizer host regressions.
Across reboots, home identity uses the filesystem UUID, Btrfs subvolume when
applicable, inode, owner and mode. Same-boot fault cleanup still requires the
exact device, inode, pinned descriptor, mount namespace and mount inventory.
Only native owned retry may restore original PAM after account deletion.
`removal::test_ownership_refusal_retry` selects three bounded ownership
histories; a full bracketed selector selects one. Case 12
(`[systemd-user-edit]`) covers the distro PAM selection authority's edit and
link conflicts. Case 14 (`[systemd-user-link]`) covers redirected child-trust
and fallback-rule records. Case 16 (`[confinement-record-owner]`) covers the
account-expiry journal's owner, link and UID conflicts. Historical IDs 13, 15,
17 and 18 are retired and reserved; their assertions remain in those groups.
Each group starts with its own baseline installation/reboot, then exercises its
two or three conflicts serially. Every conflict retains refusal, exact
restoration, rearming, a real reboot, fresh protection/identity checks and
successful native removal. Between conflicts, normal reinstallation and another
observed reboot establish a fresh installation, and public policy controls
restore the owned child's defaults before applying the next fault. This removes
four baseline restore/bootstrap/cleanup cycles; it retains every conflict's
installation, recovery reboot and successful removal.
The journal is created through lifecycle preparation,
then released through verified rollback after exact conflict restoration; no
legacy record is invented for a fresh installation.
Native refusal must preserve the exact conflict inode, metadata, bytes or link
text and referent, recovery records, enforcement and ordinary-user access.
Fixture cleanup restores only that recorded conflict; full owned integration
verification precedes each recovery reboot and successful native finalization.
Family resume reconstructs the
unfinished group's predecessors from its baseline without splicing restored
guests. Retired results never grant acceptance to the new combined phases.

`removal::test_identity_filesystem_refusal_retry` selects five histories. Case 20
(`[home-owner]`) pairs home owner/link refusals, and case 23 (`[state-owner]`)
pairs saved-state owner/link refusals. Each must recover, pass the same complete
postboot checks and finish native removal before reinstallation for the next
fault. IDs 21 and 24 are retired into those pairs. The
wrong kiosk-marker UID (19), mounted home (22) and mounted saved state (25)
remain independent: their distinct payload-erasure/finalization outcomes cannot
supply the verified installed state required by a continuation. Together with
the ownership groups, the focused refusal histories remove six baseline
restore/bootstrap/cleanup cycles while retaining all fourteen individual faults,
recovery reboots and successful native removals. These are scheduling reductions,
not a measured runtime saving.

Fedora's account-finalization history uses normal reinstall, reboot and removal;
the separate failed post-erase/repeated packaged-purge history below retains its
additional native transaction. These engineering faults do not replace customer UI acceptance.
The finite `system_removal.py exercise-live-finalization VARIANT` diagnostic
dispatch calls the same first recovery function in owned maintenance. It supplies
no acceptance; finish maintenance cleanup before a fresh installed history.

`removal::test_rpm_posterase_recovery` is Fedora-only. Its four fresh package
prerequisites and two phases, `rpm-posterase` and
`rpm-posterase-reinstalled-rebooted`, form one continuous baseline attempt.
The packaged purge action must fail in real RPM post-erase cleanup with the
payload erased, native account-expiry denials and exact recovery records
retained. A pinned self-bind on the kiosk home and a foreign-owned sentinel
remain through normal `make install` recovery. A joined observer independently
requires restored native enforcement and a denied child launch while the
UID-bound quarantine journal remains.
Only then does the fixture resolve its exact conflict. A real reboot precedes
the repeated packaged purge, owned account/home deletion, exact original PAM
and authselect restoration, and ordinary-user checks under enforcing SELinux.
An explicit selection on another package format refuses before VM work; broad
selections omit this Fedora-only case there. Frozen inputs, failure stopping,
whole-history replay and owned cleanup use the same focused controller contract.
The finite `system_removal.py exercise-live-rpm-posterase` maintenance diagnostic
calls the same first phase and supplies no acceptance credit.

The five-phase selector's assertions cover cleared live restrictions/grants,
removed payload
and generated integrations, retained preferences/logs, unrelated account
preservation, native execution, GDM and password-login health, reinstalled
readiness, and fresh policy/request defaults after purge. Ordinary erase retains
preferences/logs; the explicit installed `oh-no-parent-control-purge --yes` action
deletes them through the native package manager and shared guarded cleanup.
Before the first installation, the guest independently measures the exact
`gdm-password` and `systemd-user` bytes, modes and local-versus-vendor selection.
Every removed/purged endpoint, before and after reboot, must match that witness;
the matching hashes and disposition are retained in each phase's JUnit.
When the selected installation case includes public GDM entry and exit, the
removal fixture waits for the identity-checked kiosk manager to become inactive
before starting its own manager for the native refusal check. This bounded read-only wait never
stops or adopts the preceding manager; a persistent or unknown state refuses.
The live manager's native PAM lease can also block Debian's abort-remove
rollback. The fixture verifies retained version, payload digests, PAM records,
policy and the unchanged live manager before releasing only its owned manager.
It then finishes any pending already-unpacked configuration with native
`dpkg --configure` and requires a fully configured package, unchanged PAM/policy
and the original account expiry before continuing.
For Ubuntu's two generated integration ownership copies, comparison permits
only the broker's `sudo` group changing to `root`, with identical contents,
root ownership and mode `0600`. First broker startup can assign its group to
the state tree; `postinst` republishes these private copies as `root:root` on
configuration retry. This preserves their root-only access and ownership proof.
For Fedora's private authselect record, the comparison after native reinstall
also permits `root` changing to `wheel` when configuration starts the broker
with its declared state-directory group. This exception applies only after
reinstall; refusal checks retain their existing comparison. Record presence,
contents, root ownership and mode `0600` must still match, and all other record
groups remain exact.
The `onpc.removal.active-kiosk-recovery-record-changes` JUnit property identifies
changed record paths and metadata/content fields without exposing their contents
or account values. It uses the already captured states and preserves the full
recovery assertion and its observation order.
Foreign-edit refusals verify the retained package version, payload digests and
policy before resolving the edit. If Debian's refused abort-remove leaves
configuration pending, the fixture restores only its unchanged owned edit and
finishes that already-unpacked configuration through native `dpkg --configure`.
Strict configured-package and unchanged-policy checks must then pass before the
successful removal retry. Payload installation and reinstallation use `make install`.
The same continuous history also holds a successful installed `gdm-password`
account handle in a bounded root worker before any kiosk credential handoff.
Ordinary PAM/native controls precede native removal's exact
`kiosk-admissions-active` refusal. The same live root holder, inactive kiosk
manager, payload, service/shared PAM stacks, authselect selection/profile,
account/home ownership, lease inode, recovery records and effective ordinary-user
access/child enforcement must survive. Loaded confinement must remain enforcing;
Fedora also checks its real `xdm_t` caller domain. Controller EOF releases the handle
through normal `pam_end`; a successful removal preflight and admission gates
precede the history's existing successful removal/finalization and reboot phases.
For focused engineering diagnosis, `system_removal.py exercise-live-refusals`
reuses the same finite hook/PAM checks and leaves the package installed. It records
native configuration status before and after recovery. Feed the current helper
and its matching `system_guest` dependency through the maintained
[maintenance stdin route](../../tests/README.md#live-diagnosis-before-another-repair-attempt),
preserving the original guest/input guards. Stop maintenance before the complete
registered history; this diagnostic supplies no acceptance credit.
Debian's reboot notice conffile intentionally survives ordinary removal.
Automatic GDM login
and API policy setup are engineering fixtures, not completed customer E2E
acceptance; the public removal/reinstall journey retains its own queue and
qualification requirements.

Ordinary removal and retained-state reinstall preserve the other account's full
preference and native-policy witness. Purge deletes every product preference
record, including personal-only language choices created during GDM entry, as
required by the [saved-data contract](../../docs/SystemDesign/Package-Removal.md#remove-purge-and-retry).
The other account's native policy must still match its independent original
witness after purge and fresh reinstall; its erased preference record must not
be replayed. Saved-data deletion and policy preservation are separate assertions.

The `session` area prepares its fixture across a second reboot, then uses the
shared guarded GDM password entry for the child. Offline recovery and the
service-by-service PAM expiry checks belong to the installed-expiry case in
`enforcement` and are not repeated during graphical preparation. The session
case establishes its own zero-time policy and extension setup.

Select one graphical expiry history with a single `--id` or exact
`--area session --test` selector, or select several through the area runner.
The attempt planner restores separately for each session case when the selection
contains several cases and a graphical expiry history. Each retains its own
phase report under its attempt directory; aggregate evidence reads every report.
The `selection:separate-graphical-expiry-histories` guard still rejects multiple
graphical histories within an individual attempt, preventing shared fault state
or credit across histories.

The graphical history observes real scope creation,
expiry locking, extension recovery, PAM admission and authenticated broker
requests. The fixture is a runtime diagnostic; API requests do not establish
GUI interaction coverage. Before engineering PAM probes change credentials,
the same installed owner attaches the shared guarded desktop worker. It observes
natural expiry without the panel, challenges the actual lock with one harmless
Shift, and verifies the original native application and work after declared
recovery. A second expiry keeps another graphical user foreground and verifies
that user's original work and usable input, then challenges the retained child's
lock and verifies its original work on recovery. The shared session owner returns
directly from the verified, unlocked Parent desktop to the same protected child
without locking either desktop again; other desktop identities and lock states
must stay unchanged. The greeter-only entry retains its separate source guard.
The activity fixture uses the
attempt's existing provisioning receipt and VM lease. These engineering phases
add no standalone qualification or customer-case registration; their finite
budgets live in `natural_expiry_observation`. PAM password probes run in individually bounded, owned
processes with credentials supplied only on stdin. Native module status is
recorded before its assertion. Public ScreenSaver and logind lock state and
screen-lock settings are supporting observations only. After successful or failed session
diagnostics, the owning controller wakes the display with a fixed non-text
Shift modifier and retains a private screen capture, checking ownership around
both operations. Capture failure preserves the original test failure.

Installed histories that need ordinary daily access use the
[shared daytime clock preset](../../docs/TestAutomation/E2E-Scenario-Recipes.md#pre-test-clock-preparation)
before fixture policy or child sign-in. The runner verifies the preset again
after reboot. This covers the daily-access portions of system 282, 301, 303
and 305.

The same fixture and guarded worker supply system 303,
`session::test_foreground_revocation`. This separate engineering binding does
not replay system 282's natural-expiry or peer histories. With the child still
foreground, the real administrator management call revokes a live 20-minute
setup grant. Zero daily time requires public lock protection within 15 seconds
of the guest-monotonic call boundary, a fresh harmless-input challenge and
original-work recovery. A second revoke with 15 minutes of daily allowance
requires continued original-app input through the response window and a
positive daily-only countdown. The original boot/session/work and the other
child's account state remain pinned. The normal runner owns collection and
restoration. This exact history passed on the session-selected
`onpc-Ubuntu26.04-1` in `onpc-system-k2b8_dt6`, including worker/callback shutdown,
collection and baseline restoration. Fedora and customer scenarios receive no
acceptance from this result.

System 305, `session::test_policy_changes_before_expiry`, uses the same fixture
and guarded worker through `natural_expiry.PolicyOrderJourney`. Renewal,
increased daily allowance and disabled limits each preserve usable original
child input and work past their unchanged 180-second deadlines. Each policy
change starts with at least 120 seconds of headroom. The history then restores
restrictions and reuses the bounded natural lock, protected-input, original-work
recovery and foreground-peer checks. Eight controlled core commit/rollback order
checks and the private-bus deadline dispatch check cover the in-flight read
boundary; existing Busy/conflict and stale-callback coverage stays with its owner.
This history passed on session-selected `onpc-Ubuntu26.04-1` in
`20261107T234126Z-f7d43e80`, including collection, worker/callback shutdown,
owned cleanup and baseline restoration. Fedora remains unqualified, and this
engineering result supplies no customer-case acceptance.

System 306, `session::test_session_replacement_before_expiry`, uses
`natural_expiry.SessionReplacementJourney` and
`onpc_desktop_session::session_replacement` through the same fixture and attached
worker. A changing actual countdown display witnesses scheduled work under a
600-second original grant. Sign out, confirm the original desktop ended, then
prepare a 1200-second grant before fresh entry to the same account. Pin fresh
session identities after successful sign-in: the fresh-entry guard proves that
no session exists yet. Require a different replacement session, unchanged account
and grant, zero daily allowance, continuous replacement input and original work
across the unchanged original deadline, and the peer's same session/work with
usable input before and after it. Setup, replacement entry and the continuous
observer retain at least 300, 180 and 120 seconds of original-deadline headroom,
respectively. This qualifies pending scheduled expiry work, not a deliberately
held asynchronous read or lock completion; existing callback/disposal checks
retain their scope. The history passed on session-selected
`onpc-Ubuntu26.04-1` in `20261108T013846Z-afcf0b18`, including collection,
worker/callback closure, owned cleanup and baseline restoration. Fedora remains
unqualified; this engineering result supplies no customer-case acceptance.

System 307, `session::test_broker_crash_before_expiry`, reuses the system-282
worker through `natural_expiry.BrokerCrashJourney` and the same guest fixture.
Each of two histories prepares a 180-second grant, then crashes only the
root-owned broker main process pinned by service invocation, pidfd, process
start, credentials and cgroup. Revalidation immediately precedes SIGKILL; the
fault and process exit must be observed before original expiry, with at least
120 seconds of injection headroom. An identity-owned runtime mask prevents
D-Bus clients from shortening the declared outage. The foreground history
requires the existing timely natural lock; both histories challenge protected
input before removing the mask. Existing on-demand activation must produce a
new broker owner, zero remaining balance and unchanged grant/account state
before any declared recovery grant. Both original-work recoveries and the
foreground peer's input/work remain independent assertions. The product's
pending-lock callback under broker loss/replacement has controlled coverage in
`tests/child/indicator_logic.test.mjs`; the live history does not deliberately
hold that callback and adds no service supervision. The first live run passed
on session-selected `onpc-Ubuntu26.04-1` in `20261108T022958Z-c6ddedd9`, including
collection, worker/callback shutdown, owned cleanup and baseline restoration;
the VM ended powered off. Fedora remains unqualified, and this engineering
result supplies no customer-case acceptance.

System 308, `session::test_broker_stop_before_expiry`, uses `STOP_PLAN` /
`natural_expiry.BrokerStopJourney` and
`onpc_desktop_session::broker_stop` through the same system-282 fixture and
attached worker. One grant-only retained-desktop history prepares child and
peer work before a 180-second grant. With at least 120 seconds remaining,
`system_graphical_expiry.stop_history` masks activation and deliberately stops
only the broker invocation pinned by pidfd, start time, root credentials and
cgroup. It observes successful inactive service state and process exit, then
retains the same mask and service-start timestamp through original expiry and
the protected-input challenge. Natural locking retains the original 15-second
allowance. On-demand recovery must produce a new owner with zero balance and
the unchanged expired grant/account state before explicit recovery time is
issued. The child's authenticated return and independent original-work
readback must finish within 300 seconds of the original expiry, including
the outage and lock-input check. The peer's same session, work and real input
are checked before and after that history; this does not claim continuous
foreground peer input during the outage. The first run passed on session-selected
`onpc-Ubuntu26.04-1` in `20261108T062038Z-4e988099`, including worker closure,
collection, owned cleanup and baseline restoration; the VM ended powered off.
Fedora remains unqualified. No service supervision or customer-case credit is
introduced.

System 309, `session::test_broker_stall_before_expiry`, extends the system-282
worker through `natural_expiry.BrokerStallJourney` and
`system_graphical_expiry.stall_history`. Two 180-second histories pause the real
broker with SIGSTOP at least 120 seconds before original expiry. The recorded
service invocation, pidfd, process start, root credentials and cgroup guard both
the fault and SIGCONT restoration. The process must remain stopped through the
foreground natural-lock observation and each independent protected-input
challenge. Recovery resumes that same process and requires a useful zero-balance
reply with unchanged expired grant/account state before explicit recovery time;
process liveness alone cannot pass. Complete child-work recovery shares original
expiry plus 300 seconds, including outage and lock-input verification. The second
history preserves foreground peer input/work. Worker closure precedes an owned
restoration transition on failure; outer collection and baseline restoration
retain their existing ownership. The first live run passed on session-selected
`onpc-Ubuntu26.04-1` in `20261108T065535Z-ee8c3c20`, including both protected-input
challenges, both original-work recoveries, foreground parent input/work,
collection, worker/callback closure and baseline restoration; the VM ended
powered off. Fedora remains unqualified; no customer-case credit is supplied.

The `extension` area (system ID 295) owns the standalone native GNOME monitor
history in `system_extension_monitor.verify`. It uses guarded password entry
with saved controls initially off, then stages saved-enabled policy through the
installed preference store so startup and explicit recovery cannot satisfy the
monitor checks. On Fedora KDE with GNOME and GDM installed, the runner selects
GDM before the history's existing reboot. The outer snapshot restoration also
restores the original display manager selection. A temporary, exactly restored
AccountsService desktop-language
change supplies the initial discovery hint for the never-loaded instance;
subsequent disablement uses GNOME's public settings and extension interfaces.
Before staging saved-enabled policy, the test removes write permission from
the child's pinned dconf directory. This holds the initially disabled durable
settings through at least two failed activation verifications, independently of
observer scheduling. It waits for both failed checks to finish rollback,
restores the exact directory mode in `finally`, sets the previously clear global
disable switch, and requires automatic recovery. This real settings transition
also works when failed commits left Shell active with durable selection off.
Individual/global disablement, cooldown and the public parent-off
action run against the same broker invocation.
Native recovery timing is recorded inside the guest, separately from command
and VM preparation time. The ordinary guarded runner restores the VM after the
complete history; no expiry or authenticated approval history is repeated.

System ID 296, `test_child_extension_monitor_session_lifecycle`, retains a
separate lifecycle history in `system_extension_monitor.verify_lifecycle`.
It observes ordinary logout soon after recovery, real Shell owner loss, a new
user bus and Shell process, and monitor recovery in the fresh session with the
same broker. Recovery then completes while a genuine authentication challenge
is open, and cancelling the challenge issues no grant. A second open challenge
crosses owned broker shutdown, extension disablement and saved-off restart; the
stopped invocation must settle without late activation or error reporting.
The runner stages the existing guarded session logout command and restores the
outer VM only after this complete history. Select it with `system --id 295`, which
now runs this history.

The failure-reporting history also uses fresh password entry. For the two
entries that isolate the extension monitor from PAM recovery, the fixture
temporarily clears the native grant and then the limit type. It preserves the
saved enabled policy and restores and verifies the complete account state
before measuring the monitor in the replacement Shell.

The `startup` area (system ID 298),
`test_child_extension_startup_recovery`, keeps offline startup, a real reboot
and live broker restarts in one installed history. Its pre-GDM witness verifies
durable recovery before a child session can supply another recovery action.
On Fedora KDE, the runner selects the installed GDM before staging the offline
fault. Restoring the VM restores the original display manager selection.
The runner then performs guarded password sign-in. The fresh native desktop
must report the extension configured and active.
Individual and global disablement in the live desktop are repaired during
broker construction, before monitoring starts; a healthy restart performs no
extension writes. Exact saved controls, grants, other extension choices and
unrelated accounts remain unchanged. Existing system 281 owns the shared-payload
refusal and rollback matrix; this history does not replay it. The normal runner
restores the owned VM after the complete history. Select it with `system --id 298`.

System ID 301, `test_child_extension_login_unlock_recovery`, uses a separate
`extension-login` phase in the extension area. It starts at GDM with positive
daily time and no grant, then authenticates a fresh child login and one unlock
of that same desktop after individual and global extension disablement. The
shared guarded worker captures and resumes the child's original application
work. A temporary guest service override disables only the extension monitor,
leaving the installed child-bus helper available to the test and to live PAM
recovery. Each PAM recovery request must own the actual offline or live
activation. Native active state and positive time, exact grants and policy,
existing usage intervals and other extension choices are independently checked.
The owner removes the override and starts the normal broker before its verdict.
Existing system 281/282 zero-time denial and expiry histories remain unchanged.

### Product upgrade histories

For an explicit update check, add `--previous-artifacts '<prior-artifact-allocation>'` alongside
`--artifacts '<current-artifact-allocation>'`, using the maintained builder's
returned paths. Both inputs pass the same artifact and source
verification. The controller installs and boots the prior package, requires its
payload unchanged and its platform reboot marker cleared, then uses the frozen
checkout's `make install INSTALL_PACKAGE=<exact-package>` recipe for the selected
new payload. Make owns APT/DNF dependency resolution and same-version reinstall.
Both artifacts must use the same package format. Fedora compares exact
RPM name, epoch, version, release and architecture, and keeps SELinux enforcing.
Identical package digests are refused. The update
must request a new product reboot, and normal installed/reboot assertions run
against the new bytes. Explicit updates keep their selected post-install checks
in the same baseline-based attempt, so restoring a cached app cannot bypass the
upgrade under test. `update-activation.json` records both package digests and
the same-version reinstall observation. Neither package is installed on the host.

`package` → `test_previous_package_policy_preservation` (ID **287**) adds a finite
genuine earlier-release history to that route. The candidate is the latest main
build. On main the launcher builds the checkout it is running from. Other
branches use the locally available `origin/main` or `main` Git revision.
The runner parses [main's release history](../../docs/VersionHistory.md) and
takes the build version from `data/app.json`. The undated top entry can describe
that build or a future draft. A future draft requires a dated entry matching the
build and does not participate in upgrade selection. Earlier releases with dates
from the past two calendar months, including the cutoff day, run oldest first.
The family's `min_product_version` in [the VM registry](../../config/environment.json)
excludes older sources from the window. The minimum is 1.0 for Ubuntu 26.04,
2.0 for Fedora 44 and 45, 2.1 for Ubuntu 26.10, and 3.0 for Kubuntu 26.04.
When the window is empty, the runner uses the newest eligible earlier release.
A missing minimum is a configuration error. If the minimum is above main, the
system upgrade checks report the future support version and skip. They also
skip a family when main is already at its minimum or the requested source
release is older than that minimum, including for `--upgrade-from` requests.
Skips succeed without starting an upgrade attempt. Each selected source gets a
separate attempt and checkpoint identity bound to the target build.

To prepare just one pair, use `tools/run-tests artifacts prepare --for-vm
--upgrade-inputs --upgrade-from=v2.0 --vm NAME`. Omit `--upgrade-from` to prepare
the newest eligible pair. Artifact preparation requires an eligible earlier
release. Pass the returned `current` and `previous` directories
as `--artifacts` and `--previous-artifacts` to reuse that pair. The builder binds
the earlier source to its annotated Git tag and commit and verifies source
digests, architecture and strictly increasing native package versions. The
controller's upstream fetch follows published tags into the fetched history. For newer
Fedora targets, historical Fedora 44-only installers are adapted in a private
build copy while retaining the Workstation, native PAM and minimum Shell
requirements. Ubuntu binaries use the target series and retain the historical
product and package revision. Existing fixed release-notes qualifications retain
their own historical input pair.

For a parallel selection, VM workers on the same host share the current build
for each build target and architecture. Reloads and subsequent passes can reuse
a verified retained build under the [current-build cache contract](../../docs/Mandates/Test-Storage-Mandate.md#past-release-packages).
Workers copy the verified inputs into their own retained allocations and invoke
the same `--previous-artifacts` route:

```sh
tools/run-tests system --vm 'NAME,OTHER_NAME' --id 287 --upgrade-inputs
```

`system --upgrade-inputs` applies to an explicit lifecycle selection needing a
real package update. `--upgrade-from=vX.Y` selects one dated source at or above
the family minimum, including for replays after the date window changes. It
cannot accompany explicit artifact paths. Each worker
requires its registry `package_format` and verifies that format against the
pinned baseline before preparing inputs. The past-release package and its build
provenance are cached permanently on the build host for that checkout, branch,
release identity and target. Each attempt rechecks the binary and uses fixtures
from its current build. The [test storage mandate](../../docs/Mandates/Test-Storage-Mandate.md#past-release-packages)
owns publication and retention. Preparation failure prevents installation. Existing
explicit current/previous input paths remain supported for one target.

One baseline attempt installs and boots the old package, then runs
`previous-policy`, `installed` and `rebooted` without restoration between them.
RPMs before v2.1 use `/usr/bin/dbus-run-session` without requiring it, and the
Fedora baselines do not include it. The attempt installs it beside the old RPM,
whose bytes stay unchanged.
Public broker calls save a 37-minute daily allowance, hard and soft app rules,
custom request choices and a real Polkit-approved fixed request for twelve
additional hours.
The grant's exact issuance/duration must survive; its remaining wall-clock time
must decrease across update/reboot, following [grant arithmetic](../../docs/SystemDesign/Screen-Time.md#grant-arithmetic-and-usage-identities).
The upgrade marker must agree with the installed package manifests and any
deferred child trust activation. When a reboot is required, policy activation
returns the exact reboot-required refusal. Otherwise the broker must already
serve policy calls. The test verifies current distro PAM and retirement of
obsolete integration state in both cases. The journal must show the earlier
broker stopped once, before the update replaced its program and version file.
The earlier station session entry must be gone, and GDM's
[local copy](../../docs/SystemDesign/Screen-Time.md#session-gate) must match the
new entry, so GDM lists the station once. The test then reboots to verify persistence.
After reboot, public policy/time
queries, session preparation, hard-app denial, approved soft-app execution,
unrelated-user execution and saved identity/policy preservation must pass.
The kiosk shell must reach `/usr/sbin/nologin` from the source release's expected
shell. The test preserves UID, group, home identity and every ordinary account.
Source preference schemas depend on the release, with schema 3 through v1.2 and
schema 4 from v1.3. The candidate must save schema 4 and preserve the default
language.
Each phase is collected before crossing its next lifecycle boundary. Resume
replays the entire unfinished history; earlier phase passes cannot be spliced
into another restored guest. This engineering case supplies no customer GUI
update-journey acceptance.

`package` → `test_trusted_native_upgrade_fixtures` (ID **288**) separately
qualifies the trusted inputs for an earlier-release history. It uses the same
verified current/previous artifact pair and an isolated product-free baseline
attempt for each selected release. The runner installs and boots only the earlier package, then
runs `trusted-fixtures`; the candidate is never installed in this qualification.
Both fixed children first execute the independently named trusted hard/soft
fixtures without restriction. Public old-broker policy operations then require
child-only hard denial, strict soft denial and real authenticated soft approval,
with unrelated-child execution at every stage. Source and compiled rules are
retained. The fixture receipt, native package/tool identities, exact file-trust
database rows and unchanged original untrusted bytes/trust state must match
the prepared inputs. On clean captures, both trusted executables and their
launchers use the [attempt-owned provisioner](../support/README.md#attempt-owned-fixture-provisioning),
with comparison bytes frozen from the same authenticated bundle. Read-only
verification checks both exact trust rows and unchanged provenance before and
after policy operations. Legacy captures retain their baseline receipt checks
and preparation-owned placement and trust admission through
[`tools/prepare-vm`](Environment.md#reusable-preparation-ownership).
The selector is explicit and isolated; ordinary current-package or upgrade
selections do not add it. Its passing result qualifies inputs, without granting
candidate-upgrade or customer GUI acceptance.

### App blocks after sign-in and unlock

System **324** in the enforcement area runs on GNOME and Plasma. It denies
the child's `PrepareOwnSession` calls on the system bus and temporarily
refuses the broker's termination signal for one pinned test process.
The app starts under a real approval. With the process ready, the shared
timer fixture sets a short native grant and waits for expiry. Reapplying
the unchanged rule blocks new launches while the original app stays open.
The child then signs in through the real greeter. The test
requires a reported closure failure and the original process still running.
It removes the fault and allows one broker pass plus five seconds for
observation. The process must close, relaunch must fail and the desktop
must stay open. An allowed process and another child's copy must survive.

The same history locks that desktop and repeats the check on return through
the greeter. It checks the session identity, time and blocks, removes the
temporary bus rule and broker override, restores policy and signs out.
The fault is confined to this installed engineering check.

System **329** (`test_desktop_entry_ordering`) shares this phase, fixture and
named guarded entries, without the fault, and adds a hard-blocked app. Watchers
armed before each attempt record the pinned soft app's exit and the first time
logind reports the desktop active and unlocked. The sign-in helper's journal
record for the step that enters the desktop must fall between them, with the
expected service, Wayland type, desktop and UID, and on return the same session
ID and start time. Real launches then check both blocks, the allowed app and
another child's copy.

On Kubuntu and Fedora KDE a correct password must also be refused, with the
app open and the time, blocks and session unchanged, when:

- the password is due for renewal. Before that attempt, a renewal completed
  through the installed login service must end without admitting the child
- a restarted broker has not observed the greeter on screen
- the attempt ends during its entry check. The test stops the check and ends
  the login manager's helper; the check must end with it. On Fedora SELinux
  has moved the check to the account's domain by then. The test then restarts
  the login manager, whose own replacement greeter can stay black after this
- the account has expired, on the return to the locked desktop
- no time is left. A real grant then admits the child at that same greeter,
  with the soft app allowed and the hard block kept

Customer ordering stays in the E2E histories.

### GNOME lock loss at zero time

System **334** (`test_gnome_lock_at_zero`) uses the same guarded sign-in
and return on Ubuntu 26.04 and Fedora Workstation 44 and 45. It locks the
child's desktop and sets the daily limit to zero. Natural expiry has
[separate coverage](../../docs/Specification.md#3-end-to-end-validation-routes).

The [observation](system_gnome_lock.py) checks the live Shell and an
ordinary control process as the child, under the release's stock policy.
It closes granted handles unread. It records the reply and any change
in the reported lock separately for each public request. It also checks
whether the child can change the lock and extension settings and write
to the extension directory. It installs no extension.

The protection check uses the privileged fixture. It requests an unlock
twice, then clears the lock report even if Shell kept the screen locked.
Each lost report must return within ten seconds. The broker must log a
loss and confirm a new lock during this check. Before each Super key the
runner checks the foreground child session and Shell's lock screen.
The overview must stay unchanged behind the lock. After time is restored
and the child authenticates, Super must toggle the overview in the same
session. The case restores the original policy and signs the child out.
See the [results](../../docs/SystemDesign/Screen-Time.md#gnome-lock-loss-at-zero-time).

### Station route and sign-out on Plasma

System **330** (`session::test_sddm_station_recovery`) runs on Kubuntu and
Fedora KDE with their own greeters, alone in the session phase like the other
Plasma histories. The child signs in to Plasma with daily time ticking and no
one-time grant, then locks and returns to the greeter. The test chooses Xfce
and presses the station tile once. The
[shared station check](../../docs/SystemDesign/Kiosk-Confinement.md#plasma-station-routing)
must record only a `plasma-route` refusal, with no logind session start for the
station. The same greeter and the child's locked desktop stay in place. After
choosing Plasma, a fresh press must pass native passwordless authentication and
the product's account and session checks. The first entry completes language
setup through the request form. The Wayland session must have the station
desktop and no Plasma processes.

A broker caller is then placed in that station session's scope and drops to
the station account. Its `PauseAllowance` call, confirmed with the child's
temporary password through the process's own Polkit agent, must return true.
The child's original desktop must end while the station keeps the seat and
reads a stopped, unchanged daily balance. After the station exits, the greeter
must be in front and an immediate child sign-in opens a new desktop. The runner's
named operations perform each guarded press, the station's exit and both sign-ins
(`desktop_session.fixture_station_plan`, `onpc_sddm::fixture_station`).
These logind, journal and cgroup probes stay in this engineering check.

### Interrupted Plasma sign-in beside an outside timer

System **331** (`session::test_plasma_replacement_timer_recovery`) runs in the
session phase on Kubuntu and Fedora KDE and opens no desktop. The child has
saved time with soft-app time, and another writer has turned off native limits
with its own cap and schedule. A root caller stands in for the login manager's
sign-in helper: it reports the running manager as a greeter observation, checks
a fresh start and enters through that manager's PAM service. An owned broker
drop-in holds that transaction right after its native publication. The test
observes the provisional transfer and the temporary settings there, then kills
only that broker under a runtime mask, so recovery waits. It publishes
and verifies a later native timer while no broker runs, then releases recovery.

Recovery and a restart must keep that timer and exactly the saved and soft-app
seconds, with no usable time before the timer starts. Once it runs, it is a
deadline without fixed credit, in the configured native mode with the
independent schedule. A station request must name the replaced end and the
soft-app time; cancelling changes nothing. An approval replaces the deadline
with daily, saved and new time counted once. Restarts and a withdrawal must
replay nothing. Write interleavings stay in the broker's host tests.

### Plasma widget after a failed first activation

System **332** (`session::test_plasma_panel_activation_recovery`) runs in the
session phase on Kubuntu and Fedora KDE. The child signs in to Plasma with limits off. Plasma's
scripting interface records the default panel's widgets and removes every
panel, and the test reads that none returns. Parent's live enable must succeed
and daily time must start counting while the
[panel worker](../../broker/oh_no_parent_control/plasma_panel.py) reports a
`core.plasma-panel` layout warning. The same interface then rebuilds the panel
with its original widgets. Without another save or grant, the worker's next
retry must add one loaded widget just before the clock, publish a positive
countdown through the child's own endpoint and record `core.panel-recovered`.
After the worker's 60-second check the same widget and layout remain. Limits are
then turned off and the child signs out. Customer panel journeys stay in E2E
cases 289, 333 and 334.

### Fedora's native Plasma updates

System **333** (`package::test_plasma_native_pam_refresh`) runs on Fedora KDE
from the installed app snapshot, in an attempt of its own. It repacks the
installed `plasma-workspace` with only its locker PAM files changed, signs each
package with a throwaway key and installs it through DNF with signature checks,
so the product's [RPM file triggers](../../docs/SystemDesign/Plasma.md#native-pam-updates)
run in real transactions. The lease restores the native package and key.

A limited child signs in and unlocks. Replacing one rule file and dropping
another must leave every wrapper on the current native rules, without the
dropped file's copies. With the native `kde` rules in place of the wrapper, the
common hook must refuse the child's right password at the lock-screen service
and accept the parent's. The next refresh wraps them again.

A wrapper edited by hand must be kept through the next update. An update whose
refresh cannot reload the bus follows. DNF can report either as failed, so the
check confirms that the new package is installed. After each, the greeter must refuse
the child's right password and leave the locked desktop alone, until a completed
refresh lets the child return to it. Each update runs with the child's desktop
in front, because one behind an open greeter
[needs a new greeter](../../docs/SystemDesign/Plasma.md#evidence-for-a-return-through-sddm)
before the child can return. A reinstall stopped at the same reload
withdraws the activation marker. Another native update must then refresh the
wrappers and still leave entry closed. Only a completed reinstall admits
the child again. The parent's lock-screen password works at every stage.
Removal must then restore the updated native rules and accept both accounts.
[Case 6](#running-the-current-installed-suite) covers the rest of removal, and
E2E work owns product upgrades.

### Firefox at desktop entry

System **323** runs in the enforcement area on Ubuntu and Kubuntu.
The `vm`, `e2e` and `e2e-general` categories include it once per eligible
family. Select it directly with `tools/run-tests system --vm NAME --id 323`
or `tools/run-tests e2e-general --vm NAME --id 323`. It requires the
distribution's Firefox Snap, including its GeckoDriver command. It runs offline
with either [Snap Store setting](Environment.md#reusable-preparation-ownership).
A missing browser or a failing positive control fails the check.

The test saves Hard for the child's catalogued Firefox and uses a test policy ID
for Soft on GeckoDriver, a separate command in the same package. With zero daily
time it authenticates a station-account request through Polkit. During a
separate fault step the normal broker is stopped under the owned mask. The
installed entry code must recover missing kernel rules before background
reconciliation can run.

The child then gets daily time and a second approval with soft apps, and signs
in on the real login screen through the guarded password worker. The runner
restarts the login screen first, because the fault step restarted the broker and
a [sign-in through SDDM](../../docs/SystemDesign/Plasma.md#evidence-for-a-return-through-sddm)
needs a greeter that the running broker observed. It holds one SSH session open
until the desktop is ready, since a remote session ending there would withdraw
that evidence.

In that desktop the test launches Firefox through the public command, `snap run`
and the mounted browser binary, its app menu entry and a web link. It checks the
second command and another child. After revocation it allows Firefox, opens it
from the menu entry and waits for its page processes. Saving Hard must close
every Firefox process of that child while another child's browser keeps running.
Clearing the policy restores both commands before the child signs out. The VM
lease restores the baseline on failure.

Kernel labels and process identities prove refusal and closure; the test does not
read window contents. It submits the request over D-Bus, not on the Kiosk Station
screens. [Snap acceptance](../../docs/SystemDesign/Snap-Enforcement.md#conditions-for-shipping)
lists what remains.

### Saved-time engineering checks

`saved-time-lock::test_saved_time_lock_before_capture` (system **321**)
verifies the parts of the
[approved time states](../../docs/SystemDesign/Approved-Time-States.md) that a
customer cannot trigger. It observes the relevant logind and usage calls and
checks the saved balance against the recorded usage. The case reboots between
its two switch paths. The shared guarded password entry observes a fresh child
desktop after each boot before the case exercises that switch path.
The raw switch phase restores the prepared fixture passwords after its two
approval prompts so the second boot can verify the same credentials.

- After a raw VT switch GNOME keeps counting. `PauseGrant` is refused, and
  `PauseAllowance` saves the grant before it signs the child out.
  `SessionCaller(gdm=True)` supplies the station session that this call
  requires, through GDM's own PAM service and without a desktop.
- After an ordinary switch the desktop is locked and idle. `PauseGrant` reads
  the usage twice, first to admit the pause and then to capture the balance,
  and locks nothing.
- With Malcontent's timer unavailable the child overlay shows an unknown status
  with **Try again**, and a pause changes nothing. **Try again** works once the
  timer is back.
- The installed `gdm-password` checks run against the locked desktop with a
  grant saved. A wrong password starts nothing, entry starts the grant once, and
  authentication waits for a pause in progress. With the daily allowance used
  up both steps refuse and the grant stays saved. Fingerprint and smart card
  have no test device and stay host-tested.

A native deadline while the grant is paused holds back settled status
until the broker removes the conflict and restores the same saved balance.
The check observes the acknowledged native publication and broker clear in
D-Bus order before the first successful status reply. Status can report
recovery pending or busy while the conflict is being resolved.
An injected native tuple exercises that reconciliation. Live qualification of
the native **Ignore** action requires the real desktop action and resulting
native deadline. The live adapter binds the English GNOME restriction to the
same test boot, child session and Shell process. It requires fresh public focus
before pressing Enter through the guarded VM display when the provider lacks a
direct accessibility action. The installed engineering test uses the existing
private terminal agent for the exact Shell process and native approval action.
It observes the Shell request, the native response and the deadline published
by AccountsService. The
[screen-time design](../../docs/SystemDesign/Screen-Time.md#saved-time-transfers)
owns the timing bounds.

The [removal and rollback histories](#running-the-current-installed-suite)
verify that interrupted removal keeps the pending pause intact. Rollback
resolves it once and preserves the original fixed credit and native timer.
Normal removal clears a running grant, purge clears a saved grant, and each
reinstall verifies empty grant status. The RPM post-erase history shares the
interrupted-removal fixture.

`package` → `test_saved_grant_update` (ID **320**) is an isolated
engineering history on the same `previous-policy`, `installed` and `rebooted`
phases and `--match-activation` update. Bare `system` and `vm` schedule its v2.0
history automatically; the schema 1 history below is run manually. The previous
package chooses its history:

- Use `tools/run-tests artifacts prepare --saved-grant-schema1-inputs
  --package-format deb --build-target ubuntu26.04` to prepare the verified
  pair. For Fedora, use `--package-format rpm` and the target `fedora44` or
  `fedora45`. Pass the returned `current` and `previous` directories as
  `--artifacts` and `--previous-artifacts` immediately after preparation for
  that target. Later host runs can rotate these allocations. The predecessor
  uses commit `0be15fa5433d4375ee9ad522f1ced5254f1683f9` with a lower private
  package revision.
  A saved-only grant keeps its seconds and app choice. A second child has an
  active desktop entered through guarded password sign-in, a legacy saved
  balance and a live fixed timer with an unfinished pause. Migration preserves
  the pending work before broker
  activation. The broker abandons that pause once, holds status in recovery
  while the desktop stays unlocked, then merges the preserved credit at a
  normal lock. The merged saved grant keeps the previously approved app time.
  After the reboot, this child's guarded password sign-in starts the whole
  merged grant once, including that app time.
- The scheduled history uses v2.0, the newest earlier release
  preceding the store. A real Polkit-approved kiosk request starts a fixed
  grant before the store exists. After the update and reboot, the grant keeps
  its original start and duration. Status reports a `deadline` grant with no
  fixed credit or saved balance. A genuine fixed-duration approval then
  replaces the old deadline and exposes only the newly approved timer.

The runner records both package identities and the history name. This engineering
case supplies no customer GUI acceptance.

Native policy cases use finite sequences: the command baseline keeps
allow/hard/restore with screen-time control off, then hard/restore/soft/restore
with control on; whitespace keeps allow/soft/restore with control
off. Future-pattern and missing-launcher cases keep allow/hard/restore, leaving
the shared enabled soft-policy transitions to the command baseline.
Each observed stage retains other-child controls and each case restores its
policy independently. Historical installed results below describe the earlier
complete sequences; the reduced sequences require their own installed validation.
The systemd probe history keeps admission refusal followed by a successful fresh
generation; that recovery also covers the ordinary success path.

The whitespace stage of `test_native_command_policy_is_uid_scoped` checks its representative
transitions and other-child assertions using a fixed executable filename
containing a space.
Its quoted desktop entry must resolve to that exact target. Each deny stage
requires the executable's current SHA-256 identity in both source and compiled
rules; intervening allow stages require that denial to be absent. The launch
probe accepts only maintained fixture variants and uses
direct `execv` after credential verification. Private rule filenames and public
property names include the variant to retain both cases in a combined run.
Inspect its retained-app-snapshot prerequisite with
`tools/run-tests system --vm NAME --list --area enforcement --test test_native_command_policy_is_uid_scoped`.
Direct host regressions retain fixture and cleanup guards; the full installed
run linked above passed the earlier sequence.

`test_native_future_pattern_is_uid_scoped` checks its representative transitions
with a saved same-directory `Versioned-*.AppImage` pattern. A second matching version
is created only after the first hard policy's source/compiled rules are captured.
Its selected-child denial and other-child allowance must occur with those rules
unchanged, without an exact denial for the future path. An existing unrelated
executable remains allowed for both children. Each blocked stage requires the
unrelated file's allowance before the directory denial in both rule files;
restored stages reject retained pattern rules. The launch probe selects only
the fixed `pattern`, `pattern-future`, and `pattern-unrelated` targets, preserving
the same guest/credential checks and owned one-shot process. Fixture setup
refuses existing paths; files remain in the guest for outer baseline cleanup.
Inspect the case and its retained-app-snapshot prerequisite with
`tools/run-tests system --vm NAME --list --area enforcement --test test_native_future_pattern_is_uid_scoped`.
Host regressions retain fixture creation, catalog parsing and direct rule
coverage. System-test bodies are not replayed through synthetic fault matrices;
the full installed run linked above passed the earlier kernel enforcement sequence.

`test_native_missing_launcher_retains_policy` removes its dedicated native
launcher after witnessing the initial hard policy in source and compiled rules.
The guest guard and captured file identity must match before unlinking the
fixed launcher; replacements, changed files, links and unexpected directories
are refused. The executable remains present. The broker catalog must omit the
launcher while preferences retain its policy, including after a public
`SetPreferences` save reconciles the missing catalog entry. Both rule files must
still deny the selected child, and command launches must witness child denial
and other-child allowance. Policy restoration must allow both children with
the launcher still absent. The
outer baseline cleanup owns remaining fixture files. Inspect its prerequisite
closure with
`tools/run-tests system --vm NAME --list --area enforcement --test test_native_missing_launcher_retains_policy`.
Direct host regressions retain catalog parsing, broker preference reconciliation,
rule rendering and guarded launcher removal. Installed execution of the earlier
sequence passed in the full run linked above.

The catalogue stage of `test_native_command_policy_is_uid_scoped` uses the same prerequisite
closure and reads the installed broker catalog as the parent while selecting
child, other child, then child again. Distinct system/child/administrator
targets prove launcher precedence; role-only launchers and a hidden child
override prove scope membership. A shared system launcher with a relative
command resolves to the selected child's `.local/bin` or the other child's
`bin`, with a lower-priority child copy and administrator substitutions present.
An administrator-only relative command must remain absent from both catalogs.
An absolute desktop `Path` containing a space wins over child and system copies.
Separate commands prove `/usr/local/bin` precedence and `/usr/bin` fallback,
with administrator copies present. The fallback's higher-priority candidate
must be absent before provisioning. No fixture is written through `/bin`, which
may alias `/usr/bin` on the guest.
Its provisioner refuses existing fixture
files and symlinked directories, preserves existing account/system directory modes
and ownership, and leaves fixture cleanup to the outer guest baseline.
Host tests exercise real filesystem discovery and deliberate assertion faults;
the full installed run linked above also passed this case.

For fixed harness qualification only, add `QUALIFICATION_FAILURE=1` to
`make check-system` with `AREA=authorization` and
`TEST='test_method_role_matrix[ListManagedUsers-parent1]'`. `LIST=1` also accepts
this option. Every other scope is refused before VM mutation. The qualification
plugin is frozen in selected-input provenance and loaded only for the selected
authorization phase. Its [public pytest call wrapper](https://docs.pytest.org/en/stable/how-to/writing_hook_functions.html#hook-wrappers-executing-around-other-hooks)
injects `harness:qualification-failure` only after the real assertion succeeds;
existing assertion, setup and skip outcomes remain intact.

Qualification retains a failing exit status and labels the result
`harness-qualification`. The controller attributes the fixed fault to
infrastructure only when all five exact executions are collected, prerequisite
cases pass, and the selected case has only the fixed failure. Missing or unsafe
evidence and cleanup failures remain separate outcomes. Even if the hook fails
to inject its fault, qualification cannot become a passing product result.

One expensive attempt should collect the safe observations needed to distinguish
the current hypothesis on success and failure. Check parser/collector handling
locally first. After two attempts on the same blocker, improve the evidence or
justify a new discriminating experiment before another boot; carry that history
across handoffs. Never leave a VM running or restore an intermediate state to
save conversation context. A completed attempt's failure remains preserved.

When changing a cleanup implementation, explicitly run the applicable
[isolated cleanup-safety regressions](../README.md#cleanup-safety-prerequisites),
including persistent-caller cleanup if that helper changes. These are development
regressions, not automatic startup work. After building and
verifying the input, invoke the host controller from a root shell:

```sh
make check-system ARTIFACT_DIR=/tmp/onpc-test-artifacts/run-input
make check-system ARTIFACT_DIR=/tmp/onpc-test-artifacts/run-input \
    AREA=authorization TEST='test_method_role_matrix[ListManagedUsers-child1]'
```

From an administrator's active local graphical session, use the installed
argument-validating dispatcher. Its development Polkit rule avoids an
authentication dialog for local `sudo`-group members:

```sh
pkexec /usr/local/libexec/onpc-test-runner system \
    --artifacts <verified-directory>
```

Do not authorize or invoke `pkexec make` for this purpose; `make` is a general
execution engine and bypasses the dispatcher's argument boundary.
The command resets guest disk changes since the retained baseline. Never run
it on an unleased VM containing work that must be kept. `VM_IMAGE` is refused.

Preparation checks all directly invoked host tools, including `dpkg-deb` and
`dpkg-query`, and names a missing tool without logging command arguments.
Missing, inaccessible, or otherwise unavailable artifact sources report distinct
`assets:source-*` categories before run storage or VM access. These input errors
do not establish a missing executable; verify the supplied artifact directory
in the same privileged host context as the runner.

Both Makefile and direct controller paths suppress Python bytecode writes.
Default host pytest collection excludes `tests/system/`; guest pytest uses
its own configuration and disables plugin autoload. Do not invoke guest tests
as host pytest or bypass the controller merely to select a test.

After guarded offline bootstrap, the guest verifies its root-private run marker,
machine identity distinct from the host, DMI domain UUID, supported Ubuntu
release and package/transfer digests. Only then does
APT install the exact package. The runner waits for systemd boot completion
before service assertions; SSH alone is insufficient. A degraded boot does not
skip the service assertions. Readiness waits never retry installation or a
failed test assertion.

## Installed-package reboot observation

Systems 1 and 5 boot the installed package with the baseline GDM readiness
drop-in held aside in the disposable guest. Before any post-reboot broker call
or graphical test action, the guest records the native policy service and GDM
outcomes, checks the effective package dependencies and compares their
monotonic timestamps. Fedora also checks its separate readiness unit. The
assertion rejects failed services and automatic restarts. The runner puts the
drop-in back for later boots in the same history. Failed attempts use normal
snapshot cleanup.

Shared installed readiness observes the existing broker state before the
`ListManagedUsers` call. The public read may activate an idle static broker
once. An already active broker is queried without auto-start, and a failed
broker fails the check. The pre-reboot phase requires `RebootRequired` and
verifies that the call leaves the execution rules intact. The package cases
retain the initial service states in their JUnit report.

## Reusable implementation contracts

- `system_runner.Lease`: the existing controller lock spans validation, outer
  reset, bootstrap, the whole attempt and cleanup. Cleanup is bound to the
  recorded UUID, live domain identity, run marker, disk identities and snapshot
  metadata. It must not affect a replacement or unrelated VM.
- `stage_assets`: freezes the package/fixture manifest, verifies canonical
  fixture digests, and hashes exact transferred bytes, including variable
  Flatpak containers. `stage_selected_inputs` separately freezes the resolved
  executable test/helper closure and binds its files to the selected case IDs.
- `vm_transport.Transport`: pinned-key SSH, safely quoted argument transport,
  constrained archive extraction, bounded readiness and real reboot. Every
  readiness probe revalidates identity; a guest guard failure is not retried as
  a transient SSH error. The first phase's evidence is retrieved before reboot.
  Its separate `wait_boot_change` observation reuses that loop for customer
  reboot input: valid old-boot replies and SSH status 255 wait under one deadline,
  with ownership/configuration checks before and after each probe. It never
  requests a reboot. The existing `reboot()` and ordinary readiness behavior
  remain unchanged. This addition is locally tested, not live-qualified; see
  the [E2E contract and regressions](../e2e/README.md#customer-reboot-observation-boundary).
- `owned_commands.Commands`: pins directly spawned host/guest processes and
  bounds interruption cleanup. No guessed process discovery or ownership.
- Private namespace callback case 270 is retired. The current
  [disposition map](../../docs/SystemDesign/Kiosk-Confinement.md#c04a-installed-engineering-dispositions)
  keeps ordinary PAM/callback outcomes with their actual current consumers.
- `test_kiosk_account_classification_survives_reboot`: the package area exercises
  fresh caching, retained-visible no-op retries, retained-hidden disk/live-state
  disagreement and unsafe-state refusal/recovery. Its complete cache-byte oracle
  permits only a fresh cache's initial `0600` or `0644` mode to become exactly
  `0600` at daemon restart; every other fresh fingerprint field and the entire
  immediate retry fingerprint must remain unchanged. This models
  [AccountsService 23.13.9 startup](https://gitlab.freedesktop.org/accountsservice/accountsservice/-/raw/23.13.9/src/main.c),
  where `on_bus_acquired` enforces user-cache permissions before constructing
  the daemon. All retained-record fingerprints remain exact. The oracle
  preserves unknown user keys, comments, extension groups and custom icon state,
  including file ownership, mode and xattrs, through the full production kiosk
  provisioning function. Both declared ordinary administrator and standard-user
  roles' complete cache and icon fingerprints must also survive every restart
  and the final reboot without any fixture write to those accounts. Each witness
  requires the baseline UID/role and a declared icon route; bounded diagnostics
  identify only the fixed role and changed metadata fields. Daemon restarts are
  independently observed. Bounded child-only injection tests a precommit I/O failure and
  immediate exits before and after the exact atomic replacement while the real
  daemon is stopped and activation is masked. It checks the owned pending slot
  and committed xattr marker before normal restart exercises real hook recovery.
  A private witness verifies the final retained-hidden migration
  after the controller's real reboot. Runtime fixture masks are removed only
  while their recorded identity still matches. The outer baseline owns all
  fixture recovery. This engineering check changes no ordinary-user cache and
  resets the daemon's synthetic rapid-restart budget before each owned masked
  fixture group only after independently observing an active daemon. It refuses
  failed, inactive or transitioning services without clearing their failure or
  retrying their start. This keeps the bounded engineering restart sequence
  within systemd's start limit. The check
  also verifies exact installed-package readiness in both phases, the product's
  pending/cleared reboot request, and the complete native confinement matrix
  within that same fresh-install/reboot attempt. Before reboot, routing admission
  mutations run before the retained-metadata witness; nonmutating installed
  account-gate checks follow the final AccountsService restart and the new boot.
  Ordinary controls precede dedicated kiosk admission and exact terminal/SSH
  denials. Native positive execution precedes the execution, stale-generation,
  missing-policy and unenforced-policy denials and recovery. Append-only fault
  probes restore original bytes and nanosecond timestamps through the opened
  inode, preserving strict package verification after reboot. The final preboot
  broker check still requires the exact `RebootRequired` error and unchanged
  generated execution-policy state. The selected case stages all shared helpers;
  it never restores an app snapshot between its two phases. This supplies native
  activation evidence, not real GDM entry, restart-modal presentation or a real
  waiting-session census; those require a separate fresh lifecycle history.
  The check provides no customer UI acceptance. Select it with
  `tools/run-tests system --vm NAME --artifacts '<verified-format-allocation>' --area package --test test_kiosk_account_classification_survives_reboot`.
  Before that system run, owned maintenance can feed the same helper through
  `tools/test-vm --vm NAME exec --timeout 180 --input-file 'tests/integration/system_kiosk_accounts.py' -- env 'PYTHONPATH=/var/tmp/onpc-system-input' 'ONPC_EXPECTED_RUN=RUN' /usr/bin/python3 -B - exercise-live`.
  Replace `RUN` with the current owned guest marker's nonsecret run identity;
  keep the guest/domain/input guards. After a real maintenance reboot, the same
  command with `verify-reboot` checks its witness. This stdin diagnostic subset
  omits only the three atomic subprocess injections whose source must be staged
  in the frozen system-test payload. It does not complete the system selector.
- `system_guest`: validates the guest/attempt boundary and drives real APT and
  installed pytest phases. Package assertions account for actual packaged
  permissions, including the restricted Parent launcher and fapolicyd's
  tmpfiles-managed configuration ownership.
- `system_caller.py`: drops real/effective/saved credentials, opens a fresh
  system-bus connection and verifies the bus-reported UID. Structured replies
  and private-state assertions stay in private diagnostics, without exposing
  account contents in public assertion errors. The guarded batch protocol accepts
  UID 0 only with literal `allow_root: true`; `call`/`batch` expose that explicit
  keyword for root method coverage. The same kernel and bus identity checks apply.
  Ordinary callers, persistent callers and authentication agents still reject UID 0.
- `system_caller.PersistentCaller(uid)`: context-managed real caller connection
  with `name`, `call(method, signature, args)`, and separate `send(operation)` /
  `receive(timeout)` operations. EOF closes it; bounded context cleanup signals
  only its directly spawned pidfd. It is not an authentication agent and does
  not by itself prove password handling or approval.
- `system_caller.TextAgent(caller)`: guarded real `pkttyagent --process` attached
  to the persistent caller's pinned PID and kernel start time, with registration
  readiness on its inherited notification pipe. Polkit resolves the broker's
  real bus-name challenge to that process. Startup failure reports only a fixed
  category and child exit status; terminal bytes are never exported.
  The wrapper runs the guest guard and establishes its controlling terminal,
  then drops real/effective/saved credentials to the persistent caller's verified
  UID before executing `pkttyagent`. Polkit binds the authentication session to
  the subject user; registering a root agent for an unprivileged subject can
  prompt successfully but its helper response has the wrong UID.
  `prompt(selected_uid, other_uid)` checks the
  selected identity and waits for terminal echo to be disabled;
  `authenticate(password, succeeds=...)` drives the real PAM challenge. Terminal
  contents remain in memory; unexpected acceptance, denial or cancellation
  fails immediately with a fixed category instead of waiting for a timeout.
  Denied challenges also report an allowlisted helper failure stage (PAM or
  authority response, or `unclassified`); arbitrary helper stderr and terminal
  contents are never exported, and the category alone does not prove the cause.
  Known authority responses are further reduced to fixed session-lookup,
  authenticated-identity, response-caller, or D-Bus transport categories. Unknown
  responses retain `authority-response`; a diagnostic never substitutes for the
  actual grant or denial assertions.
  `FixturePassword` generates distinct temporary
  credentials and sets them through guarded guest stdin without diagnostic
  export. Agent cleanup signals only its directly spawned pidfd. This text-agent
  coverage does not replace graphical authentication journeys.
- `system_assertions.py`: reusable `batch`, `call`,
  `account_property` and `account_state` assertions. Account state compares
  private preferences and public limit/grant/filter state without printing
  private values. Keep phase expectations aligned with actual collection;
  fixed historical pass counts are not coverage definitions.

Current bootstrap requires the [prepared schema-2 baseline](Environment.md).
Its two sequential libguestfs appliances replace the previous three: a guarded
offline edit adds the attempt's public key to OpenSSH's `authorized_keys` file
and writes the private run marker; after sync/close, an independent read-only
open verifies the marker, key contents, ownership/modes and server public key.
Symlinked or unsafe key destinations are refused. OpenSSH/pytest installation
and archive normalization now belong to guest preparation, so bootstrap has no
`virt-customize` or package-manager transaction. Per-attempt share removal and
input/identity validation remain. Host key pinning and all disk-proof gates
remain required. Host-safe regressions cover failures and both system/E2E
composition; real transport qualification awaits a newly prepared baseline.

`test_remote_accounts_are_excluded` provisions real RFC2307 LDAP users through
`system_remote_accounts.py` only after the guest guard and restored-app readiness
checks. It refuses fixture configuration and UID/name collisions and verifies
prepared OpenLDAP/SSSD packages. Ubuntu configures the dormant OpenLDAP package
through `dpkg-reconfigure --frontend=noninteractive` and adds SSSD to the existing
passwd/group NSS sources. Fedora creates isolated slapd configuration and
database directories under `/var/lib/ldap`, preserves the RPM defaults and
SELinux enforcement, and enables SSSD through a clone of the active authselect
profile with its existing PAM stack and features. Both routes use LDAP's public
`cn=config` interface with root peer credentials and enable NSS enumeration.
The LDAP server runs on guest loopback; credentials and remote login are not
needed for this identity/authorization test. No local passwd records or private
AccountsService files are created for these identities. Public `CacheUser` and
property reads establish nonlocal, interactive, unlocked standard/admin roles
before exclusion assertions. The Fedora fixture restores the exact original
authselect selection after the test; the retained baseline restores dormant
services and removes fixture configuration and accounts after the attempt.
No host tool installation is required. This test integration activates on the
next invocation (`none`);
the broker's local-administrator enforcement is `process-restart`, with no
saved-data migration. Package versions and predicate/denial observations are
retained in JUnit; APT catalog/command diagnostics follow the existing collector.

## Evidence and failure recovery

System pytest submits an observation for each exact phase and case after
teardown. The controller also observes work it owns for that case, including
clean installation, creation of a missing installed snapshot, startup, reboots
and live checks after pytest. For example,
case 307 covers both broker outages and their recoveries before guest pytest
starts. Each child dependency allowance opens at its deliberate outage and
closes after the broker's recovery checks. The retained boot snapshot supplies
only the starting filesystem. Journal evidence begins with the attempt's boot
or a fresh fence on the already owned boot, and the runner retains earlier boot
evidence before requesting a reboot.

For the earlier-package upgrade, observation begins with the candidate boot
after current package payload verification. Historical and diagnostics-only
transition assertions still run. The earlier-release trusted-fixtures check
never installs the candidate and records that the current-build interval did
not start. `result.json` records controller and pytest observation outcomes by
phase and case. The guest's `faults-*.json` files retain the bounded evaluator
diagnostics. A verified unexpected fault follows the ordinary case failure path.
Missing observation alone withholds case completion until resume, after owned
collection and cleanup. Assertion and cleanup failures keep their original
verdicts. [Shared VM case observation contract](../support/README.md#product-failure-observation-in-vm-cases)

Every attempt retains a unique `/tmp/onpc-system-*/` directory. Public
`evidence/` contains aggregate `result.json`, xUnit `results.xml`, TAP
`results.tap`, redacted guest logs, and the applicable guest phase XML
(`installed.xml`, `rebooted.xml`, `authorization.xml`). The authentication journal
collects Polkit service and PAM helper messages through the same redaction pass;
a failed authentication-journal command fails collection explicitly.
Authentication tests also retain `onpc.authentication` JUnit suite properties
using pytest's public xunit2-compatible fixture. Each JSON value names the
registered `case_id`, its one-based `attempt`, `expected` and actual `outcome`,
and an allowlisted `helper_category` (null for accepted/cancelled outcomes).
Recording precedes the outcome assertion, so an unexpected denial retains its
category and remains a test failure. Attempt numbers restart for each case;
credentials, account identities and terminal contents are excluded. JUnit
redaction operates on decoded XML values before serialization, preserving valid
XML even when a traceback contains a password assignment.
Raw diagnostics and
temporary SSH credentials remain root-private. Use only validated redacted
exports; read source logs and journals without modifying them.
For local privileged inspection of any run artifact, use the
[`onpc-test-artifacts` helper](../README.md#prompt-free-test-artifact-access)
instead of general `pkexec` readers. Its Codex and Polkit grants apply across
all run names and file formats. Private local copies are not redacted evidence.

Results record package SHA-256, stable fixture digest,
`selected_inputs_sha256`, and `baseline_provenance_sha256`. The selected-input
digest is distinct from package/fixture identity and changes with either the
resolved execution closure or any staged test/helper byte. The baseline digest
hashes finalized provenance, not the writable active QCOW2. Cleanup independently
checks disk identities, snapshot metadata, product-free offline
inspection and host product/PAM fingerprints, including after failure.

The aggregate result also records monotonic accumulated seconds for preparation,
bootstrap, install, reboot, test, collection, and cleanup. Its `outcomes` object
reports product, infrastructure, collection, and cleanup independently. Each
domain retains its first fixed failure category; later collection or cleanup
failures remain visible without replacing the aggregate run's original category.
An outcome is `not-run` when the attempt ended before that boundary could be
established, rather than being inferred as a pass.

`system-case-timing:` lines separate individual system cases within those stage
totals, using the registered numeric case ID and phase. They measure host
monotonic elapsed time between forwarded pytest start and teardown events,
including setup and teardown. A case left active when its command closes logs
`state=incomplete`; `state=finished` records lifecycle completion, not a passing
verdict. These timings share the existing run log and add no guest probes.

An incomplete `system-run.json` prevents a new attempt. Preserve it and its
evidence for [identity-verified recovery](Environment.md#interrupted-or-invalid-state).
Never delete controller state or rebuild the baseline to conceal an error.
Normal cleanup retains a failed outcome. Missing/skipped/failed phases cannot
be called a complete pass; a later diagnostic success does not erase an earlier
failure. The pending shared evidence/aggregate work adds executable
scenario/variant/step reconciliation; current file-level requirement validation
alone cannot establish that stronger claim.

Existing tests for controller guards, transport and guest assertions remain
ordinary regressions, even though the original runner implementation task is
complete. Repeated live smoke qualification belongs to harness changes or
diagnosis, not every daily run. No documentation cleanup authorizes deletion
of historical evidence or logs.

## Graphical adapter under development

The runner has controller plumbing in `graphical_lease.py`: public generalhw
lifecycle command variables, a private Unix callback service, and revocable
graphics descriptors from a `Lease(..., graphics_type='vnc')`. The final owned
power-off callback force-restores the accepted off baseline after the worker's
last product assertion, without waiting for ACPI shutdown. The outer lease
still audits the baseline and restores the original domain configuration.
All callback processing stays in the controller thread and revalidates lease
ownership.

Graphics FD RPCs use a short-lived, separate libvirt connection. Its URI, UUID,
domain instance and exact XML must match the guarded lease before attachment,
and ownership is checked again afterward. A graphics connection failure cannot
close the lifecycle connection needed for normal baseline cleanup.

On a development host launched from the classic VS Code snap, `pkexec` retains
the `snap.code.code` AppArmor label. `setup.sh` installs the versioned
`config/apparmor/onpc-graphical-tests` rule in the managed section of
`/etc/apparmor.d/local/usr.sbin.libvirtd`, preserving other site rules. The
installer compiles the proposed whole profile before writing and reloads only
libvirtd's profile. The rule permits anonymous Unix stream send/receive with
that exact peer label; it grants no named-socket, ptrace or additional QEMU
permission. Libvirt authentication and the exclusive VM lease still apply.
This development-only integration activates immediately on profile reload
(`none` for product packaging); it changes no application data or product package.

The fixed non-booting diagnostic is
`tools/run-tests system check_graphical_transport`.
It requires the existing domain to be off and sends only an impossible graphics
index. A normal libvirt refusal with the connection still alive proves outgoing
FD RPC transport; a disconnected RPC is a failure. A separate owned fixture
runs under libvirtd's existing AppArmor profile with `aa-exec`, sends one socket
back, and requires usable bytes and no truncated ancillary data. Neither test
starts a guest or attaches a usable display. These probes distinguish basic
directional FD transfer from the live graphics RPC; their pass does not prove
`openGraphicsFD` or graphical compatibility. Raw fixture diagnostics and the
result are retained under root-private `/tmp/onpc-graphics-transport-*`. Use
this cheap probe before another boot when diagnosing descriptor receipt. The
dispatcher runs its safety regressions automatically.

`graphical_worker.Worker(directory, callback_path, run, command)` now launches
trusted backend commands inside private network/PID/mount namespaces. The
bridge listens on `127.0.0.1:5900` only there, acquiring the lease-issued display
FD lazily when the backend connects. Supply `GENERAL_HW_VNC_IP=127.0.0.1` and
`GENERAL_HW_VNC_PORT=5900` in the backend variables alongside
`graphical_lease.lifecycle_variables()`. The worker does not create those vars
or a distribution; its command is an internal controller API, not a privileged
arbitrary-command CLI.

Service callbacks from the lease owner's thread through `worker.run(server,
timeout=...)`, or `worker.poll()` plus `server.serve_once()`. Close the worker
in `finally` before closing the callback server and finishing the lease. Its
pidfd/start gate, controller EOF, and `unshare --kill-child=KILL` bound backend
descendant lifetime without process discovery. Kernel namespace cleanup also
covers orphaned backend children. This contains trusted tooling; it is not a
security sandbox for hostile root code. Working files and raw backend output
remain root-private and are not safe evidence exports.

The fixed live feasibility invocation is now
`tools/run-tests system check_graphical_smoke`.
It accepts no arguments and uses the same isolated safety prerequisites and
exclusive baseline lease. Before acquiring the lease it uses the documented
`_EXIT_AFTER_SCHEDULE=1` mode to load the distribution without starting a backend.
The pinned CLI overrides its early exit status with 1; the preflight requires
both exact schedule/completion diagnostics, and rejects an ordinary compile
failure. The actual graphical run uses `--exit-status-from-test-results` and
also requires an `ok` module result with no failed/soft-failed details.
`graphical_smoke/main.pm` loads one credential-free
generalhw test: await guarded greeter observation, capture GDM, select the first
large user tile, and dismiss the resulting credential prompt with Escape,
requiring both screen changes. It explicitly selects the backend's documented
32-bit VNC depth. The default 16-bit path can decode QEMU's initial full frame
but the pinned client's ZRLE decoder rejects a subsequent changed rectangle.
The large fixed-baseline tile proves input transport without depending on small,
theme-sensitive status icons; the graphical runner owns credential-recipient matching helpers. The
controller independently checks the active greeter and absence of logged-in
user sessions through fixed read-only SSH observations at each stage. Bootstrap
uses the existing offline SSH provisioning with `observation_only=True`; no
product package or guest pytest is installed by this smoke.

Raw screenshots, backend logs, command diagnostics, SSH keys and working vars
stay in its root-private `/tmp/onpc-graphical-smoke-*` directory. Only fixed
stage labels, dimensions, digests and classified outcomes appear in the summary.
Retaining private images does not approve them for export or prove their
semantic content; reviewed/redacted screen evidence remains an acceptance
obligation. No credentials are entered, serial capture is disabled, and no
customer E2E claim is made. Runner artifacts retain live qualification
status. These are development-only test changes, activated on next invocation
(`none`); no host tools, product services or saved-data schema change.
