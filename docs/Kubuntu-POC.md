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

## 1. Can the broker enforce policy before desktop access?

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

Record what each refusal shows the child. The stock SDDM greeter shows only
“Login Failed”, so on both SDDM paths a time limit reads like a wrong
password. That is acceptable as long as the child is refused.
[Required explanation](Specification.md#screen-time-setup-and-enforcement) · [SDDM greeter messages](https://github.com/KDE/plasma-desktop/blob/v6.6.6/sddm-theme/Main.qml#L513-L529)

On both credential paths into a retained session, let soft-app time end with
the app open and daily time remaining. A wrong password must leave the app
and grant alone. After correct authentication, the broker must restore the
block and close the app before the desktop becomes usable.
[Session-entry contract](SystemDesign/Applications.md#session-entry-reconciliation)

## 2. Can SDDM confine the passwordless request station?

Select the station in SDDM, enter the existing GNOME Kiosk form without a
password, approve one grant through the trusted parent Polkit prompt and
return to the greeter. Then choose Plasma for the station in the greeter and
verify that the account cannot reach a usable desktop. A saved default
session alone cannot establish confinement. [Station session selection](SystemDesign/Kiosk-Confinement.md#graphical-session-selection)

## 3. Can Plasma measure use and enforce expiry?

Plasma reports no use to Malcontent, so the POC supplies that report. Keep
Ubuntu's unmodified Malcontent timer and the broker's existing usage path.
With a short daily allowance and no running grant, observe the balance in the
Parent App through active use, lock and unlock. Daily time must hold while
locked and resume from that balance. Then stop whatever part of the
measurement runs as the child and keep using the desktop: that use must still
be charged. Charging time while the desktop sits unlocked and unattended is
an accepted limit, not a no-go. When time runs out, the child must lose input
while the session and its open work survive. Obtain a station grant and
unlock to the same open work. [Usage accounting](SystemDesign/Screen-Time.md#grant-arithmetic-and-usage-identities) · [Expiry enforcement](SystemDesign/Screen-Time.md#countdown-and-expiry-enforcement)

## Decision rule

- **Go** when all three behaviors work on the stock target through supported
  interfaces, with policy decisions in the broker. Documented configuration,
  such as PAM profiles and SDDM's configuration directory, is a supported
  interface; a patched or replaced component is not. Anything else found on
  Kubuntu that could prevent a required behavior needs a demonstrated path
  before calling go.
- **No-go** as soon as a required behavior depends on changing or replacing a
  stock component, weakening the [trust boundary](Threat-Model.md#trust-boundaries),
  or letting the child use the desktop before enforcement. Identify the
  behavior and the platform constraint.
- **Pending** if a decisive mechanism is still unverified. Name the smallest
  observation that would settle it.

Stop once the decision is supported.
