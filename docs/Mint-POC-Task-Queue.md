# Mint Cinnamon feasibility queue

[Master plan](Mint-POC-Plan.md) · [What counts as an answer](Mint-POC-Plan.md#what-counts-as-an-answer)

| Done | ID | Task | Requires | Scope | Estimate |
| --- | --- | --- | --- | --- | --- |
| [x] | 001 | Confirm the Mint test machines are ready | Baseline | Prove a clean, repeatable Mint 27 maintenance run | VM 91 passed twice |
| [ ] | 002 | [Find the smallest set of packages Mint needs](Mint-POC-Tasks/002.md) | 001 | Resolve the DEB on Mint and exercise its native dependencies | 2–4 h |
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
