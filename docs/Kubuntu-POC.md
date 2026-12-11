# Kubuntu feasibility decision

**Decision pending.** Can Oh No! Parent Control enforce its existing policy
on stock Kubuntu 26.04 LTS with SDDM and Plasma Wayland? Allow 4–7 engineering
days once a clean, registered Kubuntu VM is available. Use one child, one
parent, the existing request station and one soft-blocked native app.
[Kubuntu image manifest](https://cdimage.ubuntu.com/kubuntu/releases/26.04/release/kubuntu-26.04.1-desktop-amd64.manifest) · [VM mandate](Mandates/VM-Mandate.MD)

The image ships no Malcontent, fapolicyd or GNOME Kiosk; they install as
product dependencies from Ubuntu's archive. The current package also requires
GDM and GNOME Shell. Install without them, so SDDM and Plasma stay the tested
desktop. [Package dependencies](../debian/control)

VM id 42 was prepared by prepare-vm --baseline-only, and is ready for live probing.

## 1. Can the broker enforce policy before desktop access?

**Go for platform feasibility.** VM 42 exercised all four routes through
stock SDDM, Plasma Wayland and logind. Temporary privileged hooks and a root
policy service used simulated time and grants. PAM, D-Bus and the app
execution block ran live. The packaged broker and real grant flow still need
integration validation.

Start here. The current gate admits limited children only to GNOME through
GDM. Kubuntu has four ways into a child's desktop, and a successful fresh
sign-in settles only the first. [Current session gate](SystemDesign/Screen-Time.md#session-gate)

- **Fresh SDDM sign-in.** The greeter offers every session to every account.
  [Greeter session choice](https://github.com/KDE/plasma-desktop/blob/v6.6.6/sddm-theme/Main.qml#L243)
- **Direct Plasma unlock.** KScreenLocker runs only the PAM authentication
  step, and runs it as the child. The account step never runs.
  [KScreenLocker authentication](https://github.com/KDE/kscreenlocker/blob/v6.6.5/greeter/pamauthenticator.cpp#L175-L191)
- **Return through SDDM after switching users.** SDDM authenticates, then
  unlocks the retained session itself.
  [SDDM session reactivation](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L487-L497)
- **Unlock without credentials.** logind accepts an unlock request from the
  child's own processes, and KScreenLocker obeys it.
  [logind authorization](https://github.com/systemd/systemd/blob/v259/src/login/logind-session-dbus.c#L245-L271) · [KScreenLocker unlock on request](https://github.com/KDE/kscreenlocker/blob/v6.6.5/ksldapp.cpp#L304-L313)

On the first three, correct credentials at zero usable time must leave the
desktop inaccessible, and a valid grant must permit entry. On the fourth, the
child's own `loginctl unlock-session` at zero usable time must not give a
usable desktop. Admission must be specific to a session where the child's
limits are enforced.

Record what each refusal shows the child. The stock SDDM greeter uses
“Login Failed” for an authentication or account refusal. That is acceptable
as long as the child is refused. A refusal during session opening needs its
own observation because SDDM has already reported successful authentication.
[Required explanation](Specification.md#screen-time-setup-and-enforcement) · [SDDM greeter messages](https://github.com/KDE/plasma-desktop/blob/v6.6.6/sddm-theme/Main.qml#L513-L529)

On both credential paths into a retained session, let soft-app time end with
the app open and daily time remaining. A wrong password must leave the app
and grant alone. After correct authentication, the broker must restore the
block and close the app before the desktop becomes usable.
[Session-entry contract](SystemDesign/Applications.md#session-entry-reconciliation)

### Fresh SDDM sign-in investigation

**PAM boundary reproduced on VM 42.** The current product refuses limited
children in SDDM's PAM account step even with a valid grant. The Kubuntu 26.04.1 image
ships SDDM built from `4fe234b`. At that revision, SDDM's root helper checks
the password and PAM account first. It supplies `DESKTOP_SESSION` and
`XDG_SESSION_TYPE` to PAM immediately before `pam_open_session`. A required
session module can refuse before SDDM starts the selected desktop command.
[Product PAM module](../tools/pam_oh_no_parent_control.c#L346) · [Image manifest](https://cdimage.ubuntu.com/kubuntu/releases/26.04/release/kubuntu-26.04.1-desktop-amd64.manifest) · [SDDM session metadata](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L445-L475) · [SDDM PAM ordering](https://github.com/sddm/sddm/blob/4fe234b/src/helper/backend/PamBackend.cpp#L217-L281) · [SDDM helper](https://github.com/sddm/sddm/blob/4fe234b/src/helper/HelperApp.cpp#L153-L184)

The candidate is a root PAM gate scoped to fresh SDDM sessions. Bind the
selected session to the administrator-controlled Plasma Wayland entry before
calling the broker's `EnterDesktop`. SDDM supplies the entry basename and
session type, so validate the effective entry in SDDM's configured session
directories. Keep a zero-time refusal in `account` if a read-only broker
check can make it there, and recheck in `session` before admitting the
child. Grant activation and app reconciliation belong after the session
check. [SDDM entry lookup](https://github.com/sddm/sddm/blob/4fe234b/src/common/Session.cpp#L204-L229) · [Broker entry contract](SystemDesign/Applications.md#session-entry-reconciliation)

The product-free VM ran SDDM `0.21.0+git20250502.4fe234b-2ubuntu3` and
Plasma Workspace `4:6.6.7-0ubuntu0.1`. The guarded probe used SDDM's
`sddm-autologin` service and a temporary root PAM hook with simulated time
decisions. The hook saw neither session variable in `account`. In
`open_session`, it saw `plasma` and `wayland` for the stock entry and a
different basename for a temporary alternate Wayland entry. The alternate
required changing `Autologin.Session` in `/etc/sddm.conf` because Kubuntu's
main configuration overrode the drop-in value.
[Baseline-only maintenance](../tests/integration/Environment.md#baseline-only-maintenance)

| Probe | Observed result |
| --- | --- |
| Zero time, Plasma selected | `account` refused. SDDM started the greeter without a child session. |
| `account` allowed, Plasma refused in `open_session` | SDDM logged authentication success, then `Session started false`. The greeter returned without a child session. |
| Simulated grant, Plasma selected | An active Wayland user session started on `seat0` with KWin and Plasma Shell running. |
| Simulated grant, alternate selected after Plasma sign-out | `open_session` refused. The alternate command never wrote its start marker, and the greeter returned without a child session. |

### Retained-session investigation

**Native hooks identified on VM 42.** The probes used systemd
`259.9-0ubuntu0.1`, D-Bus `1.16.2-2ubuntu4.1` and KScreenLocker
`6.6.5-0ubuntu0.1`. The password probes used the installed PAM stacks
with temporary hooks and simulated time and app-policy decisions.

- **Child-originated logind requests.** A per-user system D-Bus policy
  denied the manager and session unlock methods before logind dispatch,
  using nonexistent session targets. The denial applied to existing and
  new clients using either logind's service name or its unique connection
  name, with or without an interface header. Reads and lock requests reached
  logind, as did the privileged controls. With the rule active, root
  locked and unlocked a real Plasma Wayland desktop. Both logind and
  Plasma reported the transitions, and the session leader, KWin and
  Plasma Shell kept their process identities. The first malformed rule
  was skipped despite a successful reload reply, so check the denial
  when installing the policy. [D-Bus policy rules](https://dbus.freedesktop.org/doc/dbus-daemon.1.html) · [logind session API](https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.login1.html)
- **Direct Plasma password unlock.** An `auth` hook in the `kde` PAM stack
  ran as the child after valid credentials. It denied simulated zero time
  and allowed the simulated grant. A wrong password never reached the
  policy hook. The child UID identifies the account but cannot attest to
  successful authentication. Broker operations that activate time or
  reconcile apps on authenticated entry need a trusted authentication
  result. KScreenLocker also has separate fingerprint and smart-card
  PAM services. [KScreenLocker PAM flow](https://github.com/KDE/kscreenlocker/blob/v6.6.5/greeter/pamauthenticator.cpp#L175-L191) · [Alternative PAM services](https://github.com/KDE/kscreenlocker/blob/v6.6.5/greeter/greeterapp.cpp#L137-L143) · [Broker entry authorization](SystemDesign/Broker.md#authorization-and-grant-transactions)
- **Return through SDDM.** SDDM checks the password and PAM account in its
  root helper before unlocking and activating a retained session. The
  retained route skips `open_session`. A hook appended after
  `common-account` was skipped for local users because `pam_localuser`
  returned success early. The hook ran after local account validation
  and before that early return in the corrected probe. It denied simulated
  zero time, allowed the simulated grant, and ran for neither a wrong
  password nor a deliberately expired account. [Retained session selection](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L412-L426) · [SDDM reactivation](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L464-L497)

### Live results through the stock prompts

| Route | Result on VM 42 |
| --- | --- |
| Fresh SDDM sign-in | A correct password at simulated zero time showed **Login Failed** and left no child desktop. A simulated grant admitted stock Plasma Wayland. After sign-out, the greeter preselected the alternate through SDDM's remembered choice. Correct credentials passed `account`, then `open_session` refused the alternate. SDDM returned to its normal password prompt. The alternate's launch marker was absent, and no child desktop started. |
| Direct Plasma unlock | A correct password at zero time left the desktop locked and displayed **No usable time remains.** alongside **Unlocking failed**. A wrong password showed the generic failure and left KCalc and the simulated grant alone. With usable time and expired soft-app permission, the root gate waited for the execution block and KCalc's exit before releasing the same session. |
| Return through SDDM | A correct password at zero time showed **Login Failed**. The original session stayed inactive and locked. A wrong password never reached `account` and left KCalc and the simulated grant alone. With usable time and expired soft-app permission, the root `account` hook confirmed the execution block and KCalc's exit while the original session was still locked and inactive. SDDM returned to that session without calling `open_session`. |
| Child-originated logind unlock | With the per-user D-Bus rule active, the child's `UnlockSession` call against the actual locked session returned `AccessDenied`. Both logind and Plasma still reported the lock. [The same call in `loginctl unlock-session ID`](https://github.com/systemd/systemd/blob/v259/src/login/loginctl.c#L1210-L1219) |

For direct unlock, the KDE PAM hook sent the child's candidate password over
a protected local socket. The root service resolved the account from kernel
peer credentials, checked the retained session, and ran a separate PAM
authentication and account check before evaluating time or touching app policy.
It checked the same session again before admitting entry. A direct submission
with an invalid credential also failed root authentication. PAM carried the
zero-time explanation to the stock locker. The fixture's fingerprint and
smart-card stacks refused the managed account. A separate KDE configuration
probe confirmed that administrator-immutable password and grace settings took
precedence over the fixture's conflicting settings.
[Linux-PAM command integration](https://man7.org/linux/man-pages/man8/pam_exec.8.html) · [Stock Plasma prompt messages](https://github.com/KDE/plasma-desktop/blob/v6.6.7/desktoppackage/contents/lockscreen/LockScreenUi.qml#L29-L75) · [KDE system configuration](https://develop.kde.org/docs/administration/kiosk/introduction/#kdes-configuration-file-structure-and-hierarchy)

The first retained SDDM app check reached KCalc after the compiled rule was
listed and before the live daemon enforced it. Both corrected runs waited
for a real KCalc execution denial and a successful unaffected command before
closing the running app and allowing entry. KCalc remained blocked after
unlock. The probe establishes the ordering for this native app. Integration
still needs active enforcement verification for the broker's deployed app
policy. [Execution-policy acknowledgement limit](SystemDesign/Applications.md#notification-recovery-and-acknowledgement-limit)

## 2. Can SDDM confine the passwordless request station?

**Go for platform feasibility.** On VM 42, stock SDDM confined the passwordless
station to GNOME Kiosk, and the existing request form completed a real
parent-approved grant.

The disposable package used the existing form, vendor agent and broker. Its
temporary dependency list added Ubuntu's GNOME Session packages and omitted GDM
and GNOME Shell. Archive-supplied settings schemas let the broker configure the
fixture child's zero-minute allowance through its existing settings path.

A temporary SDDM PAM rule let the reserved station account submit an empty
password while its password remained locked. The greeter displayed its usual
password field, and PAM still ran the account checks. A root `open_session`
gate allowed only the package-owned station entry with Wayland selected. It
checked the session selected at sign-in, before SDDM could start it.
[Station session selection](SystemDesign/Kiosk-Confinement.md#graphical-session-selection) · [SDDM account presentation](https://github.com/sddm/sddm/blob/4fe234b/src/greeter/UserModel.cpp#L35-L48) · [SDDM PAM session ordering](https://github.com/sddm/sddm/blob/4fe234b/src/helper/backend/PamBackend.cpp#L217-L281)

| Greeter choice | Observed result on VM 42 |
| --- | --- |
| Station session for the station account | An empty password submission started an active GNOME Kiosk Wayland session. The existing form showed **Request approved** after the selected parent's MATE Polkit authentication. The broker reported 74 seconds remaining from the 75-second grant, and the station returned to the active SDDM greeter. |
| Plasma (Wayland) for the station account | The PAM gate recorded a refusal for the selected Plasma session. SDDM returned to the greeter, and logind and the process list showed no station desktop session or compositor. |
| Plasma (Wayland) for the test parent | A normal password sign-in started an active Plasma Wayland desktop with Plasma Shell running. |

Kubuntu packaging and lifecycle qualification remain integration work.

## 3. Can Plasma measure use and enforce expiry?

**Go for platform feasibility with SDDM's X11 greeter.** On VM 42, a temporary
privileged adapter supplied Plasma usage to Ubuntu's unmodified Malcontent
`0.14.0-0ubuntu1.2`. The existing broker calculated the balance and authorized
return. At expiry the child lost input, and a real station-role grant restored
keyboard input to the same unsaved Kate draft in the original Plasma Wayland
session. [Usage accounting](SystemDesign/Screen-Time.md#grant-arithmetic-and-usage-identities) · [Expiry enforcement](SystemDesign/Screen-Time.md#countdown-and-expiry-enforcement)

Plasma set logind's `LockedHint` and left `IdleHint` false. The adapter owned
`IdleHint` and closed each usage interval through `RecordUsage`. It authenticated
the writer's D-Bus connection as the child while retaining root control of the
process. A per-user D-Bus rule denied the child's own idle-hint writes. The probe
verified the native lock and the kernel freezer before pausing the clock. An
unattended desktop continues to count while unlocked.
[Malcontent usage API](https://gitlab.freedesktop.org/pwithnall/malcontent/-/blob/0.14.0/libmalcontent-timer/org.freedesktop.MalcontentTimer1.Child.xml) · [logind session API](https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.login1.html) · [systemd freezer](https://manpages.ubuntu.com/manpages/resolute/en/man1/systemctl.1.html)

| Stage | Observed result on VM 42 |
| --- | --- |
| Use, lock and unlock with no grant | The Parent App counted from 1m 29s to 1m 21s. The broker held 80 seconds while locked. The app initially continued its cached countdown, then showed 1m 20s on its 30-second refresh and held there. After unlock, the broker showed 79 seconds and counting resumed. |
| Child observer stopped | The broker charged the remaining time through expiry after the child-owned observer stopped. The privileged adapter supplied the records. |
| Natural expiry and recovery | In the X11-greeter run, the kernel confirmed the freeze 0.82 seconds after the broker first reported zero. The Plasma session, Kate process and draft survived. SDDM ran on tty1 while Plasma stayed locked on tty2. The broker issued a real 300-second grant through `RequestAccess` from the reserved station account after the selected parent authenticated through Polkit. After `EnterDesktop` allowed return, a physical keystroke edited the original draft. |

The first run's Wayland greeter tried to reuse the retained autologin session's
VT, and keyboard input failed after the attempted return. The successful run
used the documented `DisplayServer=x11` setting and Ubuntu's Xorg packages for
the greeter. The child desktop still ran on Plasma Wayland.
[SDDM greeter configuration](https://manpages.ubuntu.com/manpages/resolute/man5/sddm.conf.5.html#DisplayServer=)

Keeping the whole child slice frozen through approval caused the broker's
child-bus call to time out. The working probe thawed the slice behind the stock
locker with a temporary PAM hold, then released the desktop after the broker's
entry check. This probe used the station's public broker call and Polkit's text
agent to isolate recovery. The graphical station-to-unlock journey remains an
integration check. [Broker authorization and grant transactions](SystemDesign/Broker.md#authorization-and-grant-transactions)

## 4. Can selecting the station account open the kiosk when SDDM remembers Plasma?

**Go for platform feasibility.** After a normal Plasma sign-out on VM 42,
the stock Kubuntu greeter still showed **Plasma (Wayland)**. Selecting the
station account and submitting the empty password with the session menu
untouched opened GNOME Kiosk. After dismissing the first-run language dialog,
the form's public UI API confirmed the **Request time** page and its enabled
**Cancel** action.
[Station entry requirement](Specification.md#installation-and-startup)

SDDM remembers one session choice across accounts. The greeter initializes
its menu from that choice and submits the selected entry at sign-in. In the
control run, the station's PAM gate refused the selected Plasma entry and
SDDM returned to the greeter before starting a graphical station session.
[SDDM saved choice](https://github.com/sddm/sddm/blob/4fe234b/src/daemon/Display.cpp#L498-L508) · [Plasma session menu](https://github.com/KDE/plasma-desktop/blob/v6.6.7/sddm-theme/SessionButton.qml#L17-L25) · [Greeter sign-in](https://github.com/KDE/plasma-desktop/blob/v6.6.7/sddm-theme/Main.qml#L241-L244)

The disposable probe used SDDM's documented Wayland `SessionCommand` hook in
an `/etc/sddm.conf.d/` drop-in. A root-owned launcher routed the station UID
to the fixed kiosk entry and passed the original command through to the stock
launcher for ordinary accounts. PAM kept the station Wayland-only, checked the
configured hook before admitting the remembered Plasma entry, and set the
kiosk desktop identity that logind recorded. The station password stayed
locked. The test parent's one-time fixture autologin started Plasma through
the same hook and the parent signed out normally.
[SDDM Wayland session command](https://manpages.ubuntu.com/manpages/resolute/man5/sddm.conf.5.html#SessionCommand=~2) · [Kiosk entry](../tools/kiosk_entry.c)

## Decision rule

- **Go** when the required behaviors work on the stock target through supported
  interfaces, with policy decisions in the broker. Documented configuration,
  such as PAM profiles and SDDM's configuration directory, is a supported
  interface; a patched or replaced component is not. An additional question
  belongs here only if a Kubuntu-specific difference from Ubuntu 26.04 or
  Fedora Workstation 44 and 45 could prevent a required behavior.
- **No-go** as soon as a required behavior depends on changing or replacing a
  stock component, weakening the [trust boundary](Threat-Model.md#trust-boundaries),
  or letting the child use the desktop before enforcement. Identify the
  behavior and the platform constraint.
- **Pending** if a decisive mechanism is still unverified. Name the smallest
  observation that would settle it.

This doc is not about actually implementing support of Kubuntu, it's all about making go/no-go decision, so we won't hit a hard blocker down the road which forces us to give up on the support.
Stop once the decision is supported.
