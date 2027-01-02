# Screen time and session limits

[System design overview](../System-Design.md)

Read this for daily limits, grant calculations, timer queries, child countdown,
GNOME locking, PAM sign-in and unlock checks, and the session gate for
limited children. See [Plasma](Plasma.md) for the two Plasma managers and KScreenLocker.

Implementation: [core.py](../../broker/oh_no_parent_control/core.py), [extension_manager.py](../../broker/oh_no_parent_control/extension_manager.py), [extension_monitor.py](../../broker/oh_no_parent_control/extension_monitor.py), [child_bus.py](../../broker/oh_no_parent_control/child_bus.py), [remainingTimeIndicator.js](../../child/remainingTimeIndicator.js), [timerQuery.js](../../child/timerQuery.js), [session-limit helper](../../tools/session_limit_check.py), [PAM module](../../tools/pam_oh_no_parent_control.c), [session gate](../../tools/session_gate.c), [gate sync](../../tools/session_gate_sync.py), [desktop allowlist](../../broker/oh_no_parent_control/desktops.py).

## Screen-time model

### Remaining-time notifications

The child extension's [notification controller](../../child/remainingTimeNotifications.js)
counts the same [time until lock](#time-until-lock) as the panel: soft-app time
while the broker reports soft-app time left on the running grant, otherwise the
verified total usable balance. Expiry enforcement stays on the total. It loads the child's persistent [reminder settings](State.md#persistent-and-derived-state)
on enable, after language refresh on session resume, and when the request overlay
exits. Preference failures retain the last successful configuration and use the
ordinary error report; notification failure never stops countdown or locking.

Reminders fire once when the time until lock crosses a configured threshold. The
timer schedules custom thresholds between normal panel updates, including
second-based values above a minute. A renewed balance above a threshold rearms
it; a two-second tolerance prevents repeated notifications from estimate wobble.
Renewed usable time, or total time returning while soft-app time was left, as
after a pause or a revocation, clears the
previous warning immediately and rearms the passed thresholds. Soft-app time
that starts with less left than a threshold crosses it at once. The panel's
hold at zero shows no reminder, and total time returning after the lock rearms
the passed thresholds.
Changing a reminder's threshold rearms that ID for its new time; text-only edits
and equivalent minute/second values retain delivery to avoid replaying a warning.
Startup does not replay past thresholds. A delayed tick crossing multiple
thresholds emits only the nearest crossed reminder. At zero, while locked or on
the greeter, notifications are cleared and no new reminder is emitted. Disabling
the extension cancels pending preference reads and destroys its owned source.

`show_in_fullscreen` chooses GNOME Shell `CRITICAL` urgency when true and `HIGH`
when false. The shared [banner renderer](../../child/reminderBanner.js) owns
presentation and fullscreen suppression using Shell's notification model and
[top-chrome API](https://raw.githubusercontent.com/GNOME/gnome-shell/50.0/js/ui/layout.js).
Like Shell's own banners, it uses the Primary Display, and fullscreen
suppression uses that display's state. This includes external-only
configurations; display changes reposition the current banner without
restarting its deadline. Banner and tooltip chrome sit above application
window groups.
Its notification model is not registered with Shell's message tray. The public
top-chrome layer also sits above override-redirect fullscreen windows.
Visible banners also temporarily inhibit compositor bypass through Mutter's
public API; their visibility and disposal lifecycle balances that owned hold.
Notifications use the product logo, user privacy scope, plain text and transient
lifetime. A later reminder replaces the previous product notification so an
undismissed critical banner cannot obstruct later reminders. Default content
combines shared localized minute/second plurals with `%(time)s left` in all
supported languages. While the time until lock is soft-app time, default text
uses `%(time)s left for games`, and `%(time)s left, save your games!` below
60 seconds. The wording follows the panel's current kind of time, so delivery
needs no broker read. Custom text bypasses translation and markup parsing.
While a default reminder remains open, its body follows the live time until
lock without replacing or reissuing the notification. Minute reminders round up to
whole minutes, then switch to seconds below one minute; second reminders update
each second. Language refresh retains the current time and its kind. Editor
previews retain their draft duration.
The [Application UI API](../TestAutomation/Application-UI-API.md#child-panel)
exposes current notification content and urgency; it does not claim native
banner visibility or installed acceptance.

Plasma uses the same scheduler, text and lifetimes with its own
[popup](Plasma.md#request-station-and-child-panel).

### Time until lock

The panel and the reminders count one number, the time until the desktop
locks ([design](Soft-App-Time.md#what-the-child-and-parent-see)). The extension
asks the broker's `GetOwnSoftAppLockSeconds()` on each regular refresh. The
broker answers the soft-app time left on the running grant, otherwise zero,
without a running-app check, so opening or closing an app changes nothing. The
extension counts the answer down on the monotonic clock. While it is positive,
the panel shows it, its tooltip says it is game time, and default reminder text
names game time. Soft-app time ends no later than the total and often with it,
so the count never passes the total, and rounding between the two estimates
never switches the kind of time. Otherwise both show total time.

When the counted soft-app time reaches zero, the panel holds at zero as game
time until the desktop locks, so total time does not show before the
[soft-app lock](Applications.md#soft-app-end). Without a lock within the
15-second lock window, the panel moves on to total time. The broker rounds its
answer up to whole seconds, so its end, its zero answer and its lock can come
up to a second before the panel's count ends. A zero answer after that point
keeps the hold. An earlier zero answer, as after a pause or a revocation,
returns to total time at once. After a lock,
the first unlocked refresh ends a count that has reached that point, so the
child sees total time after unlocking.

The question is separate from the deadline calculation. It never changes the
total deadline, its refresh serial or a pending lock decision, and locking
stays on total time; the broker's own pass locks at the soft-app end. One
question is in flight at a time, and requests during it ask once more after
the reply. A failed answer keeps the last one, which still counts down. The
broker's `Error.Busy` refusal, expected while another transaction writes,
retries after 100, 250, 500, 1000 and 2000 ms without a report. Any other
failure, such as a reply that timed out while the computer slept, retries after
1, 3 and 10 seconds like the deadline read. Requests while a retry waits leave
its delay in place; after the last retry, the next request asks afresh. The
fourth such failure with no answer in between opens the error reporter, once
until an answer succeeds, unless the [broker was away](#broker-restarts). The
preview counts total time only.

### Native Wellbeing banner suppression

The extension's [suppression client](../../child/wellbeingSuppression.js) reads
Shell's `dailyLimitTime` and `getCurrentTime()` directly, independently of the
broker-adjusted panel balance. A nonempty loaded reminder list and active
parental-control limits enable the window `55 < remaining <= 65` on an unlocked
desktop. Reminder thresholds, custom text and fullscreen preference do not
change eligibility. GNOME 50's private 60-second warning threshold and the
five-second margin are named constants in [window/lease logic](../../child/wellbeingLogic.mjs);
Shell exposes the deadline but no public warning-threshold setting.
Signals and a separate one-second timer reevaluate eligibility. Sign-in/resume
inside the window uses its remainder; a missed window below 55 seconds is not
replayed. No private notification objects or enforcement state are modified.

The unprivileged [session service](../../child/wellbeingService.js) exclusively
owns the Wellbeing application's `show-banners` override. A session-bus method
accepts only a finite expiry up to ten seconds away, or zero for cancellation.
Independent sender/instance leases share one original snapshot; the last release
restores it. A new enable gets a fresh token, so an old instance's late cancellation
cannot release its replacement. The service accepts at most 64 concurrent leases.
Unique bus-owner loss releases a crashed Shell's leases. Both real-time and
monotonic deadlines bound a lease, checked every 250 ms while work is pending.
The client watches the service's unique bus owner, invalidates acknowledgements
on replacement, and reacquires an eligible window. Requests pin a known owner;
late replies from a previous owner cannot acknowledge the replacement. Eligibility
is reevaluated before reacquisition. Shutdown detaches the watch and serializes
cancellation after in-flight calls without activating a helper for cancellation.
Asynchronous failures and reporting failures do not escape into extension startup
or enforcement.

Before suppression, the service saves and synchronizes the original explicit
boolean or unset/default state in the child schema's `wellbeing-banner-backup`.
Restoration synchronizes before clearing that record. User banner edits during
the window are deliberately overwritten; unrelated notification settings are
untouched. Invalid recovery records refuse new suppression. Failed restoration
retains the record and retries. A user systemd unit starts independently of the
extension at user-manager startup, restarts on failure and recovers before new
leases. Session D-Bus activation also starts it on demand. Ordinary termination
restores; an uncatchable crash is recovered by restart or next sign-in. Disabled
services, unavailable settings backends or locked keys can delay recovery.
Both activation routes use the same fixed native launcher. It retains ordinary
users' environment, including `DCONF_PROFILE`, `XDG_CONFIG_HOME` and
`GSETTINGS_BACKEND`, so the helper accesses the same settings as their session.
Only the dedicated kiosk UID receives the restricted startup environment.

Child diagnostics record eligibility transitions, acquisition/cancellation,
helper-owner changes, stale replies, shutdown and failures through the approved
`child.wellbeing` event. The independent helper writes fixed `onpc.child`
journal messages for settings backup, suppression, restoration and verification,
lease expiry/release, sender loss, invalid requests, capacity and recovery retries.
Repeated helper failures are suppressed per stage until recovery; healthy timer
ticks produce no logs. These messages contain only shipped categories and the
original boolean/default category, never identities, tokens, deadlines, reminder
content or exception text. Helper journal messages are local diagnostics and are
not automatically included in feedback exports.

This is best-effort presentation suppression: queued banners and startup races
can escape, and other noncritical Wellbeing banners share the window. An eligible
saved reminder need not actually be visible. No broker/AccountsService policy,
grant, PAM or fapolicyd mutation participates.
Engineering checks do not establish native banner or installed-system acceptance.

`SetPreferences` cannot alter `parent_control_enabled`. `SetParentControl`
applies screen-time settings to the account and controls the child panel
when the saved toggle changes. [Plasma panel activation](Plasma.md#request-station-and-child-panel)
follows the committed choice independently of enforcement. The extension
activation and rollback rules below apply to GNOME. `SetPreferences` can save a daily
limit value but does not apply it to Malcontent. Grant approval can also
initialize Malcontent `LimitType` and `DailyLimit`; see
[grant transactions](Broker.md#authorization-and-grant-transactions).
The saved-data validator and broker accept integer daily limits from 0 through
1440 minutes; zero is grant-only mode. The current Parent App's public editor
has a narrower range: custom values are 0–1439, with presets 0, 15, 30, 45,
then half-hour increments from 60 through 1410. It does not offer a 1440-minute
choice. These UI and storage/API bounds must not be conflated in customer tests.
App policy remains independent of whether the daily limit is enabled.

The package installs the extension system-wide so every GNOME Shell discovers
it during startup, while the broker controls activation independently for each
child. Enabling from the disabled state enables the child extension through
GNOME Shell's supported `gnome-extensions` interface when a live Shell owns it
(and through durable offline settings otherwise), clears stale
`ActiveExtension`, applies the selected daily limit, and reapplies the complete
saved app blocklist. Changing the limit while already enabled preserves the
current grant. Disabling deactivates the extension, clears the daily restriction
and current grant, retains the configured choices, and reapplies the saved app
blocklist. Account writes are read back before committing the preference record;
extension transitions also verify GNOME's configured and active state. Failures
restore the prior state. Live activation is accepted only when
GNOME Shell reports the extension both enabled and active; deactivation is
accepted only when it reports neither. Offline activation is verified against
the durable settings that Shell will consume at next sign-in.
After a verified live transition, the broker allows up to four seconds for
Shell's asynchronous settings write to become visible. It only rereads settings
during that wait, then rechecks runtime state before accepting the transition.
Persistent disagreement and failed reads retain the normal failure and rollback.

Native time transitions use the public `DailySchedule=(0,86400)` and schedule-only
`LimitType=1` as a verified temporary bridge. This keeps usable time while a
grant is cleared or restored, without publishing disabled limits with a current
grant. Unlike a fixed 24-hour daily allowance, the full-day local schedule also
covers a 25-hour day. Transactions snapshot the original schedule along with
the type, daily allowance and grant; rollback restores all four and verifies
safety-critical writes before dependent effects. A failed rollback remains an
error.

The kiosk-only API can create a native grant while the saved toggle is off,
as described in [grant transactions](Broker.md#authorization-and-grant-transactions).
A same-disabled save with a current native grant refuses before effects: it
cannot both retain that grant and safely publish disabled native limits.
Ordinary already-disabled saves and same-enabled grant retention are unchanged.

This operation reapplies the filter without terminating running applications.
It shares the app-policy/grant/session-preparation transaction lock through
native snapshots, writes and rollback. An approval cannot capture a temporary
bridge or publish a grant after a concurrent disable. The Parent App serializes
its own saves; request approvals also revalidate the saved preference snapshot
around their asynchronous work.

Shell availability checks ownership of `org.gnome.Shell`. The separate
`org.gnome.Shell.Extensions` proxy service starts on demand and exits when idle.
The supported CLI performs activation. The broker reads the configured and active
state together through `GetExtensionInfo` on the authenticated connection to the
original Shell owner. That verification remains available across proxy restarts.

GNOME may turn on `disable-user-extensions` after a session startup failure.
Startup reassertion for a saved enabled child, kiosk approval for that child,
an accepted GDM time check at sign-in/unlock, Parent's initial child selection or
later child changes, and a parent's first enablement
restore that global switch to false and verify the write before proceeding.
First enablement retains an undo action through the account and preference
transaction; a later failure restores the original global switch, exact
extension lists and observed product runtime state. Individual extension choices
are preserved; this also resumes other individually enabled extensions. A
healthy enabled extension needs only state checks: matching durable settings,
an enabled global switch, and, when Shell is running, enabled and active runtime
state cause activation to return without writes or an enable command. A
failed activation restores the switch and original lists, verifies rollback,
and remains an error. Startup isolates failed child account/home validation and
retains its diagnostics without changing saved controls or live enforcement.
Shell-confirmed product-extension failures are likewise isolated so the broker
can deliver the standard error report; shared extension dependencies still gate
readiness. A broker restart retries
enabled children after the unavailable integration is restored.
An upgrade preserves a saved disabled control; its next parent enablement can
recover the global switch without manual GNOME settings changes.

### Extension enablement monitoring

The broker observes the public GNOME extension interface on each eligible
child's existing session bus. Individual disablement or the global disable
switch schedules coalesced recovery for saved-enabled controls. Recovery clears
the global switch when necessary and enables the product extension while
preserving other extensions' individual choices. Healthy sessions wait for
notifications. A healthy observation with no active recovery or report state to
reconcile records diagnostics without taking the policy transaction lock.

On systems with Plasma hooks, a child may disable controls in Plasma after
using GNOME. When GNOME returns, the monitor also checks a saved-off choice
against the product extension's durable selection. It revalidates the desktop
and saved choice under the transaction lock before clearing stale activation.
It leaves the global switches and other extensions alone.

A bounded helper authenticates as the selected child and hands its authenticated
Unix socket to the root worker. The worker reaps that helper before using the
socket for ongoing Gio observations. Connection deadlines and shutdown close
owned descriptors and reap owned helpers; the broker never changes its own
credentials. This transport identity grants no policy authority.

Session notifications are untrusted hints, not policy authority. Before any
recovery or error-report launch, the broker revalidates current account eligibility
and saved controls under its existing transaction lock. A parent's successful
disable stops recovery. Administrator, kiosk and ineligible accounts are outside
this monitor; diagnostics-only startup creates no monitoring worker.

Recovery is asynchronous and cannot prohibit a settings write in the child's
own GNOME session. It restores attempted disablement while the broker and Shell
are available; this is not a fine-grained administrator-only GNOME settings lock
or protection against a compromised compositor. Without a confirmed extension
error or crash-protection hold, repeated individual or global disablement in a
running Shell is treated as tampering and recovered promptly. Successful
recoveries add no cooldown. Failed recovery attempts keep retrying indefinitely
with delays capped at 30 seconds. Healthy sessions remain event-driven.
A detected product-extension error suppresses repeated enable attempts
and opens the existing Child App error report when a graphical session is
available. Opening a report sends nothing, and repeated observations do not
continually reopen the same failure. A Shell crash alone does not identify the
extension responsible.

GNOME also uses its error state while asynchronously importing an extension.
The public `GetExtensionErrors` history distinguishes that loading placeholder
from a confirmed failure: an empty history stays pending without a report.
Recorded exceptions remain failures even when their
message is empty. Both automatic monitoring and explicit recovery use this
distinction.

If Shell disappears soon after recovery and its replacement still has extensions
globally disabled, automatic activation pauses rather than repeatedly undoing
GNOME's crash protection. A parent can explicitly request recovery through the
existing recovery actions. Successful explicit recovery rearms monitoring even
if its brief healthy transition is missed, while preserving any pending report.
It does not clear a newer confirmed failure.
Observing the extension healthy also clears the hold.
Signing out and back in with extensions globally enabled does not trigger an
error report or this hold. If the previous session disappears during explicit
recovery, the broker retries activation once under the same transaction lock
after rechecking administrator authority, child eligibility and saved controls.
The second attempt uses fresh settings and Shell identity. A failed retry still
fails recovery.
A confirmed product-extension error remains reportable after a Shell restart,
even if the replacement Shell has already recovered it.

### Extension recovery verification boundaries

Automatic monitoring and explicit recovery have separate triggers. A healthy
final extension state alone does not establish which path restored it. Recovery
verification observes both GNOME's configured/active state and durable settings,
independently of command success. Except for the named operation's intended
effects, recovery preserves the selected child's policy, grants and recorded
usage, other extensions' individual choices, other users and retained work.
Sign-in/unlock recovery requires positive native time; existing zero-time admission
denial remains authoritative.

The maintained standalone system checks own the engineering fault histories:

| Boundary | Existing test owner |
| --- | --- |
| Prompt repeated individual/global recovery, interference and bounded failure backoff | System 295 in [monitor checks](../../tests/system/test_extension_monitor.py) |
| Session-bus/Shell replacement, sign-out, contention and owned shutdown | System 296 in monitor checks |
| Confirmed extension errors, standard reporting without automatic submission and crash protection | System 297 in monitor checks |
| Broker startup, offline persistence, cold boot and startup failure isolation | System 298 in [startup checks](../../tests/system/test_extension_startup.py) |
| Parent initial selection, later child changes, first enablement and saved-off isolation | System 299 in monitor checks |
| Authenticated kiosk approval, activation, single-grant accounting and retained session | System 300 in monitor checks |
| Fresh GDM sign-in and authenticated retained-session unlock | System 301 in monitor checks |

These checks complement system 281/282's expiry, zero-time denial and adapter
rollback coverage. Host unit/private-bus checks cover policy, role and lock
guards, retry/error latches and rollback mechanics; they cannot establish native
cross-UID user-bus access, Fedora SELinux behavior, GNOME activation, graphical
reporting or recovery timing on Ubuntu 26.04/GNOME 50 and Fedora Workstation
44/GNOME 50. Those require installed-system checks. This allocation adds no
customer E2E cases or prerequisites and does not replace ordinary setup,
approval, countdown or retained-session journeys.

## Grant arithmetic and usage identities

Malcontent replaces an active extension starting at approval time rather than
adding to it; unused daily allowance remains valid. The product does not use
Malcontent's `RequestExtension` method because its combined time/app approval
requires one broker-verified transaction. It writes the public AccountsService
`ActiveExtension` property `(tu)` directly with a positive duration.

`ActiveExtension = (issued_at_epoch_seconds, duration_seconds)` holds the live
elapsed timer. Fixed approvals and saved-time actions calculate one destination
under the [transfer rules](#saved-time-transfers).

The Parent App and both request forms read balances and GNOME's counting state
through `GetGrantStatus`. Parent does not read the AccountsService grant
directly: cross-account
`SessionLimits.ReadAny` requires Polkit authentication, so a periodic direct
read can fail when no retained authorization is available. The broker owns the
read and calculation under the authorization boundary described below.
For a fixed-duration request, the broker launches the fixed-purpose
`oh-no-parent-control-query-usage` helper under the authenticated approver's UID
and primary GID. The helper opens a new system-bus connection and returns only
usage intervals; the root broker validates them and owns every write. A
rest-of-day request instead computes the seconds to tomorrow's midnight using
the approval timestamp's timezone and subtracts epoch timestamps.

`ServiceDependencies.now` and the broker's default clock share `core.local_now`.
It reads the operating system's `/etc/localtime` TZif rules through `ZoneInfo`
on each call, so tomorrow's midnight resolves its own seasonal offset and a
system timezone change takes effect without restarting the broker. An unreadable
or invalid timezone fails the calculation. This avoids retaining only the
approval's current fixed offset. Seasonal customer acceptance still belongs to
the paired calendar cases; fixed elapsed grants do not use this midnight calculation.

Rest-of-day replaces the entire current grant with that midnight deadline,
even when a running or saved grant offers more time. Fixed timers can carry
past midnight. Running time elapses while locked, signed out, suspended or
powered off. A paused fixed grant stores seconds that remain available when
the child starts the timer again.
The broker captures issuance time before applying account changes and stopping
required apps. `ActiveExtension` is written last, but the duration is already
running by then; completion and the UI confirmation do not reset its start.

Daily usage calculations clip intervals to the current local day and current
time and merge overlaps before subtraction, so concurrent/overlapping recorded
intervals are not counted twice. Unavailable usage is an error, not zero use.

Malcontent's records omit the open stretch of use, so the broker charges it
itself. This is the daily arithmetic of `GetTimeStatus`, `GetGrantStatus`,
approval, pause, **Use saved time** and session entry:

1. Read logind first. GNOME is counting while any Wayland or X11 session of the
   child that is not closing has `IdleHint` false. The broker sets that hint
   itself for a [desktop without its own recorder](Plasma.md#usage-expiry-and-recovery).
   The stretch began at the
   earliest of those sessions' last idle change, or at the session's start when
   it has never been idle. Logind's monotonic timestamps place it on the clock,
   so time asleep or a clock change adds no use.
2. Then read Malcontent's records. If a stretch just ended on a desktop with
   its own recorder, its record can still be on the way. The broker reads
   again every 0.2 seconds until a record ends within two seconds of the
   stretch, or until five seconds after the stretch ended. On a desktop the
   broker counts there is nothing to wait for: the broker records a stretch
   before it sets the hint.
3. The open part runs from the latest of the stretch start, the end of the last
   record and local midnight until now. On a desktop the broker counts, records
   never shorten the open part, because the broker records only finished
   stretches; its signed-out stretches still waiting for a record count as
   records. Merge it with today's records and subtract the total from the daily
   limit, never below zero.

An unavailable session or usage read is an error. The
[design](Approved-Time-States.md#show-what-gnome-will-enforce) explains why
this matches GNOME, and its [verification scope](Approved-Time-States.md#verification-scope)
records the known limitation with GNOME's automatic screen lock turned off.

For `GetTimeStatus`, the broker first validates the caller and selected child,
then runs the same fixed-purpose usage helper as that child to read only its own
usage. Malcontent's public `QueryUsage` implementation permits self-reads and
parent reads, but explicitly rejects UID 0. No administrator identity is selected
on behalf of a child or kiosk status request. Approval-time usage queries retain
the authenticated approver identity described above.

The helper tolerates the timer daemon exiting normally at its inactivity
deadline while a query is in flight. `NoReply`, `NameHasNoOwner`,
`ServiceUnknown`, and local/remote timeout errors trigger at most two further
reads addressed to the same well-known service name, allowing D-Bus activation
to select its new owner. The exact timer `Parent.Error.Busy` response uses backoff of
100, 250, 500, 1000 and 2000 ms, with at most six total attempts. Mixed failures
share attempt indices and one 25-second monotonic budget inside the broker's
30-second helper deadline; each call has at most five seconds. Other transient
reads wait 200 ms. An overdue retry never dispatches another read.
Authorization failures and malformed replies are not retried, and a failed
read never becomes zero usage. Fixed private helper exit statuses retain the
final reviewed timer category in `adapters.usage-query-failed`, while preserving
the broker's backend-unavailable result. No raw exceptions, remote names or
identities cross that diagnostic boundary. Its record mode runs as the child
and records one finished stretch through the timer's `Child.RecordUsage`, with
the same retries for `Child.Error.Busy`; failures log
`adapters.usage-record-failed`. The helper
is loaded on its next invocation (`none` activation); adapter logging changes
activate with the broker's `process-restart` classification.

Parent uses `GetGrantStatus` to show the daily balance and the one-time grant
contribution and retains `GetTimeStatus(uu) -> (uuuu)` for compatibility.
When the live timer has naturally expired, the broker retires its grant
tracking under the grant transaction lock before returning the balance and the
resulting revision. Unsettled transfers, running timers that need tracking and
state that changes during the read still use the broker's recovery path.

### Saved-time transfers

The [Approved time states](Approved-Time-States.md) design owns when each
action below is offered and what starts a saved grant, including the child
entering the desktop.

Let `D` be remaining daily time, `A` the live timer's remaining time, `S` the
saved balance and `N` the new fixed seconds. In one settled sample Parent
shows `D`, `S + max(0, A - D)`, and their sum. An absent timer or saved grant
contributes zero. A deadline contributes only its excess over daily time.
Usable time is `max(D, A)`. `D` always comes from the
[daily arithmetic](#grant-arithmetic-and-usage-identities), which includes the
open stretch. The approved fixed credit
`B` is the saved amount for a paused grant. For a tracked running fixed timer,
`B` is `max(0, A - D)` limited by the stored credit ceiling. A deadline,
including an unmatched native timer, contributes zero fixed credit.

- Both fixed request modes estimate `D + B + N`.
- **Request & use now** starts a timer of `D + B + N`, or `max(D, A) + N`
  when adding to a running fixed timer. The measured `B + N` must fit the
  credit limit. When extending a running fixed timer, carry forward the
  smaller of its prior ceiling and its remaining seconds, then add `N`.
  Bound the result by the credit limit and destination duration. This
  preserves credit that a later usage capture may confirm.
- **Request & Use Later** needs a stopped timer and stores `B + N`. A fixed grant
  covered by the daily allowance contributes zero credit. It is cleared in the
  same recoverable transfer, and the new seconds are still saved.
- **Pause timer** saves positive `B` at cutover. A deadline's pause action
  opens an explanation in the form. **Use saved time** consumes the paused grant
  and starts at `D + B`.
- **Request & use now** replaces a running deadline with the newly approved fixed
  time. The form does not offer this during **Rest of the day**, so it applies to
  deadlines from outside the product.

Soft-app seconds move in the same transfers under the
[pause and resume](Soft-App-Time.md#pause-and-resume) rules. **Pause timer**
saves the unused ones at its cutover, **Request & Use Later** adds or ends them
as the [approvals table](Soft-App-Time.md#approvals) says, and a start sets the
soft-app end time to the start plus the saved seconds. The transfer intent
keeps that end time, so a retry or restart keeps it too.

The per-request limit is unchanged. Running and paused fixed credit share a
24-hour accumulated limit, allowing the full balance to start even with the
largest permitted daily allowance. Check known bounds before authentication or
locking, and verify the destination before commit. When `SetParentControl`
edits an enabled allowance with a tracked fixed timer, measure old and new
daily balances against one trusted usage sample and evaluate `A` at the same
instant. If the difference `delta` is nonzero, set a timer of
`max(0, A + delta)` beginning at that instant, or clear it when the result is
zero. Time spent writing the policy consumes time on the destination. Keep
the soft-app end time, never after the destination's end, and limit the prior ceiling to the smaller of source and
destination duration. This preserves the fixed contribution at the sample,
including a timer currently covered by the daily allowance. A saved grant
keeps its balance and a deadline keeps its endpoint. For an allowance change,
`SetPreferences` updates the preference record and keeps its credit-cap path.
The [allowance transaction](Broker.md#authorization-and-grant-transactions)
owns commit and undo. Daily renewal adds no fixed credit.

**Pause timer** for a one-time grant first locks the child's unlocked graphical
sessions through logind's `LockSession` and waits up to five seconds each for
`LockedHint`, repeating an unconfirmed request once a second. From the overlay
this includes the caller's own session. The
station refuses while the child's desktop is active and unlocked, so there it
only locks a session that a raw VT switch left unlocked. The broker then reads
daily use. GNOME [can still be counting behind the lock](#native-usage-after-switch-user),
so the cutover charges an open stretch until its boundary. The pause fails if a
lock or the read fails, even if another lock already took effect.

**Use saved time** locks nothing. The broker refuses it while daily allowance is
ticking. It refuses **Pause timer** for a one-time grant while the child is using
daily allowance, and from the overlay while any is left, because pausing then
means [signing out](Broker.md#allowance-pause). That sign-out saves a running
fixed grant first, without a separate lock.

Pause, and a deferred approval that clears a grant adding nothing, use the
verified native cutover. The broker publishes one saved grant after the live timer has ended.
A timer that expires naturally before cutover contributes zero. The transfer
uses the daily allowance for the local date at cutover. If the source
survives a failed transfer, it remains the sole grant. The new approval adds
no credit. The five-second cutover window starts at the overlay's lock request,
or at the usage read when the caller's own desktop is not locked. An unlock
after that read and before the grant ends can leave up to five seconds of daily
use uncredited. An
AccountsService write or read-back stall can overrun the window and is reported
through the [pause overrun diagnostic](Logging-and-Feedback.md#schema-and-field-provenance).
At the shortened grant's deadline, GNOME Shell shows its
ordinary exhausted-time shield if daily time is depleted. Once redemption
provides usable time, the retained session returns to the normal password
unlock path. The child's lock and reminders use current usable time, as does
PAM. Session entry starts a saved grant first, so PAM then sees the usable
time it provides. The dock shows usable time only. A child in the desktop has no
saved grant, except after a [failure](Approved-Time-States.md#entering-the-desktop-starts-a-one-time-grant-saved),
and GNOME enforces usable time in that case too.

### Native usage after Switch User

GNOME Shell 50 can record extra daily usage after the child switches away from
a locked desktop. [GNOME Session clears the idle hint on lock-screen input](https://github.com/GNOME/gnome-session/blob/50.0/gnome-session/gsm-presence.c#L136-L229).
[Shell checks the cached logind user `State` and `IdleHint`](https://github.com/GNOME/gnome-shell/blob/50.1/js/misc/timeLimitsManager.js#L559-L582),
and [logind omits `State` from user property-change signals](https://github.com/systemd/systemd/blob/v259.9/src/login/logind-user-dbus.c#L362-L369).
The open interval can persist until the next idle transition.

The native accounting fix needs to distinguish lock-screen interaction from
unlocked desktop activity. GNOME Session [uses idle changes while the shield
is active for display dimming](https://gitlab.gnome.org/GNOME/gnome-session/-/merge_requests/10).
Malcontent's public APIs can append and query usage. The broker logs each new
recorded daily total once the balance is exhausted, so exports retain the
amount before the display clamps it to zero.

## Countdown and expiry enforcement

The broker owns product deadline arithmetic; the extension owns timing
observations and countdown presentation. The extension is still required for
the native timing bridge, existing product lock requests, session preparation
and compatibility hooks. Broker calculation does not establish independent
timing or broker-owned expiry scheduling. Native GNOME retains activity tracking,
recording and exhaustion locking when third-party extensions are disabled;
that alone does not establish extension-independent product approval,
app-policy, admission or compatibility behavior.

The retired reader investigation found that Malcontent's saved records omit
unfinished activity, so repeatedly querying its estimate is not a drop-in live
countdown source. That is a limitation of an external reader, not a reason to
replace native accounting or make an independent live balance a core requirement.

The child extension uses GNOME Shell's supported time-limit manager and the
public Malcontent estimate signal/query for timing observations. It passes both
absolute realtime endpoints to `CalculateOwnDeadline`; the broker derives the
child from the caller, selects the timing source and reads the live
`ActiveExtension` itself. The panel stores the returned monotonic-microsecond
deadline and counts down locally, without broker or timer reads on display ticks,
in hours/minutes (compact hours or minutes on a vertical panel), then seconds at
60 seconds or less, preserving its last verified estimate across a
temporary read failure. At expiry, deduplicated diagnostics record whether the
estimate and daily limit are loaded, whether Shell is already in lock/greeter
mode, and whether a lock request is pending. These contain no account/session
identifiers; a separate fixed message records each actual Lock request.
The panel and its tooltip display the [time until lock](#time-until-lock); the
tooltip shows it as `HH:MM:SS` and counts down every second. The
[right-click preference](Frontends.md#child-panel-preference) controls only
countdown effects, not the estimate, request action or enforcement.

During uninterrupted active use, Shell's finite positive `dailyLimitTime`
supplies the countdown deadline, including at expiry. Fresh Malcontent reads can
omit ongoing usage until it is checkpointed, so taking the later deadline would
restart the displayed countdown on every query. When Shell has no active
deadline, the public timer estimate supplies the recorded-use fallback. Daily
accounting must preserve inactive intervals; a deadline cached before inactivity
is not a fresh resume balance. The broker selects the native/fallback endpoint
and combines it with the live grant using the existing maximum rule. Two
direct realtime samples bracketed by monotonic reads surround the grant read.
The broker tries up to three times on each side of the grant read to obtain a
sample at most 1 ms wide. Exhausted sampling or clock-offset intervals
inconsistent beyond 1 ms fail through normal read-error handling. The earlier
sampled offset converts the original endpoint conservatively. Calculation and
reply latency never restart time.
The extension subtracts its current monotonic time and rounds once for display;
it does not reconstruct entitlement from a returned duration. This calculation
is separate from the broker's [daily arithmetic](#grant-arithmetic-and-usage-identities)
and shows no saved time.

Initial load, native state/deadline/enabled notifications, the timer's estimate
signal, session-mode transitions, overlay completion and broker-owner changes
refresh the calculation. The running overlay can also request a refresh with an
empty session-bus signal. The extension checks that the bus sender is the live
overlay process it started and uses its usual broker calculation for usable time.
GNOME's existing deadline notifications cover
session-limit/grant changes, inactivity/resume and clock adjustments; no new
event framework or expiry scheduler is added. Pending reads coalesce, and a
newer invalidation or disposal rejects obsolete replies. Requests pin the known
broker owner.

<a id="broker-restarts"></a>Package upgrades stop the broker for the whole package
transaction, and the bus starts it again on demand. A countdown, soft-app or
session-preparation call that fails while no broker is on the bus, or after the
broker it asked was replaced, opens no error report and does not count toward
one: the extension's broker-name watcher refreshes all three when the broker
returns. Only failures of the broker that is on the bus are reported.

Failures retain the last verified deadline without extending it,
with at most three recovery retries after 1, 3 and 10 seconds; a new invalidation
rearms recovery. Each failure retains its diagnostic event. Four consecutive
current-read failures open the error reporter once, including when invalidations
rearm retries; only a verified success clears that failure count. Successful
recovery does not interrupt the child. A source change also invalidates that
cached deadline for product lock requests until the latest calculation succeeds. Pending,
superseded and failed reads cannot confirm exhaustion; the retained deadline
remains available for display. Without a new invalidation, normal countdown
expiry still locks using the current verified deadline. Native GNOME enforcement
remains independent. A failed first load stays unavailable and cannot trigger the
product's zero-time lock. Broker-owner replacement invalidates outstanding work
and requires a fresh read. Grant confirmation requests a fresh calculation
rather than awarding the original duration again at receipt time.

Transient public `Lock` failures retry through the indicator's existing timer,
with one request in flight and each call limited by the remaining absolute
15-second enforcement window. Normal countdown expiry anchors that window to
its verified deadline; a newly confirmed already-exhausted read establishes a
current decision at confirmation, including after a slow initial load. Neither
a retry nor a successful acknowledgement restarts it.
Before midnight GNOME reports no deadline after midnight, and it publishes the new
allowance shortly after. A deadline at local midnight therefore holds the lock
request for about five seconds of that window, so the new deadline can replace it.
Without new time the request follows. Native secure lock,
renewal, disablement, source invalidation and disposal retire retry authority;
an already dispatched native call cannot be retracted. Exhausted failures open
the existing error reporter once, while cancelled decisions cannot report late.
Later current confirmed exhaustion can establish its own decision. This adds no
separate scheduler, fallback lock, sign-out or termination policy. The installed
transient-failure and renewal delta is `session::test_transient_lock_recovery`
(system 312). This delta and the affected secure-lock-completion regression
(system 311) passed on session-selected `onpc-Ubuntu26.04-1`, including original
work and parent input continuity. Fedora remains unqualified.

Persistent lock-action unavailability has no independent protection or fallback.
The engineering characterization `session::test_persistent_lock_outage`
(system 313) passed on session-selected `onpc-Ubuntu26.04-1` in
`20261109T000907Z-148ad941`: an identity-recorded public lock-action outage
kept the original Shell, session bus, child desktop and ordinary work alive.
Actual original-window Submit/readback remained usable after the unchanged
180-second grant expired plus its protection window, and again after explicit
revocation plus its protection window. This records unsupported protection,
not satisfaction of the expiry-lock requirement. Recovery time and restored
availability subsequently allowed a supported lock and protected-input challenge;
the original child session/work and parent input/work survived. The normal
facade, public lock setting and same native owner were restored, followed by
collection, worker closure and baseline restoration. Fedora characterization
remains unqualified. Return to protection qualification only when a supported
lock-availability contract can protect input by the original deadline without
ending ordinary work; restoration alone cannot qualify the preceding outage.

The `child.countdown-deadline` diagnostic records bounded operand durations and
the broker result, never raw deadlines or identities. The older
`child.countdown-sample` catalogue entry remains readable for historical logs.

GNOME Shell 50.1 and 50.5 do not refresh their cached parental-controls deadline
on resume, and the native dispatcher can lock using that stale deadline. The
[resume estimate controller](../../child/resumeEstimateRefresh.js) observes the
manager's public `dailyLimitTime` notifications (zero while inactive), rather
than implementing another activity tracker. At inactivity/resume boundaries,
the existing [timer client](../../child/timerQuery.js) self-reads `QueryUsage`.
While inactive it replays one complete returned interval, with identical
endpoints, through `RecordUsage`. On resume it checkpoints activity observed
since the public getter became active, including time waiting for the queued
timer operation. Malcontent's documented overlap merging preserves accounting;
its normal `EstimatedTimesChanged` signal refreshes Shell as well as the panel.
No empty transaction, invented use, policy change or private Shell mutation is
used. The relevant public contracts are
[QueryUsage](https://gitlab.freedesktop.org/pwithnall/malcontent/-/blob/0.14.0/libmalcontent-timer/org.freedesktop.MalcontentTimer1.Parent.xml)
and [RecordUsage](https://gitlab.freedesktop.org/pwithnall/malcontent/-/blob/0.14.0/libmalcontent-timer/org.freedesktop.MalcontentTimer1.Child.xml).

While inactive, the controller repeats before the cached deadline can expire,
at half the returned remaining time with a 60-second maximum and subsecond
scheduling near expiry. This is necessary because Shell also evaluates its old
deadline during inactivity. A zero balance stops this maintenance until a native
policy/state change, including the daily reset. Delayed estimate notifications
do not rearm an exhausted balance or create a replay feedback loop.
Malcontent broadcasts estimate changes across accounts. A peer's usage write
can therefore make Shell replace an active deadline with an estimate that omits
the child's ongoing activity. When an active native deadline increases, the
controller checkpoints its observed active interval through dispatch time.
The interval keeps its observed wall-clock start, and monotonic elapsed time
guards against clock corrections beyond the API's one-second precision. Such
corrections suspend active checkpoints until the clocks agree again or a new
active interval begins; Shell owns that boundary. Previously checkpointed use
is never remapped onto a different wall-clock interval. Inactive time is excluded.
Unchanged/decreasing deadlines and checkpoint echoes require no write.
The timer client keeps each observed positive-duration interval pending in
memory from selection until acknowledgement or clock retirement. A failed or
locally cancelled write therefore keeps its intervals: the daemon may still
have committed a write whose reply timed out, and resubmitting the same spans
is idempotent. The same applies when a small clock rollback keeps an endpoint
in the future until the retry window ends or is interrupted. Only
`Child.Error.Busy` is retried within a refresh, with bounded backoff that
releases the shared timer queue between attempts; other failures follow the
boundary failure handling below. The next refresh includes pending intervals
alongside new observations, and an acknowledgement clears only the submitted
intervals. A same-second resume refresh can still send its one-shot write and
stays outside recovery batches.

The timer client checks the wall and monotonic clock relationship from both the
interval's observed start and its capture. A discontinuity retires affected
pending intervals because GNOME can save the same activity with corrected
timestamps. This can also happen after suspend because monotonic time pauses
during sleep. Disabling limits or shutting down clears pending and coalesced
work. Shutdown also removes the controller's signals and timer.
Cancellation prevents obsolete dispatch; it cannot retract an already dispatched
D-Bus write. That write still contains only completed history or observed use.
The workaround remains asynchronous and cannot guarantee cache refresh during
timer-service unavailability or make native deadline evaluation atomic with resume.
Transient inactive failures back off and open the existing child error reporter
after three consecutive failures while continuing recovery. A transient
`QueryUsage` or `RecordUsage` boundary failure with a finite positive native
deadline retains that countdown. When an observed checkpoint exhausts its
Busy retries, the same boundary failure handling applies. The controller
records `child.resume-refresh-deferred` and relies on the next normal refresh
without opening a reporter for that occurrence. Repeated active failures at
the same operation stage open one report from the third occurrence. Healthy
idle refreshes do not erase this resume-only failure evidence. A complete
successful active refresh or limit lifecycle change resets it. Ordinary
countdown reads retry and report exhausted failures independently, but do not
establish that usage query/replay is healthy.
Permanent resume refresh failures, exhausted estimate reads, and failures
without a finite native deadline use the existing child error reporter
immediately. Only the daemon's exact `Child.Error.Busy` and
`Parent.Error.Busy` names are treated as contention; unrecognized remote names
remain errors. These are the names registered by the daemon's
[Child service](https://gitlab.freedesktop.org/pwithnall/malcontent/-/blob/0.14.0/libmalcontent-timer/child-timer-service.c)
and [Parent service](https://gitlab.freedesktop.org/pwithnall/malcontent/-/blob/0.14.0/libmalcontent-timer/parent-timer-service.c).
This is a product compatibility workaround for the native cache
defect, not a GNOME source fix or a second accounting/enforcement implementation.
Remove it when the supported Shell implementation refreshes estimates before
evaluating inactivity/resume deadlines.

The public estimate API is `EstimatedTimesChanged` and `GetEstimatedTimes`.
Estimate reads use bounded backoff for `Child.Error.Busy`, which can occur while
another supported client has the user's timer database open. The extension
does not modify GNOME Shell's private time-limit state.

The read-only [session observer](../../child/sessionDiagnostics.js) records native
lock decisions alongside logind activity, idle and locked hints and Shell's
locked/greeter mode. It observes only the current session's logind proxy, checks
the signal sender against its current bus owner, and records each `Unlock`
request separately from its result one second later. Native state transitions
between those observations are retained. Grant changes and these observations
never request an unlock, replay authentication or alter enforcement. See the
[diagnostic contract](Logging-and-Feedback.md#native-sign-in-and-unlock-observations).

GNOME Shell 50.6 has a separate retained-session admission limitation after
exhaustion. Its [_updateState implementation](https://github.com/GNOME/gnome-shell/blob/50.6/js/misc/timeLimitsManager.js#L973-L993)
retains `LIMIT_REACHED` while inactive even when a new estimate has positive
time. Its [ScreenShield unlock guard](https://github.com/GNOME/gnome-shell/blob/50.6/js/ui/screenShield.js#L515-L520)
can therefore refuse GDM's authenticated unlock before the activity transition
clears that state. The desktop remains locked and another credential can succeed.
Refreshing estimates alone does not correct that state transition. The existing
resume-estimate workaround does not fix this admission defect.

The [unlock continuation](../../child/sessionUnlock.js) addresses this race in
the child extension. It arms only for an `Unlock` signal from the current
session proxy's current logind owner when the native parental-controls state
is `LIMIT_REACHED` and the child desktop is locked. A grant or positive estimate
by itself cannot arm it. The original request lasts at most two monotonic
seconds. Once that same session is active, native state is `ACTIVE`,
`shouldLockSession` is false and its finite native deadline is still positive,
one idle callback invokes the public `ScreenShield.deactivate(false)` method.
This is the same entry point used by GNOME's logind handler; its final native
guard remains authoritative. The invocation runs in Shell's main loop,
so there is no extra bus hop before dispatch. No native method is replaced,
no private state is written and no credential is received or replayed.
The native positive deadline already incorporates GNOME's aggregate user activity;
a potentially delayed per-session idle hint is diagnostic, not another admission gate.

Before dispatch, a newer logind Lock, suspend, owner replacement, session departure after
activation, disabled parental limits, greeter transition, renewed exhaustion
after the native decision cleared, or extension shutdown cancels the request.
A newer authorized Unlock replaces it with a separate bounded request. The
deadline is checked again at dispatch in case the timer is delayed. Each request
can continue only once. An observed native unlock or native unlock animation
retires pending authority synchronously, before a direct ScreenSaver/shortcut
relock can reuse it. These direct lock routes do not emit logind's Lock signal.

The native call can defer completion for authentication messages and animation.
It exposes no public cancellation handle. Handoff consumes the controller's
authority permanently; GNOME's existing authentication/lock ordering owns the
native operation from that point onward. A returned method is not considered
success until public `locked` becomes false. The controller observes for another
two seconds; later interruptions and observation expiry are diagnostic, not a
claim that native callbacks were cancelled. No private callback manipulation or
unlock/relock cycle attempts to alter that native behavior. Native failure or
pre-dispatch expiry retains ordinary authentication and enforcement.
Both observer and continuation are excluded from nested previews, which have
no owned logind session. Installed single-entry return after a grant still
requires validation in a renewed child session.
Remove this compatibility controller when supported Shell versions refresh the
native admission decision before processing logind's Unlock.

The child estimate client also retries `NoReply`, `NameHasNoOwner`,
`ServiceUnknown`, and local/remote timeout errors, covering timer-owner loss
around idle shutdown and suspend/resume. Each retry addresses the well-known
service name so D-Bus activation can select its new owner. These failures allow
up to five attempts with delays of 200 ms, 1 s, 3 s and 5 s. Busy backoff retains
at most six total attempts. Mixed failures share attempt indices and one
25-second monotonic budget, with each call limited to five seconds. Cancelling
a resume refresh, superseding an indicator refresh or disposing of the indicator
releases its estimate read or retry wait. Authorization, invalid arguments and unknown
errors are not retried. A successful recovery updates the countdown without
opening the reporter; exhausted retries retain the previous verified estimate
and report the failure. No failed read becomes zero remaining time.

Diagnostics record a closed error category, attempt number, retry decision and
successful recovery. Terminal refresh diagnostics distinguish the timer read,
local allowance calculation and broker calculation, plus loaded/locked/greeter
booleans. `child.refresh-inputs-failed` also classifies each original native and
timer endpoint as not read, missing, invalid, absent (zero) or available, before
the missing native endpoint is normalized to the timer-fallback sentinel. It
retains no raw endpoint, value type or exception text. The older
`child.refresh-failed` schema remains readable for retained logs.
Error categories come only from Gio error domains/codes or the recognized
timer Busy names; raw remote names, messages and stacks never enter events. New event
IDs preserve the field-free `child.estimate-failed` contract. The
shared catalogue and child enum validator must ship together with the broker;
child changes require session renewal and the broker loads the catalogue on
process restart. No saved-data migration is needed; local checks do not establish
installed suspend/resume acceptance.

The [locked-session focus controller](../../child/lockedSessionFocus.js) owns a
GNOME 50 compatibility workaround for keyboard-device reactivation. Mutter can
restore the remembered client surface while Shell's lock grab remains active.
An after-handler for the default Clutter seat's `device-added` signal runs after
Mutter enables keyboard capability. For a keyboard-capable device, a locked
non-greeter session and an existing stage grab, it re-notifies the public
`is-grabbed` property so Mutter reapplies its existing device-focus policy.
It creates no grab, changes no actor focus and never unlocks or relocks. This is
not a dedicated Clutter focus-resynchronization API; it is qualified against the
supported GNOME 50 implementation. The synchronous hook is independent of panel
visibility, prevents reentrant notification, and disconnects on failed extension
startup or disable. It owns no idle or deferred callback. The
`child.lock-focus-sync` diagnostic records only a closed completion/failure
outcome; device, window, account and session identities are excluded.

Once an estimate has been successfully loaded, at zero usable time with a daily
limit enabled the extension invokes the public GNOME ScreenSaver `Lock` method.
It reevaluates enforcement when the retained desktop is unlocked without new
time. Grant expiry alone does not lock a desktop with daily time remaining.
The broker locks it through logind at a
[soft-app end](Applications.md#soft-app-end), with or without a soft-blocked
app open.
An initial failed estimate read is reported; the extension does not treat the
uninitialized zero as confirmed exhaustion. `pam_malcontent` independently
denies a fresh sign-in at zero. GDM runs the `auth` and `account` steps at an
unlock too, but ignores a refusal from the `account` step there. The product PAM
profile therefore splits its check for interactive `gdm-*` services, excluding
`gdm-launch-environment` and `gdm-autologin`.

- The `auth` step applies Malcontent's public remaining-time check, recovers the
  child extension and the grant record through
  [`RecoverChildExtension`](Broker.md#authorization-and-grant-transactions), and
  checks the time again. It can refuse a sign-in and an unlock alike.
- The `account` step follows native authentication and repeats Malcontent's
  check. If logind lists a local paired desktop for the UID, the helper calls
  `EnterDesktop` and checks its session ID and start time again. Otherwise it
  only checks the time. This lookup can select a different session from the
  one GDM will activate.
- The `session` step checks the type before calling `EnterDesktop`. GDM
  chooses the command to launch later.

Entering calls `EnterDesktop`, which
[starts a saved grant](Approved-Time-States.md#entering-the-desktop-starts-a-one-time-grant-saved)
and then runs [session-entry reconciliation](Applications.md#session-entry-reconciliation).
The helper waits for that operation and checks the time again. With daily
allowance exhausted, the saved grant waits for **Use saved time** at the
station. A session-hook failure refuses a fresh sign-in. The
[GDM entry binding](#gdm-entry-binding) still limits when the broker can be
called and whether its failure holds input at unlock.

A confirmed zero-time
result uses PAM's public `PAM_ACCT_EXPIRED` status, which GDM renders as its
localized time-limit explanation; an indeterminate check remains fail-closed
without being mislabeled as confirmed exhaustion. This closes the retained-
session path while preserving active one-time grants; the kiosk and Ubuntu
administrator accounts bypass this authentication check in the PAM profile;
the helper also permits UID 0. For a nonzero daily allowance without an active
grant, the `auth` step also reads `GetTimeStatus` as root. The broker's
daily arithmetic accounts for use; passing zero used seconds to
Malcontent alone would admit an already exhausted allowance. A zero broker
total denies access, while an unavailable or inconsistent read remains a check
error. Unrestricted accounts and active grants keep their native admission path.
Because the `RuntimeMaxSec` value Malcontent sets at sign-in would terminate a
live session after a later grant, the native product
PAM account module follows `pam_malcontent` and replaces its documented
`systemd.runtime_max_sec` PAM data with `infinity` before a paired session opens.
If Malcontent fails, PAM stops before the product can use a cap left by
an earlier account check on the same handle to start saved time.
This prevents even a one-second grant from creating a kill timer while the
desktop starts. The same account step refuses limited entry through unpaired
services, as the [session gate](#session-gate) describes. Exempt and confirmed
unrestricted accounts skip both modules, and other resource limits are preserved.
Broker startup also attempts to clear caps on existing managed graphical
sessions, requiring logind's user class, Wayland/X11 type and a sign-in
service with active hooks. Expiry therefore locks the
child instead of signing that child out or
ending another user's foreground session. Expiry does not itself terminate
applications. The broker retries failed entry enforcement in its 30-second
pass. On startup and unlock the child component can also request an early
check through `PrepareOwnSession`. The broker decides whether the grant is
current and signals the matching processes.
[Application policy](Applications.md#session-entry-reconciliation)
Session preparation is asynchronous: it is not a compositor admission barrier.
The broker's exact `Error.Busy` refusal is retried after 100, 250, 500, 1000
and 2000 milliseconds before reporting failure. One pending retry prevents
display updates from bypassing the delay; disposal cancels it, and a locked
or greeter session defers preparation until the desktop is usable. Other
failures are reported immediately, except while the
[broker is away](#broker-restarts). Successful preparation resets the retry budget.
Retry diagnostics identify the local attempt, retry number and scheduled delay
after the exact broker `Busy` response. Existing attempt outcomes record
completion, failure or disposal; scheduling alone does not establish success.

Administrative access to an existing user bus must also work at zero time.
Systemd's `systemctl --user --machine=UID@` transport starts a transient system
service running `systemd-stdio-bridge --user --quiet` with `PAMName=login`.
The shared session-limit helper exempts only that transport from the two product
time modules. It requires real and effective UID 0, the exact `login` PAM service,
a verified non-kiosk account, and the system manager's public `GetUnitByPID` and
service properties binding its still-live parent to the matching `MainPID`,
target user and exact bridge executable/arguments in a transient unit. The
executable field may be the native transport's preserved basename
`systemd-stdio-bridge` or `/usr/bin/systemd-stdio-bridge`; other relative and
absolute paths are rejected. An unverifiable identity, changed command or failed
query retains enforcement.
Other PAM modules and kiosk admission still run, and GDM sign-in/unlock retain
their time checks. Because the exemption skips the product account module too,
the [session gate](#session-gate)'s refusal of unpaired services does not apply
to the bridge; a limited child's own terminal or SSH sign-in is still refused.
This avoids Fedora's native
package triggers failing to reach an exhausted child's manager with
`Failed to start jobs: Transport endpoint is not connected`. The helper loads
the change on its next invocation (`none`), on both Ubuntu and Fedora, without
changing saved limits or restarting user managers.

On Fedora, the package supplies a narrow SELinux rule for the SSH and
text-console PAM checks. It permits D-Bus requests and replies between the
OpenSSH session and local login domains and AccountsService so the usual
unrestricted-account and Malcontent checks can read the live limits. That read
lets an unrestricted account sign in and marks a limited child, whose SSH or
text-console sign-in the account step then refuses. Without it, Fedora refuses
every non-administrator's sign-in on these routes with a module error. The
existing AccountsService authorization and sign-in authentication still apply.

The [package classifier](../../packaging/package_activation.py) assigns activation
on the next invocation (`none`) to the selected PAM profiles and sign-in helper.
A replacement
`pam_oh_no_parent_control.so` requires `session-renewal`; the external
session-limit helper also loads on each invocation (`none`). Boot-order changes
and removed legacy manifest members retain their applicable reboot impacts under
the [lifecycle owner](Lifecycle.md#package-activation-and-session-renewal). Extension-manager
changes activate at `process-restart`, and child-extension code at
`session-renewal`. A combined package takes every applicable impact. No
saved-data migration is needed for these integration changes. The PAM data
interface is documented in [pam_systemd](https://github.com/systemd/systemd/blob/main/man/pam_systemd.xml).

### GNOME lock loss at zero time

GNOME Shell still counts use and locks at expiry. The broker independently
checks a desktop that reopens. It remembers the paired GNOME sessions
that logind reports locked or switched away, including a lock that ends
between two reads. A change wakes the broker. When that session is active
and reported open again, the broker checks the account, limits and usable
time under the same transaction lock as approvals. A limited child with
zero or unverifiable time gets another lock request. The broker logs
`core.zero-time-unlock` without identifying the child, checks the session
identity and waits for logind to confirm the lock. It leaves the child's
apps running and other sessions alone.

The broker repeats this check after each loss. If the desktop locks and
opens again between checks, the new loss gets its own retry window.
Retries for the same loss keep the original deadline. The broker stops
when the session ends, limits are off or it verifies time left.

A recent stretch of use can still be missing from GNOME's record.
If the first reading shows time left, the broker checks again five seconds
after it first saw the desktop reopen. It releases the transaction lock
between readings. If another transaction holds the lock, the broker
checks again in one second. If the broker cannot read the configuration,
account or limits, the decision can wait until the next regular check.

[System 334](../../tests/integration/README.md#gnome-lock-loss-at-zero-time)
passed on 2027-01-01 under the stock policies below. As the child, the
test checked kernel permission to access the live Shell's memory and
file descriptors, with a successful control on each system. It closed
the handles unread. Both Fedora systems kept SELinux enforcing.

| System | GNOME Shell | Kernel access (`ptrace_scope`) | Lock after the child's three requests | Lock after two privileged requests | Lock report restored after the fixture cleared it |
| --- | --- | --- | --- | --- | --- |
| Ubuntu 26.04 | 50.1 | Denied (1) | Returned in 75, 97 and 79 ms | Returned in 126 and 75 ms | 16 ms |
| Fedora Workstation 44 | 50.7 | Allowed (0) | Held each time | Held both times | 9 ms |
| Fedora Workstation 45 | 51.2 | Denied (1) | Held each time | Held both times | 8 ms |

All three accepted the child's logind `Unlock` and `UnlockSession` and
ScreenSaver `SetActive(false)` requests, in that order. Only Ubuntu
reported a lock loss. All refused Shell `Eval`. The child could write
the extension directory and the settings for installing, enabling and
disabling extensions, development tools and `disable-lock-screen`.
The test installed no extension and changed none of these settings.

The times measure changes in logind's report. Clearing the report on
Fedora did not establish that Shell exposed the desktop. On every system
the broker logged a loss and confirmed a new lock. The guarded Super
key left the overview unchanged behind each confirmed lock. After time
was restored and the child authenticated, the key toggled the overview
in the same session.

Locking again after every loss is the
[designed behavior](../Specification.md#screen-time-setup-and-enforcement),
as on [Plasma](Plasma.md#plasma-68-lock-screen). A program that repeats
the unlock is locked out again each time. The broker adds no sign-out,
frozen session or other barrier.

With a naturally exhausted allowance the broker allows about five seconds
for GNOME to record the last use before it decides. That case has unit
coverage. System 334 sets a zero limit directly. A usage read has a
30-second deadline. The broker acts on the lock report, which the child
can change, and Shell carries out the new request. A restarted broker
starts without the remembered state. After resume the regular 30-second
pass can make the check.

## Session gate

A child with Malcontent session limits must use the sign-in screen and a
[paired Wayland desktop](Plasma.md#login-manager-and-desktop-pairing).
GDM admits GNOME. SDDM admits Plasma only on Ubuntu and Kubuntu.
Plasma Login Manager admits Plasma only on Fedora with its own verified
hook. The same checks apply on return to a retained desktop
and on direct unlock through KScreenLocker. All three automatic sign-in
services refuse limited children. Already running
sessions retain enforcement, including GNOME sessions started by automatic
sign-in before the update. Parents, unrestricted children and the request
station keep their separate routes.

**Other sign-in routes.** The [PAM module](../../tools/pam_oh_no_parent_control.c)'s
account step refuses a limited child with `PAM_PERM_DENIED` on every service
outside a paired login manager, except `polkit-1`. The session-limit helper
decides the route from the [pairing table](Plasma.md#login-manager-and-desktop-pairing).
Refused services include `login` on a text console,
`sshd`, `su`, other display managers, `cron` and `atd`. A limited child's own cron and at jobs
therefore fail, and `su - child` is refused. `polkit-1` passes because the
station's **Pause timer** and the child's own Polkit prompts authenticate as
the child. The interactive GDM checks are described in
[countdown and expiry enforcement](#countdown-and-expiry-enforcement). The
journal records `onpc.pam limited sign-in outcome=denied route=non-gdm service=<service>`.

The predicate is the `systemd.runtime_max_sec` PAM data that `pam_malcontent`
leaves earlier in the account stack. It sets that data only when session limits
are enabled, and never for root. The profile skips Malcontent for
`systemd-user`, administrators, the station, confirmed unrestricted accounts and
the verified user-bus bridge, so none of them carries the data. Root sign-in,
including the VM transport's root SSH, is never affected.

**X11 sessions.** GDM starts an X11 session through its `Xsession` script, which
sources the child's own `~/.xprofile` before the session command, so no gate in
that command can hold. The module's session phase therefore requires
`XDG_SESSION_TYPE=wayland` for a limited child. GDM sets the type before it
opens the session. Missing and unrecognized types are refused. For X11 the journal records
`onpc.pam limited sign-in outcome=denied route=x11`. Every X11 session is
refused, GNOME's included where a release still ships one; GNOME 50 ships none.
The station has its own [Wayland entry checks](Kiosk-Confinement.md#plasma-station-routing)
on both Plasma managers.

**Wayland gate.** Each gated Wayland session runs
`Exec=/usr/libexec/oh-no-parent-control-session-gate <original Exec>` as the
signing-in account. The station's own entry runs the gate without a command.
For the reserved UID the gate discards any selected command and starts only
the station's GNOME Kiosk session. An uncertain identity cannot start a desktop.
GDM merges the account's `environment.d` into the session
environment, so the [gate](../../tools/session_gate.c) runs the session-limit
helper through `execve` with a fixed environment, never the inherited one. An
account without limits continues to the original command. The gate preserves
the desktop environment variables except for [clearing the greeter's X display
when starting Plasma or the station on Wayland](Plasma.md#shared-greeter-checks). The helper reads
the manager from logind's `Service` of the gate's
own session. For a limited account under GDM or an unpaired manager, or any
account whose check fails, the gate exits with status 2 and the login manager
returns to the sign-in screen. A refusal never exits with status 1, which
[leaves the screen black](Kiosk-Confinement.md#plasma-station-routing) under
SDDM and Plasma Login Manager. The journal records, under
the identifier `oh-no-parent-control-session-gate`,
`onpc.session-gate outcome=refused reason=limited target=[Child user]`, or
`reason=check-error`. An ordinary account that chooses the station's entry
is refused with `reason=station-entry`. If the gate cannot execute the fixed
station command or an admitted desktop, it logs the failure and exits with
status 127. The gate links no libmalcontent.

**Override sync.** The root [sync](../../tools/session_gate_sync.py) writes the
gated copies. It runs as its own oneshot because the broker's
`ProtectSystem=strict` sandbox cannot write session files.

- It reads `wayland-sessions` only, along the system data directories in
  `g_get_system_data_dirs()` order, as GDM does. GDM searches its internal
  `/usr/share/gdm/greeter/wayland-sessions` first. The GNOME greeter and
  initial-setup entries there stay ungated. The station's
  [GDM-only entry](Kiosk-Confinement.md#graphical-session-selection)
  starts the gate itself. [Older GDM daemons](https://github.com/GNOME/gdm/blob/49.0/daemon/gdm-session.c#L374-L419)
  search only the ordinary Wayland directories and may still run during an
  upgrade. While GDM is configured, sync also publishes a marked local copy
  with the same session ID and command. GDM lists that ID once. Switching
  to either Plasma manager retires the copy at sync.
- When GDM is
  selected, its GNOME Wayland ids from the [desktop table](../../broker/oh_no_parent_control/desktops.py)
  also stay ungated. When either Plasma manager is selected, the sync wraps
  those GNOME entries too. The [SDDM adapter](Plasma.md#login-manager-and-desktop-pairing)
  hides the two GNOME Kiosk examples only on SDDM with Plasma installed.
- The override `/usr/local/share/wayland-sessions/<id>.desktop` copies the
  original with the gated `Exec` and the marker key
  `X-Oh-No-Parent-Control-Gate=true`. `Name` stays unchanged because the greeter
  de-duplicates sessions by name.
- Only files that carry the marker are created, updated or removed; unmarked
  files are never touched. A stale marker file is removed, including one for an
  allowlisted id. SDDM's remembered path to a removed file is
  [pointed back](Plasma.md#login-manager-and-desktop-pairing) to its original.
- An id found first in an earlier directory, such as
  `/var/lib/flatpak/exports/share`, or as an unmarked file in
  `/usr/local/share/wayland-sessions`, cannot be overridden. The sync logs
  `onpc.session-gate sync outcome=not-gated session=<id>` and leaves it ungated.

At boot, `oh-no-parent-control-session-gate.service` runs the sync as a root
oneshot ordered `Before=display-manager.service`, and
`oh-no-parent-control-session-gate.path` starts watching. The path unit's
`PathChanged=` on the session directories reruns the sync, so a desktop
installed later is gated before its next sign-in. systemd does not watch while
the sync runs, so the sync repeats until no session directory changed during
its run; a change in the last instant before the watch resumes waits for the
next change or boot (accepted limit). `StartLimitIntervalSec=0` keeps a burst of
package events from ending the watch, and a short `TimeoutStartSec` makes a
failure visible without blocking GDM. Configuration enables both units and runs
the sync once; the gate, sync and units activate on their next invocation
(`none`). The overrides are [derived state](State.md#persistent-and-derived-state),
and [removal](Package-Removal.md#generated-integration-ownership) deletes them
first.

**Saved desktop choice.** GDM remembers the last session a user picked, so a
child who once picked another desktop would be returned at every sign-in
without a message. When `set_parent_control` turns limits on with GDM
configured, the broker resets
the child's AccountsService `Session` to the empty string if it is set and not
one of GDM's paired GNOME ids, so GDM picks the distribution's default GNOME session. GDM falls
back to the legacy `XSession` property when `Session` is empty, so `XSession`
follows the same rule, and a set `SessionType` becomes `wayland`. The station
account is never a target. GNOME X11 ids count as gated here, because X11 is
refused. The station's own entry is reset too, because it opens only for the
station account. The reset is best-effort: a failure is logged, the
limits stay on, and the child picks GNOME at the sign-in screen. GDM
[saves the choice](https://gitlab.gnome.org/GNOME/gdm/-/blob/50.1/daemon/gdm-session-worker.c)
after the account step and before the session opens, when PAM cannot yet know
the desktop. A child who picks another desktop again is returned by the gate.
`EnterDesktop` therefore repeats the reset for a limited child at every GDM
entry, including when a station approval enabled native limits with the
saved switch off. The next sign-in preselects GNOME again. The Parent App
names the eligible desktop and requires sign-in at the greeter in its note
under the screen-time switch. SDDM's last choice belongs to the whole
greeter and is left alone, except that a path to a removed override is
pointed back to its original. Plasma Login Manager remembers a desktop
per account. The package leaves that history intact. Both Plasma managers
save the choice once the account step succeeds, so the hook
[refuses another desktop at that step](Plasma.md#admission-and-retained-sessions).
A child whose greeter preselects another desktop for a different reason,
such as one used before limits, may need to choose Plasma once.

**Accepted limits.**

- A child already signed into another desktop when limits turn on keeps that
  session until signing out.
- The gate runs as the child, so own-UID tampering before it decides is not
  defended, for example `LD_PRELOAD` set in the child's own `environment.d`. This is the own-UID boundary of the
  [threat model](../Threat-Model.md#supported-claims-limitations-and-release-blockers).
- Desktops installed under `/usr/local` or exported by Flatpak are reported but
  not gated.
- The station uses its own
  [admission](Kiosk-Confinement.md#admission-and-account-integrity) and
  bypasses the child's time check.
- A refused X11 choice stays saved until the child picks GNOME once. PAM
  refuses X11 before the broker's entry call, so the entry reset does not run.

### GDM entry binding

At a fresh sign-in GDM sends the session type before it opens the PAM
session. Its worker attempts to save the account's desktop preference, but
a failed save only logs a warning. After PAM returns, GDM can switch to a
retained session or resolve the chosen desktop command and send its environment
to the worker. The current session hook can therefore start saved time and
close apps before the gate returns the child to the greeter for choosing an
unsupported Wayland desktop.
After successful authentication and account validation, both starting saved
time and closing the child's matching apps whose permission has ended are
accepted effects of the ordinary entry check, even on a later refusal.
[Session open](https://github.com/GNOME/gdm/blob/50.1/daemon/gdm-session.c#L2906-L2924) · [Command selection](https://github.com/GNOME/gdm/blob/50.1/daemon/gdm-session.c#L3022-L3061) · [Saving the preference](https://github.com/GNOME/gdm/blob/50.1/daemon/gdm-session-worker.c#L2536-L2552) · [Retained-session switch](https://github.com/GNOME/gdm/blob/50.1/daemon/gdm-manager.c#L1580-L1614)

At unlock GDM waits for the PAM account stack but ignores its final result.
A required module can also run while an earlier account denial is pending.
Finding a paired session under the UID cannot establish that account
validation succeeded or identify the destination of this unlock.
[GDM reauthentication](https://github.com/GNOME/gdm/blob/50.1/daemon/gdm-session-worker.c#L1369-L1402)

The shared entry check reports app enforcement failures and admits an
otherwise authorized child to an allowed desktop when usable time is verified
at handoff. The same decision applies to fresh sign-in and unlock. If GDM
unlocks despite a failed account check, the broker checks the open desktop
for overdue app enforcement independently of the GNOME extension.
[Admission contract](Plasma.md#admission-and-retained-sessions) · [App limits](../Specification.md#application-access)

## Related design

- For authorization and grant commit/rollback order, read [Broker](Broker.md#authorization-and-grant-transactions).
- For app-policy restoration after unlock, read [Application policy](Applications.md#session-entry-reconciliation).
- For startup ordering or changed PAM/extension activation, read [Lifecycle](Lifecycle.md) and [Package update](../Publishing.md#package-update-activation).
