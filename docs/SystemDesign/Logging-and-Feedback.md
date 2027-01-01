# Logging, diagnostics, and feedback

[System design overview](../System-Design.md)

Automatic diagnostics exclude personal information. Customer-written feedback,
reply email and explicitly selected attachments remain separate voluntary inputs.

Implementation: [log storage](../../broker/oh_no_parent_control/logs.py),
[broker collector](../../broker/oh_no_parent_control/diagnostics.py),
[diagnostic catalogue](../../common/oh_no_parent_control_ui/diagnostic_catalog.json),
[feedback](../../common/oh_no_parent_control_ui/feedback.py),
[transport](../../common/oh_no_parent_control_ui/feedback_transport.py),
[editor](../../common/oh_no_parent_control_ui/rich_text_editor.py).

## Logging

The broker alone writes structured events to
`/var/log/oh-no-parent-control/<component>/YYYY-MM-DD.events`.
Directories are `0750`, files `0640`, owned by `root:sudo`.
Frontends submit role-scoped `LogEvent` envelopes; broker events are internal.
Human-readable runtime-helper prefixes use `onpc.<domain>`.
The broker, Parent, child overlay and kiosk log the product version and full
source commit at startup. The version-only event remains readable for builds
that lack a source stamp and for existing stored events.

Each component retains three available UTC dates with three 256 KiB segments
per date. Identical events from one source within 60 seconds are
suppressed/counted. Each frontend D-Bus connection is its own source, so every
new kiosk or overlay process keeps its start and exit events; the connection
name scopes suppression only and is never stored.
Routine countdown observations are sampled, retaining increases/zero transitions.
The grant observer compares wall time with suspend-inclusive boot time, so
ordinary sleep alone does not trigger clock divergence.
An error, invalid grant, clock divergence or unattributed increase over a known
previous value pins the preceding 40 records per component into the bounded
latest incident; error context has priority when trimming. A first observation,
as after a broker restart, is no increase. A Parent broker reply of
`Busy` or `RebootRequired` keeps its warning without pinning an incident.
Parent retries a busy grant status once on the worker
before using the window's bounded backoff. Counters expose suppression,
loss, rotation, invalid input and write/storage failures.

Timing events retain bounded elapsed durations, never raw clocks, frame counters
or identities. Form stages record control construction, mapping, readiness to
reveal and the first blocking modal after reveal. Artwork work can overlap
construction, so the durations are not additive. Form completion requires loaded settings/accounts/language,
settled estimates/transitions, the request page and no owned modal.
`form-painted` is not display visibility; `form-presented` requires actual
GDK feedback. The read-only same-UID `KioskTiming1` witness exposes engineering
monotonic timestamps (zero when unavailable), with bounded credential checks,
owner/process/boot binding and application-lifetime registration. Its failure
cannot block the UI; absolute timing evidence stays outside feedback.

Countdown diagnostics distinguish native/timer operands, accepted broker balance,
source changes and loaded/limit/lock/greeter states. They neither establish a
fresh native deadline nor attribute who locked a session. Logging adds no policy/
timer queries and cannot interrupt refresh or enforcement. Resume diagnostics
distinguish deferred transient reads/replays from permanent/exhausted failures;
healthy idle reads do not erase repeated active-stage failure evidence.
Identity-scoped usage-helper errors retain only reviewed categories.

`core.deadline-clock` identifies clock sampling before and after the grant read
and the offset comparison. It records recovered retries and failures without
recording clock values. `child.parent-launcher` observes the product's Parent
entry in the Shell catalogue at extension startup, catalogue changes and
Overview opening. It records the initial state and changes without collecting
search text or the displayed results.

### Native sign-in and unlock observations

The child observer records changes in native limit decisions, logind activity/
idle/locked hints and Shell lock/greeter state, without causing those changes.
Only the current session proxy's current logind owner supplies Lock/Unlock
observations. A local ordinal distinguishes repeated Unlock requests; one owned
one-second timer records resulting state. New requests, Lock, suspend, owner
replacement or disposal retire it. Observation is not password-success proof.

Unlock continuation events distinguish arming, one native dispatch, observed
unlock, cancellation, failure and expiry. After dispatch, interruption/expiry
describes observation: the public native API cannot retract its pending callbacks.
Closed reasons, bounded elapsed/remaining durations and booleans exclude
credentials and all account/session/device identities.
[Screen time](Screen-Time.md#countdown-and-expiry-enforcement) owns authority.
Optional observation/diagnostic failure cannot change admission or enforcement.

### Event timestamps

New events include broker UTC observation time with millisecond precision and
`Z`; files/incident dates use UTC. Monotonic offsets preserve elapsed timing
across clock corrections. Older records/schema-3 reports lacking UTC timestamps
remain readable without invented times or rewriting stored logs.

Legacy raw logs are never imported, exported, modified or pruned by this pipeline.
Journals, subprocess output, preferences and app inventories are not attachments.

### Product failures observed by installed tests

The broker, Parent, child extension and shared request form write an independent
native journal record when they recognize a product fault. Dialog and log-only
paths use the same contract. The write precedes presentation, report suppression
or rollback when those follow the fault. Repeated faults each get a write
attempt, independent of the support log's duplicate suppression and the broker's
availability. Cancellation, validated input refusals, defined authorization
denials and ordinary retry outcomes retain their existing meaning.

| Journal field | Value |
| --- | --- |
| `MESSAGE` | `Oh No! Parent Control product failure` |
| `PRIORITY` | `3` |
| `ONPC_FAILURE_VERSION` | `1` |
| `ONPC_COMPONENT` | `broker`, `parent`, `child`, or `kiosk` |
| `ONPC_FAILURE_CATEGORY` | `backend`, `dependency`, `operation`, `presentation`, `startup`, or `unexpected` |
| `ONPC_OCCURRENCE_MONOTONIC_USEC` | Decimal microseconds on the guest's `CLOCK_MONOTONIC` at the fault |

The reader uses the `ONPC_*` fields for the record. Journal display text and
priority can vary. A readable unfamiliar category remains observable.

Only fixed values and the guest monotonic timestamp enter the record. Exception
details stay in the existing privacy-filtered support diagnostics. The child
reporter's relaunch uses the original producer's signal. A fault in the
reporter itself may produce its own signal.

The [guest engineering reader](../../tests/support/product_failure_journal.py)
checks the journal's boot, native transport, user, executable and applicable
system or user unit. For the installed Python frontends it also checks the
launcher in the journal's process metadata. This attributes records in the
controlled guest to a role and installed entry point. Code sharing an
interpreter or Shell process has the same source metadata.

The guest reader opens and closes a span with journal-confirmed markers, then
allows one second for pending writes and confirms a final marker from the same
boot. Each marker is submitted once. Successful queries can wait for that
marker within a single deadline. A send, confirmation or read failure leaves
the observation incomplete with its first available category. The reader scans
through the final marker and tests the producer's occurrence
time against the half-open span. A fault sent after the closing marker still
belongs to that span if it occurred before the close. A complete result, even
with zero events, requires valid records and all three markers within the read
bounds. A missing boot or marker, truncated read or reported journal loss
makes the observation incomplete. The reader retains independently verified
events from the owned boot and case interval and counts candidate records that
lack source attribution. It binds the observation to the boot and case markers
and projects each accepted event to component, category, guest occurrence time
and source classification. Fault diagnostics use a bounded summary of these
fields.

An allowance covers a component and a specific recognized category during an
action window with an inclusive start and exclusive end. Unfamiliar categories
and the `unexpected` catch-all remain faults under every allowance. The case's
assertions establish the intended fault and recovery, and the allowance ends
at its guest action cutoff. A verified unexpected fault or independent case failure
retains its failed verdict when the observation is incomplete. Incomplete
observation alone blocks the case pending a new observation.

For abrupt failures the reader reuses the existing trusted OS projections
for abnormal kiosk application exit and Shell errors naming the installed child
extension when the installed diagnostic observer is available. The reader
independently recognizes the fixed bootstrap error from the installed broker
unit for failed catalogue loads and abnormal trust-helper execution. These
records use the journal's monotonic observation time. Shell attribution requires
an error that names the installed child extension. An abrupt exit before
emission, a rejected nonblocking send, a write after settlement, or journal loss
without an indication can leave the reader without an attributable signal.
Existing error handling continues independently of the nonblocking write.

The guarded installed qualification is
`tools/run-tests system check_e2e_kiosk_feedback_confinement --vm NAME`.
It uses healthy public actions, an owned broker outage followed by public error
report review, repeated broker faults, a log-only reconciliation failure, and
guest delivery probes for late and missing evidence. The outage check requires
an independently observed outage and trusted records from Parent and Kiosk.
The Child App waits for the broker to return without recording a fault during
the outage, as described under [broker restarts](Screen-Time.md#broker-restarts).
Operating-system error codes may change the category assigned to the Parent
and Kiosk records.

### Kiosk admission diagnostics

Native PAM and fixed journal/syslog markers from the sign-in helper diagnose authentication,
routing, repair, preparation and removal before the station starts. Stage success
does not prove usable entry; routing repair never converts that failed attempt
into an allowed sign-in.

The login helper records station account, session and service checks.
Only reviewed combinations of stage, outcome and reason from the root helper
are accepted. Successful checks are informational. For both Plasma managers
the export distinguishes a failed launch check from an unsafe startup profile
or account failure. Older SDDM authentication records remain readable.

If an ordinary account chooses the station session in GDM, the
[session gate](Screen-Time.md#session-gate) logs
`onpc.session-gate outcome=refused reason=station-entry` to the journal
under `oh-no-parent-control-session-gate`. This record belongs to the
signing-in account. The export accepts only the trusted admission records
described below.

The [closed parser](../../broker/oh_no_parent_control/dependency_diagnostics.py)
requires exact reviewed formats and producer provenance. It runs independently
of a surviving manager or normal policy readiness, with a five-second read of
the last 24 hours across retained boots, at most 200 entries and 20 exported
markers. Clipping preserves the first denial and newest causal-phase witnesses,
then distinct/repeated failures before successes, keeping source chronology.
Recovery does not erase the original denial. Missing/rotated history cannot be
reconstructed or treated as complete.

Output contains source UTC time, closed producer/role/stage/outcome/reason and
session/transport/recovery categories, bounded status/errno/source line and
aggregate counts. Missing status/errno/line use -256/-1/0.
Observation is complete, partial or unavailable. When collection fails, a
closed error type distinguishes timeouts from other collection failures.
The sign-in result remains unknown. Rejected records, a full tail or marker
clipping make the observation partial. Root journal credentials, reviewed executable/
unit provenance and PAM-service role agreement are required. Spoofed/unknown
formats and fields are discarded.

Raw messages, names, UIDs, session/process/mount identities, paths, arguments,
metadata and exception text never leave projection. Local package-manager
compiler errors remain local engineering output. Cleanup failures retain
ownership/recovery state; diagnostics never authorize admission.

#### Retained historical admission formats

Readers retain exact older execution-boundary, confinement-preparation,
directory-view/entry and native-view schemas for compatibility. Their retired
producers do not require replacement private views, MAC roles or manager
generations. Old stale-material/generation-limit reboot reasons describe those
old refusals, not current reboot policy.

Historical native-view parsing preserves primary versus cleanup failures and
validates closed role/stage/reason values and numeric bounds. Measurement refusals
retain only reviewed fixed causes; unavailable/malformed cause packets preserve
ordinary refusal. A stale-material classification requires independently verified
current material and the original trusted manager/record/topology, never a generic
refusal. None of these records attests installed recovery.

### Sign-in and unlock results

A customer's report alone must explain why a sign-in or unlock failed. A wrong
password reaches only native PAM, and the time checks run in PAM helpers outside
the broker, so they write fixed syslog lines. At export the
[collector](../../broker/oh_no_parent_control/dependency_diagnostics.py)
projects exact reviewed lines from the last 72 hours, matching the retention of
product logs, into `sign-in.journal` events. GDM, SDDM, Plasma Login Manager
and the Plasma lock screen share one record:

- native refusal of the password at any of the three managers, with the account's role
- each helper step (authentication, account, entry) and its outcome
- each Plasma lock screen result with its factor and native PAM status; a factor
  without hardware, such as a missing fingerprint reader, makes no attempt
- why a check failed: the exception class, the closed D-Bus error category and
  the helper's source line, beside the step it refused
- a check that never answered: a helper that was killed or could not run, or a
  lock-screen worker that stopped before its reply
- a sign-in refused because it used an unsupported route, including a limited
  child's choice of a desktop that a Plasma login manager is not paired with

The [native PAM module](../../tools/pam_oh_no_parent_control.c) also records
local diagnostic details when it cannot verify a fresh account, the station,
a locker exemption or the helper result. Fixed stage and reason labels and
a numeric code distinguish these failures without recording the account,
session, command or process ID. A failed greeter observation leaves the
greeter available and records why the observation could not be used.
These details stay in the local journal. The export continues to accept
only the reviewed sign-in results above.

Each row identifies the service from its own line. The manager categories
are `gdm`, `sddm` and `plasmalogin`, independent of the currently configured
manager and hooks. Native password refusals require the journal's executable
to match the service's GDM session worker, SDDM helper or Plasma Login Manager
helper before the collector looks up a role. Lines must arrive through
syslog from root. The one exception is the lock screen's own `interrupted`
line, accepted only from the installed lock-screen programs that the broker
already trusts: the greeter, or from Plasma 6.8 its PAM worker.
A username selects the role (child, parent or other) and is then discarded.
SDDM also logs the child's full name in its no-time message, so raw journal
text never leaves the projection. A malformed or unreviewed line counts as
rejected and makes the observation partial.

Each collection adds up to 100 records in chronological order. It reads the
newest sign-in and unlock decisions first, then uses the remaining space for
Plasma locker checks and refusals. Both reads share a five-second deadline.
This preserves earlier decisions when the locker repeatedly starts password
and hardware checks on an inactive desktop. A full result or an incomplete
second read is marked partial. The `sign-in.collection` summary distinguishes
this selection from older `sign-in.observation` records retained in the logs.

### Kiosk startup crash diagnostics

Before export, independent bounded projection reads this boot's last 24 hours:
a shared five-second budget, at most 200 entries and 20 markers per source.
Each source reports complete/partial/unavailable for that bounded read.
Invalid kiosk identity prevents querying another account; no session/service/
renderer/policy changes occur.

Reviewed security/renderer/systemd markers distinguish GPU mapping denial, Vulkan
mapping failure, Mesa crash, numeric exit/signal and failure-triggered session
shutdown. Renderer records require configured kiosk identity and executable/unit
provenance; security records require trusted kernel/audit transport and exact
policy contexts. Transient PID correlation never becomes output.
Source chronology supports diagnosis without claiming unrelated denials caused
an exit. Raw identities, addresses, paths, stack traces and messages are discarded.

### Schema and field provenance

The shipped catalogue defines stable event IDs/text, components, exact fields,
closed enums, booleans and bounded numbers. Validate at production, storage,
export, frontend and HTTP transmission. Rebuild approved records rather than
passing through unknown data. Extra fields, legacy arbitrary payloads and text
fail closed; unknown enum inputs project to fixed `other`. Foreign Python logs
produce a suppressed marker without formatting arguments/exceptions.

Permitted fields include operation outcomes, counts, duration operands, product
versions, the public source commit, elapsed timings and fixed dependency states. Random per-request
references never derive from people/accounts/devices. Export renumbers local
diagnostic segments. Grant observations may include local observation time and
UTC offset; raw grant issuance and boot/session timestamps are excluded.

Forbidden sources include names, UIDs, email, attachment names/content, paths,
commands, environments, URLs, hosts, addresses, device/app identifiers,
credentials, exception messages and traceback locals. Hashes/stable pseudonyms
do not make them permissible. Bounded numeric types still require call-site
provenance review. New logging needs a catalogue entry, source review and privacy
coverage. Preserve event/field meanings; incompatible formats need a new schema
and compatible reader/release handling.

Exception provenance retains up to nine visible causes/unsuppressed contexts,
closed exception/OS/Gio categories, reviewed shipped-module/source-line locations
and bounded subprocess exit codes (256 means unavailable). Cycle/depth limits
are explicit; deepest retained need not be original. Suppressed context, text,
arguments, output, filenames and locals are never inspected. Best-effort
provenance cannot replace the primary error or prevent rollback.

Activation diagnostics retain fixed command/key/transport, configured/active
booleans, verification/rollback stages and classified C-locale warning markers.
A successful exit alone proves neither a started offline bus nor committed
settings. Netlink/SELinux daemon startup failures remain separate.
Read-only `GetExtensionInfo` and policy/trust probes share an eight-second
budget and catch import failures before extension logging exists.
Unknown tools/results stay unknown. Database/rule observations never acknowledge
the active daemon generation.

Extension diagnostics retain product membership and aggregate other-entry counts
from GNOME's enabled/disabled lists, the global disable switch, and observed
configured/active product state. Activation and parent-control events identify
preflight, native writes, persistence and rollback stages. Startup records saved-off
skips separately from child-local unavailable integrations and shared failures.
Local operation references group child observations without account identifiers.
Late transaction undo records its result; absent Shell runtime verification remains
explicitly unobserved rather than a verified runtime restoration.

During activation and verification the broker records the direct Shell
`GetExtensionInfo` call's timeout, elapsed milliseconds and reply or error
category. The subsequent owner check is recorded separately as unchanged,
changed or unverified, even when the call exhausted the remaining budget.
A reply still needs validation. Child failure records distinguish service
activation failures, masked or missing units and unknown D-Bus objects,
interfaces and methods without retaining remote names or messages.

Every feedback export observes all eligible children, including saved-off controls
and offline sessions. Independent settings probes share eight seconds; an unreadable
key remains unknown while other probes continue. Saved-toggle and GNOME reads are
non-atomic observations and can span an in-progress transaction. Export is read-only;
it does not activate Shell, enable an extension or repair settings.

An independent five-second journal read preserves GNOME Shell exits, its
[global-disable service](https://github.com/GNOME/gnome-shell/blob/50.0/data/org.gnome.Shell-disable-extensions.service)
start/completion and Shell-reported extension errors even when Shell no longer
runs. Queries cover the last 24 hours across retained boots, up to 200 entries
and 20 markers per child; crash/recovery markers have priority over repeated
extension errors and routine Shell deactivations. Trusted executable/account/manager provenance and reviewed
GNOME 50 `@ubuntu`, `@user`, and `@classic` instances constrain projection.
Older `@wayland`/`@x11` records remain readable. Source times, exit kind/status
and our-extension versus other-extension categories exclude raw identifiers,
error text and stacks.
A service start alone does not attest a committed switch change. Extension error
witnesses are possible contributors, not proof that an extension crashed Shell;
an external actor and the historical cause of a disabled switch can remain unknown.
Missing/partial journal history is explicit and never establishes no crash.
Service lifecycle witnesses also retain Shell's `OnFailure` dependency trigger,
closed failure results, successful deactivation, and disable-service startup,
exit and condition-skip outcomes. Independent scan counts distinguish matched,
projected, rejected and clipped records, including the 200-entry limit. Zero
matches describe this bounded query, not the absence of a historical failure.

The live extension monitor records validated boolean global-switch signals
on delivery, before coalesced
recovery can replace their values. Signals identify neither the settings writer
nor a Shell crash. Failed observations distinguish extension-info, global-switch,
state-validation and extension-error reads; an empty startup reply can fail
state validation without proving a broken extension. Failure provenance remains
separate, and diagnostics never change retries or recovery.
The monitor also records changes in validated public extension state
and the global enable switch, coalesced check hints, and Shell-owner/bus-loss
observations without retaining identities. Recovery decisions distinguish
confirmed failures, startup transitions, interrupted recovery, backoff and actual
attempts with bounded elapsed/retry durations. Repeated unchanged states and
decisions are suppressed. These observations do not identify the settings writer
or turn bus loss into proof of a Shell crash.
Selection observations distinguish the first sample, global-switch changes and
product-selection changes, including changes before the runtime state settles.
They reuse the public `GetExtensionInfo.enabled` detail, which GNOME derives
from the global switch and enabled/disabled lists. Missing or malformed details
remain unknown. This does not distinguish removal from one list from addition
to the other; existing activation list reads supply membership observations when
recovery runs, without additional diagnostic queries or writer attribution.
State/decision records are buffered until the recovery scope and retry scheduling
finish; their emission timestamps/order can follow intervening broker events
and do not represent the exact action timestamps/order.

Export checks GNOME settings and Shell history only for children with a live
GNOME pairing or a GNOME default when signed out. A Plasma panel waiting for
the bus, Shell or layout gets an early retry. Repeated failures and confirmed
recovery are recorded separately. A desktop D-Bus read failure during the
usable-time pass records a closed reason and schedules one early recheck of
the complete session list, preserving any earlier lock retry.

Asynchronous D-Bus workers retain the dispatch operation number through
completion. Worker admission failures identify the method. Grant status and
child lock-time reads distinguish active transactions, revision changes,
publication and snapshot conflicts. A desktop closing during a background
entry check is informational. An earlier enforcement failure remains reportable.

Broker contention records the requested operation and an advisory, non-atomic
snapshot of the holder's closed operation category and bounded elapsed duration;
an unavailable holder stays unknown. Session-preparation events pair local
attempt numbers with completion, failure or disposal and elapsed duration.
An exact broker `Busy` response additionally records the scheduled retry number
and delay, distinguishing transient contention from terminal failure without
retaining exception text. Scheduling does not attest completion. Identical
retry observations remain subject to normal duplicate suppression.
Those numbers reset when the indicator is recreated; disposal does not cancel
broker work. Diagnostics do not change locking, retries, recovery or reporting.

[Saved-time diagnostics](../../broker/oh_no_parent_control/grant_diagnostics.py)
distinguish deferred approval, pause, redemption and recovery. The `entry`
surface marks a redemption that session entry started. A deferred
result reports the confirmed saved balance. A store-write failure with uncertain
durability reports an unconfirmed balance. A committed pause or redemption
reports the seconds moved by that operation. Recovery records a closed stage and
the disposition of the transfer or temporary time settings.
Lock diagnostics distinguish a failed request, an unconfirmed lock and an
observed lock. Each sign-out pause records its surface, outcome, what ended the
wait for the usage cutoff (the desktop ending, a recorded cutoff or the
deadline), which end request the broker dispatched (kill on GDM,
terminate on SDDM; logind's reply is not observed), `none`
when dispatch was not reached, `not-sent` when no request went out in the
dispatch window, and the elapsed time. `not-approved` covers a declined
password prompt and an approval that ended before admission. The pause overrun records
elapsed time past the monotonic budget during an attempted AccountsService
write or read-back. The three public mutations buffer their new events until the
broker releases the transaction lock, so those timestamps reflect emission.
Saved-time fields are limited to reviewed operation and surface categories,
outcomes, recovery stages and bounded durations. Account and session identifiers,
credentials, live record contents and backend error text stay out of these
events. See the [accounting window](Screen-Time.md#saved-time-transfers) for
what the overrun measures.

Dependency collection queries fixed systemd services and reviewed fapolicyd
journal markers under one five-second budget and 256 KiB pipe bound. Timeout/
overflow reaps only its owned command. Reads are independent within the budget,
retain at most 200 entries/20 markers and distinguish earlier invocation failures
without exporting invocation IDs. Earlier evidence alone does not explain a
later request. LMDB's `Cannot delete database (1)` loses its original status;
reports must not invent a mutex/permission/capacity cause. Rule-notification
markers distinguish endpoint, permissions and absent reader, otherwise `other`.

Blocked-app diagnostics distinguish preflight/query/identity/native/Flatpak
phases, subprocess outcomes and aggregate selected/still-matching counts.
Successful kill commands do not alone prove exit. Primary/rollback behavior is
unchanged; old incidents cannot acquire later instrumentation retroactively.

### Investigation coverage

Events cover authorization/cancellation, arithmetic, verified writes, rollback,
activation, enforcement/termination counts, persistence, migration/removal and
frontend request/editor/collection/delivery failures. Public error conversion
must not discard original privacy-safe provenance. Child reports carry a fixed
failure marker, not the original exception in subprocess arguments.

Child operation labels distinguish countdown, language, reminders, Wellbeing,
resume refresh, session preparation and owned process exits. Agent preparation,
sign-out handoff and selector storage retain closed stages/outcomes rather than
locale/job/path/UID values. Ordinary missing selector files remain first-run
state. Observer failure never changes native behavior.

Extension enable/disable entry observations retain the locked/greeter flags and
a closed session-mode category, including unlock-dialog. These distinguish
lifecycle context around indicator recreation; they attest neither completion
nor the actor or reason for the lifecycle call. Custom mode names are excluded.

Display collection uses fresh requesting-session Mutter state with a two-second
timeout for dimensions, scales, primary monitor and status.
On Plasma or when Mutter has no usable modes, the feedback window supplies
a fresh GDK snapshot from the GTK thread. Scaled geometry estimates resolution,
so this result is partial with unknown primary monitor and text scale.
No connectors, serials, positions, mode IDs or screen contents survive. Reminder
diagnostics distinguish configured thresholds, crossing and actor visibility/
mapping/fullscreen/inhibition state; actor state is not physical-display proof.
Plasma records popup state changes for scheduled reminders, including widget
confirmation, fullscreen suppression, dismissal and timeout. Preview popups,
message text and popup identifiers are excluded.

During a product installation/upgrade reboot guard, the broker runs diagnostics
only. Normal role checks authorize `LogEvent` and `ExportDiagnosticLogs`,
including recheck before delivery. Kiosk-only `ListKioskUsers` and
`GetChildLanguageContext` remain read-only so restart notices use child language.
No enforcement adapters, reconciliation, policy/grant observers or preference
writes are constructed. All other methods, including startup timing, return
`Error.RebootRequired`; bus ownership is not management readiness.
Migration exclusion still applies. The fieldless diagnostic identifies this
guard without inventing old failure times or recovering unrelated import failures.

Account discovery records object-path versus UID-property mismatch and fixed
greeter/other role categories. A bounded follow-up read supplies non-atomic
relationship context, preserving the original refusal; names, numeric UIDs and
paths remain excluded. Reserved dynamic-greeter exclusions carry no identity.
Request-duration snapshots log validated kind/seconds/stage with local operation
numbers; invalid text/unused custom values are excluded. Accepted frontend
estimates are distinct from approval decisions or what a person saw/intended.

Grant observation labels `our-app` only after a write and matching readback;
`external` requires a changed retained baseline with no unresolved app write.
First/ambiguous observations, cache eviction and mismatched pending writes are
`unknown`. Mark attempts before dispatch: timeout can mean the write applied.
Verified no-op app writes remain observations; unchanged background reads suppress.
A transaction revision rejects overlapping background observations.

External midnight-expiry increases describe observed rest-of-day grants, never
a particular click on the sign-in screen, authentication or actor. Remaining-duration
operands and local observation time do not expose identity/raw grant timestamps.
Same-value/intermediate writes and missing history are unknowable. Old
`unattributed` events remain readable and are not upgraded to external.

`core.grant-status-recovery` records why grant tracking requires reconciliation.
`core.grant-expiry-settled` records when a status read settles natural expiry.
`core.daily-usage-exhausted` records the allowance and aggregate native usage in
seconds before the remaining balance is clamped to zero. Repeated status reads log
each child's exhausted reading only when it changes. These events omit account
identities and raw usage intervals.
The kiosk and child overlay record manual retry requests, automatic retry
scheduling, and whether that sequence settles, stays busy, or leaves the
balance unavailable. These events retain only a retry outcome, the automatic
attempt count, and the surface category.
Approved time actions record when pause, sign-out pause, use saved time and
sign in with daily allowance start after any confirmation, and the reply
category the form received for each broker action, including save for later.
Each record is its own operation, so a repeated attempt is not suppressed. The station records changes to its
own logind session's Active flag: inactive while the station still runs means
another session or the sign-in screen took the display. The observation names
neither the actor nor the cause, and its failure is recorded as unavailable.

Catalogue and producers/validators must ship together. Broker readers load on
process restart, GTK readers on relaunch and child code on session renewal.

## Feedback and diagnostic export

Parent offers ordinary feedback; every role offers editable error reports.
An unprivileged worker sends explicitly to
`https://tech.puffyslippers.com/api/oh-no-parent-control/feedback`.
It sends plain text, optional semantic HTML/reply email, version, explicitly
selected basenames/bytes and an optional diagnostic ZIP. Ambient credentials,
proxy settings and redirects are disabled; local paths/preferences/secrets are
excluded.

Use this disclosure consistently across product, website and portal:

> Feedback, reply email addresses, attachments, and diagnostic logs are emailed to support. Retention depends on our support mailbox and service providers, including their backup policies. We do not currently guarantee deletion within a fixed period.

Privacy explains diagnostics. Dedicated kiosk omits external links, file/log
choosers and attachment shortcuts, including indirect entry points; overlay
retains them. Footer Close/Send stay reachable outside scrolling content.
User-file rows expose basename/size/Remove and explicitly have no preview.

Interactive Download asks the desktop for a destination with
`diagnostic-logs.zip` as the suggested filename. When the user accepts, the
frontend writes its prepared snapshot through the same asynchronous writer as
the [explicit-path export API](../TestAutomation/Application-UI-API.md#shared-information-and-feedback).
Writes use GIO replacement with private file creation under the frontend's
account. Completion updates the diagnostics row. Interactive cancellation
preserves the draft and prepared snapshot. Export paths stay local.

Parent feedback and Parent error reports highlight the optional reply-email
border. A valid Send with a blank reply address requires explicit Send
Anonymously confirmation; Add Email Address is the default and returns to the
email field without sending. Cancellation preserves the draft. Child App and
kiosk reports retain direct sending. Confirmation revalidates the current draft
before creating a submission; it does not authorize later explicit sends.
Footer validation, collection, attachment and submission errors use red,
flashing text; normal progress and success messages clear the error styling.
An invalid reply email also gives its field a red, flashing border after Send;
correcting or clearing the address removes that error border.
For ordinary feedback only, sending an empty message gives the editor the same
red, flashing border until nonblank content is entered.
Both fields share the same 3px error border, corner radius and flash animation.

### Error reports

Fixed public titles/explanations and at most eight closed exception categories
seed drafts; supplied explanations and exception/cause messages never do.
Customers may edit the bounded draft. Subjects identify only Parent App,
Child App or Kiosk App. Input validation/cancelled approval remain normal states.

Request errors default reporting on; exit/Escape reviews the report then leaves,
or exits directly when disabled. Startup errors show reporting-only UI except
exact Parent management denial, which shows Administrator Required.
Repeated errors preserve an active edited draft. Opening sends nothing.

Broker-observed child-extension failures use the same Child App error-report
entry point, launched under the child's identity with the user manager's graphical
environment. Reporting is independent of the failing extension and uses a fixed
public failure category rather than exception text. Recovery suppresses repeated
launches for an unresolved failure; an unavailable desktop defers reporting.
A broker that is away for an upgrade is not a child failure; see
[broker restarts](Screen-Time.md#broker-restarts).

The local Quill 2.0.3 editor runs in ephemeral WebKitGTK 6 with network-denying
CSP and blocked navigation. Its bridge returns text, semantic HTML and a delta
for web-process restart restoration. Accessible formatting follows content,
including combined underline/strike, headings/lists/quotes/code and undo.
Reject NUL/SOH before submission; normal tabs/newlines/emoji remain valid within
existing UTF-16 limits.

Ordinary drafts, attachment bytes and retries live in process memory; closing
feedback preserves them and permits its worker to continue. Closing an error
report cancels pending retries and ends that report. Already accepted remote
delivery cannot be recalled. Successful visible submission clears the draft,
hides feedback and shows a manually dismissed thank-you modal; error exit waits
for its dismissal. Background completion never reopens hidden feedback.

All roles request the same four-component report through argument-free
`ExportDiagnosticLogs`. Role is checked before collection and before delivery;
one export remains outstanding through reply delivery. No arbitrary path, UID,
date or component selector exists. Collection is off the dispatch thread and
generic failures reveal no private data. An open form's failed collection runs
again when the broker returns to the bus after being away, as after an upgrade
restart.

The collector accepts regular event files only, rejects symlinks/hard links and
bounds input to 16 MiB, records to 12,000 and ZIP to 2 MiB. Each component uses
its newest three available UTC source dates, not necessarily consecutive.
Rotations/incidents merge and deduplicate; source dates remain authoritative
even for older incident context. Missing history is never invented.

Schema 3 contains `system-info.json`, four component folders and readable
dated logs. Empty folders remain; retained counts match the log inventory.
The fixed grammar reconstructs severity, segment, elapsed/UTC time where present,
sequence, operation, event ID, fields and catalogue description. Reject modified
prose, unexpected/duplicate ZIP entries, paths or mismatched counts.
Rebuilding fixes ZIP timestamps and folder mode 0700, so extracted folders open,
and strips comments/extra metadata/trailing bytes.

Broker `system` is null; frontend adds reviewed system information before the
same snapshot is offered for download/Send. Health reports fixed liveness states
and storage/migration observations; bus ownership proves liveness only.

Transport allows five user files at most 5 MiB each, ZIP at most 2 MiB and
8 MiB combined. New selection batches are all-or-nothing; failure preserves
existing attachments. Basenames have at most 180 characters and reject control/
format characters. Bytes freeze at selection. Diagnostic download reuses the
snapshot; cancel/save failure retains it. Collection/size failure permits
explicit sending without diagnostics; Send without logs immediately attempts
the ordinary validated action.

### System information and collection state

Projection permits reviewed OS/version/kernel/architecture, effective frontend
timezone/offset, session type, desktop, configured display manager, runtime dependencies and aggregate local-account
counts. Numeric upstream package versions discard epochs/revisions/custom
suffixes; exact distro package revision is unknowable. Closed lists constrain
OS/dependency/architecture fields; timezone names use shipped IANA-derived
allowlist entries, otherwise unknown. No origins/raw branding/environment,
identity maps or encrypted/pseudonymous identifiers are serialized.

Fixed APT/RPM package lists use a ten-second read budget without dependency
traversal or general software inventory. APT bindings are preferred when
available, otherwise RPM; unsupported backends are unavailable, missing named
packages partial. Only reviewed package names/numeric versions survive.
Ubuntu with SDDM is reported as Kubuntu. Fedora retains its OS ID with
either manager. The requesting desktop is separate, including when
the request station runs GNOME Kiosk. The ZIP retains the configured
manager and its desktop packages. The [fixed RPM query](../../tools/kiosk_session.c)
reads both pairs. The [collector](../../common/oh_no_parent_control_ui/system_info.py)
reports GDM and GNOME Shell for GDM, or Plasma Login Manager, Plasma
Workspace, KWin, KScreenLocker and layer-shell-qt for Plasma Login Manager.
Missing packages from the other pair do not make collection partial.
When only GDK can supply display sizes and scales, the reading stays partial
and the primary display remains unknown.
Earlier reports without desktop and login manager remain readable.
The bundled editor version is separately included.

A bounded local-passwd/AccountsService reader counts interactive local roles,
excluding root/system/kiosk/remote identities, within five seconds.
Role lookup failure makes results partial. Optional saved user-language rows
include locked humans, sort by role/projected language and use generic numbered
Parent/Child labels without a retained identity map. Exact catalogue IDs,
unset/other/unavailable are the only values; no session language is inferred
for unset. Account/preference collection stops at 256 users/shared five seconds.

Collection starts when feedback becomes visible. A spinner keeps animating
even with desktop animations disabled. Pending collection disables Send while
editing/Close remain usable. Failures offer retry or explicit send without logs.
Reopening shares an active collection; later opening refreshes. Completion never
reopens hidden UI, disposed dialogs ignore replies, and an in-flight submission's
frozen bytes never change.

New frontends also accept structured schema 1/2 and convert them to undated logs,
never today's date. Raw archives/legacy text payloads are rejected. Older
validators need the matching package/process restart before reading expanded
reports. Ship broker/frontend validators together; no preference migration or
portal format-specific API is required.

## Multipart and retry contract

The generic endpoint accepts `title`, `body`, optional `bodyHtml`/`replyTo`
and repeated `attachments`. Client composes branding/version/receipt/counts
and component error subjects; ordinary subject is
`[Oh No! Parent Control] App feedback`. Diagnostic ZIP is an ordinary attachment.
Server validates limits, sanitizes HTML/basenames and routes to support; delivery
and retention belong to the separately deployed endpoint.

Sending is enabled; a matching deployed handler is a release dependency that
this checkout cannot establish. Each explicit Send creates one frozen content
snapshot and `Idempotency-Key`; automatic retries reuse it for at most 15 minutes,
with a 30-second request timeout and no persistent queue.

JSON `202` plus `ok: true` confirms success, optionally with a receipt.
Network/server/408/unconfirmed-202 failures retry with bounded backoff;
429 respects bounded Retry-After. 409 ends expired submission; 413 reports size.
Exact validation/response handling lives in the transport implementation.

## Related design

- [Broker permissions](Broker.md#broker-interface-and-roles).
- [Remove/purge retention](Package-Removal.md#remove-purge-and-retry).
