# Plasma desktop support

[System design overview](../System-Design.md)

**Proposed design. Kubuntu 26.04 LTS is the first Plasma target**, with SDDM
and a Plasma Wayland desktop. The [Kubuntu probes](#kubuntu-feasibility-evidence)
demonstrated the main platform mechanisms. Product integration and installed
qualification are pending. Fedora KDE Plasma Desktop 44 and 45 are follow-on
targets for the same Plasma code. Other Plasma distributions can be added when
their native integration is understood and qualified. The current
[specification](../Specification.md) and GNOME session gate describe today's
product.

## Component boundaries

| Component | Responsibility |
| --- | --- |
| Shared broker and state | Own allowance and grant decisions, saved time, authorization, app-policy reconciliation and expiry decisions. Reuse the existing AccountsService, Malcontent and fapolicyd paths and the same saved data. |
| Shared Plasma adapter | Observe validated local Plasma sessions, supply usage intervals, coordinate native locking and confirm input is blocked at expiry. The broker owns its lifetime and recovery. Use narrowly scoped helpers where native operations need different credentials. |
| Login-manager integration | Bind fresh and retained admissions to the actual session and hold access pending the broker decision. Route the reserved account to the existing request-only session. SDDM and Plasma Login Manager each supply their own wiring to the same broker and session checks. KScreenLocker integration is shared wherever the installed PAM path supports it. |
| Shared Plasma widget and GTK form | Show time until lock, deliver child reminders and open the existing in-session request overlay. The separate request station uses the same GTK form in GNOME Kiosk. |
| Distribution packaging | Supply dependencies, PAM placement, system-bus policy, service configuration and any required AppArmor or SELinux integration. Own checks, activation, upgrade and removal of those inputs. |

Choose the desktop adapter from a validated session and the login integration
from the actual display manager. Resolve the selected session through trusted
system entries and corroborate live identity through logind. Display-manager
service names, configured session directories and greeter settings belong to
their integration. A distribution with a qualified provider can reuse its
integration as well as the Plasma code. Shared policy stays in the broker and
continues to use the [existing authorization and transaction rules](Broker.md#authorization-and-grant-transactions).

The broker and privileged Plasma integration keep accounting, expiry, admission,
app restrictions and the request station working with the widget absent or
failed. Widget health affects the in-session features and their diagnostics.
The broker's readiness decision for an enforced session depends on its trusted
integration. [Trust boundaries](../Threat-Model.md#trust-boundaries)

## Admission and retained sessions

The same admission contract covers every supported credential route. After all
configured authentication factors succeed, bind the authorized account and
actual session, verify usable time, and use the broker's existing
[`EnterDesktop` contract](Broker.md#authorization-and-grant-transactions) for
saved-time activation and [app-policy reconciliation](Applications.md#session-entry-reconciliation).
Keep `EnterDesktop` root-only. Revalidate the session identity and time before
releasing desktop input. Refuse managed entry on confirmed exhaustion or an
unverifiable required check. Preserve existing administrator, unmanaged-account
and recovery routes. Confirmed exhaustion needs the explanation required by the
[screen-time specification](../Specification.md#screen-time-setup-and-enforcement).

| Route | Admission boundary |
| --- | --- |
| Fresh SDDM session | A read-only time check can refuse exhausted accounts in `account`. Validate the effective administrator-controlled Plasma Wayland entry in `open_session`, where SDDM makes the selected entry and session type available. Perform the mutating broker entry check after binding that entry and before the desktop command runs. |
| Return through SDDM | Gate in the root authentication/account flow before SDDM unlocks and activates the retained session. This route skips `open_session`. Use the retained session's verified identity. Qualify the effective PAM stack so success and early-return paths reach the check after required authentication and account validation. |
| Direct KScreenLocker unlock | Use the PAM authentication flow, including every enabled factor. The privileged authentication path verifies the credentials and binds the result to the retained session before invoking the root-only broker check. The child's UID establishes account identity alone. Credentials stay within native authentication. |
| Child-originated session state changes | Use scoped system-bus policy to prevent managed child processes from unlocking directly through logind or overriding the adapter's idle hint. Confirm effective policy while retaining authorized lock, read and privileged recovery operations. |

On retained entry after soft-app time has ended, restore effective app blocks
and finish closing matching child-owned apps before input returns. Failed or
cancelled credentials leave the grant and apps alone. A rule compile or reload
request does not witness active enforcement. Carry forward the
[acknowledgement limit](Applications.md#notification-recovery-and-acknowledgement-limit)
when selecting a production readiness check.

## Usage, expiry and recovery

Use logind session state and the native lock to identify use. Charge an eligible
active, unlocked desktop including time when it is unattended. Pause daily
usage on lock, switch away or suspend according to the shared
[usage contract](Screen-Time.md#grant-arithmetic-and-usage-identities). Report
open use through logind and record completed intervals through Malcontent's
`RecordUsage` using the child's authenticated bus identity under privileged
control. The broker combines open and completed intervals under the existing
arithmetic. Preserve interval boundaries across restart, sleep and resume so an
interval is charged once. A running grant continues on its existing elapsed
timer across those transitions.
[Malcontent usage API](https://gitlab.freedesktop.org/pwithnall/malcontent/-/blob/0.14.0/libmalcontent-timer/org.freedesktop.MalcontentTimer1.Child.xml) · [logind session API](https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.login1.html)

At zero usable time, the broker-directed adapter locks and protects the retained
desktop without ending its apps or interrupting another user's foreground
session. Confirm the native lock and, where the integration uses it, the cgroup
freeze before recording that input is blocked. Use the existing broker
[soft-app end](Applications.md#soft-app-end) behavior when game time ends. A
grant ending while daily time remains follows the same rules as on GNOME.
Keep enforcement effective across helper or broker interruption and restore
monitoring from current session and grant state.

Recovery keeps the native locker in control while any frozen processes needed
for approval or entry are thawed. This ordering keeps the child's session-bus
services available to the broker while access remains gated. Release the same
validated session only after authentication and the broker entry check. A
passing recovery check requires usable input in the retained desktop. Treat
greeter backend selection as a login-manager configuration choice. The Kubuntu
candidate uses SDDM's documented X11 greeter setting with a Plasma Wayland
desktop, subject to packaged validation.

## Request station and child panel

Selecting the reserved account at the greeter must open the confined GNOME
Kiosk session without a password or a manual session-menu change, including on
first use and after an ordinary user signs out. Bind that account to the fixed
product entry and keep its password locked. Preserve ordinary accounts' chosen
session commands and the [station's admission and confinement rules](Kiosk-Confinement.md#graphical-session-selection).
Kubuntu's SDDM integration can use the documented Wayland `SessionCommand`
configuration with a product-owned launcher. The PAM gate verifies the
effective route before admitting the station and refuses when the fixed entry
cannot be enforced. Exit returns to the active greeter and leaves other sessions
usable. [SDDM session-command configuration](https://manpages.ubuntu.com/manpages/resolute/man5/sddm.conf.5.html#SessionCommand=~2) · [Kiosk entry](../../tools/kiosk_entry.c)

Use one Plasma 6 panel widget with visible text and a primary action that opens
the shared fullscreen GTK child overlay. Use supported Plasma panel APIs to
provision one instance for controlled children, preserving their existing
layout. Show the control on the unlocked desktop with usable time, and tie
presentation to the saved screen-time toggle. Report activation failures
through the normal child diagnostics. [KDE panel scripting](https://develop.kde.org/docs/plasma/scripting/api/)

Start with the broker's own-account status reads for usable and running soft-app
time, including `GetTimeStatus(child_uid, 0)` and `GetOwnSoftAppLockSeconds`.
Count locally on a monotonic clock from a verified time sample, and refresh on
grant or session changes and after overlay actions or close. Use the existing
[time-until-lock display contract](Screen-Time.md#time-until-lock)
for the countdown and reminders. Reuse the overlay's desktop entry and pass the
Wayland activation token through the native launch path so the click can focus
one foreground window. Verify monitor selection under KWin, since the current
GTK primary-monitor helper uses Mutter and falls back to compositor placement.
[KDE widget guide](https://develop.kde.org/docs/plasma/widget/setup/) · [Wayland activation](https://wayland.app/protocols/xdg-activation-v1) · [Child request desktop entry](../../data/applications/com.puffyslippers.OhNoParentControl.ChildRequest.desktop) · [GTK display helper](../../kiosk/oh_no_parent_control_kiosk/display_config.py)

## Distribution integration

### Kubuntu 26.04 LTS

Retain SDDM as the display manager and Plasma Wayland as the managed desktop.
The Kubuntu image lacks Malcontent, fapolicyd and GNOME Kiosk, which come from
Ubuntu's archive as product dependencies. The Plasma installation path needs
GNOME Session and GNOME Kiosk for the station, while the current DEB also
requires GDM and GNOME Shell for its GNOME integration. Adapt dependency and
readiness selection to the native integration in use. Reuse the product's
shared package lifecycle and track owned PAM inputs, service dependencies and
greeter configuration through install, upgrade and removal. Keep existing
GNOME support on its own integration path.
[Kubuntu image manifest](https://cdimage.ubuntu.com/kubuntu/releases/26.04/release/kubuntu-26.04.1-desktop-amd64.manifest) · [Current DEB dependencies](../../debian/control) · [Lifecycle](Lifecycle.md#startup-sign-in-and-update-lifecycle)

### Fedora KDE Plasma Desktop 44 and 45

Both releases meet the Malcontent 0.14.0 floor and ship the timer service. Fedora
43 ships 0.13.1 and is end of life. The repo already has x86_64 RPM build targets
for 44 and 45. Keep the existing RPM execution-policy dependencies, including
the Fedora 45 fapolicyd floor, when adding the KDE integration.
[Fedora Malcontent packages](https://packages.fedoraproject.org/pkgs/malcontent/malcontent/) · [Fedora end-of-life releases](https://docs.fedoraproject.org/en-US/releases/eol/) · [RPM dependencies](../../rpm/oh-no-parent-control.spec.in) · [Fedora packaging](../Fedora-Packaging.md)

Clean Fedora KDE installs use Plasma Login Manager starting with 44. Upgrades
from older releases can retain SDDM. Qualify clean, updated installations with
Plasma Login Manager first. Fedora 44 launched with Plasma 6.6 and Fedora 45
with 6.8. The stable Plasma Login Manager updates reviewed for both are 6.8.4.
Share the adapter and widget, and qualify the installed `plasmalogin` and
KScreenLocker PAM paths, system-bus policy and SELinux enforcement on each
release. Existing RPM dependencies and broker session recognition are
GDM-specific and need provider-aware wiring. Preserve the active provider on
upgrades. Support for a retained SDDM installation needs its own qualification.
[Fedora login-manager change](https://docs.fedoraproject.org/en-US/release-notes/f44/#_kde_plasma_login_manager) · [Fedora 44 Plasma package](https://packages.fedoraproject.org/pkgs/plasma-workspace/plasma-workspace/fedora-44.html) · [Fedora 45 Plasma release notes](https://docs.fedoraproject.org/en-US/release-notes/f45/#kde-plasma-6-8) · [Plasma Login Manager packages](https://packages.fedoraproject.org/pkgs/plasma-login-manager/plasma-login-manager/) · [Broker session recognition](../../broker/oh_no_parent_control/adapters.py#L228)

Plasma Login Manager checks authentication and account state before opening a
fresh session. Its retained path reactivates the existing session through
logind. The Fedora package selects `/etc/plasmalogin/wayland-session` at build
time. Its configuration differs from SDDM's `SessionCommand` setting. On the
reviewed 6.8 release, the greeter remembers sessions per account after login.
That leaves first-use station routing under the stock greeter open, alongside
the live expiry-and-return check with its KWin Wayland greeter.
[PAM flow](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/helper/backend/PamBackend.cpp#L212-L277) · [Retained activation](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/daemon/Seat.cpp#L95-L124) · [Fedora package source](https://src.fedoraproject.org/rpms/plasma-login-manager/blob/f45/f/plasma-login-manager.spec) · [Per-account session history](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/frontend/greeter/qml/GreeterState.qml#L174-L220) · [Wayland greeter unit](https://github.com/KDE/plasma-login-manager/blob/v6.8.4/src/frontend/startkde/plasma-login-kwin_wayland.service.in)

## Installed qualification

Qualify the packaged integration on Kubuntu 26.04 first. Use native interfaces
and supported configuration, preserve the stock components and broker trust
boundary, and observe the customer outcomes in the
[test automation contracts](../TestAutomation/E2E-Building-Blocks.md#functional-validation).

- Exercise fresh sign-in, direct unlock and return through the greeter at zero
  time and after a real grant. Exercise alternative desktop selection,
  child-originated unlock, and the enabled authentication factors. Confirm
  failed credentials make no policy or grant changes and expired app blocks
  take effect before successful retained entry.
- Let usable time expire with the widget absent. Confirm the lock, the correct
  balance and uninterrupted use by another account. Approve from the station
  through the graphical Polkit prompt and return to the same unsaved draft with
  working input. Exercise lock, switch, suspend and restart accounting under
  the shared time contract.
- From a clean station account, select it with the session menu left on Plasma.
  Confirm the request form and return to the greeter, verify refusal of an
  alternate station desktop, and preserve an ordinary user's sign-in.
- With the widget present, verify the countdown and reminders, one focused
  overlay on repeated activation, and refresh after a grant change or overlay
  close. Verify startup, upgrade and removal of the owned integrations through
  the normal package lifecycle.

For Fedora 44 and 45, start with stock Plasma Login Manager station entry and
expiry, approval and retained keyboard recovery. Then qualify their installed
admission paths and security policy using the same customer checks. Package
availability and source review establish the candidate design. Record actual
results per provider and distribution before claiming support.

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
locker displayed an exhaustion reason. The required explanation at the SDDM
greeter remains open.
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
journey remains an installed check.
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
