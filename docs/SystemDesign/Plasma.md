# Plasma desktop support

[System design](../System-Design.md) · [Sign-in rules](../Specification.md#screen-time-setup-and-enforcement) · [Session gate](Screen-Time.md#session-gate) · [Installed qualification](#installed-qualification)

The broker enforces screen time and app limits on both desktops. Plasma
supplies the lock screen and panel. The login manager determines how to
verify a sign-in. The distribution determines how to install the hooks.

| Target | Sign-in and desktop | Package | Status |
| --- | --- | --- | --- |
| [Kubuntu 26.04 LTS](#kubuntu-2604-lts) | SDDM and Plasma Wayland | Ubuntu DEB, shared with GNOME | [Qualified](#kubuntu-qualification-result) on x86_64; not yet marked officially supported |
| [Fedora KDE 44 and 45](#fedora-kde-44-and-45) | Plasma Login Manager and Plasma Wayland | Fedora Workstation RPM for that release | [Qualified](#fedora-kde-qualification-result) on x86_64; not yet marked officially supported |

The [Fedora RPM](../Fedora-Packaging.md) activates each complete desktop
pair without changing the default login manager. Released GNOME installations
retain their upgrade and removal paths. A Fedora upgrade retaining SDDM
cannot admit limited children through SDDM.

[Pairing](#login-manager-and-desktop-pairing) · [Sign-in and return](#admission-and-retained-sessions) · [Unlock](#direct-plasma-unlock) · [Usage and expiry](#usage-expiry-and-recovery) · [Station](#request-station-and-child-panel) · [Panel](#child-panel-and-request-form) · [Installation](#distribution-integration) · [Previews](#development-previews)

## Component boundaries

GNOME and Plasma follow the same product rules. Keep each enforcement
decision in one place. Use the login manager's public interfaces for
sign-in and the desktop's own APIs once the session is running.

| Component | Responsibility |
| --- | --- |
| Broker | Own authorization, allowance and grant arithmetic, saved time, app rules and expiry decisions. Reuse the existing D-Bus methods, stores, AccountsService, Malcontent and fapolicyd. |
| Broker session adapter | Record usage where the desktop needs a recorder. Use the broker's existing deadline pass to request and confirm locks through logind. Use a fixed-purpose helper where an operation requires different credentials. |
| GTK front ends | Share the Parent App and the request form used by the child overlay and the kiosk. |
| Plasma | Integrate native unlock with KScreenLocker and read the child's saved display layout. The panel widget shows time and reminders and opens the shared overlay. |
| Login manager | Bind fresh sign-in and greeter return to the correct session. Route the reserved account to GNOME Kiosk. |
| Packaging | Install dependencies, PAM hooks, service configuration and AppArmor or SELinux policy through the existing DEB or RPM lifecycle. |

### Later Plasma targets

Reuse the existing desktop behavior. A new manager needs a verified
[pairing](#login-manager-and-desktop-pairing) and a way to identify the
destination before it returns control to the child. A new distribution
needs [native setup and removal](#distribution-integration) and explicit
eligibility for limited entry. Qualify both on the installed system.
Plasma minor versions and package formats confer no eligibility.

## Login manager and desktop pairing

Use [one table](../../broker/oh_no_parent_control/desktops.py) for the
[session-limit helper](../../tools/session_limit_check.py), [broker session
lookup and cap cleanup](../../broker/oh_no_parent_control/adapters.py) and
[gate sync](../../tools/session_gate_sync.py). The [PAM module](../../tools/pam_oh_no_parent_control.c)
binds the calling service, helper, account check and PAM message to this
attempt. Its helper supplies desktop policy. Only a manager with its own
installed hooks can admit a limited child.

| Rule | GDM | SDDM | Plasma Login Manager |
| --- | --- | --- | --- |
| Normal PAM service | `gdm-*` except the two services below | `sddm` | `plasmalogin` |
| Greeter service | `gdm-launch-environment` | `sddm-greeter` | `plasmalogin-greeter` |
| Automatic service | `gdm-autologin` | `sddm-autologin` | `plasmalogin-autologin` |
| Limited child's desktop | GNOME Wayland entries | `plasma` on Wayland | `plasma` on Wayland |
| Trusted OS IDs for limited entry | No OS restriction | `ubuntu`, `kubuntu` | `fedora` |
| Fresh session evidence in PAM | Session type | Type and `DESKTOP_SESSION` entry ID | Type and absolute path of the effective entry in `DESKTOP_SESSION` |
| Refusal of another desktop | Gate in the entry's override | Account step by launch command, then root `open_session` | Account step by launch command, then root `open_session` |
| logind `Desktop` | Entry ID, sometimes empty initially | Stock `DesktopNames=KDE` | `KDE` for the stock Plasma entry |
| Remembered choice | Per account in AccountsService, reset when limits turn on and at each limited entry | One choice for the greeter, a refused choice is not saved | Per account, a refused choice is not saved |
| Return to a locked desktop | GNOME unlock through the same services | Greeter activation or KScreenLocker | Greeter activation or KScreenLocker |
| [Pause timer](Broker.md#allowance-pause) sign-out | SIGKILL to the session | SIGTERM to the helper, with Plasma's stop passed on to the graphical session | SIGTERM to the [native helper](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/helper/HelperApp.cpp#L44-L54), with the same setting |

For sign-in use the actual PAM service. For live sessions check
logind's `Service`, `Type` and `Desktop`.
Verify the local session, UID and start time before returning to it.
Neither the default manager nor the child's environment proves this
identity. A mixed installation uses the same rules.
[Trust boundaries](../Threat-Model.md#trust-boundaries)

Check the running system's OS ID before **fresh Plasma sign-in, greeter
return and direct unlock** for a limited child. Stock Kubuntu reports
`ID=ubuntu`. Read the root-owned `/etc/os-release`, accepting the standard
link to `/usr/lib/os-release` and using that vendor file when the local file
is absent. Reject group or world writable files, missing, unreadable,
malformed or ambiguous identities and unknown IDs. Ignore `ID_LIKE`, edition,
release and package format. An ineligible child stays at the greeter or
remains locked even with valid credentials and time. Enforcement continues
on running desktops. GDM, unrestricted accounts and the station remain
outside this OS restriction.

Offline setup and gate sync can identify the configured manager even
when its hooks are missing. This setting never authorizes a live session.
The two Plasma rows share usage, expiry, cap cleanup, locker and panel
behavior. SDDM uses `sddm.service`, greeter account `sddm` and
`/usr/lib/<multiarch>/sddm/sddm-helper`. Plasma Login Manager uses
`plasmalogin.service`, account `plasmalogin` and
`/usr/libexec/plasmalogin-helper`. Each manager needs its own
[final environment script](#shared-plasma-installation) for both limited
child entry and the [shared station route](#shared-station-routing).
A Fedora upgrade retaining SDDM has
neither an eligible Plasma pairing nor an SDDM station route. Preserve
the owner's default manager.

[Kubuntu sign-in testing](../../tests/integration/Environment.md#kubuntu-sign-in-testing) · [SDDM PAM services](https://github.com/sddm/sddm/blob/4fe234b/src/helper/backend/PamBackend.cpp#L220-L226) · [SDDM session environment](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L446-L460) · [SDDM last session](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L498-L508)

- **Automatic sign-in.** Refuse it for limited children on every manager.
  SDDM then shows its greeter. GDM 50 stays on the startup screen as it
  does for any refused automatic sign-in. A GNOME session opened by
  automatic sign-in before upgrade retains its normal enforcement.
  Plasma Login Manager [starts its greeter on failure](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/daemon/Display.cpp#L170-L178).
  Confirm manual entry afterward. Greeter services only observe.
- **Other routes.** Keep the [restrictions](Screen-Time.md#session-gate)
  on alternate desktops, X11, text and SSH. Enabling limits leaves an
  already open alternate desktop alone until sign-out.
- **Shared override directory.** SDDM's default session directories start
  with `/usr/local/share/wayland-sessions`, where the gate sync writes GDM's
  overrides. `plasma` stays out of the global ungated list, or GDM would admit
  it too. SDDM therefore starts the gated copy of the Plasma entry. The gate
  reads the manager from its own logind session, like every other check, and
  refuses a limited child under GDM and rechecks distribution eligibility
  under SDDM. SDDM's `open_session` step checks the selected entry. [SDDM session directories](https://github.com/sddm/sddm/blob/4fe234b/src/common/Configuration.h#L82-L83) · [SDDM entry lookup](https://github.com/sddm/sddm/blob/4fe234b/src/common/Session.cpp#L221-L230)
- **First login after installation.** SDDM remembers the absolute path to
  Plasma. Once the gated copy takes precedence, the old path no longer
  matches and [SDDM defaults to the first visible session](https://github.com/sddm/sddm/blob/4fe234b/src/greeter/SessionModel.cpp#L125-L175).
  Both [Kiosk Script](https://github.com/GNOME/gnome-kiosk/blob/50.0/kiosk-script/wayland-sessions/gnome-kiosk-script-wayland.desktop.in)
  and [Search Appliance](https://github.com/GNOME/gnome-kiosk/blob/50.0/search-app/wayland-sessions/org.gnome.Kiosk.SearchApp.Session.desktop.in)
  sort ahead of Plasma. With SDDM selected and Plasma installed, the gate
  sync sets `NoDisplay=true` on its copies of these two GNOME Kiosk examples.
  This also excludes a previously remembered example from the menu. The
  vendor files and dedicated request station stay intact. When the sync
  deletes a copy, including at removal, the [SDDM adapter](../../broker/oh_no_parent_control/sddm_gate.py)
  points the remembered `Session=` path back to the matching entry in
  `/usr/share/wayland-sessions`, even after a change of login manager.
  Other directories in GDM's search path do not affect that choice. The
  examples, installed through GNOME Kiosk's recommendations, are visible again
  after removal, and the next untouched sign-in still opens Plasma.
- **Runtime cap.** The same row tells the PAM account step and the broker's
  startup cleanup where to clear Malcontent's session runtime cap, so expiry
  locks the desktop with its apps intact.
- **Enforcement and panel activation.** The broker owns the saved toggle, grant
  recovery and transactional changes to enforcement. If required enforcement
  cannot be applied, report failure and use the existing rollback or recovery.
  The GNOME integration owns the extension activation and recovery required
  on its route today. On Plasma, commit the controls even if the widget cannot
  be added on first enablement. Report a panel failure separately through
  diagnostics. With the child signed out, retain the saved choice for the next
  eligible session. Broker startup, sign-in, unlock, grant redemption and
  station approval must all work while the Plasma widget is absent.
  [Broker transactions](Broker.md#authorization-and-grant-transactions) · [Broker readiness](Lifecycle.md#broker-readiness)

## Admission and retained sessions

After native authentication and the required account checks succeed, the
privileged hook binds the authenticated UID to the selected entry or retained
session. Both Plasma managers pass the verified service to the broker's root-only
`EnterDesktopForService` method along with the helper's start time since
boot. A return also carries the session ID and monotonic session start
time. GDM uses `EnterDesktop(uid)`. The hook
owns the session binding and holds input. The broker owns the usable-time
decision, saved-time activation and app-policy reconciliation. Recheck the
session identity, protection, deadline and usable time before releasing
input. An app enforcement failure alone allows sign-in or unlock with
verified usable time. Refuse entry on exhaustion or an unverifiable account,
session or time check. Explain confirmed exhaustion where the greeter or
locker can show it. Administrators, children without limits and the station
keep their own admission rules. [Broker transactions](Broker.md#authorization-and-grant-transactions) · [Session-entry reconciliation](Applications.md#session-entry-reconciliation) · [Screen-time requirements](../Specification.md#screen-time-setup-and-enforcement)

The [shared greeter checks](#shared-greeter-checks) follow the same
sequence for both Plasma managers. A greeter can reactivate
an online session of its own service as soon as authentication and account
checks succeed. A session created through autologin can therefore be left
locked while a second desktop opens. This is why limited children must
sign in manually.

| Stage | Fresh desktop | Return to a retained desktop |
| --- | --- | --- |
| Authentication | Verify helper, parent, arguments and user. Recover interrupted grants and read time only. | Same checks. Neither path starts saved time or closes apps at a password prompt. |
| After native account validation | Require a launch command and proof there was no return target. Check time, then refuse unless the launch command is the effective Plasma entry's full command. Bind the account name and UID on this PAM handle. Replace that proof on every account check. | Require no launch command and the same unique eligible local session before and after selection. Call `EnterDesktopForService` with service, UID, session ID and monotonic start before success reaches the daemon. |
| Before `pam_systemd` opens a user session | Recheck the account and service on this handle, the Wayland entry and its full command. Verify the fresh selection again. Call the same broker method with empty session ID and zero start. | No session hook runs. A stale command plus a candidate must already have been refused without spending saved time. |

Both greeters save the chosen desktop once authentication and account
validation succeed: [SDDM](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp)
for the whole greeter, [Plasma Login Manager](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/frontend/greeter/qml/GreeterState.qml#L164-L224)
per account. The account step therefore refuses a launch command that is
not the effective Plasma entry's, so a refused choice is never saved. The
greeter keeps the password prompt and shows its own failure text. The
session step stays authoritative, because only it sees the selected entry.

[Direct unlock](#direct-plasma-unlock) belongs to KScreenLocker on both
distributions. Credentials stay with PAM and the locker. The child's UID
alone cannot attest authentication.

[SDDM session reuse](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L413-L428) · [SDDM autologin failure](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L271-L282)

### Evidence for a return through SDDM

SDDM keeps the chosen session ID in the daemon. The optional root
`sddm-greeter` session hook runs the session-limit helper with
`--observe-greeter` after logind registers the greeter and before it
starts. On the first greeter after boot, the broker may not yet be running.
The hook requests activation over D-Bus and waits up to 25 seconds for the
reply. The broker snapshots the sessions from every seat, including inactive
and closing SDDM sessions. It then reads the daemon's public
`org.freedesktop.DisplayManager.Seats` property on the same main thread that
chooses the session and starts each sign-in helper. The snapshot applies to
helpers started after that read, regardless of which greeter requested them.
An earlier selection cannot borrow a later greeter's snapshot.

The broker observes logind removals before collecting the snapshot. SDDM
returns only to an online session of its own service. If a session ends
during collection, the broker retries the snapshot up to twice. It excludes
sessions from other services and those already closing at sign-out. A
greeter opened by the station can also observe the station before logout.
With its reserved name, configured UID and local kiosk session verified,
the broker excludes that session and refuses lookups for its name or UID
through this snapshot. For each exclusion only the first removal of the
same logind ID and path is ignored. Any other removal invalidates the snapshot, including
the end of a remote login that began while the greeter waited. A Fedora package
update can do the same, because systemd's update helper briefly logs in to
each account whose user manager is running. A competing
session could have appeared and disappeared before PAM saw it, and logind
can reuse IDs.

After authentication, `verified_return` checks the helper's user and launch mode.
Exactly one possible target must have been observed for the account, it must
remain the only candidate, and its UID, service, session ID, start time and
paired desktop must still match. A broker restart or change of logind or
display manager owner loses the observation. A later greeter can establish
fresh evidence.
For a fresh sign-in, the helper must carry a launch command and the
observation must rule out a retained destination for that child. SDDM can
unlock an earlier selection as soon as the account check succeeds, before
`open_session`. A session SDDM could have chosen that disappears during
authentication therefore invalidates the evidence even if the current session
list is empty. A closing session is no destination for either route. The
account check binds its fresh-session proof to the account name and numeric
UID for the session check on the same PAM handle. A limited child needs a
new greeter observation if the earlier observation has been invalidated.
Ordinary accounts and the station keep their own sign-in routes.
[Sign-in evidence](../../broker/oh_no_parent_control/greeter_return.py) · [SDDM selection and helper start](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L413-L497) · [SDDM desktop manager properties](https://github.com/sddm/sddm/blob/4fe234b/data/interfaces/org.freedesktop.DisplayManager.xml)

After a failed fresh sign-in, the same greeter can pass its previous launch command to
the root helper during a return. A refused desktop choice is such a failure,
for any account that returns from that greeter. A launch command together with an existing
SDDM session leaves the destination uncertain, so the hook refuses the
attempt before starting saved time. The entry hook must run before
`pam_systemd` registers the new session. Its own session then never counts as
existing, and a refusal leaves no session whose removal would invalidate the
greeter's evidence. Retrying on that greeter can give the
same result. Signing in to another account, letting the greeter close, then
choosing **Switch User** opens a fresh greeter if the seat has none.
[E2E case 285](../../tests/e2e/scenarios.json) checks that recovery with the
child's desktop retained, on both Plasma managers.
[SDDM command selection](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L471-L476) · [Greeter selection](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/SeatManager.cpp#L149-L174)

The time-limit reason travels in the PAM conversation. KScreenLocker displays
it on the lock screen. SDDM forwards the reason to its theme
as an information message, but the stock Plasma theme shows only **Login
Failed**. Leave the theme's failure handling intact and add no second
message channel. This is the greeter limitation in
[ONPC-CORE-TIME-008](../Specification.md#screen-time-setup-and-enforcement). [SDDM PAM messages](https://github.com/sddm/sddm/blob/4fe234b/src/helper/backend/PamBackend.cpp#L312-L318) · [SDDM information message](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L519-L537) · [Plasma SDDM theme](https://github.com/KDE/plasma-desktop/blob/v6.6.5/sddm-theme/Main.qml#L513-L516)

On retained entry after soft-app time ends, restore the
effective app blocks and close matching child-owned apps before input returns
on the normal path. The broker reports an app-only failure and retries on
its regular pass while the desktop is open, even if the widget is absent.
Failed or cancelled authentication leaves grants and apps
alone. A production check must account for the gap between rule compilation
and active enforcement. The widget can request earlier reconciliation after
sign-in and unlock with the caller-scoped `PrepareOwnSession`. [Session-entry reconciliation](Applications.md#session-entry-reconciliation) · [Enforcement acknowledgement limit](Applications.md#notification-recovery-and-acknowledgement-limit)

### Shared greeter checks

Both managers use the [same observer](#evidence-for-a-return-through-sddm).
The optional greeter hook checks the greeter service, account and helper.
The broker checks that the parent process owns the display manager on
the system bus. The observation covers every seat and belongs only to
the matching normal service. Its sign-in helper must start strictly after
the `Seats` read. The broker checks this ordering again under the grant
lock so a waiting attempt cannot borrow a replacement observation.
A missing or invalid observation denies limited entry
while leaving administrator recovery available.

Plasma Login Manager [selects an online session of its own service](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/daemon/Seat.cpp#L95-L124)
before starting the [root helper](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/auth/Auth.cpp#L369-L387).
It [activates that selection on authentication success](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/daemon/Display.cpp#L249-L310).
The [helper](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/helper/HelperApp.cpp#L135-L178)
can finish without opening a session. A failed fresh attempt can leave
`--start` on a subsequent return. Neither that argument alone nor a late
list of sessions proves which path the daemon chose.
The daemon [selects the session and starts the helper in one call](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/daemon/Display.cpp#L225-L295)
on the [application thread](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/daemon/DaemonApp.cpp#L36-L51)
that also serves `Seats`. A read cannot fall between the two.

The [broker](../../broker/oh_no_parent_control/service.py)
[root-only interface](../../data/dbus-1/com.puffyslippers.OhNoParentControl1.xml)
exposes `ObserveGreeter`, `GetGreeterReturn` and `VerifyFreshStart`
to the [PAM helper](../../tools/session_limit_check.py). Both managers
use the same evidence and the same entry transaction.

Fedora [supplies the session environment at open](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/helper/backend/PamBackend.cpp#L232-L277).
Its [entry lookup](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/common/Session.cpp#L26-L111)
uses the first matching file. Match the reported path exactly against the
effective trusted entry under `/usr/local/share/wayland-sessions` before
`/usr/share/wayland-sessions`. SDDM supplies the ID for the same lookup.
Keep the no-follow, ownership, mode and regular-file checks. Compare the
full `Exec` with the helper's command, including the gate when present.
Reject a basename match from another directory, a shadowed vendor path,
a mismatched command or an ambiguous selection.

**Retry after an X11 refusal.** SDDM [adds the X display for X11](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L458-L477)
and [merges the next attempt's environment](https://github.com/sddm/sddm/blob/4fe234b/src/auth/Auth.cpp#L308-L310).
On the same greeter, a subsequent Plasma Wayland launch can inherit that
`DISPLAY`, even for another account. KWin can try to use the greeter's
X server and exit. At the station the accessibility bus can inherit that
display before the station starts Xwayland, preventing registration.
After admission, the [session gate](../../tools/session_gate.c) unsets
`DISPLAY` for Wayland sessions with SDDM's `XDG_SEAT_PATH` before starting
either Plasma (`DESKTOP_SESSION=plasma`) or the fixed station session.
The gate identifies the station by UID because PAM has already replaced
the selected desktop name. Environment variables supply no admission evidence.

**PAM integration.** Both distributions use one [common session hook](../../data/pam-configs/oh-no-parent-control-kiosk-only)
with `requisite` control. It checks the station's identity independently
of time policy. For limited Plasma entry, each account attempt clears
the previous proof before native checks can stop the stack. A fresh
sign-in consumes the new proof before calling the broker. The
[time block](../../data/pam-configs/oh-no-parent-control-session-limits)
stops on Malcontent failure, preserves the worker's inner-handle exemption
and replaces the runtime cap on success.
The [shared](../../packaging/distro_pam.py), [Ubuntu](../../packaging/ubuntu_plasma.py)
and [Fedora](../../packaging/fedora_pam.py) verifiers check skip destinations
and placement before `pam_systemd` and any session `pam_env`,
including Ubuntu's noninteractive stack. A refusal must leave no new
logind session whose removal would invalidate a retry.
Verify [Fedora's account ordering](#fedora-account-ordering) separately.
The native PAM module binds the account and passes the service to the
shared helper. Keep desktop policy in Python.

**Time-limit explanation.** The [PAM module](../../tools/pam_oh_no_parent_control.c)
uses `pam_info` on both normal Plasma services for confirmed
exhaustion. The helper reserves a distinct result for this case so
an interpreter startup failure cannot produce that explanation.
Plasma Login Manager 6.8.4 [forwards the information](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/daemon/Display.cpp#L321-L344),
then [reports account refusal as an authentication error](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/helper/backend/PamBackend.cpp#L232-L243).
The [greeter's failure handler](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/frontend/greeter/qml/Main.qml#L369-L390)
then overwrites that message with **Login Failed**. The product's
[Fedora screen](#fedora-refusal-message) keeps the reason on the form. Only
SDDM has a [message exception](../Specification.md#screen-time-setup-and-enforcement).
On both Fedora releases the greeter showed the reason at zero time on fresh
entry and on return to a locked desktop. A PAM trace alone cannot establish
what the child sees, so read the screen again when the greeter changes.

### Direct Plasma unlock

KScreenLocker accepts the result of PAM authentication before refreshing
credentials and never runs the account step. Wrap the original authentication
rules of every service it uses (`kde`, `kde-fingerprint`, `kde-smartcard`,
and from Plasma 6.8 `kde-face` and `kde-u2f`) with the
[locker hooks](../../data/pam-configs/oh-no-parent-control-plasma-locker).
Resolve each service's native rules separately. The package owns the
wrapper and any saved copy. See [Kubuntu's dpkg handling](#kubuntu-2604-lts)
and [Fedora's RPM handling](#native-pam-updates).

A service the system ships no rules for wraps PAM's `other` rules, which PAM
would use for it anyway. If an unwrapped locker reaches common authentication,
that hook refuses limited or unverified accounts. It recognizes the root
worker's inner attempt and leaves wrapped exemptions to the final check.
Keep early successes inside the native PAM substack. Administrators, the
station and confirmed unrestricted accounts keep their native authentication.
Check the exemption again before returning success. A change during a prompt
can require a new attempt. For a limited child the
[PAM module](../../tools/pam_oh_no_parent_control.c) holds the conversation
open while a [root PAM worker](../../tools/plasma_locker_auth.c) runs the
same native authentication and account checks. The worker takes the user
and process from the kernel's credentials for the accepted connection. That
process is the greeter, or from Plasma 6.8 its
[PAM worker](https://invent.kde.org/plasma/kscreenlocker/-/blob/v6.8.4/greeter/pamauthenticator.cpp#L318-L335),
a direct child that the kernel kills when the greeter exits.
Only the two PAM endpoints exchange prompts and replies.

The [session check](../../tools/plasma_locker_check.py) binds that process
to the active locked desktop before authentication, checks it again after
success and calls the broker's root-only
[`EnterLockedDesktop`](Broker.md#authorization-and-grant-transactions).
The worker holds the attempt until the broker replies. Only a confirmed
zero balance sends the existing time-limit explanation through PAM.

The child's answer has no time limit. KScreenLocker starts an attempt when
the lock screen first shows its password box and keeps that box open until
the child answers, which can be hours later or after a suspend. A limit would
refuse that correct password without checking it. The attempt ends when either
process exits or closes the connection. Only the worker's wait for its own
session check is bounded, above the check's own call timeouts: a check that
hangs refuses the attempt instead of holding the lock screen. A reply that
arrives after its worker stopped is refused and never relayed to a new
attempt; KScreenLocker then starts a new one. Each result and each interrupted
attempt is logged for
[diagnostics](Logging-and-Feedback.md#sign-in-and-unlock-results).

The [session adapter](../../broker/oh_no_parent_control/adapters.py) checks
the [native locker](../../broker/oh_no_parent_control/plasma_lock.py)
independently of logind's writable `LockedHint`. It checks the live greeter,
its private connection to its KWin parent, and the graphics device KWin
shares with logind on the same seat. It uses `pidfd_getfd` and
`F_DUPFD_QUERY` to verify that both processes hold the same open file
description. This works on drivers that omit `drm-client-id` and rejects
an independent open of the same card. A user service outside the login scope
needs the matching logind display and no other open login of that child on
the seat. A login that logind reports as closing, or that ends during the
check, is signed out and does not count. Any other failure to read a listed
login leaves the desktop unverified. The device check cannot show
[which login the card was granted through](#fedora-kde-observations).
The private connection is the Wayland socket that
[KWin](https://invent.kde.org/plasma/kwin/-/blob/v6.8.4/src/wayland_server.cpp#L615-L641)
opens before it starts the greeter in the locked state and closes at unlock.
Every Plasma 6 release passes it in the greeter's `WAYLAND_SOCKET`. Plasma 6.8
removed the separate `--ksldfd` channel.
Without this evidence the broker cannot confirm a lock or pause use of an
active desktop. The locker can keep reporting the hint to wake the broker.

The [broker's system-bus rules](../../broker/oh_no_parent_control/plasma_policy.py)
deny the protected UID direct logind unlocks and idle writes. Apply protection
before enabling limits on a retained Plasma desktop, including during a
[station approval](Broker.md#authorization-and-grant-transactions) with the
saved switch off. The broker reconciles the rules during entry, when limits
change, on startup and in the periodic pass. A sign-out during a pass
[restarts its session listing once](Broker.md#allowance-pause).
It checks ownership before
replacement and retries a failed reload. The rules leave reads, lock
requests, native locked-state reports and privileged recovery available.

Both packages provide a root-owned `/run/oh-no-parent-control-plasma` directory
(0755) writable by the broker and include its `limits.conf` with
`ignore_missing="yes"` in the system bus configuration. Preserve it across
broker restarts. Install the [socket](../../data/systemd/oh-no-parent-control-plasma-locker.socket)
and [worker service](../../data/systemd/oh-no-parent-control-plasma-locker@.service)
with the PAM-linked worker and the session check at
`/usr/libexec/oh-no-parent-control-plasma-locker-check`. The worker requires
kernel support for `SO_PEERPIDFD`. Refresh the
[common account stack](../../data/pam-configs/oh-no-parent-control-session-limits)
before activating the hooks. Only the worker's inner PAM handle skips the
duplicate product time checks. Enforce password protection and zero grace
for managed children so the native locker requires authentication on every
return. The broker publishes `system.kdeglobals` in the same runtime
directory, with a read ACL for managed UIDs only. It leaves the system's
`/etc/xdg/kscreenlockerrc` alone.

[KConfig](https://github.com/KDE/kconfig/blob/v6.23.0/src/core/kconfig.cpp#L699-L875)
reads `system.kdeglobals` before `kdeglobals` and then `kscreenlockerrc`.
It searches each layer from the last directory to the first. The first
immutable value wins. A user's immutable global settings could therefore
defeat rules placed only in `kscreenlockerrc`. The broker locks just three
keys in the global `[Daemon]` group, `Lock`, `RequirePassword` and `LockGrace`.
They apply to any KDE application reading those same keys. Each key also
has an [empty locale suffix](https://github.com/KDE/kconfig/blob/v6.23.0/src/core/kconfigini.cpp#L228-L313)
(`[]`) to protect the separate localized value in every language.
KConfig caches global files by path, locale and each file's modification
time in milliseconds. An ACL update alone leaves that time unchanged. The
broker advances it by at least a millisecond when access changes so a live
reload picks up the new rules, including for a second child.

Before requesting a live reload to enforce limits, the
[broker](../../broker/oh_no_parent_control/plasma_lock.py)
verifies that KWin still belongs to the same live desktop. The
[session adapter](../../broker/oh_no_parent_control/adapters.py) reads
the native lock again for that KWin process and verifies the session,
seat and graphics device. If switching to the sign-in screen or back
interrupts verification, the adapter can retry once within the same
deadline. The desktop must stay in the same foreground or background
state during the retry. When enabling limits, the broker uses the
fresh lock state to end any existing grace period.

The broker checks the verified KWin process's own `XDG_CONFIG_DIRS`. The runtime path
must be the final entry and have no earlier lexical equivalent.
[Qt](https://github.com/qt/qtbase/blob/v6.10.2/src/corelib/io/qstandardpaths_unix.cpp#L370-L413)
cleans paths and keeps the first occurrence. The broker collapses repeated
slashes, `.` and `..` without following paths such as `/proc/self/cwd` in
its own process. It also rejects `XDG_CONFIG_HOME` pointing at the policy
directory. A later user script can change the path, but an invalid order
or missing policy directory fails verification.

Broker startup selects the policy adapter from the installed hooks and
restores required protections before registration, independently of the widget.
Check that the broker has loaded the rules before opening admission.
An invalid path prevents a verified reload and blocks admission on return.
Periodic reconciliation reports the failure and retries while the desktop
is running. It does not sign the child out.

### Plasma 6.8 lock screen

The existing checker recognizes the separate `kscreenlocker_worker`
present on [both Fedora guests](#fedora-kde-observations), where the
installed lock and expiry checks passed.
Keep the same kernel peer, greeter parentage, KWin, seat and device
checks before and after authentication. Only the current attempt on the
same locked session may reach `EnterLockedDesktop`.

**Not isolated.** The lock screen is not isolated from the child's
other processes under the stock `ptrace_scope=0`. On 2026-12-31
[system 325](../../tests/integration/system_plasma_session_policy.py)
checked both Fedora KDE guests with SELinux enforcing during a live
password attempt. With default settings the kernel refused those processes
access to the greeter and its worker. It allowed access to both once the
child's own Qt logging settings turned on the
[greeter's debug configuration](https://invent.kde.org/plasma/kscreenlocker/-/blob/v6.8.4/greeter/main.cpp#L60-L63).
The greeter also kept accepting connections where it
[adopts its worker](https://invent.kde.org/plasma/kscreenlocker/-/blob/v6.8.4/greeter/pamauthenticator.cpp#L318-L345)
after the workers had connected. The check measured access only and
attempted no unlock. An ordinary child process is
[in scope](../Threat-Model.md#scope-and-attacker) even when the defect lies
in a native service. The product therefore does not rely on this
isolation. It keeps a child without time out of the desktop when the lock
screen opens without the broker's approval.

**Lock loss at zero.** Each pass keeps the desktops it leaves natively
locked with no usable time. While it waits for the next pass, the broker
checks the [native lock](#direct-plasma-unlock) of those desktops alone,
once a second. A lost lock starts the pass at once. The pass rechecks
identity, limits and time, logs `core.zero-time-unlock`, locks again and
confirms the native lock, retrying within
[15 seconds](#usage-expiry-and-recovery) of the loss. The check ends on
switch, sign-out, restored time or an unreadable session. After a broker
restart or a failed usage read the next pass resumes it. The hint takes no
part, so withholding or repeating it gains nothing. Time that ends while
the desktop is already locked joins the check at the next pass. As at
expiry, the pass reads the child's usable time before it locks. A usage
read that stalls holds the pass, and with it this check and the lock,
until the read's 30-second deadline falls back to the last verified
deadline.

With time left the per-second check does not run. The regular pass finds
the open desktop, up to 30 seconds later behind a stale hint, charges use
from then and reconciles entry policy as after any entry.

On 2027-01-01 system 325 ended a confirmed lock at zero from its
engineering fixture on Fedora KDE 44, Fedora KDE 45 and Kubuntu 26.04.
The confirmed lock returned within 0.4 seconds of a visible loss and
within 1.2 seconds of a loss hidden behind a stale hint. Typed input
never reached the child's work, and restored time reopened the same
desktop. Locking again after every loss is the designed response, as
decided on 2027-01-01. A program that repeats the unlock is locked out
again each time. The broker adds no sign-out, frozen session or other
barrier.

A later run that day on each Fedora KDE guest repeated the access check
with the same result and kept these times. The desktop stayed locked
during the check. With time available the child's password then reopened
the same desktop.

**Compositor restart.** KWin owns the lock screen, and the child can
restart KWin over the session bus. The lock screen ends with it. Running Qt
programs reconnect to the new KWin and GTK programs close. Logind's hint
keeps its value across the restart. With the hint still true,
[the new KWin locks by itself](https://invent.kde.org/plasma/kscreenlocker/-/blob/v6.8.4/ksldapp.cpp)
as it starts. Once the child has cleared the hint, only the check at zero
brings the lock back. Its first request can go out while no KWin is
listening, so the broker
[repeats an unconfirmed request](#usage-expiry-and-recovery).

On 2027-01-01 system 326 restarted KWin twice from the child's account at
zero on Fedora KDE 44, Fedora KDE 45 and Kubuntu 26.04: once under the true
hint and once after the child had cleared it. Each time the compositor
changed, the session stayed the same and the native lock was back within
the check's five-second limit. After the cleared hint the broker logged
the loss and confirmed the new lock by itself. Typed input stayed blocked
until time was restored. The child then used new work in the same session,
because the restart had closed the GTK test window. Probes on a Fedora
KDE 45 guest that day gave the times. Under the true hint the lock
returned 0.5–0.65 seconds after each of nine restarts. After a cleared
hint, four of eight restarts left the desktop without a lock for 6.2–6.6
seconds before the broker repeated its request. With the repeat, ten of
ten relocked in 0.6–1.5 seconds. Many restarts in a row exhaust systemd's
restart limit for the Plasma shell, which leaves the session without its
panels.

Treat logind's [`LockedHint`](https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.login1.html)
as a wake-up only. Writing the hint from the broker cannot guarantee
notification of a later unlock. The user can change it again and a
repeated value need not produce a signal.
Retain [native confirmation, deadlines and retries](#usage-expiry-and-recovery).
The [installed expiry check](../../tests/integration/system_plasma_expiry.py)
passed on both guests with a false locked report from the child, with the
broker stopped across the deadline and across a compositor restart with a
stale hint.

Avoid a system-wide poll or ptrace policy change. A usable desktop at zero
[blocks support](../Threat-Model.md#supported-claims-limitations-and-release-blockers).

## Usage, expiry and recovery

The session adapter uses logind, Malcontent and systemd. Keep usage recording
and expiry handling separate within the existing broker pass. Recording owns
interval writes and idle hints. Expiry uses the verified balance and session
identity to request and confirm a lock. The [pairing table](#login-manager-and-desktop-pairing)
selects both operations for Plasma. GNOME uses its existing recording and
expiry paths. Each session has one recorder.

Charge an active, unlocked desktop even when unattended. Close the
interval on lock, switch away, sign-out, suspend or shutdown. The adapter clears the
session's logind idle hint to expose the open interval. For a completed
interval the usage helper's record mode calls Malcontent's `RecordUsage` as
the child, then the adapter sets the hint again. A failure in between leaves
the arithmetic counting from the recorded end, and the next pass retries. A
signed-out interval keeps its end for the retry and counts until it is
recorded. Counting and expiry treat a session that logind reports as closing
as signed out. The installed expiry check holds such a session after sign-out
and confirms that its compositor exited and the seat was released, so the
child has no usable input. While a desktop is in use the broker holds a logind sleep and
shutdown delay, so suspend and shutdown wait for its record. An unclean stop,
such as power loss, loses the open interval.
The broker's daily arithmetic takes the open stretch from the idle hint and
completed use from Malcontent, and clips and merges intervals per child. Unlike
GNOME, the adapter records only finished intervals, so on its desktops no
record, including one the child sends itself, shortens the open stretch. On
restart or resume, the pass reads the hint and recorded use afresh, so each
interval is charged once. The adapter keeps the hint set on a child's desktop
while limits are off, so enabling them starts a fresh interval; an
administrator's logind idle action would then treat that desktop as idle. A
running grant keeps its original expiry across those transitions. [Usage and grant arithmetic](Screen-Time.md#grant-arithmetic-and-usage-identities) · [Malcontent usage API](https://gitlab.freedesktop.org/pwithnall/malcontent/-/blob/0.14.0/libmalcontent-timer/org.freedesktop.MalcontentTimer1.Child.xml) · [logind session API](https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.login1.html)

At the deadline, recheck usable time and session identity. At zero the
adapter locks the retained desktop, keeps its apps open and leaves other
users' sessions usable. Reuse what the broker does at a soft-app end: the
usable-time deadline joins the pass that already wakes for that end, and the
lock goes through logind and waits for [native confirmation](#direct-plasma-unlock). Logind
hands a lock request only to a lock screen service that is running. The
broker repeats an unconfirmed request once a second within its five-second
wait, so a compositor that was restarting hears the next one. It repeats no
faster and only while no lock is confirmed, because a request that reaches a
lock screen process still starting [ends that process](#fedora-kde-observations). Logind lock,
switch, session, sleep and shutdown signals also wake the pass, which applies
deadlines before its policy sync. A deadline runs only
while the desktop is in use; switching back rechecks it. Confirm the native
lock before recording that input is blocked. Expiry locks and nothing more, as
on GNOME: the session is not frozen and no second barrier is added. A Plasma
lock that ends at zero without approval is
[locked again](#plasma-68-lock-screen). Report an
unconfirmed lock and wake the same pass to retry within 15 seconds of the
original deadline. Recheck the retained session, limits and usable time before
each retry. Ordinary enforcement continues if the window ends without a lock.
Keep the desktop protected at expiry across a helper or broker interruption and
restore monitoring from current session and grant state. While usage reads fail,
keep the last verified daily deadline, including after an unlock, and still check
the current grant. Daily use
pauses during suspend. A running grant keeps its original end time even if
the next read after resume fails. Expiry of a grant alone permits use while
daily time remains. [Soft-app end](Applications.md#soft-app-end)

During orderly shutdown, the running broker asks systemd to start the
[expiry continuation](../../data/systemd/oh-no-parent-control-plasma-expiry.service).
The continuation waits for the broker to release its system bus name, then
uses the same usage and expiry pass for the active Plasma desktops it finds.
It checks the original logind session identity and current limits, uses the
running grant's existing end, and records usage at the confirmed native lock.
The broker stops the continuation when it is ready to resume enforcement.
Package configuration and removal stop it before changing policy or saved data.

When a station approval enables native limits with the saved switch off,
only the running grant supplies time. Check that timer directly at entry
and expiry, even when daily usage cannot be read. Soft-app permission can
end before the grant. Restore the blocks even if the newly admitted desktop
has yet to appear in logind.

The locked desktop keeps running, so the child's session-bus services stay
available to the broker during approval and entry. Release the same validated
session after authentication and the broker entry check. Confirm recovery with
usable input in the retained desktop.

## Request station and child panel

### Plasma station tile

[SDDM](https://github.com/sddm/sddm/blob/4fe234b/src/greeter/UserModel.cpp)
and [Plasma Login Manager](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/frontend/settings/models/usermodel.cpp#L124-L138)
both treat a shadow password marker as requiring a password. Their avatar
lookups can also miss the packaged icon referenced by AccountsService.
Both packages use the [same station tile](../../data/plasma/Login.qml).
The tile shows the packaged artwork in place of the default face. While
selected, it hides Breeze's shared password and **Log In** row with a
[conditional Qt binding](https://doc.qt.io/qt-6/qml-qtqml-binding.html#conditional-bindings).
If the password field's parent is no longer a row layout, the theme keeps
its own controls. Click, Enter or Space submits an empty password through
the theme's normal login action. Remembering or highlighting the station
never starts a session. Ordinary accounts and manual username entry use
the original controls. The station uses native passwordless authentication
and the same account and session checks for either form of entry.

On Kubuntu, [SDDM's theme API](https://github.com/sddm/sddm/wiki/Theming)
loads the tile as an extension of Breeze, Kubuntu or Kubuntu Light's Login.
On Fedora, the [service drop-in](../../data/systemd/user/plasma-login.service.d/oh-no-parent-control.conf)
sets the [Qt import path](https://doc.qt.io/qt-6/qtqml-syntax-imports.html#qml-import-path)
only for `plasma-login.service`. The [module](../../data/plasmalogin/qmldir)
re-exports the installed Breeze components through the `native` link and
puts the tile in place of SessionManagementScreen, the base of the
[built-in login form](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/frontend/greeter/qml/Login.qml).
The tile's own [base](../../data/plasmalogin/base/qmldir) is a
[Fedora-only screen](../../data/plasmalogin/base/Login.qml) that extends the
native one. The vendor greeter retains its login action, session selection
and authentication. The locker and desktop keep their normal imports.

<a id="fedora-refusal-message"></a>

Plasma Login Manager's greeter replaces what a sign-in module said with
**Login Failed** when it refuses an attempt. The
[time-limit reason](#shared-greeter-checks) would show for about two
seconds. The Fedora-only screen listens to the same
[authentication signals](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/frontend/greeter/qml/Main.qml#L369-L390)
and records the messages of an attempt started on its own form. The last
message of a refused attempt is PAM's closing error. The screen keeps the
one before it on the form with a conditional binding. A wrong password
gives only the closing error, so **Login Failed** still shows. The kept
message clears on the next attempt and when the selected account or typed
name changes. It replaces the Caps Lock hint while shown.

The greeter cannot tell which module spoke without matching translated
text, so every module gets the same rule. The product's module sends only
the time-limit reason, and Fedora's stock stack for this greeter has no
fingerprint or security-key prompt. A module an administrator adds would
leave its last message on a refused form in place of **Login Failed**.
The `org.kde.plasma.login` import stays out of the shared tile,
so SDDM keeps its [stock behavior](#evidence-for-a-return-through-sddm).

The RPM relies on Fedora's `/usr/lib64/qt6/qml/org/kde/breeze/components`
module layout. Check module loading in the stock greeter's `--test`
mode when qualifying changes to that layout. The
[Qt delegate chooser](https://doc.qt.io/qt-6/qml-qtqml-models-delegatechooser.html)
requires Qt 6.9 or newer. The login component and user delegate belong to
Breeze. When qualifying a new theme or Plasma release, check that Escape
leaves the station focused, arrowing away restores password entry, and
exiting the station returns to the greeter.

SDDM remembers one session choice for the whole greeter. A child can open the
station with Plasma still selected, including on first use. The
[Wayland gate](../../tools/session_gate.c) starts the shared GNOME Kiosk
session for the reserved account, whichever session is selected. Ordinary
accounts keep their chosen command. The same GNOME Kiosk session starts the
request form and Polkit agent, then returns to the greeter on exit.
[Station admission and confinement](Kiosk-Confinement.md#graphical-session-selection)

Ordinary logout in [SDDM](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Seat.cpp)
and [Plasma Login Manager](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/daemon/Seat.cpp)
starts a new greeter when the station is the last display on its seat.
The [station](../../kiosk/oh_no_parent_control_kiosk/session_logout.py)
leaves that handoff to the manager. Starting another greeter before logout
can prevent the next desktop from taking the display.

When the same manager has another local graphical user session online on
that seat, logout would bring the retained desktop forward. Only then does
the active station request `SwitchToGreeter` before GNOME logout.
Console logins, closing sessions and other seats do not count. For a quick
cancellation, wait until the previous greeter leaves that seat so the
manager cannot reactivate a screen that is about to close.

On Kubuntu, SDDM starts the X11 greeter on another virtual terminal (VT).
Ubuntu's `fix-vt-hang-on-logout.patch` in the
[SDDM packaging](https://launchpad.net/ubuntu/+source/sddm/0.21.0+git20250502.4fe234b-2ubuntu3)
resets the foreground VT when a session exits. If that VT already belongs
to the greeter, Xorg can keep the graphics device when the next desktop
starts. After SDDM starts the greeter, the station asks logind to activate
its own session for logout. Xorg releases the device, SDDM resets the
station's VT and the new greeter remains last in SDDM's display list.
The retained desktop stays locked in the background.

The handoff has a ten-second deadline. Failure is logged and logout still proceeds, so the
station can close even if the manager is unavailable. The next sign-in
requires the usual account selection and credentials. Fedora KDE uses
the same exit path.

### Shared station routing

Both Plasma managers use the Wayland gate to route the station by UID
before starting the chosen desktop. The DEB activates this route for SDDM
and the RPM for Plasma Login Manager. Both managers
use the reserved account, GNOME Kiosk, graphical MATE Polkit agent and
shared form. [GDM keeps its native route](Kiosk-Confinement.md#graphical-session-selection).

Plasma Login Manager has [no configurable session command](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/common/mainconfig.kcfg)
and [remembers the desktop per account](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/frontend/greeter/qml/GreeterState.qml#L164-L224).
With no history it can retain the choice on screen. A station must work
on first use with Plasma selected. Do not edit private greeter state,
replace the vendor Wayland script or install a custom Fedora greeter.

1. **Account visibility.** Plasma Login Manager [filters by UID
   and literal shell suffix](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/frontend/settings/models/usermodel.cpp#L100-L120).
   Where its integration is configured, the package-owned account uses
   `/usr/libexec/oh-no-parent-control-nologin`, a root-owned link to
   `/usr/sbin/nologin`. The link stays out of `/etc/shells` and counts as
   noninteractive in account enumeration and diagnostics. Other installations
   use the native path. [AccountsService provisioning](../../tools/provision.py)
   preserves GDM's selection. [Removal](Package-Removal.md#pam-and-kiosk-ownership)
   restores the native path under quarantine before retiring the link.
2. **Native passwordless authentication.** Both packages delete the
   reserved account's password under the same
   [quarantine and lease](Kiosk-Confinement.md#admission-and-account-integrity).
   Native PAM policy still decides whether to accept an empty password.
   The [station tile](#plasma-station-tile) must open the form in one
   action without a password field or wallet prompt on both greeters.
3. **Wayland choices.** The station appears only as an account. Install its
   [dedicated entry](../../data/wayland-sessions/oh-no-parent-control.desktop)
   in [GDM's greeter directory](Kiosk-Confinement.md#graphical-session-selection)
   outside the shared session directories. Plasma Login Manager
   [lists desktop files without checking NoDisplay](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/frontend/settings/models/sessionmodel.cpp#L191-L227).
   With a Plasma manager selected, [gate sync](../../tools/session_gate_sync.py)
   also wraps GNOME choices so every stock Wayland entry starts
   the gate. It reconciles owned copies at configuration and boot and restores
   GDM's GNOME exemptions when switching back. Plasma stays gated under
   GDM. Only SDDM hides the two kiosk examples.
   [Fedora sorts Plasma first](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/frontend/settings/models/sessionmodel.cpp#L157-L165).
4. **Launch authorization.** The [station checks](Kiosk-Confinement.md#plasma-station-routing)
   bind the root helper's actual request to the account, PAM handle and
   effective Wayland selection. Stale or unwrapped commands fail before
   `pam_systemd`. The station can open diagnostics without the policy broker.
5. **Execution.** The [gate](../../tools/session_gate.c) dispatches the
   station UID before the ordinary time check. It discards all selected
   arguments and starts the fixed GNOME Kiosk session. An uncertain
   identity cannot start a desktop. An ordinary user keeps the selected
   command and existing checks. Leaving Plasma selected works for both
   the station and the next ordinary sign-in.

The distribution's Wayland script runs before the gate on both
[SDDM](https://github.com/sddm/sddm/blob/4fe234b/data/scripts/wayland-session)
and [Plasma Login Manager](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/helper/UserSession.cpp#L40-L64).
The [identity check](../../tools/oh-no-parent-control-login-check) rejects
child-writable startup profiles. The [SSH, TTY, user-manager and Polkit boundaries](Kiosk-Confinement.md#service-and-routing-boundary)
remain in force.

Plasma Login Manager [loads its account list at startup](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/frontend/settings/models/usermodel.cpp#L12-L18).
A running greeter can miss a new station or still display a removed one.
Use the [existing reboot notice](../Specification.md#updates-removal-and-reinstallation)
and check visibility on a fresh greeter. Never restart the display manager
during packaging to refresh the list. Apply the same admission checks to
a typed name and a tile. A stale tile grants no access.

For [station display layout](../../broker/oh_no_parent_control/core.py),
the broker uses the station's single live pairing. Both Plasma
managers read the selected child's KWin layout, even when signed out.
Missing or ambiguous information leaves the current display unchanged.

### Child panel and request form

The [broker worker](../../broker/oh_no_parent_control/plasma_panel.py) reads
committed choices for eligible Plasma sessions. After locating each bus,
it rechecks the account, session and saved choice. It connects as the child to
the live user bus and sends a [fixed script](../../broker/oh_no_parent_control/plasma_panel.js)
to the current shell owner. It keeps one working instance, preferring a
connected display, and waits for a disconnected panel to return. If Plasma
retained a placeholder for a missing plugin, the worker verifies a replacement
on that same panel before removing the placeholder. A new widget
goes just before the clock, or at the end of a panel without one. An existing
widget stays where the child put it. The worker never moves other widgets. A missing shell, panel or plugin is reported and retried outside
the enforcement transaction. [KDE panel scripting](https://develop.kde.org/docs/plasma/scripting/api/)

The [QML applet](../../child/plasma/contents/ui/main.qml) asks its
[session controller](../../child/plasmaPanel.js) for the display once a second.
The controller accepts the shell's requests only while attached to that owner
and exits on removal or loss of the shell. It uses the same installed
[formatter](../../child/indicatorLogic.mjs), [reminder scheduler](../../child/notificationLogic.mjs),
language catalogues and settings as GNOME. The panel is visible only on the active,
unlocked desktop with positive usable time.

The widget shows the logo and then the time, in the same order as GNOME, but
with a native look. Its tint, border, text, fonts, corners and spacing come
from Plasma's [theme](https://develop.kde.org/docs/getting-started/kirigami/style-colors/)
through Kirigami, so it follows the child's color scheme and accent. Only
the logo and the final-minute glow have fixed colors. The glow copies
[GNOME's](../../child/stylesheet.css), and the border stays still while it flashes.
The logo shrinks on a thin panel and sits above the time on a vertical one.
A divider appears on each side that has room for another widget before the
panel's edge. Plasma has no public API for a widget's place in its panel, so
the widget checks its own position in the panel window.

Hovering over the widget shows the GNOME tooltip's text in Plasma's own
tooltip, with an icon for each line in place of its bullet. Plasma shows a
widget's standard tooltip properties only for a compact icon, so the widget uses a
[`ToolTipArea`](https://api.kde.org/qml-org-kde-plasma-core-tooltiparea.html).

The controller decides [when a reminder shows](../../child/plasmaNotifications.js)
and the widget draws it in its own [popup](../../child/plasma/contents/ui/Reminder.qml),
because Plasma's notification service cannot show a countdown bar. The popup
matches the GNOME reminder's [sizes and colors](../../child/stylesheet.css) and
uses the same [frame](../../data/reminder-frame.svg) and action icons, so it stays
light in a dark theme. Its font and tooltips come from Plasma. It is a plain Qt
Quick window, because Plasma's own window types draw the theme's background. The
window sits at the top center of the widget's display through [layer-shell](https://invent.kde.org/plasma/layer-shell-qt).
The widget starts on the primary display's panel, so this matches GNOME's Primary
Display unless the child moves that panel. The overlay layer puts a Critical
reminder above fullscreen apps. Other reminders use the top layer and wait while
a fullscreen window covers that display, even without focus. The popup never
takes the keyboard. It does not follow Plasma's Do Not Disturb setting, since
the lock still comes. The widget confirms each popup it has on screen. Without
a confirmation within five seconds the controller drops the reminder and
records the failure; the countdown and the lock continue.

The controller reads `GetTimeStatus(child_uid, 0)` and `GetOwnSoftAppLockSeconds`
and counts down on the monotonic clock. Grant and session changes, overlay
actions and overlay exit refresh the estimate. Sign-in and unlock also repeat
`PrepareOwnSession` independently of display updates. A failed call keeps the
last time shown and repeats after two seconds. `Error.Busy` is expected while
another transaction runs, so it is not logged as a failure. The [launcher](../../child/plasma/contents/ui/launcher.js)
asks Plasma's task model to run the desktop entry for the [request](../../data/applications/com.puffyslippers.OhNoParentControl.ChildRequest.desktop)
or its [preferences](../../data/applications/com.puffyslippers.OhNoParentControl.ChildPreferences.desktop)
on each click. KIO obtains the [Wayland activation token](https://github.com/KDE/kio/blob/v6.23.0/src/gui/kprocessrunner.cpp#L311-L329).
The GTK application presents its existing window with the new caller's token.
[Time until lock](Screen-Time.md#time-until-lock)

The GTK overlay asks Mutter for the primary monitor and falls back to compositor
placement. With no target output, [KWin uses the window's output](https://github.com/KDE/kwin/blob/v6.6.5/src/xdgshellwindow.cpp#L1720-L1740).
Verify focus and placement in the [installed session](#installed-qualification).
In the station, the broker can read
the selected child's [saved display layout](State.md#persistent-and-derived-state)
while the child is signed out. The [GTK display helper](../../kiosk/oh_no_parent_control_kiosk/display_config.py)
converts [KWin outputs and setups](https://github.com/KDE/kwin/blob/v6.6.5/src/outputconfigurationstore.cpp#L1297-L1511)
into the same layout used for Mutter. It reads each
[form of KWin's saved mode](State.md#persistent-and-derived-state), including
the kernel timings that KWin 6.8.4 saves on Fedora. Both use the same mode selection,
unchanged-screen check and persistent application in GNOME Kiosk.
[Station display requirement](../Specification.md#request-station)

## Distribution integration

A distribution that ships the same desktop and login manager can reuse both
integrations. Use the existing payload map, lifecycle templates and activation
classifier for both package formats. Preserve the active display manager and
install its hooks through supported configuration. Track owned PAM, service
and greeter changes so upgrades can retry and removal preserves administrator
settings. Installation accepts any distribution. Only limited-child Plasma
access checks the running distribution as described in the
[pairing policy](#login-manager-and-desktop-pairing). [Shared packaging](../Fedora-Packaging.md#shared-packaging-authority) · [Lifecycle](Lifecycle.md#startup-sign-in-and-update-lifecycle)

### Shared Plasma installation

The [shared installer](../../packaging/plasma.py) owns generated files,
locker composition, socket checks, environment scripts, bus reload and
removal. [Ubuntu's adapter](../../packaging/ubuntu_plasma.py) supplies dpkg
checksums, service policy, SDDM setup and PAM checks.
[Fedora's adapter](../../packaging/fedora_pam.py) supplies RPM digests,
authselect and Plasma Login Manager checks, SELinux label verification
and [native update handling](#native-pam-updates).

The [payload map](../../Makefile), package file lists and
[activation digests](../../packaging/package_activation.py) cover the
widget and child service, environment scripts, locker executables, socket,
worker and expiry units, broker drop-in, bus include and tmpfiles rule.
They also cover the [setting that ends the whole desktop](Broker.md#allowance-pause)
when Plasma stops.
SDDM settings, theme and `pam-auth-update` profiles belong only in the DEB.

1. **Prepare under the existing lifecycle barriers.** Check the manager's
   native PAM service and the Plasma Wayland entry. Fedora also checks
   its vendor PAM directory. A GNOME-only machine keeps Plasma
   inactive. A mixed machine can configure both routes. Plasma and its
   login manager can also arrive later. The native package trigger then
   calls [`setup_needed`](../../packaging/plasma.py). A usable pair qualifies
   if neither the final environment script nor its receipt exists and no
   configuration is under way. SDDM's theme alone can already be installed.
   If the check succeeds and requests setup, the trigger runs this
   same configuration once, so no reinstallation is needed. A failure has
   the result of a [failed update](Lifecycle.md#startup-sign-in-and-update-lifecycle).
2. **Configure before publishing.** [Configuration and recovery](../../packaging/lifecycle/postinst.in)
   restore PAM and sync session gates while the station is quarantined.
   The installer checks ownership before replacement, prepares runtime
   state, native backups, wrappers, the socket and manager hooks, and
   verifies the system bus reload. Preserve the distribution's `env.sh`
   defaults. Fedora sets its KDE profile when `XDG_CONFIG_DIRS` is unset.
3. **Publish one manager's integration last.** The installer writes the
   [final environment script](../../data/plasma-env/zz-oh-no-parent-control.sh)
   in `/etc/xdg/plasma-workspace/env` as `zz-oh-no-parent-control-sddm.sh`.
   Plasma Login Manager requires `zz-oh-no-parent-control-plasmalogin.sh`.
   The [broker](../../broker/oh_no_parent_control/desktops.py) checks each
   path separately. The [expiry unit](../../data/systemd/oh-no-parent-control-plasma-expiry.service)
   accepts either path and the [preview](../../tools/plasma_preview/prepare.sh)
   uses SDDM's. Verify the result before releasing quarantine. The broker
   must still load protections before admitting a child.
4. **Retire by ownership.** Use the existing [removal transaction](Package-Removal.md#generated-integration-ownership)
   even when Plasma or its manager has already gone. Stop expiry and
   protect admission before withdrawing the hook. Restore native PAM
   before deleting its backups. Retire workers, socket, environment,
   runtime policy and owned overrides. Check all
   common, sign-in, greeter, automatic and locker services, including the
   `other` fallback, for dangling references before erasing the module.
   Preserve foreign changes, keep
   interrupted states retryable and cover abort-remove and purge.

### Kubuntu 26.04 LTS

Kubuntu already maps to the Ubuntu 26.04 DEB build. One DEB serves both
desktops. Kubuntu has its own `official_support` flag in the
[environment registry](../../config/environment.json). It stays off until the
owner enables it, so the Parent App still shows its experimental notice.
Stock Kubuntu reports `ID=ubuntu`, so the [Parent App's experimental notice](../../common/oh_no_parent_control_ui/platform_support.py)
treats Ubuntu with SDDM as its default login manager as Kubuntu.
Stock SDDM and Plasma satisfy `gdm3 | sddm` and
`gnome-shell | plasma-session-wayland`. Reminders need Plasma's layer-shell QML
module, so the DEB asks for `qml6-module-org-kde-layershell | gnome-shell`.
Stock Kubuntu includes it. Malcontent and fapolicyd remain required
for enforcement. The station uses GNOME Kiosk and the GNOME Session binaries
and common files. The DEB uses `pam-auth-update` for common PAM stacks.
GNOME Shell extension recovery belongs to the GNOME desktop
integration. [Build target mapping](../../tools/build_targets.py) · [DEB dependencies](../../debian/control) · [Distro PAM integration](../../packaging/distro_pam.py) · [Kubuntu image manifest](https://cdimage.ubuntu.com/kubuntu/releases/26.04/release/kubuntu-26.04.1-desktop-amd64.manifest)

#### Kubuntu account and password checks

The [SDDM verifier](../../packaging/ubuntu_plasma.py) checks the native
Unix account decision before the managed checks. Ubuntu's optional SSS
profile follows them with `pam_localuser` and then `pam_sss`. A local
child finishes at the first of these. A directory check on its own would
allow a later denial after a retained session had already consumed time.

SDDM can accept a password change without another account check. A
limited child must sign in again after renewal. Unix password success
jumps to `pam_permit` and the [renewal check](../../data/pam-configs/oh-no-parent-control-sddm).
On Unix failure, the [fallback check](../../data/pam-configs/oh-no-parent-control-sddm-fallback)
runs before the SSS module can return early. The verifier checks both
paths and the exact jump generated by `pam-auth-update`.

#### Native locker files on Kubuntu

The [shared installer](../../packaging/plasma.py) references vendor
files in `/usr/lib/pam.d` directly. For a KScreenLocker conffile in
`/etc/pam.d`, it checks the bytes against dpkg's installed checksum and
saves the rules under `/etc/oh-no-parent-control/pam-<service>` before
replacing the service with its wrapper. A [dpkg file trigger](../../debian/triggers)
refreshes existing wrappers after a KScreenLocker update without changing
SDDM. It also watches the SDDM executable, its PAM service and the Plasma
Wayland entry to [configure a pair that arrives later](#shared-plasma-installation).
Checking for the executable keeps a leftover PAM conffile from triggering
setup after SDDM removal. If dpkg keeps an owned wrapper during an upgrade, a matching
`.dpkg-dist` can supply the new rules. When the distribution retires a
conffile the wrapper switches to the current native rules before dropping
the old copy. Local edits block replacement. The
[removal transaction](Package-Removal.md#generated-integration-ownership)
restores each saved service before retiring its copy.

#### Kubuntu desktop defaults

GNOME Kiosk needs the session targets from `gnome-session-common`. Its
profile script also sets `XDG_CONFIG_DIRS` at Plasma sign-in, which prevents
Kubuntu's `env.sh` from adding its desktop defaults. The
[shared installer](#shared-plasma-installation) installs two
[owned scripts](Package-Removal.md#payload-and-reversible-enforcement-cleanup)
in `/etc/xdg/plasma-workspace/env` with the locker hooks.
[Plasma sources them in name order in one shell](https://github.com/KDE/plasma-workspace/blob/v6.6.4/startkde/startplasma.cpp#L295-L333).
The [first script](../../data/plasma-env/00-oh-no-parent-control.sh) clears
only the exact profile value `/etc/xdg/xdg-$DESKTOP_SESSION:/etc/xdg`.
Kubuntu can then supply its own `org.kubuntu.desktop` look and feel.
The [last script](../../data/plasma-env/zz-oh-no-parent-control.sh) removes
earlier copies of the locker directory and puts it last, using `/etc/xdg`
as the default.
Custom search paths and personal theme choices stay in place.
These scripts require [session renewal](Lifecycle.md#package-activation-and-session-renewal).
An existing desktop missing the final directory cannot pass the live locker
check until the user signs out and signs back in. If such a managed desktop
is open when package configuration starts the broker, startup can fail.
Sign the child out before retrying package configuration.

Plasma can index applications while the package manager is still unpacking
the [administrator-only Parent launcher](Broker.md#accounts-and-roles).
After granting the administrator group read access, [package configuration](../../packaging/lifecycle/postinst.in)
updates the modification time of `/usr/share/applications` so
[KService rechecks its cache](https://github.com/KDE/kservice/blob/v6.23.0/src/sycoca/ksycoca.cpp#L578-L608)
in the running session.

#### SDDM configuration

The [Ubuntu integration](../../packaging/ubuntu_plasma.py) installs the
[greeter configuration](../../data/sddm.conf.d/90-oh-no-parent-control.conf)
under `/etc/sddm.conf.d` and the [PAM profile](../../data/pam-configs/oh-no-parent-control-sddm)
through `pam-auth-update`. Verify the effective station account check before
any early local-user success and the session check before `pam_systemd`.
The installer keeps the package-owned account quarantined while changing
routes. It checks the [Ubuntu session script](https://manpages.ubuntu.com/manpages/resolute/man5/sddm.conf.5.html#SessionCommand=~2)
and leaves SDDM's Wayland command in place. The [shared station route](#shared-station-routing)
checks the selected command again on each sign-in. Upgrade and removal
preserve the active login manager and administrator settings.

The same managed drop-in selects the station tile for an available,
unambiguous Breeze variant. Earlier local settings take precedence over
vendor settings. Ubuntu's default theme qualifies when it links to Breeze.
The DEB links to the original theme files and settings so distribution
updates and local wallpaper choices remain in effect. A custom theme
directory, unknown or conflicting themes, a later theme selection or a
selection in `/etc/sddm.conf` keeps the original sign-in UI. Such screens
may require submitting an empty password. Removing the drop-in restores
the original theme selection.

Stock Kubuntu uses a Wayland greeter and ships without an X server. The
SDDM drop-in sets `DisplayServer=x11` so a desktop returning from the greeter
can resume keyboard input. The stock Wayland greeter can try to reuse the
retained session's virtual terminal and leave its keyboard input unavailable.
The shared DEB depends on `xserver-xorg` for the server and input
drivers, even when APT omits recommended packages. The managed child's
desktop and the request station stay on Wayland.
[SDDM Wayland session command](https://github.com/sddm/sddm/blob/4fe234b/data/man/sddm.conf.rst.in#L179-L183) · [SDDM greeter backend](https://github.com/sddm/sddm/blob/4fe234b/data/man/sddm.conf.rst.in#L39-L47)

### Fedora KDE 44 and 45

The [Fedora Workstation RPM](../Fedora-Packaging.md#shared-packaging-authority)
includes Plasma Login Manager integration and Plasma Wayland support.
[Build targets](../../tools/build_targets.py) map both desktops to the
same build per release and architecture. Fedora uses the
[shared installation](#shared-plasma-installation) with its own PAM
ordering, package ownership checks and SELinux labels.

[Pairing](#login-manager-and-desktop-pairing) · [Greeter](#shared-greeter-checks) · [Station](#shared-station-routing) · [Locker](#plasma-68-lock-screen) · [PAM](#fedora-account-ordering) · [SELinux](#selinux-and-the-system-bus) · [Stock systems](#fedora-kde-observations) · [Fedora qualification](#fedora-kde-qualification) · [Result](#fedora-kde-qualification-result)

The [RPM spec](../../rpm/oh-no-parent-control.spec.in) requires
`((gdm and gnome-shell) or (plasma-login-manager and plasma-workspace))`.
Two independent alternatives would admit mismatched halves. It includes
`(layer-shell-qt if plasma-workspace)` for reminders and `acl` for
locker policy. Both guests have the QML module and ACL tools at the
paths the product uses. Both desktops retain GNOME Kiosk, GNOME Session, GJS, MATE
Polkit, Malcontent ≥ 0.14 and the Fedora 45 fapolicyd ≥ 2.0.2 floor.
The [Fedora lifecycle](../Fedora-Packaging.md#fedora-lifecycle) uses the
shared [desktop actions](../../packaging/distro_pam.py) for configuration,
verification, removal preflight, abort and retry. Reconfiguration withdraws
the final script before preparing the profile. A native refresh cannot
reopen entry after an interrupted setup or failed bus reload.

#### Fedora account ordering

The [Fedora PAM helper](../../packaging/fedora_pam.py) prepares the
Plasma rules and installs the normal and greeter service adapters when
the native manager and session are available. It verifies the selected
profile and features before publishing the hook and again at commit.
On both guests `plasmalogin` runs `pam_nologin` then
includes `password-auth`, whose native account rule is `required pam_unix.so`.
A `required` failure can be remembered while PAM keeps executing. Simply
adding a pairing could start saved time on a retained desktop before an
expired account is refused. Moving the call below a `required` line alone
has the same problem. [Linux-PAM control flow](https://github.com/linux-pam/linux-pam/blob/master/libpam/pam_dispatch.c#L200-L274)

The prepared normal service requires native account success before
the managed account decision.

* Use an owned `/etc/pam.d/plasmalogin` adapter for the verified vendor
  service. Delegate authentication and session to the vendor file by
  absolute path. In the account section make `pam_nologin` requisite and
  retain the `password-auth` include. Keep the vendor file intact.
* For `plasmalogin`, the owned authselect profile runs the observed
  `pam_unix` rule before the shared account block. Only success continues.
  Every other result returns immediately, including `PAM_NEW_AUTHTOK_REQD`.
  A second service check skips the original Unix rule only on that route.
  GDM and other services keep the original order. Check the service rules
  before changing the profile and verify the effective rules and enabled
  features after activation and on native service updates. Never replace an
  unfamiliar stack with a copy of the observed `local` rules.
* [Plasma Login Manager accepts a successful password change directly](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/helper/backend/PamHandle.cpp#L65-L75).
  Run the vendor password rules as a substack so their early success
  reaches Kubuntu's `renew` check. After renewal a limited child must sign
  in again with the changed password. Preserve native renewal for others.
* Neither Plasma greeter can complete a renewal itself. Its
  [daemon answers one or two prompts](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/daemon/Display.cpp)
  and a renewal asks three. The attempt stays open, and the greeter ignores
  every later sign-in until a new greeter starts.
* `plasmalogin-autologin` uses `pam_permit` and includes `system-auth` for
  account and session. Enforce refusal in account even if no common
  authentication hook ran. The account decision also runs after the normal
  service's early `pam_selinux_permit` success, so setup does not depend on
  how Fedora writes that rule. Verify the greeter separately. It includes
  neither common stack, so `/etc/pam.d/plasmalogin-greeter` includes the
  vendor rules by path and appends the optional observation after session
  registration.

Preserve administrator overrides and existing profile selection. If the
effective stack cannot enforce this order, report the conflicting route
and keep it closed to limited entry. Preserve ordinary sign-in and the
working GDM installation. Do not force authselect or enable `nullok`.

Fedora runs `pam_selinux.so open` before the session include. A
[domain transition can clear the parent-death signal](https://github.com/torvalds/linux/blob/v6.18/security/selinux/hooks.c#L2497-L2498).
The native module passes the original PAM caller PID from before fork.
The helper checks that PID before and after rearming the signal following
exec, before any broker action. The broker also checks the live caller
and deadline. On both Fedora guests, killing the login helper during the
entry check ended the check across the actual domain transition and spent
no time.

#### Native PAM updates

The [locker rules](#direct-plasma-unlock) cover all five services.
The native fallback `other` denies access on both Fedora guests. The
module checks `wheel` on Fedora and `sudo` on Ubuntu.

The [RPM triggers](../../rpm/oh-no-parent-control.spec.in) match exact
locker, login manager, shared authentication and fallback service names
in both PAM directories. [RPM supplies removed filenames only before
the transaction](https://rpm.org/docs/6.0.x/manual/file_triggers.html).
An empty directory in `/run` carries a matching removal to the final
callbacks. The [Fedora helper](../../packaging/fedora_pam.py) refreshes
only recorded integrations. An ordinary GNOME installation stays unchanged.
The install trigger also matches the Plasma Wayland entry. For a usable
pair with no recorded desktop state it runs the
[full configuration](#shared-plasma-installation) from the installed
lifecycle script instead of a refresh. RPM runs this trigger after every
`%posttrans`, so the product's own update configures first.

Inside the transaction the helper reads the final installed RPM headers
for each path. RPM 6.0 tries to reacquire the enclosing transaction's lock
when the first lookup loads signing keys. The RPM scriptlets mark their
calls so the Fedora PAM helper can preload those keys under the separate
`.keyring.lock` used by newer RPMs. Standalone calls and RPMs that already
define `_keyring_lockpath` use native locking. The helper keeps RPM's header
verification settings and verifies the owner, digest algorithm and digest of native
rules, including the vendor login services and the locker's fallback.
The [shared installer](../../packaging/plasma.py) accepts a current native
file, recorded copy or `.rpmnew` with matching bytes. It checks that the
locker can reach the selected rules and that new files will keep their
permissions. It publishes the readable copy before switching the wrapper.
On retirement it switches
to the verified fallback before dropping the obsolete copy. A saved
`.rpmsave` is removed only while the old or new wrapper receipt still
identifies it. Administrator edits and unrelated saved files stay in place.

Refresh suspends limited sign-in and unlock through Plasma Login Manager
with one atomic write beside its final environment script. The private
`.disabled` file doubles as the ownership record. Any file at that path
closes entry, and only the package's own record can be removed.
The script stays in place so the broker still counts time and locks a running
child session at expiry, even after a restart. The broker rechecks entry
before committing saved time, including during a return or unlock already
in progress. A conflict or interruption leaves entry suspended. DNF then
reports a failed transaction, although RPM has installed the native packages.
A retry can reopen an active manager only after
checking the session, the authselect profile and features, the effective
normal, automatic and greeter rules, and all owned PAM services. Both
activation and refresh require a running locker socket, correct runtime
labels and a successful system bus reload on Fedora.

A refresh cannot enroll a new desktop. If the manager disappears, refresh
withdraws its owned PAM adapters and keeps the locker rules current.
Configuration or removal retires the remaining runtime protections and
the [station's shell link](Package-Removal.md#pam-and-kiosk-ownership)
under quarantine.

Verify the effective PAM path through RPM upgrades and interrupted refresh.
If a native locker reaches common authentication without its wrapper,
the common hook must refuse a limited account. The locker never runs the
account phase itself. Preserve native access for confirmed exempt accounts
and the verified inner worker. A trigger failure alone cannot prevent an
unprotected unlock.

The prepared Fedora profile runs the locker's native authentication in a
PAM substack so an early success still reaches the exemption check after
the prompt. It keeps the effective native rules inside the owned profile,
checks that the locker can read them and verifies the jump past their
originals after selection. Other services continue through the original
rules. The dedicated wrapper still owns the final check when present.

#### SELinux and the system bus

Both guests run the system bus as `system_dbusd_t` and the login helper
as `xdm_t`. Policy queries denied the bus permission to open `var_run_t`
files and allowed `system_dbusd_var_run_t`, the type used under `/run/dbus`.
The predicted file type for creation by `unconfined_service_t` in such a
directory was also `system_dbusd_var_run_t`. The login helper lacked read
access to both types and to shadow. Keep the separately labeled kiosk
lease and keep greeter checks independent of the Plasma runtime files.

The [owned CIL module](../../data/pam-configs/onpc-ssh-accounts.cil)
assigns `system_dbusd_var_run_t` to `/run/oh-no-parent-control-plasma`
and its contents, retaining the SSH and console rules and ownership receipt.
After policy installation the Fedora helper checks the directory and any
existing `limits.conf` and `system.kdeglobals` before relabeling those
paths and verifying the result. The [broker](../../broker/oh_no_parent_control/plasma_policy.py)
checks the labels of open files, including new files before publication.
The directory belongs to `root:root`. Files created by the Fedora broker
inherit its `wheel` group. Only root can write and the locker ACL grants
read access by managed UID. A missing optional include is allowed. An
[unreadable include can fail an entire bus reload](https://github.com/bus1/dbus-broker/blob/v37/src/launch/config.c#L1305-L1321).
Verify actual labels after reboot during installed qualification.

Policy queries predict access for the specified contexts. Verify the real
PAM, broker, worker, child and bus domains with SELinux enforcing. Require
a successful reload and effective per-UID protection on [already open
connections](https://github.com/bus1/dbus-broker/blob/v37/src/bus/listener.c#L127-L146)
as well as new ones. Check privileged recovery, unaffected users, failed
reload and retry, and removal before retiring the label. Never expand
access to arbitrary files under `/run`.

### Parent App and diagnostics

The [Parent App](../../parent/oh_no_parent_control_parent/main.py) names
the [eligible desktop](#login-manager-and-desktop-pairing) beside the
screen-time switch. An unknown manager, missing Plasma hook, suspended
admission or ineligible OS gets an unavailable sign-in message. Plasma
Login Manager may require choosing Plasma once when the account remembers
a desktop used before limits. Only GDM uses the
[saved desktop reset](Screen-Time.md#session-gate): when limits turn on with
GDM configured, even if the child is still using another desktop, and at
each limited GDM entry.

The [platform notice](../../common/oh_no_parent_control_ui/platform_support.py)
uses the configured manager independently of admission and the requesting
desktop. On Fedora, Plasma Login Manager selects the
[KDE family](../../config/environment.json) (`fedora44-kde-x86_64` or
`fedora45-kde-x86_64`). Only GDM selects Workstation. A retained SDDM or
unknown manager gets no official support claim.

[System information](Logging-and-Feedback.md#system-information-and-collection-state)
reports the selected packages and the desktop requesting the export.
[Sign-in results](Logging-and-Feedback.md#sign-in-and-unlock-results)
identify the service that handled each attempt, including earlier attempts
under a different manager.

## Development previews

`tools/preview-child --plasma`, `tools/preview-parent --plasma` and
`tools/preview-kiosk --plasma` show what Kubuntu users see. Each opens a window
on the development desktop from a [container](../../tools/plasma_preview/Containerfile)
with Kubuntu 26.04's own packages and defaults, and leaves the host's desktop,
packages and settings alone. The package list follows Kubuntu's
[release manifest](https://cdimage.ubuntu.com/kubuntu/releases/26.04/release/kubuntu-26.04.1-desktop-amd64.manifest). `./setup.sh` builds the image and
`./setup.sh --preview-only` builds just the image. Both reuse an image that matches the recipe
and the [package dependencies](../../debian/control). A preview never builds it.

| Real | Sample |
| --- | --- |
| KWin, the Plasma shell and panel, KDE's password dialog, fonts, icons and theme | Screen time, reminders and language from a [stand-in broker](../../tools/plasma_preview/broker.py) |
| A logind session on a local seat, Polkit and password checks | The request form's and Parent App's preview data |
| The widget, its controller and the [script that places it](../../broker/oh_no_parent_control/plasma_panel.js) | Grants, which change nothing |

The child preview signs in as Jordan and the Parent App preview as Jamie. Every
account's password is `preview`. The request station runs GNOME Kiosk on Kubuntu
too, so its preview keeps the usual viewer and uses Kubuntu's packages and the
station's MATE password dialog. [Setup links the installed paths](../../tools/plasma_preview/prepare.sh)
to the checkout, mounted read-only. Edits to the child files restart the Plasma
shell. The GTK apps reload themselves. The container has no network and is
removed when its window closes or on Ctrl+C.

Plasma starts through SDDM's own login script and the same two environment
scripts as the DEB. The preview disables automatic locking and cannot
qualify unlock or greeter return. It fills the window of [labwc](../../tools/plasma_preview/labwc/rc.xml),
a small compositor, and follows its size. KWin's own nested window cannot
be moved or resized on GNOME.

The preview needs X11 or Xwayland on the host. It does not show the SDDM
sign-in screen, several monitors or a display's own scale, and it draws with
Mesa even where the host uses a vendor driver. Check those on an
[installed system](#installed-qualification).

## Installed qualification

Start from a clean installation of each target with its native manager.
Reuse the existing broker and GTK behavior checks. Exercise the following
desktop and login-manager boundaries on the installed system. Check that the
Parent App names the admitted desktop and explains required sign-in at the
greeter (`ONPC-CORE-TIME-013`). [Screen-time requirements](../Specification.md#screen-time-setup-and-enforcement) · [Installed validation](../TestAutomation/E2E-Building-Blocks.md#functional-validation)

- Exercise fresh sign-in, direct unlock and return through the greeter at zero
  time and after a real grant, using the enabled authentication factors. At
  zero the Plasma lock screen must explain the time limit. The SDDM greeter
  may show only **Login Failed**. Failed or cancelled authentication must
  leave a saved grant unstarted. If the desktop choice is refused after the
  timer starts, verify the child returns to the greeter. After soft-app time ends, verify the
  blocks take effect and matching apps close before input returns.
  Verify automatic sign-in is refused for a limited child and check
  the [manager's recovery behavior](#login-manager-and-desktop-pairing).
- Check that the native locker still requires authentication immediately
  with conflicting immutable and localized settings in the user's
  `system.kdeglobals`, `kdeglobals` and `kscreenlockerrc`. Check KWin itself.
  [kreadconfig6 with an explicit file](https://github.com/KDE/kconfig/blob/v6.23.0/src/kreadconfig/kreadconfig.cpp#L68-L78)
  skips global settings.
- Let usable time expire with the widget absent. Confirm the lock, the correct
  balance and uninterrupted use by another account. Approve from the station
  through the graphical Polkit prompt and return to the same unsaved draft with
  working input. Exercise lock, switch, suspend and restart accounting under
  the shared time contract.
- Select a fresh station account with the session menu left on Plasma. Verify
  the confined form, the selected child's matching resolution and scale, and
  return to the greeter. Verify refusal of an alternate station desktop and a
  successful ordinary-user sign-in.
- Enable and disable screen-time control in a live Plasma session. Confirm
  the countdown and reminders, one focused overlay on repeated clicks, and
  refreshed time after an approval or close. Re-enable and verify one panel
  instance and the original layout.
- Repeat the core limits with the widget removed by the child, uninstalled and
  crashed while in use. Screen limits, app blocks, soft-app end, requests,
  **Pause timer** and saved time must work in full, since the widget enforces
  nothing (`ONPC-CORE-TIME-003`).
- Verify install, reinstall, applicable upgrades and removal preserve the
  active display manager and administrator settings. On mixed installations
  GDM must admit a limited child only to GNOME and an eligible Plasma
  manager only to Plasma. Test both with the gate overrides in place.
- In installed engineering checks, verify that child-originated unlock, idle
  and locked-state changes cannot override enforcement. Keep internal probes
  and faults separate from [customer acceptance](../TestAutomation/README.md).

On Kubuntu, check that existing and new accounts keep the default theme
or their explicit selection. SDDM must show its greeter after automatic
refusal and accept normal password sign-in. Check GDM's different response
on Ubuntu.

### Kubuntu qualification result

Kubuntu 26.04 LTS x86_64 with SDDM and Plasma Wayland passed these checks on
clean installed systems. Admission, unlock and return, expiry and recovery,
the station, the panel, package lifecycle and limits without the widget
passed with the shared Ubuntu DEB. The [scenario catalogue](../../tests/e2e/scenarios.json)
lists the Kubuntu cases and their requirements. The
[requirement manifest](../../tests/requirements.json) names their test files,
including installed system checks 325–332. Shared-code changes select them from there.

The qualification has these limits:

- The stock SDDM greeter may show only **Login Failed** at zero time, as
  [ONPC-CORE-TIME-008](../Specification.md#screen-time-setup-and-enforcement)
  allows. The Plasma lock screen shows the time-limit explanation.
- GDM automatic sign-in was checked for refusal only.
- Upgrades do not apply, because this is the first Kubuntu release.
- The greeter runs on X11. The child's desktop and the station stay on Wayland.
- Only x86_64 was qualified. Kubuntu 26.10 is not qualified.

### Fedora KDE qualification

Each Fedora release needs these checks before it counts as qualified.
Workstation results cover GNOME. Apply the shared checks above to the
installed RPM with SELinux enforcing.

Keep Fedora's native Wayland greeter. Plasma Login Manager
[can allocate another virtual terminal](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/daemon/Display.cpp#L255-L266)
and [restored keyboard input on both guests](#fedora-kde-observations).
The [password-protected return](../TestAutomation/E2E-Building-Blocks.md#greeter-entry-unlock-and-return-compositions)
passed on both stock systems, and again through expiry and a station
grant on the installed product. Verify the
session identity and type into the same unsaved document with the VM
keyboard. A visible desktop alone cannot establish usable input.

| Boundary | Additional Fedora checks |
| --- | --- |
| Clean and mixed systems | Verify the starting packages and transaction. The RPM adds neither GDM nor GNOME Shell on clean KDE. A Workstation upgrade keeps its manager and desktop. Switch the default on a mixed system and check both pairings again. Add Plasma Login Manager after the product and check that the product configures itself in that transaction. |
| Admission | Confirm actual helper arguments, PAM selection, logind identity and observation ordering. Check manual recovery after automatic refusal, retry after a grant on the same greeter, stale selections and recovery with a new greeter. A refused desktop keeps the password prompt and leaves the remembered choice unchanged. Expired accounts and password renewal leave grants and apps untouched. |
| Messages | The **Login Failed** exception in [ONPC-CORE-TIME-008](../Specification.md#screen-time-setup-and-enforcement) covers only SDDM. The Fedora greeter [keeps the time-limit reason](#fedora-refusal-message) after a zero-time refusal on the account list and the typed-name form. A wrong password still ends with **Login Failed**. The reason also [stays on return through the greeter and shows on the lock screen](#fedora-kde-observations). |
| Station | The desktop menu excludes the station. First use, remembered Plasma or GNOME and typed station entry reach only the confined form. X11, missing hooks or an unverified command give no desktop. Check that ordinary sign-in still works. |
| Desktop | Verify [Plasma 6.8 lock integrity](#plasma-68-lock-screen) and the helper's response to **Pause timer**. Check sign-out, station focus, other users and immediate re-entry. |
| Lifecycle | Check effective bus reload, native locker updates and retirement, local edits, interrupted configuration, retry, erase and purge without related SELinux denials. Native PAM, ordinary unlock and unrelated policy survive. |

### Fedora KDE qualification result

Fedora KDE Plasma Desktop 44 and 45 x86_64 with Plasma Login Manager and
Plasma Wayland passed these checks on installed systems with SELinux
enforcing. Each release used its own Fedora RPM.
Clean installation, admission, unlock and return, the time-limit message,
expiry and recovery, the station, the panel, limits without the widget,
native updates, reinstallation, removal and switching between the two login
managers passed.
By design, the broker locks a desktop without time again each time its
lock ends without approval, including when the child restarts KWin. It
does [not rely](#plasma-68-lock-screen) on the lock screen being isolated
from the child's other processes.
Fedora Workstation kept GDM and GNOME through an upgrade from v2.0. Plasma
Login Manager added later was set up while GDM stayed selected. The
[dated results](#fedora-kde-observations) give the details.

The [scenario catalogue](../../tests/e2e/scenarios.json) lists the Fedora KDE
cases and their requirements. The Plasma cases are shared with Kubuntu. The
round trip between both login managers runs only on Fedora KDE. The
[requirement manifest](../../tests/requirements.json)
names each shared test file once for both Plasma targets and adds the
[native update check](../../tests/integration/system_plasma_native_update.py).
Both Fedora KDE `official_support` flags in the
[environment registry](../../config/environment.json) stay off until the
owner enables them, so the Parent App still shows its experimental notice.

The qualification has these accepted limits:

- The graphics device check does not show
  [which login](#fedora-kde-observations) the card was granted through.
- The broker does not count KWin's
  [emergency screen](#fedora-kde-observations) as locked. The desktop
  stays locked. Recovery from it through a logind unlock was not exercised.
- A wrong password still shows **Login Failed**. A zero-time refusal shows
  the time-limit reason.
- Signing in may take up to 10 seconds off saved time. That is an
  [accepted loss](Approved-Time-States.md#entering-the-desktop-starts-a-one-time-grant-saved).
- Upgrades do not apply on Fedora KDE, because this is its first release.
  Only the Workstation upgrade was checked.
- Only x86_64 was qualified. The guests had Plasma 6.8.4 when
  [first observed](#fedora-kde-observations). Fedora with SDDM is not an
  eligible pairing.

## Fedora KDE observations

On 15 December 2026, VM 71 (Fedora 44) and VM 81 (Fedora 45) ran
the stock login and locker stacks without the product.
Both are x86_64 with `ID=fedora`,
`VARIANT_ID=kde` and SELinux enforcing. Plasma Login Manager, Plasma
Workspace, KWin and KScreenLocker were 6.8.4 (`-1.fc44` and `-2.fc45`).
These are observations, with no minor-version check in the design.

| Observed on both guests | Design consequence |
| --- | --- |
| `display-manager.service` resolves to `plasmalogin.service`. The Wayland greeter ran as `plasmalogin` on `seat0` with service `plasmalogin-greeter`. The daemon exports `org.freedesktop.DisplayManager.Seats`. | Use the public display-manager and logind interfaces. The daemon's [call order](#shared-greeter-checks) settles observation ordering. |
| The fresh session leader was `plasmalogin-helper` with `--start` and the vendor command `/usr/libexec/plasma-dbus-run-session-if-needed /usr/bin/startplasma-wayland`. KWin inherited `DESKTOP_SESSION=/usr/share/wayland-sessions/plasma.desktop`. logind reported `plasmalogin`, `wayland` and `KDE`. | Check the effective entry again after gate sync. Confirm the path at PAM session open. The desktop environment alone cannot establish what PAM saw. |
| On lock, KWin launched `kscreenlocker_greet` with a live `WAYLAND_SOCKET` and no `--ksldfd`. Its children included `kscreenlocker_worker` for `kde` and `kde-fingerprint`. | The [existing locker checks](#direct-plasma-unlock) cover this process layout. The product does [not rely](#plasma-68-lock-screen) on worker isolation. |
| The login and locker PAM files matched across releases. Both use authselect `local` with `with-silent-lastlog` and `with-mdns4`. The login services live under `/usr/lib/pam.d`. | Use one Fedora adapter. Validate the effective includes and controls, including the profile's selected features. |
| `plasma-workspace` owns `/etc/pam.d/kde`, `kde-fingerprint` and `kde-smartcard` as `%config(noreplace)`. Neither guest supplies `kde-face` or `kde-u2f`. | Keep all five locker hooks. Track the owner of the actual PAM files during updates. |
| dbus-broker 37 runs with targeted SELinux policy. The default label for the Plasma runtime directory and files is `var_run_t`. | Check creation, replacement and reload under [enforcing SELinux](#selinux-and-the-system-bus). |

**Account visibility and entry.** A disposable unprivileged account on
each guest used a root-owned shell link ending in `-nologin` that pointed
to `/usr/sbin/nologin`. The running greeter missed the new account. A
fresh one listed it even though AccountsService reported
`SystemAccount=true` and `Saved=false` for the unprovisioned account.
The greeter open during deletion kept the tile until the next greeter
started. With the account password temporarily deleted, entering the
username through **Other…** and submitting a blank password opened a full
Plasma desktop. The shell link permits discovery. Confinement depends on
the [station admission and launch checks](#shared-station-routing).

**Return and input.** On each guest, two lock and switch cycles left
the same locked session online on VT2 while the greeter ran on VT1.
Each empty-password return started a new helper without `--start` and
reactivated the original session with unchanged ID, leader and monotonic
start time. VM keystrokes changed the same unsaved field from `a` to
`ab` and then `abc`. This exercises the normal return path. It cannot
rule out a stale launch command after a failed sign-in.

On 18 December 2026, password sign-in and return on both guests preserved
the same child session, leader and start time. The VM keyboard appended
`b` after `a` in the same unsaved field without refocusing it.
The [focused check](../TestAutomation/E2E-Building-Blocks.md#greeter-entry-unlock-and-return-compositions)
ran with SELinux enforcing and the product absent.

**Lock start.** On 25 December 2026 the installed product ran on both
guests. KScreenLocker 6.8 [reports the lock as active](https://invent.kde.org/plasma/kscreenlocker/-/blob/v6.8.4/ksldapp.cpp)
before its lock screen process runs. Each further lock request signals
that process, which ends it until it has installed its handler. KWin
starts another and shows its own emergency screen after the fourth exit.
On VM 81, four `Lock` calls from the child within 10 ms of a new lock
produced that screen. The session stayed locked and the bus refused every
child unlock and idle call. The [native check](#direct-plasma-unlock)
reported no lock, since no lock screen process was running. The policy
then leaves the child unable to recover alone. KScreenLocker handles a
logind unlock in that state; that recovery was not exercised. The
[installed check](../../tests/integration/system_plasma_session_policy.py)
now waits for the lock screen process before it sends further lock
requests. As decided on 2027-01-01, the broker does not count KWin's
emergency screen as locked and has no special handling for it. The child
stays out of the desktop.

**Refused bus reload.** On 25 December 2026 a malformed file in
`/etc/dbus-1/system.d` made dbus-broker refuse `ReloadConfig` on both
guests and keep its loaded rules. The broker then refused to enable
limits. The saved setting, the native limit, the child's bus access and
the locker ACL stayed as before. Enabling succeeded once the file was
removed. The same installed check found no related SELinux denial.

**Lock and expiry checks.** On 25 December 2026 installed checks 325 and
326 passed on both guests with SELinux enforcing. They covered the bus
rules on open and new connections, immediate authentication despite
conflicting user settings, false locked reports, a broker stop across the
deadline, suspend and usage charged once. Two parts of
[lock integrity](#plasma-68-lock-screen) were left unchecked: same-user
isolation of the lock screen's authentication worker under the stock
`ptrace_scope=0`, and loss of lock after a compositor restart with a stale
hint. The first was checked on 31 December 2026 and 1 January 2027. The
second [passed on 1 January 2027](#plasma-68-lock-screen) on both guests.

**Station checks.** On 26 December 2026 installed check 267 and E2E case
286 passed on both guests. With Plasma or GNOME selected, the tile opened
only the request form by click, Enter and Space. So did the account name
typed through **Other…** with Plasma selected. The form matched the child's
screen layout. With Xfce selected the greeter showed **Login Failed**
and opened no session. A cancelled approval changed nothing. A real
20-minute approval reached the right child, and the parent returned to
the same desktop. Check 267 refused every wrong, missing or stale launch
request, with and without the broker, and found the Breeze import only in
the greeter. Escape also blanks this greeter, and the next key only wakes it.

**Sign-in and unlock checks.** On 26 December 2026 E2E cases 282–285 and
installed checks 324 and 329 passed on both guests. At zero time the right
password was refused on fresh sign-in, on return through the greeter and
on the lock screen, each with the time-limit reason. After an approval the
child signed in, and unlocked to the same work. GNOME and Xfce were
refused on the password form, and Plasma chosen there then opened.
Automatic sign-in was refused with time left. A wrong password, a
cancelled entry, a refused desktop and a stale launch command left saved
time unused. The next accepted entry started it once. After the stale
command a new greeter returned the child to the same work. The exported
sign-in records named `plasmalogin` and `kde` as the actual services.

**Recovery checks.** On 26 December 2026 E2E cases 120, 122, 124, 125, 287
and 288 and installed checks 330 and 331 passed on both guests. With the panels
removed, the desktop locked itself when a real approval ran out and
refused the right password at zero. After a new approval the child
returned to the same session, and the next key landed at the same place in
the unsaved draft. Saved time, daily time while the child was away, reboot,
idle, sleep and wake kept the expected balances and work. A changed station
route was refused and then recovered. Pausing daily time from the station
ended only the child's desktop, and the child could sign in again at once.

Two native behaviors appeared during these checks:

* On return to a locked desktop, the lock screen sometimes ignored the
  first key although its password box had focus. The next key showed it.
* When the login helper was killed on Fedora 44, the replacement greeter
  sometimes stayed black until the login manager was restarted.

**Closing login.** On 27 December 2026 on VM 81 with systemd 262.2,
`pam_oo7` started `oo7-daemon-login` in the child's login at sign-in. It
exited 120 seconds later with no daemon connected. A child who signed out
after 24 seconds left that login closing for another 97 seconds and signed
in again beside it. A parent turned on limits 45 seconds after the
sign-out. The [session check](#direct-plasma-unlock) passed with the first
login still listed.

That check shows that logind granted a card on the seat, not through which
login. logind lets an account
[take control](https://github.com/systemd/systemd/blob/v262/src/login/logind-session-dbus.c#L381-L409)
of any of its own logins that has no controller, a closing one included,
and take the seat's card through it. A second packaged KWin holding such a
card would pass the check. It could run in the user manager beside a
closing login, or inside the selected login's scope beside any second
login. This was not exercised. It needs a deliberate setup and two logins
of the same child at once. As decided on 2027-01-01, this is an accepted
limit and the product adds no further check.

**Widget checks.** On 27 December 2026 E2E cases 289, 333 and 334 and
installed check 332 had passed on both guests. The countdown followed
Parent's changes, and repeated clicks kept one request form. With the widget
files hidden, live app blocks, a real approval, the lock at the end of game
time, pause and saved time still worked. With the child's Plasma shell
stopped, the desktop locked at the original deadline and refused the right
password at zero. A new approval returned the child to the same work, and the
restarted shell showed one countdown that agreed with Parent. In two runs of
case 333 the saved grant read two seconds less after the next sign-in. The
[accepted loss](Approved-Time-States.md#entering-the-desktop-starts-a-one-time-grant-saved)
is up to 10 seconds.

**Update and removal checks.** On 28 December 2026 installed checks 4, 6 and
333 passed on both guests with SELinux enforcing. An interrupted setup kept
the station closed until a retry finished it. Signed updates of
`plasma-workspace` replaced and dropped locker rules without losing
protection. After a local edit, an interrupted refresh or an interrupted
setup, the greeter refused the child's right password until recovery, and the
parent's lock-screen password kept working. Reinstalling with the station open
closed it and kept both locked desktops, the saved choices and the exact
paused balance. Removal and purge restored the current native rules, the
authselect selection and the SELinux labels. The station's tile opened nothing
in the greeter still running and was gone after the reboot. The child then
signed in to the remembered Plasma desktop and unlocked it.

**Mixed desktop checks.** On 28 December 2026 E2E case 335 passed on both
guests with GNOME, Xfce and GDM installed. Under Plasma Login Manager a GNOME
desktop opened before limits stayed until the child signed out. GNOME, Sway
installed later and Xfce were then refused without changing the remembered
GNOME, and Plasma opened. The station opened only its form with GNOME chosen
or remembered. After GDM was selected and the guest restarted, GNOME ran
without the product's gate. Plasma returned the child to the account list with
GNOME saved, and the next sign-in opened GNOME without the menu. GDM listed
the station session once. With Plasma Login Manager restored, its guidance,
refusals and station tile returned.

Two native behaviors matter for later checks:

* An account with no remembered desktop gets the previous account's choice on
  Plasma Login Manager's password form.
* After the child signed out of GNOME there, `ksecretd` from the login's PAM
  step kept that login closing for minutes on both guests.

The stock guests in the first observations also had GDM, GNOME Shell and
GNOME Classic installed. The [fixture inventory](../../tests/integration/guest_test_dependencies.py)
required `gnome-classic-session` on all Fedora guests at the time.
The [qualification result](#fedora-kde-qualification-result) lists the
accepted limits.
