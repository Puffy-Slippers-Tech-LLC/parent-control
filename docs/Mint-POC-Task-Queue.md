# Mint Cinnamon feasibility queue

[Master plan](Mint-POC-Plan.md) · [What counts as an answer](Mint-POC-Plan.md#what-counts-as-an-answer)

| Done | ID | Task | Requires | Scope | Estimate |
| --- | --- | --- | --- | --- | --- |
| [x] | 001 | Confirm the Mint test machines are ready | Baseline | Prove a clean, repeatable Mint 27 maintenance run | VM 91 passed twice |
| [x] | 002 | Find the smallest set of packages Mint needs | 001 | Resolve the DEB on Mint and exercise its native dependencies | 27 additions. Mint checks passed. |
| [ ] | 003 | [Follow a child from sign-in back to the same work](Mint-POC-Tasks/003.md) | 001 | Stock sign-in, lock, return, authentication and safe observation | 2–4 h |
| [ ] | 004 | [Start the right desktop without asking the child to choose](Mint-POC-Tasks/004.md) | 002, 003 | Automatic Cinnamon Wayland selection, enforcement and recovery in LightDM | 4–8 h |
| [ ] | 005 | [Check that the lock protects open work](Mint-POC-Tasks/005.md) | 003 | Native lock confirmation, direct authentication and recovery | 4–8 h |
| [ ] | 006 | [Check who can return through the sign-in screen](Mint-POC-Tasks/006.md) | 004, 005 | Retained session identity, cancellation and changes during entry | 3–6 h |
| [ ] | 007 | [Measure how much time a child actually uses](Mint-POC-Tasks/007.md) | 002, 005, 006 | Accounting, expiry, sleep, switching and interruption | 3–6 h |
| [ ] | 008 | [Open the request station safely from the sign-in screen](Mint-POC-Tasks/008.md) | 002, 004, 006 | Confined station, parent authentication, display and exit | 4–8 h |
| [ ] | 009 | [Check which apps Mint can block and close](Mint-POC-Tasks/009.md) | 002, 003 | Native and Flatpak identity, policy and other-user isolation | 3–5 h |
| [ ] | 010 | [Try reminders and requests on the child’s desktop](Mint-POC-Tasks/010.md) | 003, 008 | Cinnamon panel, notifications, shared GTK form and accessibility | 2–5 h |
| [ ] | 011 | [Check that updates and removal leave sign-in working](Mint-POC-Tasks/011.md) | 004, 005, 008, 009, 010 | Reversible integration, native package changes and recovery | 3–5 h |
| [ ] | 012 | [Follow a child through expiry, approval and return](Mint-POC-Tasks/012.md) | 006, 007, 008, 009, 010, 011 | Prove the proposed handoffs together on clean Mint boots | 4–8 h |
| [ ] | 013 | [Resolve the remaining risks before planning support](Mint-POC-Tasks/013.md) | 012 | Challenge the decisions and map every required outcome to implementation | 2–4 h |
| [ ] | 014 | [Write the Mint implementation plan](Mint-POC-Tasks/014.md) | 013 | Create and validate the complete unstarted Mint 27+ execution plan | 3–6 h |

## Working decisions

Use a short paragraph or small table per question, keyed by task ID. Keep
the current decision, control and contrasting observation, critical ordering
or measured bound, source and interface, and implementation consequence.
Distinguish a live finding from a proposed policy and a future acceptance
check. Include any decision from the developer that changes the scope.
Keep raw diagnostics in the maintained tools. Task 014 carries the decisions
into the new plan so it stands alone.

### 001 — Mint maintenance baseline

- `m27` (`mint27-x86_64`) has one eligible guest, `onpc-Mint27-91`, on
  `local` with the `general` tag. Use `--vm '91'` for maintenance and include
  `local` if filtering a family-aware command by host. Run again on 91 after
  restoration. Parallel Mint runs need another prepared member.
- The `vm_config_general_m27` profile selects `linuxmint-27-cinnamon-64bit.iso`.
  Provisioning checks the volume and Cinnamon edition, copies the Casper
  filesystem with Mint's archives and preferences intact, removes the ISO's
  live packages, and checks LightDM and both session entries on disk. The
  Ubuntu 26.04 DEB and `common/ubuntu/common` fixtures are shared inputs.
  Preparation separately verifies Mint identity, `adm` and `sudo` for the
  administrators, and captures the powered-off `onpc_baseline` snapshot. Both
  starts validated the pin and product-free schema 4 baseline. The running
  guest had no host filesystem share or attached host device. SPICE remained
  available with file transfer disabled. [Provisioning and baseline contract](../tests/integration/Environment.md#baseline-only-maintenance)
- The guest reported Mint 27 Adrien Cinnamon on Ubuntu Resolute, x86_64 and
  kernel `7.0.0-56-generic`, with `en_US.UTF-8` and US X11 keys. LightDM ran
  Slick Greeter on X11. `loginctl` identified the active local greeter on
  `seat0`, and `/sys/class/tty/tty0/active` independently confirmed its VT.
  LightDM's effective default was `cinnamon`. The X11 and Wayland entries
  launch `cinnamon-session-cinnamon` and `cinnamon-session-cinnamon --wayland`.
  AppArmor was active and enforcing profiles. Logind and AccountsService were
  active. Login and lock PAM files are `/etc/pam.d/lightdm` and
  `/etc/pam.d/cinnamon`. Cinnamon's schema defaults showed lock enabled with a
  zero-second delay after the 900-second idle interval. A desktop sign-in and
  lock still need their own live checks. [Mint 27 release notes and integrated locker](https://www.linuxmint.com/rel_adrien_cinnamon_whatsnew.php)
- APT's Mint Adrien backports supplied Cinnamon `6.8.7+mint27`, Cinnamon
  Session `6.8.1+mint27`, Muffin `6.8.9+mint27` and Slick Greeter `2.2.15+mint27`.
  The packaged changelogs record the Cinnamon return-to-login change, the
  Cinnamon Session Wayland logout wait and the Slick Greeter live-user fix at
  those versions. LightDM `1.32.0+mint1+mint27` came from Adrien `upstream`.
  Its installed Debian changelog records the Mint shared-data security patch
  over Resolute `1.32.0-6ubuntu4`. Cinnamon 6.8 includes its locker, and the
  separate `cinnamon-screensaver` package is absent. [Cinnamon tag](https://api.github.com/repos/linuxmint/cinnamon/git/ref/tags/6.8.7) · [Cinnamon Session tag](https://api.github.com/repos/linuxmint/cinnamon-session/git/ref/tags/6.8.1) · [Muffin tag](https://api.github.com/repos/linuxmint/muffin/git/ref/tags/6.8.9) · [Slick Greeter tag](https://api.github.com/repos/linuxmint/slick-greeter/git/ref/tags/2.2.15) · [LightDM base tag](https://api.github.com/repos/canonical/lightdm/git/ref/tags/1.32.0)
- Preparation supplies two administrator and two standard fixtures, welcome
  suppression, SSH, the SPICE agent, and system Flatpak A/H/S apps and runtime.
  Use the [private fixture credential route](../tests/README.md#controlling-a-manually-started-vm)
  and the guarded graphical recipient checks for subsequent authentication.
  The guarded SSH connection worked. No product package, product state or
  integration hooks were found. Mint's Snap restriction remained active.
  Malcontent and GNOME Kiosk had Resolute candidates but were absent from the
  guest and its APT cache. The cache held some native DEBs, including Slick
  Greeter and `xdg-dbus-proxy`. The installed Flatpak fixtures are present locally.
  An offline DEB closure and native enforcement fixtures remain unqualified.
- Use `tools/test-vm --vm '91' start`, then guarded `exec` for the live reads.
  Keep Watch active. Its initial feed disconnected during handoff, and the
  shutdown collectors published live frames before disconnecting. One owned
  `reboot` changed the boot ID, preserved the prepared machine identity and
  returned to the active greeter. Each `stop` passed the baseline restoration
  audit, and `status` confirmed the guest was off. This establishes stock Mint
  maintenance readiness for the investigation.

### 002 — Native package closure on Mint 27 Cinnamon

Use the existing Ubuntu 26.04 DEB's [relationships](../debian/control) with
these changes for the Mint pairing. Replace `gdm3 | sddm` with `lightdm`,
and `gnome-shell | plasma-session-wayland` with
`cinnamon, cinnamon-session, slick-greeter`. Omit the Qt Layer Shell
alternative and both Ubuntu notifier packages for this pairing. Depend on
`mate-polkit`, which already supplies
`/usr/libexec/polkit-mate-authentication-agent-1` on Mint. The current
station service invokes that executable directly, and
`mate-polkit-bin` only adds a launcher wrapper. Cinnamon supplies its own
desktop agent. Keep GNOME Kiosk and both GNOME Session packages for the
dedicated station, plus the remaining shared dependencies. Preserve the
other pairings' requirements in the implementation.

| APT transaction on the prepared baseline | New packages | Archive / added disk |
| --- | ---: | ---: |
| Current Ubuntu 26.04 DEB relationships, with recommendations | 147 | 126.58 / 315.31 MB |
| Current relationships with SDDM and Plasma selected, with recommendations | 602 | 375.15 / 1,330.03 MB |
| Mint candidate, with recommendations | 34 | 37.90 / 146.07 MB |
| Mint candidate, required packages only | 27 | 37.58 / 143.80 MB |

- All four simulations had zero removals and upgrades. The current DEB
  selected GDM, GNOME Shell and Ubuntu Session. Choosing SDDM and Plasma
  selected Qt Layer Shell and the KDE Polkit agent. The Mint candidate kept
  the stock greeter and desktop. Its seven optional additions were the two
  GNOME Kiosk sample sessions, GNOME Text Editor and its three libraries,
  and `systemd-oomd`. Keeping `update-notifier-common` alone added ten
  packages with recommendations, including Ubuntu's release-upgrade tools.
  The native DEB payload audit found no overlapping files.
- On VM 91, `apt-get -s satisfy` resolved the exact binary relationships.
  Use `apt-get --download-only --no-install-recommends --no-remove satisfy`
  with the candidate relationships in an owned maintenance guest, then
  `apt-get --no-download --no-install-recommends --no-remove satisfy` for
  the reviewed transaction. This used signed Mint Adrien and Ubuntu Resolute
  archives under the guest's existing pins. The live install added the 27
  packages and the wrapper as a comparison, then removed the wrapper and
  retested. A fresh restored baseline reproduced the 27-package closure.
- `cinnamon-common` owns the X11 and Wayland entries. `cinnamon` owns their
  wrapper, and `cinnamon-session` supplies the session binary. LightDM
  loaded Slick Greeter on the active X11 VT after reboot. Its native session
  catalogue still contained both Cinnamon choices, the configured default
  was `cinnamon`, and the account provider listed the same five local
  accounts. The `sudo` group agreed with AccountsService administrator
  flags. eCryptfs was available in the kernel and its PAM hooks remained
  intact. The prepared accounts used ordinary ext4 homes, so encrypted
  home unlock remains unmeasured.
- Resolute's GNOME Kiosk `50.0-1` and GNOME Session `50.1-0ubuntu0.2`
  supplied the compositor, session executable and user targets. GJS
  `1.88.0-1` and Python GI imported GTK, Adwaita, GStreamer, Malcontent
  and WebKit. A GTK/WebKit sample mapped on the headless Kiosk Wayland
  display after reboot without the wrapper. This exercised the libraries
  and compositor. The dedicated station's greeter handoff and authentication
  remain checks for task 008.
- Malcontent `0.14.0-0ubuntu1.2` initially lost its bus names. Reloading
  the system bus after its service users existed and starting the timer,
  extension agent and web service brought all three up. They exit cleanly
  when idle and activate on demand. AccountsService `23.13.9-8ubuntu5.2`
  exposed the packaged extensions. LightDM's PAM account check allowed the
  unrestricted standard account. A timer query allowed self and administrator
  reads and refused a different standard account, including after reboot.
  Resolute's fapolicyd `1.3.6-1` shipped disabled, with sample rules but no
  active rule directory. Compile rules before starting it, and wait for a
  real decision after the daemon builds its trust database. A disposable
  UID-scoped rule denied one account's execution and allowed the same file
  for another. This passed again after reboot. Follow the existing
  [activation ordering](../packaging/lifecycle/postinst.in).
- Mint Update Manager `7.1.14` uses Mint's APTKit `1.1.9`. Its restart
  banner follows its kernel and NVIDIA update rules. For the future Mint
  DEB, have the [package lifecycle](../packaging/ubuntu.inc) write the
  standard `/run/reboot-required` and `/run/reboot-required.pkgs` markers
  directly when the Ubuntu helper is absent. Keep the product's transaction
  notice and verify presentation through Mint's update route in task 011.
  Ubuntu still lists the measured Malcontent version as affected by
  CVE-2026-44931. Apply the
  [supported-package review policy](Threat-Model.md#supported-claims-limitations-and-release-blockers).
  [Ubuntu advisory](https://github.com/canonical/ubuntu-security-notices/blob/main/osv/cve/2026/UBUNTU-CVE-2026-44931.json)
