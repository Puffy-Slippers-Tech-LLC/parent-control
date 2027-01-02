# Mint Cinnamon feasibility queue

[Master plan](Mint-POC-Plan.md) · [What counts as an answer](Mint-POC-Plan.md#what-counts-as-an-answer)

| Done | ID | Task | Requires | Scope | Estimate |
| --- | --- | --- | --- | --- | --- |
| [x] | 001 | Confirm the Mint test machines are ready | Baseline | Prove a clean, repeatable Mint 27 maintenance run | VM 91 passed twice |
| [x] | 002 | Find the smallest set of packages Mint needs | 001 | Resolve the DEB on Mint and exercise its native dependencies | 27 additions. Mint checks passed. |
| [x] | 003 | Follow a child from sign-in back to the same work | 001 | Stock sign-in, lock, return, authentication and safe observation | Stock paths observed on VM 91. Worker bindings open. |
| [x] | 004 | Start the right desktop without asking the child to choose | 002, 003 | Automatic Cinnamon Wayland selection, enforcement and recovery in LightDM | Shown on VM 91. Three stock LightDM limits recorded. |
| [x] | 005 | Check that the lock protects open work | 003 | Native lock confirmation, direct authentication and recovery | Lock, gate and relock shown on VM 91. Two decisions for 013. |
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

### 003 — Stock sign-in, lock and return

Results are live on VM 91, on one boot from the restored baseline, unless
marked temporary, source or open. Builds: Slick Greeter `2.2.15+mint27`,
LightDM `1.32.0+mint1+mint27`, Cinnamon `6.8.7+mint27`, Cinnamon Session
`6.8.1+mint27`, polkitd `127+mint3+mint27` and MATE Polkit
`1.26.1+mint2+mint27`. The repository has no LightDM, Slick Greeter or
Cinnamon prompt adapter, so the protected worker could not drive these
prompts. The probes used guest-only fixture passwords under the developer's
[temporary-password permission](Mint-POC-Plan.md#live-investigation). This
gives no installed worker qualification.

#### Prompt owners and bindings

| Prompt | Owner and stack | Accessible recipient | Challenge and independent result |
| --- | --- | --- | --- |
| Sign-in and return | `/usr/sbin/slick-greeter` as `lightdm` in a logind `greeter` session, always X11. PAM `lightdm`: `common-auth`, `common-account`, optional keyring. | App `slick-greeter`, frame “Login Screen”. One focused `password text` named “Enter password for DISPLAY NAME”, beside the selected account's label. | LightDM log: `Greeter start authentication for USER`, then `Session pid=N: Started with service 'lightdm', username 'USER'`. Bind N and its start time. Result: `Authenticate result for user USER`, `Greeter requests session NAME`, then a logind session led by N. |
| Direct unlock | The `cinnamon` process, which owns `org.cinnamon.ScreenSaver`. Its child `/usr/libexec/cinnamon/cinnamon-screensaver-pam-helper` runs as the session user. PAM `cinnamon`: `common-auth` and optional keyring, with no account stack. | App `cinnamon`. The session owner's display name above one unnamed, focused `password text`. | Session ID, `GetActive` true, logind `LockedHint=yes`, and the helper's PID and start time. Result: `GetActive` false, `LockedHint=no`, helper exit, same session timestamp and leader. |
| Administrator approval | Cinnamon's built-in agent in the same `cinnamon` process. polkitd starts a `polkit-agent-helper@….service` unit that names the agent process and user. PAM `polkit-1`: `common-auth`, `common-account`. | App `cinnamon`. “Authentication Required”, the action message, a button naming the account, one focused `password text`, Cancel and Authenticate. | Helper unit instance and the shown account. Nothing outside the dialog names the account before input. Result: the requesting unit's exit status and the `pkexec` journal line. polkitd logged no success line. |

- Read each prompt from its owner's own accessibility bus. Run as the owner
  with `XDG_RUNTIME_DIR=/run/user/UID` and
  `DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/UID/bus`, using `Atspi` 2.0
  through Python GI. Only the character count of a masked field was read.
  A root uinput keyboard delivered keys to the X11 greeter and to Wayland
  Cinnamon. Each delivery took two matching checks of account, challenge and
  focused empty field, one delivery from a root-only file, a count check,
  then Enter.
- Each prompt refused with nothing typed when the shown account differed
  from the intended one, and when the challenge changed between the two
  checks. The change was a new selection or Escape at the greeter, and
  Escape at the locker and the approval dialog. The same route then passed
  the positive control on each prompt.
- Greeter limits: Up and Down change the selection. Every selection change,
  Escape and failed attempt ends the challenge and starts a new PID, so an
  earlier observation is void. Escape also clears typed text. A wrong entry
  logged `Authentication failure`, showed “Invalid password, please try
  again” and opened a new challenge with no session. The greeter's
  `last-user` state follows the selection, not the last sign-in. One greeter
  crash restarted LightDM in the first attempt and did not recur. Reacquire
  the seat, greeter owner and challenge after any restart.
- Locker limits: the dialog and helper exist only after a wake.
  `SimulateUserActivity` woke it, but once the seat had been idle for 30
  seconds the dialog hid again at once and the helper logged
  `conversation failed`. A first printable key lands in the field, so wake
  with one non-printing key. The dialog hides after 30 idle seconds and
  cancels the helper. A wrong entry kept the lock, cleared the field, showed
  “Incorrect password.” and logged `pam_unix(cinnamon:auth): authentication
  failure`, and the same helper kept prompting. Hidden warning labels still
  report as showing. The dialog's buttons expose no accessible action.
- Approval limits: `pkexec /usr/bin/true` from the standard fixture resolved
  `unix-session:N`. Stock `49-ubuntu-admin.rules` offers members of `sudo`,
  and the dialog preselected the provisioning administrator, not a parent
  fixture. Its account button has no accessible action, so the stock prompt
  could not be pointed at the intended parent and input was refused. Escape
  gave `pkexec` exit 126 and polkitd's “FAILED to authenticate”. Temporary
  change: a rule naming one parent fixture as the only administrator made the
  prompt show that parent. A wrong entry then showed “Sorry, that didn't
  work. Please try again.”, logged `pam_unix(polkit-1:auth): authentication
  failure` for that parent and started a new helper instance. The correct
  entry ran the command. The rule was removed.
- MATE Polkit's `/usr/libexec/polkit-mate-authentication-agent-1` autostarts
  only in MATE and ran in neither Cinnamon session. Task 008 owns its live
  qualification.

#### Session choice

- Entries are `cinnamon` (“Cinnamon”), `lightdm-xsession` (“Default
  Xsession”) and `cinnamon-wayland` (“Cinnamon (Wayland)”). The greeter's
  “Session Options” button accepts an accessible click and lists “Cinnamon
  (Default)”, “Cinnamon (Wayland)”, “Default Xsession” and “Back”. A choice
  stays in the greeter until success and does not restart the challenge. The
  button is disabled for an account with a retained session.
- A never-used standard fixture had no `.dmrc` and an empty `XSession`. An
  untouched sign-in logged `Greeter requests session cinnamon` and ran
  `lightdm-session cinnamon-session-cinnamon` on the greeter's X server.
  Logind showed service `lightdm`, desktop `cinnamon`, type `x11`, `seat0`,
  VT 7 and a leader equal to the challenge PID.
- Choosing “Cinnamon (Wayland)” logged `Greeter requests session
  cinnamon-wayland` and `Creating display server of type wayland` on a new
  VT, and ran the same command with `--wayland`. Logind showed desktop
  `cinnamon-wayland` and type `wayland`. The session had
  `XDG_SESSION_TYPE=wayland`, `WAYLAND_DISPLAY=wayland-0`, rootless Xwayland
  on `:0` and `XDG_CURRENT_DESKTOP=X-Cinnamon`. The greeter's X server stopped.
- On success LightDM wrote the choice to the home `.dmrc`,
  `/var/cache/lightdm/dmrc/USER.dmrc` and AccountsService `XSession`.
  `Session` stayed empty. After a normal sign-out the chooser focused
  “Cinnamon (Wayland)”, and an untouched sign-in requested `cinnamon-wayland`
  again with a new session ID, timestamp and leader. The second standard
  fixture, never signed in, still got `cinnamon` on X11. The choice is per
  account.
- Temporary changes on the signed-out account: setting only `XSession`
  through `org.freedesktop.Accounts.User.SetXSession` moved the greeter's
  default. Changing only both `.dmrc` files did not. With all three records
  naming a missing entry, the chooser focused “Cinnamon (Default)”, the
  sign-in requested `cinnamon`, X11 started and all three were rewritten to
  `cinnamon`.
- For 004: `XSession` is the per-account preselection, and it is only a
  hint. The chooser overrides it. A missing entry silently becomes X11 and
  the Wayland choice is forgotten. Enforce on the actual logind type and
  desktop. Open: whether the child can rewrite their own `XSession`.

#### Lock, switch and return on Wayland

- The draft was `xed --new-window` (xed `3.9.5`) in a transient user unit,
  identified by PID, start time and Cinnamon window sequence. Text went in
  only after two focus checks.
- `cinnamon-screensaver-command --lock` set `GetActive` true and
  `LockedHint=yes`. A direct unlock kept the session timestamp, leader and
  draft. New text reached the same draft.
- After a lock, `dm-tool switch-to-greeter` with
  `XDG_SEAT_PATH=/org/freedesktop/DisplayManager/Seat0` made LightDM log
  `Locking login1 session N` and start a new X greeter on a free VT. The
  session stayed `online` and locked. Source: Cinnamon's Switch User locks,
  then calls `org.freedesktop.DisplayManager.Seat.SwitchToGreeter`.
- On return through the greeter LightDM logged `Returning to existing user
  session`, `Unlocking login1 session N` and `Activating VT 8`. `LockedHint`
  and `GetActive` cleared at once. **Cinnamon did not ask again.** Source:
  the [locker](https://github.com/linuxmint/cinnamon/blob/6.8.7/js/ui/screensaver/screenShield.js)
  unlocks on logind's `Unlock` signal without a password. The session
  timestamp and leader and the draft's PID, start time and window were
  unchanged on two separate returns, and new text reached the draft each
  time. On the second, Mint's Update Manager window had focus and the typing
  guard refused until the draft was refocused.
- Cancel: Escape at the return prompt, with an entry typed but not
  submitted, cleared the field and restarted the challenge. The retained
  session stayed online, locked and unchanged. The second standard fixture
  then returned to its own retained X11 session the same way, and its
  desktop answered.
- Sign-out: the unsaved draft registered a session inhibitor, “There are
  unsaved documents”. `Logout(0)` on `org.gnome.SessionManager` opened
  Cinnamon's “Log Out” dialog with Cancel, Switch User and Log Out. Log Out
  then showed “Some applications are busy or have unsaved work.” and listed
  the editor. Escape returned the session to running with the draft intact.
  “Ignore and continue” ended the session, discarded the draft with no saved
  file and started a new greeter. The other account's session remained. The
  next sign-in was a new session with no draft.
- A no-prompt sign-out with that inhibitor stalled twice.
  `cinnamon-session-quit --logout --no-prompt` and `Logout(1)` returned
  success, showed no dialog and left the desktop running. `IsSessionRunning`
  turned false. Every later request, including `--force`, was rejected with
  “Logout interface is only available during the Running phase” while the
  helper still exited 0. `org.cinnamon.SessionManager.EndSessionDialog.Cancel`
  restored the running phase. Without an inhibitor `Logout(1)` ended the
  session within seconds. Confirm a sign-out through logind, never through
  the helper's exit status.

#### Other sign-in paths

| Path | State on VM 91 | Stack and safe observation |
| --- | --- | --- |
| Automatic sign-in | Off. No `autologin` key in `lightdm --show-config` and no `autologin` group. | PAM `lightdm-autologin` permits without a password once configured. Read the effective configuration and LightDM's log. |
| Guest session | Unavailable. No `guest-account` script and no guest entry in the greeter. | LightDM guest hooks. Same reads. |
| Empty password | Off for the fixtures: `passwd -S` reports `P`. No `nopasswdlogin` group or PAM group bypass. | `pam_unix.so nullok` in `common-auth` would accept an empty password in every stack. Read the state field only. Not exercised. |
| Fingerprint | Disabled, and the VM has no reader. Fingwit `1.1.4+mint27`, fprintd `1.94.5` and both PAM modules are installed. Their profiles are `Default: no` and absent from `common-auth`. `fprintd-list` found no device. | Once enabled, `pam_fingwit.so` and `pam_fprintd.so` become primary authentication for the greeter, locker, approval, `sudo` and console together. Needs a reader. Open. |
| Token, directory or face sign-in | Not installed: `libpam-u2f`, `libpam-sss`, `howdy`. | Package query. |
| Unlock without a password | Enabled by design through logind's `Unlock` signal. The user can also turn off `lock-enabled`. Defaults: lock on, zero delay, 900-second idle, lock on suspend. All `org.cinnamon.desktop.lockdown` keys are false. | Cinnamon locker and `gsettings`. Task 005 chooses the gate. |
| Text console | Enabled: `getty@tty1` and logind's on-demand VTs. | PAM `login`: `common-auth`, `common-account`. Would appear as a logind `tty` session. Not exercised. |
| Remote sign-in | SSH comes only from test preparation. LightDM's XDMCP and VNC are off. | Not a stock path. |
| Recovery boot | Present: hidden GRUB menu with zero timeout, no GRUB password and two recovery entries. Root is locked and the recovery `root` option runs `sulogin`. | Needs the boot console. Not exercised. A physical-access case for the threat model. |

Mint also ships passwordless `sudo` entries for four fixed maintenance
commands and a Polkit rule for Flatpak metadata updates. Neither opens a
session. The keyring and eCryptfs PAM hooks are side effects of
authentication, not separate paths.

#### Consequences and open points

- Order for 012: select the child at the greeter, check the session choice,
  sign in, check logind, open the draft, lock, unlock directly, switch to
  the greeter, return, repeat with the second account, cancel once, sign out
  and sign in fresh.
- Installed E2E needs new bindings for Slick Greeter, the Cinnamon locker
  and the Cinnamon approval dialog. The bindings table is the candidate proof
  set. None is qualified in the sealed worker.
- For 005: direct unlock runs no PAM account stack. Return through LightDM
  skips the locker's own check. `org.Cinnamon` offers `Eval` to any client
  in the session. Source: locked-state persistence and the backup locker
  are X11-only. Judge the lock against a same-user attacker and a locker
  crash on Wayland.
- For 006: LightDM's authentication is the only gate on return. Bind the
  returning account to the retained session's owner in LightDM's log and
  logind.
- For 008 and 010: a standard user's approval prompt names an administrator
  chosen by Polkit, and automation cannot change it. Use a route that names
  the intended parent.
- Open: fingerprint with hardware, empty-password and console sign-in,
  recovery boot, and the child's ability to rewrite `XSession`.

### 004 — Automatic Cinnamon Wayland at sign-in

Results are live on VM 91, on one boot from the restored baseline, unless
marked source, fixture or open. Builds are those of 003, with AccountsService
`23.13.9-8ubuntu5.2`, libpam-modules `1.7.0-5ubuntu3.2` and libpam-systemd
`259.9-0ubuntu0.1`. No product code ran. The fixture was a root shell hook
called through `pam_exec` from temporary lines in `/etc/pam.d/lightdm` and
`/etc/pam.d/lightdm-autologin`. It answered from fixed lists of limited,
zero-time and policy-unavailable accounts and wrote journal markers. Prompts
used 003's guarded driver and guest-only passwords. Everything was removed,
`dpkg --verify` was clean and a stock sign-in and sign-out passed before stop.

**Proposed policy.** The broker selects, the PAM session step enforces, and
both repair. No one picks a session, and no machine-wide setting changes.

- Selection: the broker calls `org.freedesktop.Accounts.User.SetXSession`
  with `cinnamon-wayland` for that child when limits turn on, by the parent
  switch or a station approval, and again at every session step.
- Enforcement: the module's session step, placed as the first `session` line
  of both LightDM services. It admits a limited child only for service
  `lightdm`, `XDG_SESSION_TYPE=wayland` and `DESKTOP_SESSION=cinnamon-wayland`.
  An allowlist also refuses entries installed later.
- Time and unavailable policy: the account step, the only place where the
  greeter shows the product's text.

#### Decision table

| Service and phase | Trusted inputs | Decision | Saved choice | Visible result |
| --- | --- | --- | --- | --- |
| `lightdm` auth | Account and service. No desktop yet. | Stock password check. Never consume time. | Untouched | Wrong entry: “Invalid password, please try again” and a new challenge. |
| `lightdm` account | The same, plus the broker's policy. The greeter names the desktop only after this step. | Refuse no time and unavailable policy with a PAM text. Never consume time. A wrong desktop, a missing entry or a return to a retained session can still follow. | Untouched. LightDM has not written yet. | The text replaces the stock error on the same screen, for example “User ‘NAME’ has no time remaining”. Without a text the screen shows the wrong-password message. |
| LightDM, between account and session | Not a hook. | Writes the requested entry when it differs from the saved one, resolves the entry, then looks for a retained session. | `XSession` and both `.dmrc` files, even for a choice that is then refused or missing. | Missing entry: “Failed to start session”. Retained session: return with no session step. |
| `lightdm` session, first line | Service, account, `XDG_SESSION_TYPE`, `DESKTOP_SESSION` and `XDG_VTNR`, set by the root daemon from the entry's directory and file name. No logind session yet. The PAM process becomes the logind leader. | Admit only the paired Wayland entry for a limited child. **The broker may consume saved time here, after these checks.** | Rewritten to `cinnamon-wayland`, 43–91 ms after LightDM's write on a refusal. | A refusal shows no text. A new sign-in screen opens with the account selected and an empty field. |
| `lightdm-autologin` auth and account | Account and service. | Always pass a limited child, whatever the time or policy state. Refusing here loops LightDM (below). | Untouched | None |
| `lightdm-autologin` session | As the session row. | Refuse every limited child. | Unchanged | The sign-in screen, with the child selected. |
| Other services, account | Account and service. | Refuse a limited child. `polkit-1` and `systemd-user` pass. | Not involved | The service's own failure. |

#### Order and influence

- Stock order for one sign-in, in journal time: credential success, account
  check 5 ms later, LightDM's `SetXSession` at 14 ms, session hook at 47 ms,
  `pam_unix` session open, logind `New session` at 54 ms, last session line
  at 178 ms with the session ID set, `~/.xprofile` at 293 ms and
  `~/.xsessionrc` at 477 ms. The compositor started after both files.
- `/usr/sbin/lightdm-session` wraps every entry, X11 and Wayland. It runs as
  the user, sources `~/.profile`, `~/.xprofile` and the `Xsession.d` scripts,
  then replaces itself with the session command. The child's startup markers
  ran before Cinnamon on both types. A wrapper in the desktop entry is
  therefore too late, and the root session step is the last reliable check.
- The child controls the chooser, their startup files and their own
  `XSession`. A `SetXSession` call from the child's session succeeded for
  their own account and failed with “Authentication is required” for another
  account. A planted `~/.pam_environment` naming Wayland did not change what
  the first session line saw for a deliberate X11 choice. A saved preference
  alone cannot enforce anything.
- LightDM skips its write when the request equals the saved value. The
  `.dmrc` files change only with LightDM's own write, so they went stale and
  named X11 or a refused entry. The greeter followed `XSession` every time.

#### Selection without a choice

Each case used the fixture transition and an untouched session menu. The
first three needed one authentication. Every Wayland entry showed logind type
`wayland`, desktop `cinnamon-wayland`, the child's UID and a compositor with
`XDG_SESSION_TYPE=wayland`.

| Start state | Transition | Result |
| --- | --- | --- |
| First child fixture in stock X11 with an unsaved editor draft, choice remembered as `cinnamon` | During that session | Session, compositor and draft unchanged. The next fresh sign-in opened Wayland. |
| Second child fixture, never signed in, empty `XSession` | Sign-in screen open on another account | Selecting the child and signing in opened Wayland. |
| Second child fixture remembering X11 | Another account's session occupied the seat, as the station does | After that session ended, the child's sign-in opened Wayland. |
| First child fixture remembering X11 | Sign-in screen open **with that child already selected** | The screen requested `cinnamon`. Refused once without a text, then the new screen opened Wayland. |

- The system default stayed `user-session=cinnamon`. A never-used parent
  fixture kept an empty `XSession`. An unrestricted child fixture kept
  `cinnamon` and still got X11, including while the other child was limited.
- Source: [Slick Greeter](https://github.com/linuxmint/slick-greeter/blob/2.2.15/src/user-list.vala)
  copies an account's session only when the selection changes. Moving the
  selection, Escape or any new sign-in screen reads the new value.
- Rejected refresh: `org.freedesktop.DisplayManager.Seat.Lock` replaced the
  open screen in 0.3 s and the new one requested `cinnamon-wayland`. LightDM
  then logged `Returning to existing user session` for the replaced screen's
  unfinished sign-in and failed that attempt too. The greeter's own
  `SetActiveEntry` bus method is private and was not tried.
- The real station and broker calls belong to 008 and 012. The fixture used
  the same `SetXSession` call for both triggers.

#### Refusal and recovery

- Zero time after a correct password: account refusal, the product's text,
  the same screen and a new challenge. No LightDM write, session step, logind
  session or startup marker followed.
- Unavailable policy without a text looked like a wrong password. With a
  text the screen showed it. The logs separated all three: `pam_unix`
  authentication failure, the time marker, and the policy marker with
  `System error` in LightDM's log. The module must send a text for both
  refusals.
- A deliberate “Cinnamon (Default)” and a harmless Wayland entry added after
  setup were both refused at the session step, with `XSession` already
  naming Wayland. LightDM had saved each choice first, and the hook rewrote
  it. Neither started a logind session, a startup marker or its command.
- A child who rewrote their own `XSession` to X11 was refused once. The next
  untouched sign-in opened Wayland.
- Wayland entry removed while the screen already held it: LightDM logged
  `Can't find session` and the screen showed “Failed to start session”. No
  desktop started.
- Wayland entry removed before the screen started: the greeter fell back to
  `cinnamon`, and the session step refused it. X11 never started. After the
  entry returned, that open screen asked for X11 once more. The next screen
  requested Wayland and the desktop opened. Recovery needs no choice.

#### Stock LightDM 1.32 limits

1. **Open screen, child already selected.** One silent refusal, then
   automatic recovery (above). No supported interface was found that
   refreshes the screen.
   By inspection, reaching it takes raw VT switching by the parent between
   the switch and the child's sign-in. Any starting session, the station's
   included, stops the open screen. Open for 013: accept this as a stated
   limit or keep it open.
2. **Automatic sign-in refused before the session step.** With a Wayland
   choice, an account-step refusal made LightDM log `Failed to start session,
   starting greeter` 4,496 times in about 70 seconds at full CPU. It showed
   no sign-in screen and ignored SIGTERM. Source:
   [`switch_to_greeter_from_failed_session`](https://github.com/ubuntu/lightdm/blob/1.32.0/src/seat.c)
   starts a display server for the failed session when the server cannot be
   shared. Refusing only at the session step showed the sign-in screen in
   0.3 s with the child selected. The unrestricted child's automatic sign-in
   still reached X11. By the same source path, any failure of this service's
   auth or account step loops once Wayland is the saved choice, so the module
   must pass those steps.
3. **Unfinished sign-in kept as a session.** After `Can't find session`, the
   next correct password on the same screen logged `Returning to existing
   user session` and a failed assertion. The seat then had no session and no
   sign-in screen until LightDM restarted. Source: `greeter_start_session_cb`
   returns without stopping the authenticated session, and
   `find_user_session` matches any unfinished session by account name. This
   is stock behavior once the saved entry disappears under an open screen.
   The entry belongs to `cinnamon-common`. Task 011 checks that product
   updates and removal never remove or rename it.

#### Active X11 and return

- Limits turned on during X11 use left the session ID, leader, compositor
  and the editor's unsaved document untouched. Sign-out was then held by the
  editor's “There are unsaved documents” inhibitor, as in 003. The probe
  closed its editor and ended that session through logind.
- For 006: return to a retained session ran only the `lightdm` auth and
  account steps. LightDM ignored the requested entry, logged `Returning to
  existing user session` and `Unlocking login1 session`, and ran no session
  step. The retained X11 session came back with the same ID and compositor.
  The account step must decide a return from logind's record of that
  account's session on the seat. Limit 3 shows LightDM can mistake an
  unfinished sign-in for a retained session.
- For 007: a kept X11 session has no entry event when limits turn on.
  Accounting must start at the transition for a session that is already
  active, and on return when logind reports it active and unlocked. Expiry
  of a kept X11 session needs its own check. For a new session, consume
  time only at the session step.

#### Other routes

- `common-account` is included by `login`, `sshd`, `su`, `sudo`, `cron`,
  `cups`, both LightDM services, `polkit-1` and `systemd-user`. Cinnamon's
  unlock service `cinnamon` has no account stack. Task 005 owns that gate.
- Fixture: a disposable `onpc-poc-console` service with `common-auth`,
  `common-account` and the account rule. A root PAM client ran it. The
  limited child was refused, also after a correct password. The unrestricted
  child, both parent fixtures and root passed.
- Fixture: a temporary `/etc/pam.d/polkit-1` with the stock content and the
  same rule. The limited child authenticated and passed, also at zero time.
  A parent passed. The transport's `sshd` and the shared stacks stayed stock.
- Joining `common-account` through `pam-auth-update`, as on Ubuntu, reaches
  every listed service. The module must keep passing `systemd-user` and
  `polkit-1`, as the [session gate](SystemDesign/Screen-Time.md#session-gate)
  already does. Refusing `systemd-user` would break the child's own session.

#### Reproduction for 012

- Session lines, first in both LightDM services:
  `session [success=1 default=ignore] pam_exec.so quiet HOOK session`, then
  `session requisite pam_deny.so`. Account lines after `@include
  common-account`: `account [success=ok default=die] pam_exec.so quiet
  stdout HOOK available`, `account [success=1 default=ignore] pam_exec.so
  quiet stdout HOOK time`, then `account requisite pam_deny.so`. The hook's
  output becomes the greeter's text.
- Transition as root: `busctl call org.freedesktop.Accounts
  /org/freedesktop/Accounts/UserUID org.freedesktop.Accounts.User
  SetXSession s cinnamon-wayland`. Watch writes with `dbus-monitor --system`
  on that member. LightDM's writes come from its own bus name.
- Automatic sign-in: a temporary `lightdm.conf.d` file with `[Seat:*]`,
  `autologin-user=USER` and `autologin-user-timeout=0`, then restart LightDM.
  Keep the refusal at the session step.
- Confirm entry through logind type, desktop, UID and leader, and the
  compositor's environment. Confirm a refusal by the absence of a logind
  session and of the startup markers.
- Driver: a key press racing the accessibility reader's disconnect crashed
  the greeter once in `gtk_main_do_event`, and LightDM restarted. Waiting
  1.5 s after each read avoided it in every later delivery. The chooser
  listed the added entry on the next sign-in screen. An already open screen
  was not checked.

#### Open points

- For 013: limit 1, and whether the Parent App should warn about automatic
  sign-in, which is refused for a limited child.
- Not staged: a saved `XSession` naming a missing entry before the
  transition. The transition overwrites that property, and the missing
  Wayland entry covered the fallback.
- Session-step text is dropped by LightDM (source). The hook sent none here.
- Fingerprint, empty-password and console sign-in stay open from 003.

### 005 — Lock, direct unlock and recovery

Results are live on VM 91, on one boot from the restored baseline, unless
marked source, fixture, proposed or open. Builds are those of 003, with
systemd `259.9`, libpam `1.7.0`, dbus-daemon `1.16.2` and `ptrace_scope=1`.
The installed locker scripts matched upstream 6.8.7 and `/etc/pam.d/cinnamon`
matched its package. No product code ran. The fixtures were temporary lines
in `/etc/pam.d/cinnamon` built from stock modules (`pam_exec` with a
root-owned hook, `pam_access`, `pam_deny`, `pam_nologin`), a fixed decision
file standing in for the broker, and a temporary system-bus file holding the
[Plasma rules](../broker/oh_no_parent_control/plasma_policy.py) for one
child. A GTK sample window with unsaved text logged every key it received.
A root uinput keyboard sent probe keys, and a 10 ms reader followed logind
and the locker. Prompts used 003's guarded driver and guest-only passwords.
Everything was removed. Both PAM files matched their stock checksums,
`dpkg --verify` was clean, and a wrong and a correct password behaved
normally under stock rules before stop. This gives no installed worker
qualification.

**Proposed policy.**

| Step | Choice | Live reason |
| --- | --- | --- |
| Lock request | The broker's existing logind `LockSession`, as root. | It locked every time: windowed, fullscreen, blanked and with the child's lock settings turned off. |
| Confirmation | `org.cinnamon.ScreenSaver.GetActive` answering `true` from the compositor of that logind session. `LockedHint` only wakes the broker. | The hint was wrong in both directions. `GetActive` agreed with the key probe in every case. |
| Direct unlock gate | PAM service `cinnamon`, authentication phase: the native rules as a substack, then the product check, refusing with `PAM_PERM_DENIED`. A root worker decides, as on Plasma. | The locker ignores the account phase, and its helper runs as the child. |
| Retry | Repeat the lock request once a second until confirmed. At zero time read `GetActive` once a second and lock again after every loss, as on GNOME and Plasma. Deny the child's logind unlock with the existing bus rules. | A new desktop lost early requests. One kind of loss changed no logind report. |

The lock keeps the work. Through every lock, refusal and recovery the first
child fixture's session ID, timestamp and leader and the draft's PID, start
time and text stayed the same.

#### Lock request and confirmation

| Request on the unlocked desktop | `GetActive` | `LockedHint` | Key probe |
| --- | --- | --- | --- |
| None (control) | `false` | no | Reached the draft in 1–2 ms. |
| Root `LockSession`, draft windowed | `true` in 3–31 ms | yes within 85 ms | Shift, F9, Escape and letters never reached the draft. The first key only opens the prompt. |
| Same, draft fullscreen | `true` in 5–11 ms | yes | Blocked. Unlock restored the fullscreen draft. |
| Same, after the child set `lock-enabled false`, `lock-delay 600` and lockdown `disable-lock-screen true` | `true` in 3–6 ms | yes | Blocked. A wrong password was refused and the correct one was needed at once. |
| Session-bus `Lock` with those settings | `false` | no | No lock. The child's own setting refuses this route. |
| Session-bus `SetActive(true)`, blank only | `false` | no | The first key woke the screen. The second reached the draft. |

- Source: logind's `Lock` signal calls
  [`lock(true)`](https://github.com/linuxmint/cinnamon/blob/6.8.7/js/ui/screensaver/screenShield.js),
  which skips the setting and lockdown checks that the session-bus method
  and the menu apply. `lock()` ignores a request while locked or activating.
- `IdleHint` follows the screensaver and is written by
  `cinnamon-session-binary` as the child. The `cinnamon-screensaver` sleep
  inhibitor disappeared when the child turned locking off. Neither is lock
  evidence.
- New desktop: on the second child fixture's fresh sign-in, a lock request
  went out about every 60 ms from session creation. The first 19 were lost.
  The locker's bus name first answered at 1.09 s, `GetActive` turned `true`
  at 1.22 s and the hint at 1.48 s. Source: Cinnamon subscribes to logind
  only after an asynchronous session lookup. One request at sign-in or
  expiry is not enough.
- A root unlock and lock 1 ms apart showed no open state. At 20 ms apart
  the desktop opened briefly and was locked again 57 ms after the request.
  Open: the VM ran without animations. Source: with animations the locker
  keeps its locked state through a 200 ms fade and would ignore a request in
  that window. The per-second repeat covers it. Check on accelerated graphics.
- The broker cannot ask as root. The child's session bus closed root's
  connection. Read as the child's UID through the existing session-bus
  transport, and bind the answer to the owner of `org.cinnamon.ScreenSaver`.
  That was `/usr/bin/cinnamon`, a child of the session's
  `cinnamon-session-binary`. The child's attempt to take the name with
  replacement returned “exists”.

#### What the child's own programs can do

| Action as the child | Stock policy | With the bus rules for that child |
| --- | --- | --- |
| logind `Session.Unlock` or `Manager.UnlockSession` | Accepted. The desktop opened in 9–23 ms with no password, and the next key reached the draft. | `Access denied`. Lock held. |
| `SetLockedHint` | Accepted both ways while locked. Cleared, it stayed `no` although keys were still blocked. A further lock request did not restore it. | Accepted. The rules do not cover it. |
| `SetIdleHint` | Cinnamon Session's own writes succeed. | Denied, for Cinnamon Session too. The hint kept its last value. |
| Session-bus `SetActive(false)` while locked | Ignored. | — |
| `org.Cinnamon.Eval` | **Executed.** A harmless read returned the lock state. No unlocking expression was run. | Same. |
| Killing the password helper | Lock held. A new helper started about 250 ms later. | — |
| Killing the compositor | The session ended (below). | — |
| Lock requests | Session bus accepted (003). | logind and session bus accepted. |

- Root `UnlockSession` still worked under the rules.
- Read only: the child can write Cinnamon's extension and applet directories
  and the settings `enabled-extensions`, `enabled-applets` and lockdown
  `disable-lock-screen`. Nothing was installed or left changed.
- The lock is state inside the compositor, which runs as the child and
  accepts `Eval`. No lock evidence exists outside the child's UID, unlike
  Plasma's greeter connection. The [threat model](Threat-Model.md#supported-claims-limitations-and-release-blockers)
  already assumes this for GNOME Shell, which refused `Eval`. On Mint it
  needs no special access.

#### Direct unlock gate

The hook saw service `cinnamon`, the session owner as user, tty `:0` and the
child's UID as real and effective user. Its parent was
`/usr/libexec/cinnamon/cinnamon-screensaver-pam-helper`, and the helper's
parent was the session's `/usr/bin/cinnamon`. The helper is not setuid. It
starts when the prompt appears, within 55 ms of a wake key, and loads the
PAM rules then. A rule change under an open prompt applied only to the next
prompt. The check itself runs at submission. One helper survived wrong and
refused entries. It ended on Escape in about 0.1 s, on the 30-second idle
hide and on success.

Fixture lines followed `@include common-auth` unless noted.

| Case at the lock screen | Lock | Closing text |
| --- | --- | --- |
| Stock rules, wrong password | Held | “Incorrect password.” |
| Stock rules, typed then Escape | Held. The field was empty at the next prompt. | None |
| Stock rules, correct password | Opened within 1 s | None |
| Account-phase refusal only, zero time | **Opened** | None |
| Auth refusal by `pam_exec` with a text on stdout, zero time | Held | The text showed briefly, then “Authentication error: System error”. |
| Same, policy unavailable | Held | Its own text briefly, then the same error. |
| Auth refusal by `pam_deny` | Held | “Incorrect password.” |
| Auth refusal by `pam_access` (`PAM_PERM_DENIED`) | Held | “Not permitted to gain access at this time.” |
| `pam_nologin` error text after the password | Held | “Incorrect password.” only |
| Wrong password with the gate in place | Held | “Incorrect password.” The gate did not run. |

- Every refusal kept `GetActive`, the hint, the session and the draft. With
  the decision changed to allow, the correct password on the same lock
  opened the same draft, and new text reached it.
- Source: the [helper](https://github.com/linuxmint/cinnamon/blob/6.8.7/src/screensaver/cinnamon-screensaver-pam-helper.c)
  ignores the account step's result. The journal showed
  `pam_unix(cinnamon:account): setuid failed` on each ordinary success.
- Stock Cinnamon keeps none of the product's wording. The closing message
  replaced an info text within seconds and dropped an error text, and a text
  sent before the prompt never appeared. `PAM_PERM_DENIED` gives the only
  fitting stock sentence.
  [ONPC-CORE-TIME-008](Specification.md#screen-time-setup-and-enforcement)
  asks for a time-limit explanation. Open for 013.
- Early success: a native rule that ends the stack on success, placed before
  the gate, let the correct password **open the desktop at zero time**. The
  same rule inside a `substack` returned to the gate, which refused. Wrap the
  native rules as on [Plasma](SystemDesign/Plasma.md#direct-plasma-unlock).
- Fingerprint: `pam-auth-update --enable fingwit` put `pam_fingwit` and
  `[success=2 default=ignore] pam_fprintd.so` ahead of `pam_unix` in
  `common-auth`. That success jumps to `pam_permit` and continues into the
  service file, so it reaches a check placed after the include. With the
  profile on and no reader, the password path was still refused at zero
  time. The profile was turned off again. A real fingerprint stays open.
- Source: the locker uses only the `cinnamon` service
  ([`cs-auth-pam.c`](https://github.com/linuxmint/cinnamon/blob/6.8.7/src/screensaver/cs-auth-pam.c)).
  Its file is a conffile of the `cinnamon` package. Task 011 owns its
  replacement and restoration.
- Proposed, from Plasma and not exercised: a module inside the child's
  helper cannot decide. It hands the conversation to the root worker. The
  worker identifies its peer from kernel credentials as the helper of the
  compositor of the active, natively locked session, runs the native rules
  and calls `EnterLockedDesktop`.

#### Lock loss and recovery at zero time

| Loss | What the child got | Reports | Recovery |
| --- | --- | --- | --- |
| Child's logind unlock, stock policy | The desktop. A key 200 ms later reached the draft. | `GetActive` false, hint no | A root lock one second later held in 13 ms and blocked the next key. The correct password was refused. After allow it opened the same draft. |
| Helper unable to start (fixture: root made it non-executable) | The first key on the lock screen dropped the lock in 12–48 ms. Later keys reached the draft. | `GetActive` false, **hint still yes** | A root lock held in 11 ms, until the next key. |
| Child cleared the hint | Nothing | `GetActive` true, hint no | None needed. Waiting for the hint would never finish. |
| Child killed the helper | Nothing | Unchanged | Cinnamon started a new helper. |
| Child killed the compositor (second child fixture, locked) | Nothing. The draft was lost. | Session `closing` at once, hint still yes 12 s later | None. Cinnamon Session logged “exited unexpectedly. Terminating the session” and a sign-in screen opened in 0.4 s. Treat a closing session as signed out. |

- Source for the helper case: `showUnlockDialog` logs “PAM initialization
  failed, deactivating screensaver” and hides the shield without clearing
  the hint. A trigger the child can reach was not established. Open.
- Other users: with the first child fixture locked at zero in the
  background, its own unlock and the root relock took effect there in 24 ms
  and 5 ms. The second child fixture's desktop stayed active and unlocked,
  and its draft accepted keys before and after. The kernel refused the
  second child's signal to the first child's compositor.
- Bound: a loss stays open for the detection delay plus at most 60 ms. The
  bus rules close the logind route. The remaining losses show only in
  `GetActive`, so the per-second read sets the bound, as on
  [Plasma](SystemDesign/Plasma.md#plasma-68-lock-screen) and
  [GNOME](SystemDesign/Screen-Time.md#gnome-lock-loss-at-zero-time).
- Natural expiry therefore locks and never signs out. Only a compositor
  exit loses work, and it gains no access. A fresh sign-in then meets 004's
  gate.

#### Plasma assumptions to split out

| Plasma mechanism | Cinnamon |
| --- | --- |
| Native lock read from the greeter process, its private KWin connection and the shared graphics device | No separate locker process exists. Read `GetActive` from the verified compositor. The compositor's session, seat and device checks can stay. Not exercised. |
| Five locker PAM services, with the greeter or its worker as peer | One service. The peer is the helper, a child of the compositor. |
| Lock settings forced through `system.kdeglobals` and a live reload | Not needed. The system's lock request ignores the child's lock settings. |
| Bus rules against unlock and idle writes | Reused unchanged. Cinnamon Session's idle writes stop, which task 007 must account for. |
| Per-second native check at zero time and a new lock after every loss | Reused with the new native read. |
| Session bus reached through the child transport | Required. Root's own connection is refused. |

#### Reproduction for 012 and open points

- Lock as root with `busctl call org.freedesktop.login1
  /org/freedesktop/login1 org.freedesktop.login1.Manager LockSession s ID`,
  once a second. Stop when, as the session owner, `gdbus call --session
  --dest org.cinnamon.ScreenSaver --object-path /org/cinnamon/ScreenSaver
  --method org.cinnamon.ScreenSaver.GetActive` returns true and
  `GetConnectionUnixProcessID` for that name is the session's compositor.
- Gate fixture in `/etc/pam.d/cinnamon`, after `@include common-auth`:
  `auth requisite pam_access.so accessfile=FILE`, holding `-:USER:ALL` at
  zero time and `+:ALL:ALL` otherwise. Open a new prompt after any rule
  change: Escape, then one non-printing key.
- Bus rules: the four deny lines for the child's UID in a `system.d` file,
  then `ReloadConfig` on the system bus.
- Confirm each state with a key sent to a focused sample window. Refocus it
  first. Update Manager took the focus once, as in 003.
- For 006: return through LightDM again logged `Returning to existing user
  session` and `Unlocking login1 session`, and opened the desktop with no
  locker prompt. That route needs its own gate.
- For 007: count use from `GetActive`, never from the hint. A stale
  `LockedHint=yes` covered an open desktop. Check idle handling with
  Cinnamon Session's writes denied.
- For 013: accept or close the `Eval` and extension exposure, and decide
  the refusal wording.
- Open: fingerprint with a reader, an animated unlock, the lock of a kept
  X11 session, suspend and resume, and the installed worker binding.
