# Plasma desktop support

[System design overview](../System-Design.md)

**Kubuntu 26.04 LTS is the first Plasma target.** The shared Ubuntu DEB
includes SDDM and Plasma Wayland support alongside GDM and GNOME Wayland.
The [specification](../Specification.md#screen-time-setup-and-enforcement)
defines the sign-in restrictions. The Kubuntu probes exercised individual
mechanisms. [Installed qualification](#installed-qualification) is pending.
Fedora Plasma remains disabled. [Session gate](Screen-Time.md#session-gate) · [Kubuntu feasibility evidence](#kubuntu-feasibility-evidence)

## Component boundaries

Both desktops follow the same product rules, including sign-in restrictions.
Use the existing broker to enforce them and the pairing table to identify
the sign-in route. Keep calls to public desktop and login-manager APIs in
their native integrations, and distribution-specific setup in packaging.
Extract shared code when it removes duplication or
keeps an enforcement decision in one place. Scope refactoring to the routes
Kubuntu needs and the GNOME behavior they already share.

| Component | Responsibility |
| --- | --- |
| Broker | Own authorization, allowance and grant arithmetic, saved time, app rules and expiry decisions. Reuse the existing D-Bus methods, stores, AccountsService, Malcontent and fapolicyd. |
| Broker session adapter | Record usage where the desktop needs a recorder. Use the broker's existing deadline pass to request and confirm locks through logind. Use a fixed-purpose helper where an operation requires different credentials. |
| GTK front ends | Share the Parent App and the request form used by the child overlay and the kiosk. |
| Plasma | Integrate native unlock with KScreenLocker and read the child's saved display layout. The panel widget shows time and reminders and opens the shared overlay. |
| SDDM | Bind fresh sign-in and greeter return to the correct session. Route the reserved account to GNOME Kiosk. |
| Packaging | Install dependencies, PAM hooks, service configuration and AppArmor or SELinux policy through the existing DEB or RPM lifecycle. |

## Login manager and desktop pairing

Admit a limited child only through a login manager and a desktop that have a
working integration together. The first new pairing is **SDDM with Plasma
Wayland**. Every check reads the manager from the route it is deciding: the
PAM service at sign-in, and logind's `Service` for a live session. A package
installed on disk, the configured display manager and a desktop name supplied
by the child establish nothing. A computer with both managers or both
desktops installed therefore needs no rule of its own. Bind a fresh sign-in to
the manager's effective system-owned session entry and type. For a retained
desktop, verify the local logind session, its UID and its start time.
[Session gate](Screen-Time.md#session-gate) · [Trust boundaries](../Threat-Model.md#trust-boundaries)

One table in the shared desktop module holds a row per login manager. The
session-limit helper, the broker's session lookup and runtime-cap cleanup, and
the gate sync ask it. The native PAM module takes its answer from the helper
it already runs, so C keeps no second list. It names SDDM's sign-in service
only to bind that attempt to its helper, account check and PAM message. A row
takes effect only where the package has installed that manager's hooks.
The SDDM hook executable activates its integration after PAM configuration.
The row separately limits **Plasma access for children with limits** to
`ID=ubuntu` (including stock Kubuntu) and `ID=kubuntu`. Read the running
system's root-owned `/etc/os-release`, accepting the standard link to
`/usr/lib/os-release` and using that vendor file when the local file is
absent. Reject group or world writable files, missing, unreadable, malformed
or ambiguous identities and unknown IDs. Neither `ID_LIKE` nor the package
format nor the presence of hooks qualifies a system.

Check before fresh entry, return through SDDM and direct unlock. An ineligible
child stays at the greeter or remains locked even with valid credentials and
time. The rule does not stop accounting, expiry locks or other enforcement
on running sessions. GDM, unrestricted accounts and the request station are
outside this distribution restriction. [PAM module](../../tools/pam_oh_no_parent_control.c) · [Session-limit helper](../../tools/session_limit_check.py) · [Desktop IDs](../../broker/oh_no_parent_control/desktops.py) · [Broker session lookup and cap cleanup](../../broker/oh_no_parent_control/adapters.py) · [Gate sync](../../tools/session_gate_sync.py)

| Rule | GDM, shipping | SDDM, Kubuntu |
| --- | --- | --- |
| Sign-in services | `gdm-*`, without the greeter's `gdm-launch-environment` and without `gdm-autologin` | `sddm`, without the greeter's `sddm-greeter` and without `sddm-autologin` |
| Desktops for a limited child | The GNOME Wayland entries | `plasma` on Wayland |
| What PAM learns at a fresh sign-in | The session type | The entry in `DESKTOP_SESSION` and the session type |
| Where another desktop is refused | The gate in the entry's override | The root `open_session` step |
| logind `Desktop` of the session | The entry id, at times empty at first | The entry's `DesktopNames`, which is `KDE` for the stock Plasma entry |
| Remembered desktop | Saved per account in AccountsService and reset when limits turn on | One last-used entry for the whole greeter, so nothing to reset per child |
| Return to a locked desktop | GNOME's unlock, through the same services | The greeter unlocks and activates the session through logind, or KScreenLocker authenticates through `kde` |
| [Ending the desktop](Broker.md#allowance-pause) for **Pause timer** | SIGKILL to the whole session | SIGTERM to SDDM's helper |

These rows are the only differences between the two managers, and each
follows from how the manager works. The SDDM column comes from the probed
SDDM source and the autologin probe. Confirm logind's `Service`, `Type` and
`Desktop` on the installed system after native password sign-in. [Kubuntu sign-in testing](../../tests/integration/Environment.md#kubuntu-sign-in-testing) · [SDDM PAM services](https://github.com/sddm/sddm/blob/4fe234b/src/helper/backend/PamBackend.cpp#L220-L226) · [SDDM session environment](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L446-L460) · [SDDM last session](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L498-L508)

- **Automatic sign-in.** PAM refuses both `sddm-autologin` and
  `gdm-autologin` for a limited child. SDDM then shows its greeter. GDM 50
  shows none and stays on the startup screen, as it does for any refused
  automatic sign-in without the product. A GNOME session opened by automatic sign-in before upgrade
  retains its normal enforcement. [Return through SDDM](#admission-and-retained-sessions)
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
  vendor files, SDDM state and dedicated request station stay intact.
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
session. SDDM passes the verified service to the broker's root-only
`EnterDesktopForService` method. A return also carries the session ID and
monotonic start time. GDM uses `EnterDesktop(uid)`. The hook
owns the session binding and holds input. The broker owns the usable-time
decision, saved-time activation and app-policy reconciliation. Recheck the
session identity and time before releasing input. An app enforcement failure
alone allows sign-in or unlock with verified usable time. Refuse limited-child
entry on exhaustion or an unverifiable account, session or time check, and explain confirmed
exhaustion where the greeter or locker can show it. Administrators, children
without limits and the station keep their own admission rules. [Broker transactions](Broker.md#authorization-and-grant-transactions) · [Session-entry reconciliation](Applications.md#session-entry-reconciliation) · [Screen-time requirements](../Specification.md#screen-time-setup-and-enforcement)

The two SDDM routes belong to the login manager integration. The
KScreenLocker route belongs to the Plasma integration and serves every Plasma
target.

| Route | Binding |
| --- | --- |
| Fresh SDDM session | In `account`, verify that SDDM selected a fresh session and check the time without starting a grant. In root `open_session`, bind the entry and Wayland type from PAM to the command in the effective system-owned Plasma entry, including its gated override. Enter through the broker before the desktop command runs. |
| Return through SDDM | Gate in the root authentication/account flow before SDDM unlocks and activates the retained session. This route skips `open_session`. Use the retained session's verified identity. Qualify the effective PAM stack so success and early-return paths reach the check after required authentication and account validation. SDDM reuses only an online session whose logind service is `sddm`. A child signed in by autologin would get a second desktop on return, with the first left locked. Automatic sign-in is therefore refused for a limited child on every login manager. SDDM then shows the greeter and the child signs in there. |
| Direct KScreenLocker unlock | Bind successful native authentication to the retained session through a privileged path. The child's UID alone cannot attest authentication. Credentials stay within PAM and the native locker. Qualify every enabled authentication path, including fingerprint or smart card where configured. |

[SDDM session reuse](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L413-L428) · [SDDM autologin failure](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L271-L282)

### Evidence for a return through SDDM

SDDM keeps the chosen session ID in the daemon. The optional root
`sddm-greeter` session hook runs the session-limit helper with
`--observe-sddm-greeter` after logind registers the greeter and before it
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
sessions from other services and those already closing at sign-out. It
ignores the first removal of each excluded ID because that session could
never be selected. Any other removal invalidates the snapshot, including
the end of a remote login that began while the greeter waited. A competing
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
[Sign-in evidence](../../broker/oh_no_parent_control/sddm_return.py) · [SDDM selection and helper start](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L413-L497) · [SDDM desktop manager properties](https://github.com/sddm/sddm/blob/4fe234b/data/interfaces/org.freedesktop.DisplayManager.xml)

After a failed fresh sign-in, the same greeter can pass its previous launch command to
the root helper during a return. A launch command together with an existing
SDDM session leaves the destination uncertain, so the hook refuses the
attempt before starting saved time. The entry hook must run before
`pam_systemd` registers the new session. Its own session then never counts as
existing, and a refusal leaves no session whose removal would invalidate the
greeter's evidence. Retrying on that greeter can give the
same result. Signing in to another account, letting the greeter close, then
choosing **Switch User** opens a fresh greeter if the seat has none. Qualify
that recovery with the child's desktop retained during installed testing.
[SDDM command selection](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L471-L476) · [Greeter selection](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/SeatManager.cpp#L149-L174)

The time-limit reason already travels in the PAM conversation, the supported
way to show text at a greeter or locker, and needs no product change.
KScreenLocker displayed it in the probe. SDDM forwards such text to its theme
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

### Direct Plasma unlock

KScreenLocker accepts the result of PAM authentication before refreshing
credentials and never runs the account step. Wrap the original authentication
rules of every service it uses (`kde`, `kde-fingerprint`, `kde-smartcard`,
and from Plasma 6.8 `kde-face` and `kde-u2f`) with the
[locker hooks](../../data/pam-configs/oh-no-parent-control-plasma-locker).
The [Ubuntu installer](../../packaging/ubuntu_plasma.py) selects the native
rules for each service separately. It references vendor files in
`/usr/lib/pam.d` directly. For a KScreenLocker conffile in `/etc/pam.d`, it
checks the bytes against dpkg's installed checksum and saves the rules under
`/etc/oh-no-parent-control/pam-<service>` before replacing the service with
its wrapper. A [dpkg file trigger](../../debian/triggers) refreshes existing
wrappers after a KScreenLocker update without changing SDDM. If dpkg keeps an
owned wrapper during an upgrade, a matching `.dpkg-dist` can supply the new
rules. When the distribution retires a conffile the wrapper switches to the
current native rules before dropping the old copy. Local edits block replacement.
The [removal transaction](Package-Removal.md#generated-integration-ownership)
restores each saved service before retiring its copy.

A service the system ships no rules for wraps PAM's `other` rules, which PAM
would use for it anyway. An unwrapped service would reach only the common
authentication hook, which leaves the time check to the account step.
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

No target release ships Plasma 6.8 yet. Before supporting it, confirm on a 6.8
guest that neither of two upstream changes lets a child unlock without these
hooks. Its greeter and PAM worker become traceable when the account enables
their debug logging
([greeter](https://invent.kde.org/plasma/kscreenlocker/-/blob/v6.8.4/greeter/main.cpp#L61)),
which matters where Yama's ptrace scope is 0, as on Fedora. The greeter also
takes the PAM result from any later connection to its private D-Bus server
([connection](https://invent.kde.org/plasma/kscreenlocker/-/blob/v6.8.4/greeter/pamauthenticator.cpp#L337-L345)).

The [session adapter](../../broker/oh_no_parent_control/adapters.py) checks
the [native locker](../../broker/oh_no_parent_control/plasma_lock.py)
independently of logind's writable `LockedHint`. It checks the live greeter,
its private connection to its KWin parent, and the graphics device KWin
shares with logind on the same seat. It uses `pidfd_getfd` and
`F_DUPFD_QUERY` to verify that both processes hold the same open file
description. This works on drivers that omit `drm-client-id` and rejects
an independent open of the same card. A user service outside the login scope
needs an unambiguous login on that seat and the matching logind display.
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
change, on startup and in the periodic pass. It checks ownership before
replacement and retries a failed reload. The rules leave reads, lock
requests, native locked-state reports and privileged recovery available.

The DEB provides a root-owned `/run/oh-no-parent-control-plasma` directory
(0755) writable by the broker and includes its `limits.conf` with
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
checks the verified KWin process's own `XDG_CONFIG_DIRS`. The runtime path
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
as signed out; installed qualification must confirm that such a session leaves
the child no usable input. While a desktop is in use the broker holds a logind sleep and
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
lock goes through logind and waits for [native confirmation](#direct-plasma-unlock). Logind lock,
switch, session, sleep and shutdown signals also wake the pass, which applies
deadlines before its policy sync. A deadline runs only
while the desktop is in use; switching back rechecks it. Confirm the native
lock before recording that input is blocked. Expiry locks and nothing more, as
on GNOME: the session is not frozen and no second barrier is added. Report an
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

The [SDDM station tile](../../data/sddm/Login.qml) extends the installed
Breeze, Kubuntu or Kubuntu Light login component. SDDM's
[user model](https://github.com/sddm/sddm/blob/4fe234b/src/greeter/UserModel.cpp)
uses fixed avatar paths and treats a shadowed password as required.
The tile shows the packaged artwork in place of the default face. While
selected, it hides Breeze's shared password and **Log In** row with a
[conditional Qt binding](https://doc.qt.io/qt-6/qml-qtqml-binding.html#conditional-bindings).
If the password field's parent is no longer a row layout, the theme keeps
its own controls. Click, Enter or Space submits an empty password through
the theme's normal login action. Remembering or highlighting the station
never starts a session. Ordinary accounts and manual username entry use
the original controls. The station password stays locked and the existing
PAM checks still apply.

[SDDM's theme API](https://github.com/sddm/sddm/wiki/Theming) provides
the user model and login request. The
[Qt delegate chooser](https://doc.qt.io/qt-6/qml-qtqml-models-delegatechooser.html)
requires Qt 6.9 or newer. The login component and user delegate belong to
Breeze. When qualifying a new theme or Plasma release, check that Escape
leaves the station focused, arrowing away restores password entry, and
exiting the station returns to the greeter.

SDDM remembers one session choice for the whole greeter. A child can open the
station with Plasma still selected, including on first use. The
[Wayland session hook](../../tools/sddm_session.c) sends the reserved account
directly to the shared [kiosk entry](../../tools/kiosk_entry.c). Ordinary
accounts keep their chosen command. The same GNOME Kiosk session starts the
request form and Polkit agent, then returns to the greeter on exit.
[Station admission and confinement](Kiosk-Confinement.md#graphical-session-selection)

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
into the same layout used for Mutter. Both use the same mode selection,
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

### Kubuntu 26.04 LTS

Kubuntu already maps to the Ubuntu 26.04 DEB build. One DEB serves both
desktops. Kubuntu has its own `official_support` flag. Stock Kubuntu reports
`ID=ubuntu`, so the [Parent App's experimental notice](../../common/oh_no_parent_control_ui/platform_support.py)
treats Ubuntu with SDDM as its default login manager as Kubuntu.
Stock SDDM and Plasma satisfy `gdm3 | sddm` and
`gnome-shell | plasma-session-wayland`. Reminders need Plasma's layer-shell QML
module, so the DEB asks for `qml6-module-org-kde-layershell | gnome-shell`.
Stock Kubuntu includes it. Malcontent and fapolicyd remain required
for enforcement. The station uses GNOME Kiosk and the GNOME Session binaries
and common files. The DEB uses `pam-auth-update` for common PAM stacks.
GNOME Shell extension recovery belongs to the GNOME desktop
integration. [Build target mapping](../../tools/build_targets.py) · [DEB dependencies](../../debian/control) · [Distro PAM integration](../../packaging/distro_pam.py) · [Kubuntu image manifest](https://cdimage.ubuntu.com/kubuntu/releases/26.04/release/kubuntu-26.04.1-desktop-amd64.manifest)

GNOME Kiosk needs the session targets from `gnome-session-common`. Its
profile script also sets `XDG_CONFIG_DIRS` at Plasma sign-in, which prevents
Kubuntu's `env.sh` from adding its desktop defaults. The Ubuntu integration
installs two [owned scripts](Package-Removal.md#payload-and-reversible-enforcement-cleanup)
in `/etc/xdg/plasma-workspace/env` with the locker hooks.
[Plasma sources them in name order in one shell](https://github.com/KDE/plasma-workspace/blob/v6.6.4/startkde/startplasma.cpp#L295-L333).
The [first script](../../data/plasma-env/00-oh-no-parent-control.sh) clears
only the exact profile value `/etc/xdg/xdg-$DESKTOP_SESSION:/etc/xdg`.
Kubuntu can then supply its own `org.kubuntu.desktop` look and feel.
The [last script](../../data/plasma-env/zz-oh-no-parent-control.sh) appends
the locker directory to the resulting path, using `/etc/xdg` as the default.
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

The [Ubuntu integration](../../packaging/ubuntu_plasma.py) installs the
[Wayland configuration](../../data/sddm.conf.d/90-oh-no-parent-control.conf)
under `/etc/sddm.conf.d` and the [PAM profile](../../data/pam-configs/oh-no-parent-control-sddm)
through `pam-auth-update`. Verify the effective station account check before
any early local-user success and the session check before `pam_systemd`.
Keep the package-owned account quarantined while changing routes. Each
[SDDM helper loads its configuration at startup](https://github.com/sddm/sddm/blob/4fe234b/src/common/ConfigReader.h#L40-L45).
Before enabling passwordless entry, ensure helpers started with the old
command can no longer admit the station. Lock the station password for
SDDM, including on upgrade from a deleted password. Check that
the [Ubuntu session script](https://manpages.ubuntu.com/manpages/resolute/man5/sddm.conf.5.html#SessionCommand=~2)
is available for ordinary accounts. Publish the executable
`/usr/libexec/oh-no-parent-control-sddm-session` only once the manager's
hooks are ready. Preserve the active login manager and administrator settings
through upgrade and removal.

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
SDDM drop-in selects X11 for the greeter because the [retained session
probe](#usage-expiry-and-retained-input) recovered keyboard input with that
setting. The shared DEB depends on `xserver-xorg` for the server and input
drivers, even when APT omits recommended packages. The managed child's
desktop and the request station stay on Wayland.
[SDDM Wayland session command](https://github.com/sddm/sddm/blob/4fe234b/data/man/sddm.conf.rst.in#L179-L183) · [SDDM greeter backend](https://github.com/sddm/sddm/blob/4fe234b/data/man/sddm.conf.rst.in#L39-L47)

## Later Plasma targets

Fedora KDE Plasma Desktop is a possible later target. DEB and RPM build from
the same sources. The current RPM enables GNOME through GDM. A later Plasma
target needs a working manager integration and explicit inclusion of its
trusted OS ID in the shared allowlist. Installing hooks alone cannot
enable Fedora Plasma. A later target can
reuse the shared broker, Plasma 6 integration and customer journeys, adding
its native sign-in and packaging details at the [component boundaries](#component-boundaries).
The known Fedora differences are listed below.

| Known difference | Part that absorbs it |
| --- | --- |
| Clean installations use Plasma Login Manager from 44. Upgrades can keep SDDM. | Add a pairing and native hooks for Plasma Login Manager. Package and qualify SDDM separately if supported. |
| Plasma Login Manager remembers a session per account, and Fedora fixes `/etc/plasmalogin/wayland-session` at build time. Station routing before any session history needs its own supported way. | Login manager integration |
| It reactivates a retained session through logind. Where it can hold that return for the broker decision is not known yet. | Login manager integration |
| The RPM requires GDM and GNOME Shell. `plasmalogin` and the locker need `authselect` placement, and system-bus policy must hold with SELinux enforcing. | Distribution packaging |
| Its Plasma 6 minor version can differ from Kubuntu 26.04's. | None. The Plasma integration has no minor-version gate. |

The RPM keeps its Malcontent minimum and the Fedora 45 fapolicyd floor. A
later target runs the same installed journeys with its own login manager and
security policy. Existing Fedora Workstation results cover GNOME only. [Fedora login-manager change](https://docs.fedoraproject.org/en-US/release-notes/f44/#_kde_plasma_login_manager) · [Plasma Login Manager packages](https://packages.fedoraproject.org/pkgs/plasma-login-manager/plasma-login-manager/) · [Fresh PAM flow](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/helper/backend/PamBackend.cpp#L212-L277) · [Retained activation](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/daemon/Seat.cpp#L95-L124) · [Per-account session history](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/frontend/greeter/qml/GreeterState.qml#L174-L220) · [Fedora package source](https://src.fedoraproject.org/rpms/plasma-login-manager/blob/f45/f/plasma-login-manager.spec) · [RPM dependencies](../../rpm/oh-no-parent-control.spec.in) · [Fedora lifecycle](../Fedora-Packaging.md#fedora-lifecycle)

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

Qualify the packaged product on a clean Kubuntu 26.04 installation first.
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
  blocks take effect and matching apps close before input returns. With
  automatic sign-in set for a limited child, verify the refusal on SDDM and
  on GDM, and that SDDM's greeter appears and the child signs in there.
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
- Verify install, upgrade and removal preserve the active display manager and
  administrator settings. Check Kubuntu's default theme for existing and new
  accounts after sign-in and preserve explicit user theme selections.
  On GDM with both desktops installed, a limited
  child must still be able to enter GNOME and be refused entry to Plasma.
  Through SDDM with the gate overrides present, a limited child must enter
  Plasma and be refused GNOME and every other desktop.
  In installed engineering checks, verify that child-originated unlock, idle
  and locked-state changes cannot override enforcement.

The registered Kubuntu admission, expiry and recovery histories cover later
changes to the shared broker or package. The test cases own the expected
outcomes. Desktop-specific sign-in, unlock and panel operations belong in
their respective test bindings.

## Kubuntu feasibility evidence

These observations came from VM 42 on the Kubuntu 26.04.1 baseline. Disposable
hooks and a temporary privileged adapter exercised stock SDDM, Plasma Wayland,
logind and Malcontent. Each result below describes the mechanism the probe
exercised. [Baseline-only maintenance](../../tests/integration/Environment.md#baseline-only-maintenance)

### Sign-in, unlock and app policy

The baseline used SDDM `0.21.0+git20250502.4fe234b-2ubuntu3`, Plasma Workspace
`4:6.6.7-0ubuntu0.1`, KScreenLocker `6.6.5-0ubuntu0.1`, systemd
`259.9-0ubuntu0.1` and D-Bus `1.16.2-2ubuntu4.1`. Temporary hooks used simulated
time and grant decisions. Native PAM, system-bus policy and KCalc execution
were exercised live.

| Probe | Observed result |
| --- | --- |
| Fresh SDDM sign-in | The `account` check refused simulated zero time. SDDM showed **Login Failed** for correct credentials at zero. In the autologin probe, the selected-entry variables arrived in `open_session`, with `plasma` and `wayland` for the stock entry. A simulated grant admitted Plasma. Refusing in `open_session` after successful account checks returned to the greeter before the alternate Wayland command wrote its launch marker. |
| Direct Plasma unlock | The child-run `kde` PAM hook reached a root service that verified the child identity and session and authenticated the candidate password through PAM. A correct password at zero time left the desktop locked and showed **No usable time remains.** beside the stock failure message. An invalid credential left KCalc and the grant alone. With usable time after soft-app expiry, the lock held until the execution block and KCalc's exit were confirmed. |
| Return through SDDM | The retained path skipped `open_session`. A hook after `common-account` was skipped by `pam_localuser`'s early success for local users. The corrected hook ran after local account validation and before that return. Zero time kept the session inactive and locked, and a wrong password or an expired account skipped the policy hook. With usable time and expired soft-app permission, SDDM returned to the same session after the block and app exit were confirmed. |
| Child-originated logind unlock | The per-user system-bus policy denied both unlock methods for existing and new clients, including calls to logind's unique connection name. A real locked session stayed locked on `AccessDenied`. Read and lock requests and privileged lock/unlock remained usable. A malformed initial policy had been skipped despite a successful reload response. |

The locker probe refused the fixture's fingerprint and smart-card paths for the
managed child. An administrator-immutable KDE configuration took precedence
over the fixture's conflicting password and grace settings. Production must
qualify the configured factor paths for each supported target. The direct
locker displayed an exhaustion reason. The SDDM greeter's **Login Failed** is
an [accepted limit](#admission-and-retained-sessions).
[KScreenLocker PAM flow](https://github.com/KDE/kscreenlocker/blob/v6.6.5/greeter/pamauthenticator.cpp#L175-L191) · [SDDM PAM ordering](https://github.com/sddm/sddm/blob/4fe234b/src/helper/backend/PamBackend.cpp#L217-L281) · [SDDM retained session](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L464-L497) · [KDE configuration policy](https://develop.kde.org/docs/administration/kiosk/introduction/#kdes-configuration-file-structure-and-hierarchy)

In the first app check, KCalc could still start after compilation and before
fapolicyd enforced the rule. The corrected runs waited for a real KCalc denial
and an unaffected command to succeed before closing KCalc and allowing entry.
KCalc stayed blocked after unlock. This establishes ordering for the probe's
one native app.

### Usage, expiry and retained input

The privileged adapter used archive Malcontent `0.14.0-0ubuntu1.2`'s public
interface. Plasma reported `LockedHint` and left `IdleHint` false. The adapter
owned the idle hint and recorded closed intervals. The broker's daily balance
held at 80 seconds while locked and resumed after unlock. The Parent App
settled to the paused balance on its 30-second refresh. Stopping the
child-owned observer did not stop the privileged accounting or expiry.

The stock Wayland greeter run tried to reuse the retained autologin session's
VT and failed to restore keyboard input on return. With SDDM's documented
`DisplayServer=x11` setting and the child still on Plasma Wayland, a real
300-second station-role approval restored a physical keystroke to the same
unsaved Kate draft. The kernel freeze was confirmed 0.82 seconds after the
broker first reported zero in that run.

Keeping the whole child slice frozen through approval timed out on the child
bus. The successful probe thawed behind the stock locker with a temporary PAM
hold and released access after `EnterDesktop`. It used the station-role broker
request and Polkit's text agent. The complete graphical approval-to-return
journey remains an installed check. The design locks without freezing, so the
freeze and thaw results are background only.
[SDDM greeter setting](https://manpages.ubuntu.com/manpages/resolute/man5/sddm.conf.5.html#DisplayServer=) · [systemd freezer](https://manpages.ubuntu.com/manpages/resolute/en/man1/systemctl.1.html)

### Passwordless station and remembered selection

A disposable package used the existing form, vendor agent and broker. It kept
SDDM for sign-in and used archive GNOME Session and Kiosk for the station. An
empty password opened the confined Wayland station and the selected parent's
MATE Polkit authentication approved a real 75-second grant. The form showed **Request approved** and
returned to SDDM. The broker reported 74 seconds remaining. The station
password stayed locked, and an ordinary parent password sign-in opened
Plasma normally.

After an ordinary Plasma sign-out, SDDM still showed **Plasma (Wayland)**.
Without the routing hook the station's PAM gate refused that selection before
a graphical desktop started. With the documented Wayland `SessionCommand`
hook, selecting the station with the session menu untouched opened GNOME Kiosk.
The public UI reported **Request time** and enabled **Cancel** after first-run
language selection. The launcher passed ordinary accounts' commands through
and PAM recorded the station's kiosk desktop identity.
[SDDM remembered choice](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L498-L508) · [SDDM Wayland session command](https://manpages.ubuntu.com/manpages/resolute/man5/sddm.conf.5.html#SessionCommand=~2)
