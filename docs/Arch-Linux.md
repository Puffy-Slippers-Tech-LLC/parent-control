# Arch Linux support proposal

**Status as of 1 January 2027.** Oh No! Parent Control (ONPC) has no Arch
package, registered Arch test target or installed qualification. This proposal
covers Arch Linux x86_64. The [specification](Specification.md#installation-and-startup)
and [platform registry](../config/environment.json) describe current support.

Start with GNOME Wayland and GDM. Prove that the request station, screen-time
limits and application blocking survive a full system upgrade and that removal
restores normal sign-in. Then qualify KDE Plasma Wayland with Plasma Login
Manager. Both use existing [desktop integrations](SystemDesign/Plasma.md#component-boundaries).
The main new work is Arch packaging, PAM and execution policy.

## Which desktop can a child use?

Arch has no single default desktop. When installing one desktop with
[archinstall 4.5](https://archlinux.org/packages/extra/any/archinstall/), the
[GNOME profile](https://github.com/archlinux/archinstall/blob/4.5/archinstall/default_profiles/desktops/gnome.py)
selects GDM and the
[KDE Plasma profile](https://github.com/archlinux/archinstall/blob/4.5/archinstall/default_profiles/desktops/plasma.py)
selects Plasma Login Manager. Both select Wayland.

For a **child with screen-time limits**, the proposed rules depend on the
active login manager, even when both desktops appear in the session menu.

| Active login manager on Arch | GNOME Wayland | KDE Plasma Wayland |
| --- | --- | --- |
| GDM | Allow | Deny |
| Plasma Login Manager | Deny | Allow |

Both installer defaults fit the matrix. A child with limits cannot switch
between GNOME and Plasma at each sign-in. The same restriction covers return
to a retained session and direct unlock. Parents and children without limits keep the
desktop choices offered by the system. The request station always opens its
dedicated session.

GNOME tracks usage and locks through GNOME Shell. On Plasma the broker
records usage and enforces expiry, with KScreenLocker handling unlock.
The [Fedora mixed-desktop checks](SystemDesign/Plasma.md#fedora-kde-observations)
illustrate the intended behavior in E2E case 335. Arch needs its own results.

Today [the pairing table](../broker/oh_no_parent_control/desktops.py) puts no
OS restriction on GDM. Plasma Login Manager admits limited children only on
Fedora, and SDDM only on Ubuntu or Kubuntu. Arch needs its own installed
hooks, verified helper paths and explicit `ID=arch` eligibility for Plasma
Login Manager. Keep the [OS identity checks](SystemDesign/Plasma.md#login-manager-and-desktop-pairing).
SDDM on Arch would need separate qualification and is outside the initial scope.

## Packages and upgrades

Use the official Arch repositories plus a signed ONPC pacman repository.
Customers would receive binaries through normal full system upgrades without
building packages from the Arch User Repository (AUR).

| Package in the ONPC repository | Purpose |
| --- | --- |
| `oh-no-parent-control` | Shared broker, front ends, native helpers and Arch integration |
| `gnome-kiosk` | Dedicated request station on **both** GNOME and KDE |
| `fapolicyd` | Per-child enforcement of native application blocks |

Arch already ships [Malcontent 0.14](https://archlinux.org/packages/extra/x86_64/malcontent/files/)
with the timer service, AccountsService interfaces and PAM module. At the
time of review, [GNOME Kiosk](https://aur.archlinux.org/packages/gnome-kiosk)
and [fapolicyd](https://aur.archlinux.org/packages/fapolicyd) had AUR recipes
only. ONPC would maintain the builds, signatures and compatibility of all
three packages in its repository. Use upstream releases for both dependencies.

**Mutter upgrades affect KDE customers too.**
[GNOME Kiosk 51.0](https://github.com/GNOME/gnome-kiosk/blob/51.0/meson.build#L86-L93)
requires Mutter API 51. Declare the corresponding `libmutter-51.so`
dependency provided by [Arch's Mutter package](https://archlinux.org/packages/extra/x86_64/mutter/sonames/).
When the API changes, stage a matching Kiosk release and test the full upgrade
on both desktops. A missing compatible build can hold up a customer's system
upgrade. Keep the dependency accurate and flag the incompatibility immediately.

## Feasibility questions

### Can upstream fapolicyd enforce the policy?

**Developing or forking fapolicyd is strictly disallowed.** Use unmodified
upstream releases, standard build options, configuration and public interfaces
only. No source patches, private variants or custom trust backends. ONPC may
own packaging, signing, rules and integration. If upstream features cannot
meet the requirements, report the blocker.

The [AUR 2.0.1 recipe](https://aur.archlinux.org/cgit/aur.git/plain/PKGBUILD?h=fapolicyd)
builds without RPM support. Neither
[upstream 2.0.1](https://github.com/linux-application-whitelisting/fapolicyd/blob/v2.0.1/configure.ac)
nor [2.0.3](https://github.com/linux-application-whitelisting/fapolicyd/blob/v2.0.3/configure.ac)
provides a native pacman trust backend. The following approach remains unverified.

- Use file trust for the [exact shipped child modules](SystemDesign/Lifecycle.md#exact-child-module-trust).
  Adapt the [ONPC trust reader](../packaging/package_activation.py) to
  [Arch's unversioned `liblmdb.so`](https://archlinux.org/packages/extra/x86_64/lmdb/files/).
- Adapt [Fedora's policy handling](Fedora-Packaging.md#fedora-lifecycle) only
  where the installer can prove the machine previously had no enforcement.
  Deny the readiness probe and the selected child's blocked applications
  ahead of the rule that permits unrelated activity. Preserve existing
  administrator policy whenever it is present or its prior state is uncertain.
- Verify [boot readiness](SystemDesign/Lifecycle.md#boot-enforcement-and-recovery),
  blocking outside the launcher, access for unaffected users, rule changes
  after upgrades and restoration of the original policy on removal.

### Can the request station sign in safely?

Arch's [GDM password stack](https://github.com/GNOME/gdm/blob/51.2/data/pam-arch/gdm-password.pam)
includes `system-local-login`, which reaches
[`system-login`](https://gitlab.archlinux.org/archlinux/packaging/packages/pambase/-/raw/main/system-login).
Its required [`pam_shells` check](https://man.archlinux.org/man/pam_shells.8.en)
expects a listed login shell. The [station account](SystemDesign/Kiosk-Confinement.md#admission-and-account-integrity)
deliberately uses `nologin`. Resolve this conflict narrowly for the verified
station route. Keep `nologin` out of the global shell list and preserve
ordinary authentication and administrator restrictions.

Add an Arch adapter to the [shared PAM integration](../packaging/distro_pam.py).
Verify passwordless station access, genuine parent approval, ordinary account
access, child lock and unlock, and refusal of unintended sign-in routes.
Preserve local changes across PAM and login-manager upgrades and removal.

### Can pacman recover from interruption?

Add a rolling Arch target to the [build tooling](../tools/build_targets.py)
and a PKGBUILD using the [shared payload and lifecycle](Fedora-Packaging.md#shared-packaging-authority).
Keep `make install` as the checkout installation entry point. The package
must handle configuration, migration, reboot notices and cleanup independently
of the checkout.

Only pre-transaction [pacman hooks](https://man.archlinux.org/man/alpm-hooks.5.en)
can abort a transaction. Post-transaction hooks do not run after a failed
transaction. Verify recovery for first install, upgrade and removal, including
safe PAM restoration before the module disappears. Preserve preferences and
eligible saved time through [migration](SystemDesign/Data-Migration.md#package-lifecycle).
Follow the [removal and purge contract](SystemDesign/Package-Removal.md#remove-purge-and-retry)
for retained preferences, logs, grant retirement and explicit purge.

## Keeping up with Arch

Run these checks daily once Arch targets exist. No monitoring, builds or
publication jobs are configured for Arch.

1. Check [GNOME Kiosk releases](https://download.gnome.org/sources/gnome-kiosk/cache.json)
   and [fapolicyd releases](https://github.com/linux-application-whitelisting/fapolicyd/releases)
   for stable versions. Track Arch package changes with
   [nvchecker](https://nvchecker.readthedocs.io/en/latest/usage.html#check-arch-linux-official-packages),
   especially Mutter, GNOME Shell, Plasma, login managers, PAM and Python.
2. Build affected packages in clean Arch chroots and use a staging repository.
   Keep a frozen baseline for reproducible comparisons. Exercise Arch stable
   and testing on both GNOME and KDE in [registered VMs](Mandates/VM-Mandate.MD#target-selection).
   The testing repositories can give advance warning of changes, with no
   guaranteed lead time before they reach stable.
3. Cover fresh installs and full upgrades, reboot, station access and approval,
   sign-in and desktop selection, expiry and unlock, application blocking,
   removal and reinstall. Keep interrupted recovery in the
   [installed suite](../tests/integration/README.md) and verify customer
   outcomes through the [E2E routes](TestAutomation/README.md).
4. Alert maintainers on failures. Qualify each candidate against its target
   repositories before signing and publishing it to customers.

The initial estimate for one experienced developer was **21–41 working days
for GNOME** and **5–12 additional days for KDE**. These ranges assume reuse
of the existing product and test infrastructure. Revisit them after testing
upstream fapolicyd, station admission and pacman recovery on a clean Arch VM.
