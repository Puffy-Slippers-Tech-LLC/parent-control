# Broker, accounts, and authorization

[System design overview](../System-Design.md)

Read this for caller identity, D-Bus permissions, broker responsibilities,
approvals, revocation, and transaction rollback.

Implementation: [service.py](../../broker/oh_no_parent_control/service.py), [core.py](../../broker/oh_no_parent_control/core.py), [adapters.py](../../broker/oh_no_parent_control/adapters.py), [D-Bus contract](../../data/dbus-1/com.puffyslippers.OhNoParentControl1.xml), [Polkit integration](../../data/polkit-1).

## Runtime hierarchy and trust boundaries

Front ends do not read or write the private preference files. The parent reads
remaining time through the broker's `GetGrantStatus` method. The broker checks
the current caller and selected child before reading the AccountsService grant
and querying Malcontent usage under the child's own identity. This avoids a
separate AccountsService authentication requirement during periodic refresh.
Runtime product policy changes and cross-account writes pass through
the broker. The system-bus policy permits callers to reach the service; the broker,
not possession of the bus name or a client executable, is the authorization
boundary.

During the child-trust upgrade reboot guard, the same service admits
`LogEvent`, `ExportDiagnosticLogs`, `ListKioskUsers` and `GetChildLanguageContext`,
with their normal caller/target authorization and privacy checks. All other
methods return `Error.RebootRequired`. This
[diagnostics-only mode](Logging-and-Feedback.md#investigation-coverage) owns no
enforcement adapters, subscriptions or policy workers and does not claim
management readiness.

## Broker layers

The broker is divided into these layers:

- `service.py`: service construction, startup reconciliation, D-Bus dispatch,
  asynchronous approval workers, and public error translation
- `core.py`: caller roles, target eligibility, validation, time arithmetic,
  serialization of approval/revocation, and rollback transactions
- `adapters.py`: caller credentials, AccountsService, logind/systemd,
  and Malcontent timer access
- `authorization.py`: scoped interactive Polkit approval and silent cancellation
  until the requesting connection/session passes final effect admission
- `preferences.py`: current schema, strict normalization, and atomic per-child
  storage
- `catalog.py`: launcher discovery in the selected child's XDG and system
  application directories, with native, Snap, or Flatpak target projection
- `execution_policy.py`: aggregate UID-scoped fapolicyd rule generation,
  replacement, activation, and rollback
- `app_termination.py`: UID-confined native, Snap, and Flatpak process discovery
  and termination, including desktop application scopes and their descendants
- `extension_manager.py`: safe per-child activation and runtime verification of
  the immutable GNOME extension payload
- [Plasma panel worker](../../broker/oh_no_parent_control/plasma_panel.py) for
  independent reconciliation of the saved choice on the child's live bus
- `config.py` and `logs.py`: fail-closed machine configuration and broker-owned
  component logs
- `data_migration.py`: offline, version-stepped migration of saved application
  data before a new broker may start

## Accounts and roles

Candidate accounts are enumerated from current NSS identities so a newly
created local user can appear before first sign-in. Accounts with a noninteractive
shell are excluded from the discovered lists. AccountsService is then the
authority for UID, local/system status, account type, lock state, display name,
and icon. The current AccountsService shell also determines interactive approver
eligibility on direct UID selection and transaction revalidation.

Discovery also excludes systemd's reserved dynamic-greeter UID range
60578–60705 before AccountsService lookup, on both supported distributions.
These transient display-manager identities are not persistent children or
approvers. After a session transition, AccountsService can retain an older
greeter object for the same name; querying it with the current NSS UID can
otherwise abort discovery and execution-policy reconciliation. Ordinary accounts
outside this range still use fresh NSS enumeration, including newly created and
high-UID accounts, and all direct lookups retain the object-path/UID checks.
See [systemd UID ranges](https://systemd.io/UIDS-GIDS/#special-systemd-uid-ranges).

An eligible child is a local, non-system, non-administrator account with UID at
least 1000, excluding the configured kiosk UID. An eligible approver is a local,
non-system, unlocked, interactive administrator with UID at least 1000 and a username safe
for the Polkit identity rule. The broker reloads these account records rather
than trusting cached front-end labels or roles.

The dedicated kiosk UID is generated into the root-owned machine configuration
at installation. It is neither a child nor an administrator and may use only
the request-station operations allowed by the broker.

The Parent App's `.desktop` entry is owned by `root:sudo` on Ubuntu and
`root:wheel` on Fedora with mode `0640`, restricting its discovery by group.
The executable launcher is separately installed with mode `0755`. Parent startup calls
`ListManagedUsers`, which rejects an ordinary child but also permits the
configured kiosk UID. Consequently `_can_start` is not an administrator-only
gate: a directly launched Parent process under the kiosk identity can pass it,
although the installed restricted session offers no such launch route.
`ListApplications`, `SetPreferences`, `SetParentControl` and
`RevokeOneTimeGrant` independently require management authorization at the
broker. Do not equate window-startup permission with policy-write permission.

Management authorization uses the live AccountsService administrator and local-account flags and
also accepts UID 0. This is distinct from approver eligibility: root is not
listed as a selectable approver, and approvers must meet all the local-account,
unlocked-account, and username restrictions above.

## Broker interface and roles

The Admin column includes UID 0 for management authorization.

`own` means that the broker derives or verifies the child identity against the
calling UID. `selected child` means a caller may supply an eligible target UID;
the broker resolves and revalidates it.

| D-Bus method | Child | Kiosk | Admin |
| --- | --- | --- | --- |
| `ListManagedUsers` | - | yes | yes |
| `ListKioskUsers` | - | yes | - |
| `ListApprovers` | yes | yes | yes |
| `GetOwnAccount` | own | - | - |
| `GetOwnLanguage` | own | own | own |
| `GetOwnWhatsNew` | own | - | own |
| `AcknowledgeOwnWhatsNew` | own | - | own |
| `GetChildWhatsNew` | - | selected child | - |
| `AcknowledgeChildWhatsNew` | - | selected child | - |
| `SetOwnLanguage` | own | own | own |
| `GetOwnNotifications` | own | - | - |
| `SetOwnNotifications` | own | - | - |
| `GetChildNotifications` | - | selected child | - |
| `SetChildNotifications` | - | selected child | - |
| `GetOwnTimeGrantPresets` | own | - | - |
| `SetOwnTimeGrantPresets` | own | - | - |
| `GetChildTimeGrantPresets` | - | selected child | - |
| `SetChildTimeGrantPresets` | - | selected child | - |
| `GetOwnSoftAppLockSeconds` | own | - | - |
| `GetChildLanguage` | - | selected child | - |
| `GetChildLanguageContext` | - | selected child | - |
| `GetChildMonitorsConfig` | - | selected child | - |
| `SetChildLanguage` | - | selected child | - |
| `GetPreferences` | own | selected child | selected child |
| `GetPolicyWarnings` | own | selected child | selected child |
| `ListApplications` | - | - | selected child |
| `GetTimeStatus` | own | selected child | selected child |
| `GetGrantStatus` | own | selected child | selected child |
| `PauseAllowance` | own | selected child | - |
| `HasRunningSoftBlockedApps` | - | - | selected child |
| `ListRunningSoftBlockedApps` | - | - | selected child |
| `CalculateRemainingTime` | own | selected child | selected child |
| `CalculateOwnRemainingTime` | own | - | - |
| `CalculateOwnDeadline` | own | - | - |
| `PrepareOwnSession` | own | - | - |
| `RecoverChildExtension` | - | - | selected child (including root PAM helper) |
| `RecoverChildGrants` | - | - | root PAM helper only |
| `EnterDesktop` | - | - | - (root PAM helper only) |
| `EnterDesktopForService` | - | - | root PAM helper only |
| `ObserveGreeter` | - | - | root greeter hook only |
| `GetGreeterReturn`, `VerifyFreshStart` | - | - | root sign-in hook only |
| `UpdateRequestPreferences` | own | selected child | selected child |
| `UpdateRequestPreferencesWithUnit` | own | selected child | selected child |
| `SetRequestMuted` | own | selected child | selected child |
| `SetPreferences` | - | - | selected child |
| `SetParentControl` | - | - | selected child |
| `RevokeOneTimeGrant` | - | - | selected child |
| `RequestOwnAccess` | own | - | - |
| `RequestAccess` | - | selected child | - |
| `RequestDeferredAccess` | own | selected child | - |
| `PauseGrant` | own | selected child | - |
| `UseSavedTime` | own | selected child | - |
| `LogEvent` | child component | kiosk component | parent component |
| `ExportDiagnosticLogs` | all product logs | all product logs | all product logs |
| `GetStartupTimings` | read | read | read |

`LogEvent` is intentionally role-scoped: a front end cannot choose another
component's log, and no D-Bus caller may write the broker component log.

`GetGrantStatus(uu) -> (ttuuuuustubub)` returns the settled revision and evaluation
time, daily balance, grant contribution and total, pausable fixed credit and
saved seconds, timer mode and endpoint, and one fixed-request estimate shared
by both actions. `counting` says whether GNOME is counting the child's use now,
so the front ends know whether the daily balance is running down.
`soft_app_seconds` is the one-time grant's
[soft-app time](Soft-App-Time.md#soft-app-time): the time left until the running
fixed or deadline grant's soft-app end time, otherwise the saved grant's
soft-app seconds, which start with it. It is zero for a deadline without
recorded soft-app time and when there is no grant. The last value,
`soft_app_open`, says that a soft-blocked app is still open behind the child's
lock although entering the desktop would close it: time is left but no
soft-app time, and soft-app time has ended or a saved grant without any would
start. Only then does the read check for a locked graphical session and for a
matching soft-blocked app running as the child. Both checks must confirm the
condition for `soft_app_open` to be true.
The [time calculation](Screen-Time.md#saved-time-transfers) defines the display
amounts and the separate pausable credit. Every caller gets the same
[daily arithmetic](Screen-Time.md#grant-arithmetic-and-usage-identities),
including the open stretch of use. A zero estimate means no duration was
requested or the request would exceed the credit ceiling. For a naturally
expired timer, the status read retires private grant tracking under the
transaction lock and returns the new settled revision. An unresolved transfer,
allowance edit or native state conflict returns recovery pending and can queue
reconciliation. `GetTimeStatus` continues to measure usable desktop time.
`RequestDeferredAccess`, `PauseGrant` and `UseSavedTime` require a current
record revision, enabled screen-time control and a bound local session. The
[D-Bus introspection](../../data/dbus-1/com.puffyslippers.OhNoParentControl1.xml)
defines the current request and reply shapes.

The broker derives kiosk or child rules from the sender credentials and binds
the sender to the expected local, active, unlocked logind session. It
revalidates eligibility and the session before effect admission. A confirmed
child pause may continue in the same session after issuing its own lock.
The shared station can pause or use already approved time for its selected
child without a password. The child path acts only on the sender's own account.
Only a fresh selected-parent approval can add new minutes or choose their app
permission, and the Polkit message binds immediate or deferred intent.
See [caller and session binding](../Request-and-Use-Later-Design.md#caller-and-session-binding).

For the language methods, `own` means the caller's account for every role,
including the kiosk and administrators, rather than a selected child. These
methods persist only presentation intent. The child-language methods are kiosk-only
and validate an eligible child target before accessing storage; see the
[language contract](State.md).

The own-notification methods accept only eligible child callers and no target
UID. They persist personal reminder choices through the same store without
changing time limits, grants or application policy; see the
[notification storage contract](State.md#persistent-and-derived-state).

The What's New methods bind component visibility and acknowledgement to the
caller role. Administrators use their own Parent record; children use their own
Child record; the kiosk uses its selected child's Child record. Queries return
only the installed version, and acknowledgement collects deleted metadata IDs;
see the [backend contract](State.md#whats-new-backend).

`GetOwnSoftAppLockSeconds() -> (u)` is an eligible-child-only, read-only query
for the panel and the reminders. It answers the
[soft-app time](Soft-App-Time.md#soft-app-time) left on the running grant,
otherwise zero: the same soft-app end time behind `soft_app_seconds` in
`GetGrantStatus`, so the panel, the reminders and the capsule count one number.
It makes no running-app check. A paused grant, an unsettled transfer, or a
record left by a previous account or awaiting invalidation answers zero. The
read runs outside the service's main loop in one worker slot, independent of
the slots for grant actions. The query takes no transaction lock. It checks the
transaction revision before reading and before returning. Both this query and
`GetGrantStatus` can start over once if the revision changed solely because
Plasma or Snap policy refreshes completed during the read. They repeat all
authorization and snapshot checks. An active transaction, other transaction
overlap, occupied worker or another collision returns `Error.Busy`.
The child query uses a read-only grant snapshot. The service converts the verified deadline to
seconds when it sends the reply, using the grant's clock so time spent waiting
or asleep still counts. Successful reads
write no policy or preferences, and the service does not log them. The extension owns the
[time until lock](Screen-Time.md#time-until-lock).

`ExportDiagnosticLogs` is a separate, read-only permission for all three product
roles. It takes no arguments and returns the bounded ZIP of all four components
from the latest three available log dates. It never accepts arbitrary filesystem
paths or grants direct log-directory access. The broker rechecks the caller's
role before delivery and permits only one outstanding export. See
[diagnostic export](Logging-and-Feedback.md#feedback-and-diagnostic-export).

`GetStartupTimings` uses the same role check as diagnostic export and returns
six monotonic startup timestamps. It is a read-only technical interface, not a
parent-management operation or customer-facing timing screen. Those raw timing
values do not enter the automatic feedback report.

`SetRequestMuted` authorizes the target account as shown above and validates
`surface` as `child` or `kiosk`; it does not bind that value to the caller role.
The shared form selects its own surface. `CalculateRemainingTime` validates
caller-supplied arithmetic operands and returns a calculation; it does not
authorize or write a grant.

`CalculateOwnDeadline(native_deadline_realtime_usec, timer_deadline_realtime_usec)`
derives the eligible child from bus credentials and returns absolute monotonic
microseconds. Both inputs are absolute realtime microseconds; zero means no
endpoint. Inputs and the result must be safe integers for GJS. No caller-selected
target or grant is accepted. The broker uses a positive native endpoint even
after expiry, falling back to the timer endpoint only when the native one is
absent. A live AccountsService grant can extend the countdown. A scheduled
grant can extend it only if the allowance lasts until the grant starts.
The broker checks the wait and duration separately, since their sum can
exceed either limit. Inputs retain the existing child-observation trust and
authorize no writes. The older calculation methods remain compatible.
Clock mapping, refresh and failure behavior belong to
[countdown and expiry](Screen-Time.md#countdown-and-expiry-enforcement).
This calculation adds no background worker, timing observer, subscription or
persistent state to the broker; the extension pushes its timing observations.

### Allowance pause

`PauseAllowance(u) -> (b)` owns the confirmed desktop sign-out that pauses a
ticking daily allowance. The
[Approved time states](Approved-Time-States.md#pause-timer) design owns when the
forms offer it and what happens to a one-time grant first.
The broker pins the original active local caller and the selected child's
original local GNOME graphical sessions to logind's current owner. The overlay
uses its credential-derived child identity. The station skips authentication
only when the selected child is the sole eligible child, counting signed-out
accounts and accounts with controls off. Uncertain enumeration also requires
authentication. A dedicated, non-retained
Polkit action authenticates only the selected child's numeric UID. The rule
denies a missing or invalid UID before authentication. A dismissal returns
false. Lifecycle and policy checks precede effect admission, including
rechecking the sole-child shortcut. The broker completes admitted work
independently of the form connection. The existing transaction lock
serializes the cutoff and termination dispatch with grant and policy changes.
GDM can register the session with logind before exporting the selected desktop
name. The broker accepts a GDM session with an empty desktop name only as
the child's sole live graphical session.

The broker requests normal locks and gives GNOME one five-second accounting
window across the original sessions. It can terminate sooner when a sole
desktop is locked and idle and Malcontent's recorded intervals cover the
session through the cutoff. At the deadline it ends the surviving revalidated
original identities through logind even if usage is unverified.
No elapsed credit is manufactured. The whole open interval can be lost.

The [login manager's row](../../broker/oh_no_parent_control/desktops.py) sets
how the broker ends the desktop, from either surface. The station stays in front
of a background desktop. A desktop that was in front gives way to the sign-in
screen, or on SDDM to another desktop that is still signed in.

- **GDM:** logind Kill with SIGKILL for the whole session scope. GDM's session
  worker [switches to the sign-in screen](https://gitlab.gnome.org/GNOME/gdm/-/blob/50.1/daemon/gdm-session-worker.c)
  on every clean exit, even when another session is in front. A killed worker
  cannot switch. gnome-session
  [stops the desktop services](https://gitlab.gnome.org/GNOME/gnome-session/-/blob/50.0/gnome-session/leader-systemd.c)
  when its leader dies, as it does after a clean request. PAM's session-close
  modules do not run for the killed session.
- **SDDM and Plasma Login Manager:** SIGTERM to the session leader, the
  manager's helper ([SDDM](https://github.com/sddm/sddm/blob/4fe234b/src/helper/HelperApp.cpp),
  [Plasma Login Manager](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/helper/HelperApp.cpp#L44-L54)),
  which stops Plasma and closes the session. An open KDE crash dialog can delay
  that past the broker's five-second check. The form then shows a failure, and
  the sign-out completes later. After SIGKILL, Plasma's services keep
  running for about ten seconds, and a child who signs in again meanwhile gets a
  black screen. logind Terminate also sends SIGHUP, which the helper does not
  handle. SDDM reads that death, signal 1, as
  [authentication error 1](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp)
  and keeps the dead display, a black screen.

A terminated Plasma [stops only its own target](https://github.com/KDE/plasma-workspace/blob/v6.8.4/startkde/startplasma.cpp#L762-L775).
KWin, the shell and the lock screen belong to the graphical session, which
ends once no running service needs it. On Fedora 44 and 45 the desktop portal
[needs it for as long as the portal runs](https://github.com/flatpak/xdg-desktop-portal/blob/1.22.2/src/xdg-desktop-portal.service.in),
so the old session stayed `closing` and the child's next sign-in showed its
dead screen. Ubuntu 26.04's older portal does not. A
[packaged setting](../../data/systemd/user/plasma-workspace.target.d/oh-no-parent-control.conf)
for every Plasma desktop passes the stop of Plasma's target on to the graphical
session, which an ordinary sign-out
[stops itself](https://github.com/KDE/plasma-workspace/blob/v6.8.4/startkde/plasma-shutdown/shutdown.cpp#L155-L166).
GNOME and the station have no such target. Plasma loads the setting when a
desktop starts, so a desktop opened before the package arrived gains it at its
next sign-in, or sooner where the package manager reloads user services, as
Fedora's does. Removing the package removes the setting.

The broker independently verifies desktop exit, and the station refreshes
the measured allowance state. logind can remove the ended session during that
refresh. Whenever a listed session ends before the broker can read its
properties, the broker discards the listing and logs one fresh attempt within
the original deadline. A second loss fails the read. Only the best-effort
[expiry watch](../../broker/oh_no_parent_control/plasma_expiry.py) skips the
session instead.

## Authorization and grant transactions

Time grant preset customization uses the child-owned and kiosk-selected-child
permissions described in the [preset backend](State.md#time-grant-preset-backend).
These personal-setting APIs persist editable durations without changing active
grants, AccountsService policy or the approval transaction.

The kiosk's forked MATE agent can finish systemd startup before registering with
PolicyKit. With interactive authorization enabled, an unfulfilled challenge
(`authorized=false`, `is_challenge=true`, no dismissal) permits the same kiosk
check to be retried every 100 ms for at most five seconds from its initial
dispatch. This follows the ordinary PolicyKit
[interactive authority result](https://github.com/polkit-org/polkit/blob/main/src/polkitbackend/polkitbackendinteractiveauthority.c):
completed authentication clears the challenge flag. Approval, rejection,
dismissal and D-Bus errors are terminal; the child overlay does not retry.
The original worker, approval slot, subject, selected identities and lifecycle
subscriptions remain in force. Lock, session loss or caller disconnect cancels
the wait, and an active retried check uses the same remote cancellation path.
Native-agent readiness and translated approval still need installed qualification.

`RequestAccess` is restricted to the configured kiosk UID.
`RequestOwnAccess` derives its target from the child caller and requires
enabled screen-time control. `RequestDeferredAccess` derives its surface from
the caller and requires a fixed duration. All three validate the requested
duration, approver, target, and saved preference and grant snapshots before
invoking a dedicated interactive Polkit action. Immediate and deferred
approvals and timer actions share the
[grant transition rules](Screen-Time.md#saved-time-transfers). Approval to run
and **Use saved time** use native activation and verified app-policy effects.
`RequestDeferredAccess` needs a stopped timer. Before the parent prompt it
refuses while daily allowance is ticking, a fixed grant still adds time or a
deadline is running. From the overlay it also refuses while any daily allowance
is left, the rule `PauseGrant` has. Approval to save is then one durable store write. Only a
fixed grant that adds nothing but still has a future end time needs the native
stop of **Pause timer**, without a lock.
Pausing saves the unused soft-app seconds with the grant and follows the
ordinary expiry policy at session entry. Deferred approval adds to saved
soft-app time or keeps it as the [approvals table](Soft-App-Time.md#approvals)
says, and clearing a fixed grant that adds nothing saves its soft-app time left
as a pause does.
The legacy `pause_error` reply field stays empty.

The broker supplies the selected administrator username as an action detail.
It also supplies the complete product-owned approval message through PolicyKit's
supported [`polkit.message` detail](https://polkit.pages.freedesktop.org/polkit/eggdbus-interface-org.freedesktop.PolicyKit1.Authority.html).
The GTK-independent shared gettext loader uses the signed-in child's saved
language for child requests and the selected child's saved language for kiosk
requests. Message operands come only from broker-validated request data. The
message describes the selected action, any deadline or saved balance being
replaced, and the soft-app time that results. Duration units
and plurals, rest-of-day and optional soft-app access are translated across
the supported catalogue. The account label stays in `target-account`, expanded
once by PolicyKit after translation so user data is not interpreted as properties.
Empty/unsupported selections and missing entries preserve the shared loader's
English fallback without consulting the root service locale. Agent-owned
authentication labels, buttons and errors retain their normal session language;
see [localization ownership](Localization.md#responsibilities-and-language-ownership).
The installed Polkit administrator rule restricts the challenge to exactly that
identity, so the standard agent shows one password prompt without a second
identity-selection page. The action uses `auth_admin`, implies no AccountsService
permission, and retains no reusable authorization in either front end. The
kiosk session runs the maintained MATE Polkit agent as a restartable user
service; agent failure denies the in-flight attempt without permanently ending
the request station.

An unadmitted approval belongs to the requesting bus connection and its logind
session. The broker resolves the process's session, falling back to the owning
user manager's primary graphical `Display` for apps launched as user services,
as Polkit does. An already locked/inactive/closing session cannot start a prompt.
Through effect admission, the broker retains subscriptions for that session's
lock, activity, closing/removal events, loss of logind, and disappearance of the
original bus name. While authentication is pending, these cancel only that
request through Polkit's public `CancelCheckAuthorization`, using the original
broker connection and cancellation ID. The local GIO wait is cancelled as well;
a late approval cannot revive the request. After authentication, cancellation
locally invalidates the approval and discards the outstanding read result;
there is no remote check left to cancel. Authentication otherwise remains
user-driven without an idle timeout.
Sessionless callers with a bus-registered agent retain disconnect cancellation.
For user-manager fallback, the original `User.Display` is also monitored and
rechecked; its replacement is cancellation, never permission to adopt another
session. Existing sessionless resolution remains compatible with both callers.

Agent Cancel is identified by the nonempty `polkit.dismissed` detail in
Polkit's public authorization result. Its `is_challenge` flag describes whether
authentication could authorize the subject and is not a cancellation signal.
Cancellation returns the existing `cancelled` result, which both shared request
interfaces handle silently. Logs include the random request correlation ID,
fixed cancellation reason, and remote cleanup result, without account names,
session IDs, bus names, or authentication details. The broker admits a new
request after the local wait finishes and remote cancellation completes or
reaches its five-second cleanup deadline.
Account writes are not reached by a cancelled authorization. The implementation
loads on broker process restart.

On GDM, the root PAM helper calls `RecoverChildExtension` in its `auth` step when
Malcontent restricts the child signing in or unlocking, including
daily-allowance entry without kiosk approval. For root this also recovers the
child's grant record, because GDM ignores a later `account` refusal at unlock.
Recovery runs in a D-Bus worker and waits up to 30 seconds
for the shared transaction lock, so background monitoring cannot immediately
reject a valid sign-in. After acquiring it, the broker rechecks the caller's
administrator role, reloads and validates the target child, and reasserts
activation only for a saved enabled control. Recovery failure refuses that
authentication attempt. It creates no
grant and changes no saved preference. PAM checks current
remaining time after recovery before accepting admission.

For Plasma, the root PAM helper uses `RecoverChildGrants(u)` to settle the
same child's grant record under the transaction lock. The helper can run
before the desktop starts or while the Plasma panel is unavailable.

`EnterDesktop(u) -> (b)` requires a root caller that has validated native
authentication and account access. The caller must hold input through the
result and verify the desktop before releasing input. GDM's current hooks have a
[session binding and unlock limitation](Screen-Time.md#gdm-entry-binding). The broker
waits up to 30 seconds for the transaction lock, recovers the grant record and
refuses entry with an error if the record cannot be read. With daily allowance
left and a one-time grant saved, it starts the whole grant and its saved
soft-app time with the same activation as **Use saved time**. With time left it
then runs [session-entry reconciliation](Applications.md#session-entry-reconciliation).
If applying or confirming the blocks or closing a matching app fails, it
reports the failure and records pending app work for the broker's next
pass. The pass uses the same transaction lock and revalidates the child's
desktop, account, grant and rules. It retries only app enforcement, even
when the child panel is missing. Before handoff the entry check verifies
usable time again. A positive
balance allows entry, a zero balance returns false and an unverifiable balance
raises an error. An account that is not an eligible child, or has its
saved control off, is allowed. Entry and **Use saved time** re-read the same record under the
same lock, so the grant starts only once. If the station starts it first, entry
uses the running grant without starting it again. If entry starts it first, the
station's original revision is stale and the form refreshes its status.

For both greeter entry to Plasma and direct unlock, the broker checks the
[running OS identity](Plasma.md#login-manager-and-desktop-pairing) before
admitting a limited child. Refusal leaves the retained desktop locked.
Recording use and enforcing expiry continue independently of eligibility.

For both Plasma managers, `EnterDesktopForService` receives the authenticated child's UID and
the verified service. A fresh entry carries an empty session ID and zero start
time. A return carries the local session ID and monotonic start time from
[the greeter's observation](Plasma.md#shared-greeter-checks).
The helper supplies its own start time and reply deadline on a clock that
includes time spent suspended. Under the grant lock the broker checks that
the helper still owns its bus connection and the observation from before
the helper started is still valid. It rechecks the destination before
applying policy and handing back control. A fresh start requires
no competing session for that manager. A return requires the same unique
local desktop. Saved time stays
reversible until the broker verifies the attempt and usable time at
handoff. If the clock moves back before the grant's start, only remaining
daily time can permit entry. When app access expires during this check, the broker attempts both
to restore the blocks and to close matching apps. The login manager owns the
subsequent unlock or launch.

For direct Plasma unlock, the root PAM worker calls `EnterLockedDesktop`
with the same retained identity and deadline, plus the native locker's
process ID. The broker requires an active local desktop and checks that
this process still belongs to its native lock before and during the same
entry transaction. Only confirmed exhaustion returns false. An unavailable
check refuses unlock with an error. No credential reaches the broker.
[Plasma unlock and lock confirmation](Plasma.md#direct-plasma-unlock)

During rollback the broker compares each native timer or temporary setting
with the value recorded for that step. It preserves an observed replacement
timer alongside the saved balance. AccountsService exposes separate property
reads and writes. These checks can detect a changed value up to the last
read before a write. They cannot identify who last wrote an identical value.

Replacing the provisional record with the settled record commits the grant.
If the helper disconnects after that decision, the grant can already be
running even if the login manager misses the reply.
If the replacement succeeds but syncing its directory repeatedly fails, the
running broker honors the visible decision. Power loss at that point can
leave either complete record on disk. With the settled record, recovery
accounts for the grant once. With the provisional record, recovery restores
the saved balance and undoes the timer only if it still belongs to that
attempt. In the latter case time used between admission and power loss can
be available again.

For saved time started through `EnterDesktop`, the redemption intent records whether the
native grant has been observed. Entry rechecks daily time before closing
apps and before issuing the grant. When recovery confirms the grant never
started, the balance stays saved. Entry applies the policy for the child's
current permission and decides on time already usable. If the grant has already
started and the filter changes during activation, entry fails. Recovery
preserves the external change and accounts for the grant already issued.
If the native timer has been cleared and both the broker's observation and
its durable receipt are lost, recovery cannot establish whether it started.
Older records without the entry marker retain their existing recovery rules. See
[sign-in and unlock enforcement](Screen-Time.md#countdown-and-expiry-enforcement).

The Parent App uses the same recovery method while loading the selected child's
settings. Initial child-selector loading enters the same selection-change
handler as later child changes. Recovery runs only for saved enabled controls
and finishes before settings become editable. Failure reports an error while
leaving management available; recovery changes no grant, account policy or
saved preference. The broker rechecks saved enablement under its transaction lock.

An approved request initializes `DailyLimit` from saved preferences and enables
Malcontent limits if necessary before applying the filter and grant. Unlike the
child request, the kiosk request does not require `parent_control_enabled` to
be true. It does not change that saved toggle. On GNOME, when the saved toggle is on,
the kiosk approval reasserts child-extension activation after verifying the
grant, recovering GNOME's global extension switch if needed. Activation failure
restores the prior extension settings and rolls back the account transaction;
the existing post-termination strict-filter rule still applies. A saved-off
control does not activate the extension.
On [Plasma](Plasma.md#login-manager-and-desktop-pairing), the panel worker
retries independently. Grant recovery also applies this distinction to
older records that requested extension activation. For a signed-out child,
either configured Plasma manager defers panel setup until
sign-in. This offline choice cannot authorize entry.
Both installed request forms nevertheless disable submission when that toggle
is false. This UI guard is narrower than the kiosk D-Bus method's authorization.

The broker admits one request that can prompt at a time. It checks and recovers
current state under the transaction lock, releases the lock while the prompt is
open, and takes it again after approval. Approvals, pauses, saved-time use and
a parent's policy saves and revocations wait up to 30 seconds for another
transaction, so background checks do not refuse them. A parent's change to the
child's limits, app rules or controls can therefore complete while a prompt is
open, and the approval is then refused. So
is an approval whose grant record or live grant changed, except when a status
read settled a timer that expired during the prompt.

After authentication, the broker confirms that the requesting bus name still exists
and revalidates the child, approver, and preferences after authentication,
after the identity-scoped usage query, and immediately before writes. The
broker transaction lock permits only one app-policy save, approval, revocation,
session-entry reconciliation, [soft-app end](Applications.md#soft-app-end) or
saved-time transaction at a time. The 30-second pass waits up to 30 seconds for
it at a soft-app end and otherwise tries again on its next run. Once the
transaction and its cleanup finish, a new request may begin on either request
surface, including for another child at the kiosk. There is no repeat-request
timer or successful-request history. Every new request requires fresh parent
authentication and the full current-state validation.

The [effect-admission boundary](#request-lifetime-and-effect-admission) keeps
lifecycle monitoring active through preflight and snapshots, then admits one
original transaction immediately before its first possible write.

`SetParentControl` holds the same lock through its native snapshots, commit and
rollback, preventing an approval from capturing the temporary time bridge or
writing a grant after disable. A parent's saves and revocations refuse a
non-administrator before waiting for it. Both request-preference methods and
`SetRequestMuted` do not take that lock, so a policy save can write back the
request choices from its own snapshot. The parent serializes its own saves, and
approval checks for stale preferences; other settings writes retain their
existing boundaries.

The broker resolves a child's pending transfer or native conflict under this
lock before admitting ordinary grant and policy mutations for that child. It
uses the same [recovery path](State.md#saved-time-grant-records) at startup and
for work queued by grant status reads. A revisioned request refreshes its
revision after recovery changes the record. After a lost reply, refresh status
before retrying. An open approval or **Pause timer** password prompt does not hold
the lock; another request that can prompt returns `Busy`.

For an approval that leaves no soft-app time, the broker writes and verifies the
complete hard-and-soft filter, terminates matching apps owned by the selected
child, and writes `ActiveExtension` last. Native and Snap processes are pinned
with pidfds and signalled only after all four kernel-reported UIDs match the
child. Snap processes additionally match the kernel-applied
`snap.<instance>.<app>` AppArmor security label rather than the transient
executable path inside a mounted Snap revision. Flatpak instances are
enumerated and killed by instance ID using the child's
UID, primary GID, empty supplementary groups, and runtime directory. Every live
session for that UID is in scope; another user's process is never signalled.
When an approval leaves [soft-app time](Soft-App-Time.md#approvals) on the grant
record, the broker installs the hard-only filter and preserves all open apps,
including already-open hard-blocked apps.

Parent revocation uses the same process-ownership boundary. It restores and
verifies the complete filter, terminates matching apps for the selected child,
and clears `ActiveExtension` last. No active-grant precondition is required:
revocation can reconcile strict policy with a zero or expired grant and leaves
the daily allowance untouched. Reversible failure before termination
restores the complete old account state. Once termination may have changed a
process, that side effect cannot be rolled back; failure instead restores the
old time values, keeps the strict filter active, and reports the failure. A
rollback read-back failure is reported distinctly.
Revocation and a control toggle durably withdraw the grant record and pending
grant effects before changing native policy. During recovery, Revoke remains
available. An interrupted start may leave native time settings that the broker
repairs after the clear using a record that cannot replay the grant. Native
rollback leaves the clear in place. `SetPreferences`, and `SetParentControl` while control stays enabled, refuse
before any write while soft-app time runs on the running fixed grant or
deadline: `Error.SoftAppsGrantRunning` for a fixed grant, and its subtype
`Error.SoftAppsDeadlineRunning` for a deadline, which cannot be paused. Both
would otherwise reinstall the complete filter while soft-app time still allows
soft apps. Once soft-app time has ended they proceed while the grant still
runs, and a paused grant never blocks them. Changing the allowance through
`SetParentControl` while control stays enabled keeps saved time or a deadline
and shifts a running fixed timer by the sampled change in daily balance.
The broker stages the [allowance edit](State.md#saved-time-grant-records) before
writing native policy. It verifies the new daily limit, rechecks the bound
account and the exact, still-running source before admitting the destination
write. The native adapter checks the source tuple and its active interval
again on the resolved account immediately before dispatch. The broker
verifies native effects before saving the preference. If a
preference save has an uncertain outcome, it reads the stored allowance to
determine commit and confirms durability before settling a visible commit.
After commit, record settlement adopts the destination without replaying the
native write. Ordinary reconciliation handles later native changes or expiry.
Before commit, guarded rollback restores the previous native limit when it
still holds the attempted value, and the timer's original endpoint when the
live tuple still matches a destination whose write may have started. A
cleared tuple can also come from another writer. Undo restores access after
a clear only when the broker durably recorded its verification of the write.
The broker consumes that verification before reinstalling the original timer.
An ambiguous clear stays pending while the original grant could still allow
access. Its expiry, Revoke or a control toggle can settle it. A different
live timer is left to reconciliation. The record tracks daily-limit rollback
separately so later recovery of the timer leaves newer daily limits alone.
When restoring an unrestricted account, the broker restores disabled native
limits before restoring a zero allowance. The broker attempts native time
rollback independently of app-policy rollback. Unverified edits withhold
settled balances. Other time-state transitions use the
verified [native transition bridge](Screen-Time.md#screen-time-model).

`HasRunningSoftBlockedApps` is an administrator-only read for an eligible child.
It resolves saved soft-block targets and patterns through the same native,
AppImage, desktop-scope, descendant, Snap and Flatpak discovery as termination,
without signaling or changing policy. Parent queries it when remaining time is
zero and refreshes the result with time status every 30 seconds and after
revocation. A positive result enables Revoke even in a locked child desktop.
`ListRunningSoftBlockedApps` returns the matching saved policy IDs for the
Revoke dialog. The two queries share two worker slots independent of grant
actions and the child countdown. Each request uses a fresh process scan and
shares launcher and runtime discovery across its policies. A child with no
verified processes needs no desktop catalogue. Native scope discovery keeps
desktop file precedence and skips display metadata and Snap resolution.

App-policy save rollback has a different persistence boundary: before termination,
failure restores the old preference record and filter; once termination starts,
failure keeps the requested preferences and strict filter. Session preparation
also keeps strict policy once termination starts. Any pending transfer is resolved
before session preparation evaluates the current grant.
Account read-back and successful fapolicyd compile/reload commands are the current
verification boundary. There is no active-generation acknowledgement in the
production adapter; see [notification recovery](Applications.md#notification-recovery-and-acknowledgement-limit).

### Request lifetime and effect admission

The [specification](../Specification.md#kiosk-request-lifetime) owns cancellation
and once-only completion outcomes. The implementation boundary lives in
[authorization.py](../../broker/oh_no_parent_control/authorization.py) and
[core.py](../../broker/oh_no_parent_control/core.py).
There is no gate-created visit record, controller registration, private agent
generation or form-supplied visit token on the selected request path.

`_session_for_caller()` resolves the system-bus sender's PID through logind
`GetSessionByPID`. Only `NoSessionForPID` permits fallback through
`GetUserByPID` to that user's `Display`. An absent user or empty display permits
a sessionless caller with a bus-registered agent; this existing behavior applies
to both request methods. The original fallback display is subscribed and
rechecked through admission. No later session is adopted, and neither process
start identities nor agent generations are pinned by this implementation.

Authentication success yields a scoped approval while its worker context and
lifecycle subscriptions remain alive. Usage queries, applicable termination
preflight and account snapshots, and account, approver, preferences and grant
revalidation precede the first possible effect. Approval binds the observed
record revision, native grant tuple and replacement terms. Ordinary time
elapsing recalculates the result. A changed source, a newly required lock
confirmation, or an elapsed local midnight shown to the parent requires fresh
consent.
`_PendingAuthorization.admit()` drains queued events, checks the original bus
name, display and session, drains again and claims its single local latch.
Observed departure followed by return cancels the old request. This is worker
ordering, not an atomic transaction with logind: a transition first observed
after admission cannot retract the accepted original transaction.

Before admission, cancellation makes no policy or rollback writes and terminates
no apps. Pending Polkit is cancelled
on its original connection/cancellation ID and the local wait is cancelled;
after authentication, the approval is invalidated locally and late read results
cannot authorize effects. Owned cleanup and subscription disposal finish before
the transaction slot is released. A fresh request needs fresh authentication.

After admission, only the original session, child, duration, action and
soft-app choice may finish under the verified-write, termination and rollback
rules. The broker's own confirmed lock after admission lets the original
operation finish. Admission permits an attempt. After restart the broker
resolves any durable transfer using its verified source and destination. A
later form may read actual time granted to the child and needs fresh
authentication for a new request. Human decision/password time has no machine
deadline. Startup retries and cleanup bounds remain scoped to their operations under
the [lifecycle timing boundary](Lifecycle.md#machine-work-and-human-pauses).

Cancellation, late-result and once-only host checks do not establish installed
or complete customer-journey acceptance. No visit-record or native-receipt
mechanism participates in the current request path.

## Related design

- For grant arithmetic, read [calculations and usage identities](Screen-Time.md#grant-arithmetic-and-usage-identities); for screen-time activation, read [enablement](Screen-Time.md#screen-time-model).
- For termination matching, read [running application identity](Applications.md#running-application-identity); for expired grants at sign-in/unlock, read [session reconciliation](Applications.md#session-entry-reconciliation); for the lock when soft-app time ends, read [soft-app end](Applications.md#soft-app-end).
- For preference fields being written, read [State](State.md).
- For file-log handling, read [Logging and feedback](Logging-and-Feedback.md#logging).
