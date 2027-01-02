# Mint Cinnamon feasibility queue

[Master plan](Mint-POC-Plan.md) · [What counts as an answer](Mint-POC-Plan.md#what-counts-as-an-answer)

| Done | ID | Task | Requires | Scope | Estimate |
| --- | --- | --- | --- | --- | --- |
| [x] | 001 | Confirm the Mint test machines are ready | Baseline | Prove a clean, repeatable Mint 27 maintenance run | VM 91 passed twice |
| [x] | 002 | Find the smallest set of packages Mint needs | 001 | Resolve the DEB on Mint and exercise its native dependencies | 27 additions. Mint checks passed. |
| [x] | 003 | Follow a child from sign-in back to the same work | 001 | Stock sign-in, lock, return, authentication and safe observation | Stock paths observed on VM 91. Worker bindings open. |
| [x] | 004 | Start the right desktop without asking the child to choose | 002, 003 | Automatic Cinnamon Wayland selection, enforcement and recovery in LightDM | Shown on VM 91. Three stock LightDM limits recorded. |
| [x] | 005 | Check that the lock protects open work | 003 | Native lock confirmation, direct authentication and recovery | Lock, gate and relock shown on VM 91. Two decisions for 013. |
| [x] | 006 | Check who can return through the sign-in screen | 004, 005 | Retained session identity, cancellation and changes during entry | Return gate, cancel and kept X11 shown on VM 91. Two decisions for 013. |
| [x] | 007 | Measure how much time a child actually uses | 002, 005, 006 | Accounting, expiry, sleep, switching and interruption | Stock Mint counts nothing. Recorder route measured on VM 91. Three decisions for 013. |
| [x] | 008 | Open the request station safely from the sign-in screen | 002, 004, 006 | Confined station, parent authentication, display and exit | Route shown on VM 91. Five decisions for 013. |
| [x] | 009 | Check which apps Mint can block and close | 002, 003 | Native and Flatpak identity, policy and other-user isolation | Blocks and closes shown on VM 91. One matcher change for Cinnamon. Five decisions for 013. |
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

### 006 — Return through the sign-in screen

Results are live on VM 91, on one boot from the restored baseline, unless
marked source, fixture, proposed or open. The first start refused an
outdated preparation. The [baseline-only route](../tests/integration/Environment.md#baseline-only-maintenance)
refreshed it, and the builds matched 003–005. The installed
`loginManager.js` and `screenShield.js` were byte-identical to Cinnamon
6.8.7, and `/usr/sbin/lightdm` held the log texts of the traced path. No
product code ran. The fixture was a root hook called through `pam_exec` from
temporary lines in `/etc/pam.d/lightdm` (004's lines and two observers in
the auth stack), with 005's `pam_access` gate in `/etc/pam.d/cinnamon`. The
hook answered from a fixed decision file per account. It could wait inside
the account step for a release file, and it logged its parent process and
logind's sessions for the account. A GTK sample window with unsaved text
logged every key. A root uinput keyboard, a 10 ms logind reader and
`dbus-monitor` gave the order. Prompts used 003's guarded driver and
guest-only passwords. Everything was removed. Both PAM files matched their
stock checksums, `dpkg --verify` was clean for the sign-in packages, a
return under stock rules passed, both fixture sessions were closed and
`stop` passed the restoration audit. This gives no installed worker
qualification.

**Proposed policy.**

| Question | Choice | Live reason |
| --- | --- | --- |
| Who chooses the destination | LightDM's daemon, after the account step, by account name from its own list of sessions on the seat. The menu, the saved choice and PAM do not choose. | A request for `cinnamon` opened a kept Wayland desktop, and a request for `cinnamon-wayland` opened a kept X11 desktop. |
| Gate for a return | The `lightdm` account step, after the native rules. The root helper calls the broker's existing `EnterDesktopForService` with the service, the UID and the kept session's logind ID and monotonic start. | A return ran the auth and account steps only. Nothing else runs before the unlock. |
| Destination evidence | logind, read in that step: the account's local `user` sessions of LightDM's two services that are not closing. None means a fresh sign-in, which 004's session step decides. One is the return target. More than one is refused. | LightDM resolved the target after the step from live state. A kept session that ended during the step became a fresh Wayland sign-in through the session step. |
| Admitted kept desktops | The paired Wayland desktop, or a session recorded for that child when limits were turned on. | A Wayland-only rule stranded the X11 draft. The recorded identity returned it. |
| One answer for one attempt | The helper's parent must still be the LightDM PAM process it started under, by PID and start time, and a child of the daemon that owns `org.freedesktop.DisplayManager`. The broker checks this under the grant lock. | Cancel and replacement killed only that PAM process. The waiting hook lived on under PID 1 and its late answer reached no one. |
| Saved time and expired apps | Start saved time and close expired apps inside that call, before success returns to LightDM. | The unlock followed the step by 15–20 ms and input by 0.1–0.3 s, with no later hook. |

#### PAM phases by route

| Route | Service and phases | Session step and logind |
| --- | --- | --- |
| Fresh sign-in | `lightdm`: auth, account, session | The session step sees seat, VT, type and entry. logind creates a session led by the PAM process. |
| Return through the sign-in screen | `lightdm`: auth and account only | None. The PAM process exits 0. The kept session keeps its ID, start and leader. |
| Direct unlock | `cinnamon`: auth only (005) | None |

- At the account step the hook saw the service, the account, root as both
  UIDs and, as `PAM_TTY`, the sign-in screen's own X display. It saw no
  seat, VT, session or desktop. Those exist only at the session step. Its
  parent was the attempt's PAM process and its grandparent the LightDM daemon.
- Source: the [PAM process](https://github.com/ubuntu/lightdm/blob/1.32.0/src/session-child.c)
  authenticates, runs the account stack, reports and then waits for a
  command. An empty command means no session: it refreshes credentials and
  exits 0. [`greeter_start_session_cb`](https://github.com/ubuntu/lightdm/blob/1.32.0/src/seat.c)
  saves the requested entry, resolves it and only then looks for a session
  of that account name that is not stopping. It stops the new attempt, calls
  logind `UnlockSession` and activates the old session.
  [Cinnamon](https://github.com/linuxmint/cinnamon/blob/6.8.7/js/ui/screensaver/screenShield.js)
  opens on logind's `Unlock` without a password, and
  [Slick Greeter](https://github.com/linuxmint/slick-greeter/blob/2.2.15/src/greeter-list.vala)
  asks for the session as soon as authentication completes, and ignores a
  completion that arrives after the selection has moved.
- Source, not exercised: `Seat.SwitchToUser` (`dm-tool switch-to-user`)
  authenticates through the same service with no one to answer a prompt and
  then unlocks the same way. A password account falls through to the sign-in
  screen. The account step covers this route too. An automatic sign-in that
  finds a kept session activates it without unlocking, so 005's gate applies.

#### Order of one return

First child fixture, locked Wayland desktop with an unsaved draft, no limits.
Times are milliseconds from Enter.

| ms | Event |
| --- | --- |
| 52 | Native password check done. |
| 76–101 | Account hooks run and pass. |
| 116 | LightDM calls `UnlockSession` for the kept session. logind emits `Unlock`. |
| 117–122 | Cinnamon clears `LockedHint` and emits `ActiveChanged(false)`. |
| 118 | LightDM's log: `Authenticate result … Success`, `Greeter requests session cinnamon-wayland`, `Returning to existing user session`, `Unlocking login1 session`, `Activating VT 8`. |
| 124 | The session is unlocked and still in the background. |
| 154–168 | The sign-in screen's session ends. LightDM calls `ActivateSession`. |
| 248 | logind reports the session active. |
| 367–370 | The draft has focus and the first probe key reaches it. |

- No session hook ran and logind created no session. The session ID, start
  and leader and the draft's PID, start and text were unchanged, here and
  after every later return and refusal.
- A fresh sign-in on the same boot: account hooks at 103–131 ms, `Greeter
  requests session` at 151, session hook at 169, logind's new session at 178
  and the VT switch at 381.
- Other returns: the unlock came 15–20 ms after the account step ended, and
  60 ms after Enter under stock rules. logind reported the session active
  130–180 ms after the unlock. The first key arrived 0.29–0.45 s after
  Enter. On X11 the draft had focus within 5 ms of the unlock, before the
  VT switch, and keys arrived about 90 ms after the unlock. Typed letters
  were added to the draft after a Wayland and an X11 return.
- The desktop is unlocked before it is in front. For 007: count use only
  while logind reports the session active and `GetActive` is false.
- After one long idle period the draft did not regain focus by itself.
  Refocus before a typing check, as in 003.

#### Decisions before release

The sign-in screen stood over the first child's locked Wayland desktop.
“Kept” means: session online, inactive and locked, `GetActive` true, the VT
unchanged, no `UnlockSession`, no new logind session, and the same draft.

| Answer at the account step | LightDM | Text on the screen | Desktop |
| --- | --- | --- | --- |
| No limits, or time available | `Success`, return | None | Opened, same session and draft |
| Zero time | `Authentication failure`, new challenge | “User ‘NAME’ has no time remaining” | Kept |
| Answer unavailable | `System error`, new challenge | “Screen time could not be checked for ‘NAME’” | Kept |

- Alternate selection: with the Wayland desktop kept, the saved choice was
  set to `cinnamon` and the selection moved away and back. The screen
  requested `cinnamon`. LightDM returned to the Wayland session. The saved
  choice stayed `cinnamon`, because no session step ran to repair it. The
  repairs at the transition and at the next session step (004) still apply.
- “Session Options” was disabled for an account with a kept session and
  enabled for the others, as in 003.
- Different user: the second child fixture signed in fresh, and later
  returned twice, while the first child's desktop stayed kept. Under
  stock rules the first child then returned to their own draft while the
  second child's desktop stayed locked. Each attempt touched only the
  selected account's session.
- Once the hook lost its execute bit (a fixture defect). `pam_exec` failed,
  LightDM logged `System error` and the desktop stayed kept. A check that
  cannot run fails closed at this step.

#### Changes, waiting and cancellation

| Case | Result |
| --- | --- |
| Prompt open while allowed, changed to zero, then the password | Refused with the time text. Kept. |
| Prompt open at zero, changed to allowed, then the password | Returned to the same draft. |
| Waiting in the account step, allowed changed to zero, then released | Refused with the time text. Kept. |
| Waiting, zero changed to allowed, then released | Returned to the same draft. |
| Waiting 75 s with no change | The screen kept the filled, inactive field and the same challenge. Then it returned. LightDM and the greeter set no limit. |
| Waiting, then Escape | LightDM logged `Cancel authentication` and sent SIGTERM to the PAM process. The hook was reparented to PID 1 within 7 ms and received no signal. Its later “allowed” changed nothing. Kept. A new challenge started 25 ms later. |
| Waiting, then another account selected | `Greeter start authentication for` the other account, SIGTERM to the old PAM process and the same orphaned hook. Kept. |
| Waiting, then the kept session ended through logind | At release logind listed no session. LightDM logged no return, started a Wayland display server and ran the session step, which passed the paired entry. logind created a Wayland session led by the same PAM process. |

- The auth stack starts when the prompt opens and waits there for the
  password. The account step runs only after submission, so it reads the
  current answer. A check made when the prompt opens would be stale.
- During a waiting step root read the kept session's logind record and, as
  the child's UID, `GetActive` true.
- **Final check point: the end of the `lightdm` account stack.** There the
  helper can recheck the UID, the candidate's seat, ID, monotonic start,
  leader, type and desktop, the compositor that owns
  `org.cinnamon.ScreenSaver` and its `GetActive` (005), and the remaining
  time. Nothing can be hooked after it.
- Cancellation and replacement show during the step, as the helper's parent
  changing to PID 1, and in LightDM's log. Success shows only after the
  step: `UnlockSession` from LightDM and logind's `Unlock` for the bound
  session, then `GetActive` false and an active session. The PAM process
  exits 0 on a return. Source: it also exits 0 when LightDM
  [stops an authenticated attempt](https://github.com/ubuntu/lightdm/blob/1.32.0/src/session.c)
  that never got a session, so its exit code proves nothing.
- Proposed: keep [Plasma's commit rule](SystemDesign/Broker.md#authorization-and-grant-transactions).
  The broker's answer in the account step commits the grant, after the
  parent check. An orphaned helper is refused and spends nothing. A cancel
  that lands between the answer and LightDM's unlock starts saved time
  without a return, which that design already accepts. It gives no access.
- Timeout: LightDM never gives up. The helper's existing reply deadline is
  the only bound. Past it, refuse with the unavailable text.
- Every step is ordered by events. The measured gaps come from one VM
  without graphics acceleration and are no bound for the design.

#### Return after time is restored

- After a zero-time refusal and a change to allowed, the next password on
  the same screen opened the same session and draft. The draft had focus
  and received its first probe key 0.45 s after Enter.
- App reconcile: a second sample window stood in for an app whose permission
  had expired. The hook closed it inside the account step. It was gone 5 ms
  later, the unlock followed 20 ms after that and the draft had focus 0.28 s
  after the unlock.
- Direct unlock on the kept X11 desktop cleared the lock 68 ms after Enter,
  and a key reached the draft at 107 ms. On both routes, reconcile inside the
  product's own PAM call: `EnterDesktopForService` in the `lightdm` account
  step and `EnterLockedDesktop` in the `cinnamon` auth step (005). Neither
  route has a later point before input. An app-only failure still admits
  the child, as on [Plasma](SystemDesign/Plasma.md#admission-and-retained-sessions).

#### Kept X11 desktop

The second child fixture signed in to stock X11 and left an unsaved draft.
Then 004's transition ran: limits on and `SetXSession cinnamon-wayland`. The
session ID, leader and draft were unchanged.

| Check | Result |
| --- | --- |
| Root `LockSession` | `GetActive` true and the hint yes within 0.7 s. 40 probe keys never reached the draft. |
| Direct unlock at zero time, 005's gate | “Not permitted to gain access at this time.” Lock and draft kept. |
| Direct unlock with time, same prompt | Opened the same draft. |
| Return, gate ignoring the destination | The screen requested `cinnamon-wayland`. LightDM returned to the X11 session. **The request proves nothing.** |
| Return, Wayland-only destination rule | Refused with a text. Locked, draft intact, and no way back through the sign-in screen. Rejected as stranded. |
| Return, recorded session admitted, time available | Returned. New text reached the draft. |
| Same, zero time | Refused with the time text. Locked, draft intact. |
| Kept session ended, next sign-in | Cinnamon Wayland, with no choice made. |

- Proposed: at the transition the broker records the child's existing local
  sessions by logind ID and monotonic start, for the current boot. Both
  gates admit a limited child to the paired Wayland desktop or to a recorded
  session, under the same time rules. Decide from logind's record of the
  real session, never from the request or the saved choice. A new X11
  session can never be recorded, because 004's session step refuses it. The
  record ends with the session or the boot. logind can reuse an ID, so the
  start time belongs to the identity. Fixture: the hook matched ID, start
  and leader.
- This meets [ONPC-CORE-TIME-013](Specification.md#screen-time-setup-and-enforcement).
  The desktop stays until sign-out, the lock and both gates apply, a refusal
  leaves it locked and the family changes nothing.
- While locked, X11 ran a `cinnamon-backup-locker` process (003 source). A
  compositor crash on a kept X11 desktop was not exercised. Open.

#### Plasma assumptions to split out

| Plasma | LightDM on Mint |
| --- | --- |
| The manager picks the return target before the helper starts, so the broker needs an earlier greeter observation. | LightDM picks after the account step from live state. Read logind in that step. No greeter hook is needed. |
| A launch command marks a fresh attempt. | The helper cannot tell. No candidate means fresh, and the session step on the same PAM process settles it. |
| The account step refuses a wrong desktop before the manager saves it. | LightDM saves after the account step. The session step refuses and repairs (004). |
| A return target must be the paired desktop. | Also a session recorded at the transition. |

#### Reproduction for 012 and open points

- Fixture: 004's account lines after `@include common-account`. The hook
  reads `PAM_USER`, lists the account's sessions with `loginctl` and may
  wait for a file. Watch `dbus-monitor --system` for `UnlockSession`,
  `ActivateSession`, `SetLockedHint` and logind's signals, the child's
  session bus for `org.cinnamon.ScreenSaver`, and LightDM's log.
- Sequence: sign in, open the draft, root `LockSession`, `dm-tool
  switch-to-greeter` as the child, then one guarded delivery per case.
  Cancel with Escape, replace with Up or Down, and end the kept session with
  `loginctl terminate-session ID`.
- Driver: X11 Cinnamon's accessibility tree is larger. A reader capped at
  600 nodes missed the lock prompt. Skipping containers that are not showing
  found it.
- For 008: an approval only has to change the broker's answer. An open
  prompt used the new answer at submission.
- For 011: the account lines sit in the `lightdm` package's PAM file.
- For 012: repeat the waiting, cancel and replacement cases under load.
- For 013: accept the cancel window or hold the grant until logind confirms
  the unlock. Confirm that a kept X11 desktop stays reachable through both
  gates under ONPC-CORE-TIME-013.
- Open: `SwitchToUser` live, a second seat, a broker restart with a recorded
  session, fingerprint and the installed worker binding.

### 007 — Counting a child's time

Results are live on VM 91 unless marked source, fixture, proposed or open.
They come from one boot of the restored baseline and, after a reboot made
for the restart check, a second boot. The builds matched 003–006, with
002's 27 packages installed (Malcontent 0.14.0, systemd 259.9). No product
code ran. Limits were native AccountsService values written by root. The
recorder was a probe that does what
[Plasma's recorder](SystemDesign/Plasma.md#usage-expiry-and-recovery) does:
root `SetIdleHint`, one `RecordUsage` sent as the child, and a logind sleep
and shutdown delay. Other fixtures: the product's four bus deny rules for a
child's UID, one line in `/etc/pam.d/common-account` (below), a root logind
reader, a reader on each child's session bus, a two-second sampler of
`GetEstimatedTimes` and `QueryUsage` as the child, `timerfd` deadlines on
three clocks, a root uinput keyboard and 003's guarded driver with
guest-only passwords. Everything was removed. The PAM file matched its
stock checksum, both children's limits were cleared, no probe unit or
inhibitor was left and `stop` passed the restoration audit. This gives no
installed worker qualification.

**Proposed policy.** Stock Mint counts nothing, so the broker counts, as on
Plasma.

| Question | Choice | Live reason |
| --- | --- | --- |
| Sole writer | The broker. Root sets the idle hint under the bus rules. The existing usage helper sends each finished stretch as the child. | Stock Cinnamon recorded nothing in a 358 s session. No Cinnamon program searched contains the timer interface. Under the rules Cinnamon Session's hint writes were refused. |
| When a stretch is open | While logind reports the session active and `GetActive` is false (005, 006). | An idle lock and a suspend lock never changed the hint under the rules. The stock hint trailed a switch away by 0.39 s and led the return by 0.38 s. |
| Trusted inputs | Read by root from logind: session class, type, state, `Active`, the hint and its monotonic stamp. `GetActive` from the verified compositor (005). Malcontent's records. AccountsService limits and grant. | The child could only add use to their own records. Another child could not read or change them. |
| Not trusted | The native estimate, the native session cap, `LockedHint`, Cinnamon's idle state and the child's lock settings. | The estimate ignored the open stretch and cut a grant at midnight. The cap logged a child out. |
| Daily deadline | The broker's own arithmetic on the monotonic clock. | After 110 s asleep a monotonic timer fired at 100.001 s of awake time. |
| Grant deadline | The fixed wall-clock end, checked again at resume. | Wall-clock and boot-time timers fired at resume, 41 s late. The monotonic one fired 110 s late. |
| Expiry action | Root `LockSession`, confirmed as in 005. The record does not gate the lock. | Locked in 8–30 ms on Wayland and 24 ms on X11, also while the timer service was stalled. |
| Failed or slow read | Keep the last verified deadline, lock on it and retry. | A stalled service held the read for 8 s and then answered `Busy`. |
| Native cap | Remove it in PAM before the session opens. | A cap on a live session could not be changed. |

#### Clocks and sampling error

- Every probe event carried the wall, monotonic and boot clocks. Awake they
  advanced together. Across the sleep the boot clock gained 109.966 s on the
  monotonic clock and the wall clock followed the boot clock.
- A timer call as the child took 1–8 ms, 45 ms on first activation, and
  10–32 ms for `RecordUsage`. Through a helper process a record took
  0.10–0.16 s. A command from the host took 3–4 s, so all times were taken
  inside the guest.
- Records hold whole seconds. The probe cut both ends down to the second.
  Measured and recorded: 50.75 and 51, 83.89 and 84, 22.24 and 22, 45.00
  and 45, 9.95 and 9. **Tolerance: under one second per stretch**, plus
  the lock delivery time at expiry.

#### Stock Mint counts nothing

First child fixture, Wayland, native daily limit of 7200 s with 60 s
already recorded, no recorder and no bus rules. Lengths are monotonic.

| Phase | Length | Desktop open | Stock hint “not idle” | Charged |
| --- | --- | --- | --- | --- |
| Sign-in and settling | 25.5 s | 25.2 s | 25.5 s | 0 |
| Active, 12 key bursts | 61.8 s | 61.8 s | 61.8 s | 0 |
| Active, no input | 58.2 s | 58.2 s | 58.2 s | 0 |
| Locked by root | 60.0 s | 0 | 0 | 0 |
| Unlocked | 20.1 s | 20.1 s | 20.1 s | 0 |
| Sign-in screen in front | 70.3 s | 0 | 0.8 s | 0 |
| Back through the sign-in screen | 62.6 s | 62.6 s | 62.6 s | 0 |
| **Total** | 358.4 s | 227.9 s | 228.9 s | **0 s** |

- Samples two seconds apart through the whole run showed the same four
  fixture records and 7140 s left. The estimate's end moved forward with
  the clock. No `UsageChanged` came from another writer.
- Cinnamon Session wrote the hint within 2 ms of `ActiveChanged` at each
  lock and unlock. The 0.8 s is the hint trailing the switch away and
  leading the return. No input for 11 minutes changed nothing (idle delay
  900 s).
- Under stock policy the child's own `SetIdleHint true` was accepted and
  stayed for 8 s on an open desktop. With the rules it was refused, and so
  were Cinnamon Session's writes (six refusals logged in one run, no
  failure). Root's writes worked and stamped `IdleSinceHintMonotonic`.
  Writing the value it already had kept the stamp.
- Idle with the rules, idle delay set to 15 s: the screensaver locked
  14.1 s after the last key. `ActiveChanged(true)` and `LockedHint` followed
  within 1 ms of each other and the hint stayed “not idle”. A key left it
  locked. With the child's `lock-enabled` off nothing locked in 90 s and the
  desktop stayed open. So the hint is the broker's alone, and the lock is
  seen from `GetActive`.

#### One native record

First child fixture, no session, one call at a time as the child.

| Record sent | Result | Charged today |
| --- | --- | --- |
| A closed 60 s stretch | Stored | 60 s |
| Start equal to end | Accepted, not stored | 0 |
| 50 s overlapping the first by 30 s | Merged | 20 s |
| The first again | Merged | 0 |
| 40 s touching the end | Merged | 40 s |
| 10 s inside | Merged | 0 |
| Two separate 10 s stretches in one call | Stored | 20 s |
| End before start | `InvalidRecord: Times out of order` | 0 |
| End in the future, fully or partly | `InvalidRecord: End time in the future` | 0 |
| 300 s on the previous day | Stored | 0 |
| The second child or a parent fixture, as themselves | Stored for that account | 0 for the first child |
| Root | `IdentifyingUser: Invalid or unknown user` | 0 |

| Read of the first child's usage | Result |
| --- | --- |
| The child | Allowed |
| A parent fixture and the provisioning administrator | Allowed, no prompt |
| The second child, in both directions | `PermissionDenied` |
| Root | `IdentifyingUser`, for records and the estimate too |

- The store is one file per account under `/var/lib/malcontent-timerd`,
  mode 600 and owned by the service. The child could not list it or read
  the AccountsService file.
- Overlapping sessions cannot double count: spans merge, and each account
  has its own file. A child had one desktop session plus a `manager`
  session with no seat, which must not be counted. LightDM returned to the
  kept desktop instead of opening a second one (006). A console login by the
  child was not exercised.
- Source: the [usage helper](../broker/oh-no-parent-control-query-usage)
  already reads and records as a user, never as root, and retries `Busy`.

#### Native session cap and stock sign-in

| Case | Result |
| --- | --- |
| Stock PAM profile, limits off | Signed in. `RuntimeMaxUSec=infinity`. |
| Stock profile, limits on, time left | **Sign-in failed.** `pam_systemd(systemd-user:session): Failed to create session: Device or resource busy`, the user manager failed and Cinnamon Session lost its bus name. The sign-in screen returned in 0.6 s with no text. Repeated after a reboot. |
| Fixture line skipping Malcontent for `systemd-user`, limits on | Signed in. The desktop session got a cap. |
| Cap with a 7200 s limit and 60 s used | `2h`. The PAM module counts no earlier use. |
| Cap with a grant ending 420 s after midnight | `10min 59s`, the time to midnight. At midnight systemd stopped the session (`Scope reached runtime time limit`): apps got SIGHUP, the session was removed 2.2 s later and the sign-in screen returned. The desktop had been active and unlocked, with no lock first. |
| Changing a live cap | Refused both ways: `systemctl set-property` and the broker's exact `SetUnitProperties` call answered `Cannot set property RuntimeMaxUSec`. |
| Limits turned on during a session opened without them | Cap stayed `infinity`, on Wayland and X11. |
| Root `su` account check at a reached limit | Passed. |

- The fixture line was `account [success=1 default=ignore]
  pam_succeed_if.so quiet service = systemd-user`, before the
  `pam_malcontent.so` line that `libpam-malcontent` enables by itself.
- Source: the product's [PAM profile](../data/pam-configs/oh-no-parent-control-session-limits)
  already skips Malcontent for `systemd-user` and replaces the cap with
  `infinity` before the session opens. That is the only working point.
  The broker's later [cap clearing](../broker/oh_no_parent_control/adapters.py)
  cannot work on systemd 259.9. Not exercised with the product's module.

#### Recorder timeline

First child fixture, Wayland, bus rules loaded, recorder probe, limit
7200 s. “Left” is Malcontent's estimate after the record.

| Stretch | Measured open | Recorded | Left |
| --- | --- | --- | --- |
| Sign-in to the sleep request | 50.75 s | 51 s | 7000 → 6949 |
| Asleep 109.97 s, then locked 10.8 s | 0 | 0 | 6949 |
| Unlock to a close, recorder killed for 20 s inside | 83.89 s | 84 s | 6865 |
| Reopen to the expiry lock, timer service stalled | 22.24 s | 22 s | 6843 |
| **Total** | 156.88 s | **157 s** | |

- Sleep: `PrepareForSleep(true)` arrived with the request. The record took
  0.11 s, the hint followed and the delay was released 0.114 s after the
  signal. The kernel began to suspend 0.15 s after the request. Cinnamon had
  already locked (`lock-on-suspend`, its default). An RTC alarm woke the
  guest on time. The desktop came back locked, the hint unchanged.
- A 100 s deadline armed 30 s before the sleep:

  | Clock | Fired after | Awake time used |
  | --- | --- | --- |
  | Wall clock, absolute | 141.0 s, at resume | 31.0 s |
  | Boot clock | 141.0 s, at resume | 31.0 s |
  | Monotonic | 210.0 s | 100.001 s |

  The monotonic clock suits the daily allowance: time asleep costs nothing.
  A grant's fixed end needs a fresh check at `PrepareForSleep(false)`.
- The child's `lock-on-suspend` off, recorder locking only at resume: sleep
  began 5.0 s after the request, logind's maximum delay. Which delay holder
  waited was not identified. The stretch was already closed, so **up to
  5 s of open desktop before each sleep is uncounted.** At resume the
  desktop was open. Root's lock was confirmed 51 ms after the resume
  signal.
- Same setting, recorder locking before it releases its delay: locked 9 ms
  after the request, delay released 0.16 s after the signal, sleep began
  within 0.7 s and the desktop was locked at resume. These two sleeps
  ended at once (see the reproduction notes), so they show the order, not
  a long sleep.
- Recorder killed with a stretch open: its delay left logind's list at
  once. The hint and its stamp stayed. A new recorder 20 s later found the
  same start, and one record covered the whole 84 s. Nothing was free and
  nothing counted twice.
- Timer service stalled 2 s before a deadline: the lock was confirmed in
  30 ms. The record waited 7.9 s and then stored the right 22 s, because
  its end was fixed before the call. The hint followed the record. The
  read waited 8.0 s and then failed with `Busy`, as the record held the
  child's file.
- Restart: at `PrepareForShutdown(true)` the record took 0.10 s. After the
  reboot it was in the store. The limits, the saved desktop choice, the
  bus rules and the grant `(issued, 1800)` were unchanged, and the
  estimate still ended at issue plus 1800 s. logind's sessions, hints and
  stamps were gone. A fresh session starts a new stretch at its own start.
- An unclean stop loses the open stretch, as on Plasma. Sending the open
  stretch again later is safe, because records merge.
- At that shutdown `malcontent-timerd` ignored the stop request and systemd
  killed it after 10 s. Not separated from the earlier stall on that boot.

#### Limits turned on during X11 use

Second child fixture, stock X11, no limits at sign-in, 90 s recorded earlier
that day. The first child's locked Wayland desktop stayed in the background.

| Step | Result |
| --- | --- |
| 39.5 s of use before the change | Not charged. No estimate exists without limits. |
| The change: rules, root hint set and cleared, limit of 135 s, limits on, saved desktop set to Wayland | 0.23 s in all. The hint's stamp became the stretch start. Same session, leader and `infinity` cap. |
| Half-way | The estimate still said 45 s left. It never counts an open stretch. |
| 45.001 s after the stamp | Root lock confirmed in 24 ms. Record of 45 s. The estimate turned to “reached”. Used today: 135 s. |
| Keys on the lock | Still locked. |
| The child's unlock and hint calls | `Access denied`. |
| The child against the first child's session | Lock and terminate: authentication required. Unlock and hint: `Access denied`. |
| The first child's session and records | Unchanged throughout: in the background, locked, 376 s used. |
| The session | Same ID and leader, no logout, apps running. |

- This protects a kept X11 desktop through 006's transition without a
  logout. Use before the change is free, and the charge starts at the stamp.
- Lock delivery needs no applet: logind's `Lock` reached Cinnamon's own
  lock screen each time.

#### Day boundary and grants

No clock was changed. Both children had a 600 s limit and records placed
before midnight. Samples ran every two seconds across 00:00.

- Measured: at the first sample of the new day both estimates showed the
  full 600 s, also for the child whose limit had been reached 478 s
  earlier. A record from 60 s before midnight to 60 s after charged 60 s
  to the new day. `QueryUsage` returned it uncut.
- Measured, the native estimate:

  | State | Estimate |
  | --- | --- |
  | Limit 0, no grant, or a grant that ended | Reached |
  | Limit 0, grant of 300 s | 300 s left |
  | 510 s left, grant of 300 s | 510 s left |
  | 510 s left or limit reached, grant of 900 s | 899 s left |
  | Limit 0 or 600 s, grant ending 420 s after midnight | Ends at midnight |

- Broker calculation, unchanged for Mint: [daily arithmetic](SystemDesign/Screen-Time.md#grant-arithmetic-and-usage-identities)
  cuts records at local midnight, merges them and adds the open stretch.
  Usable time is the larger of daily time and the running grant. Both match
  the measurements. A fixed grant carries past midnight, which the native
  estimate and cap do not allow. That is one more reason to use neither.
- Grant-only mode is a limit of 0: natively “reached” unless a grant runs.
  A saved balance is broker state (source), and the OS holds no part of
  it. Soft-app time runs on the wall clock like the grant (source), so it
  needs the same check at resume.
- In-flight grants: the stored grant kept its issue time and length across
  sleep and reboot. Nothing on Mint changes the existing grant transaction.
  No grant was running when limits were turned on.

#### Reproduction for 012 and open points

- Limits: as root, `busctl set-property org.freedesktop.Accounts
  /org/freedesktop/Accounts/UserUID
  com.endlessm.ParentalControls.SessionLimits`, then `DailyLimit u N`,
  `LimitType u 2` or `ActiveExtension '(tu)' ISSUED SECONDS`.
- Timer calls as the child with `setpriv --reuid UID --regid GID
  --init-groups`: `RecordUsage a(ttss)` with type `login-session` and an
  empty identifier, `QueryUsage uss` and `GetEstimatedTimes s` on
  `org.freedesktop.MalcontentTimer1`.
- Recorder: root `SetIdleHint` on the session, start taken from
  `IdleSinceHintMonotonic` or the session's `TimestampMonotonic`, and a
  `sleep:shutdown` delay from logind's `Inhibit`.
- Sleep: `rtcwake -m no -s N`, then `systemctl --no-block suspend`, from a
  detached unit. Only the first sleep of a boot held. Two later ones
  entered S3 and woke in the same millisecond. Cause not found. Plan one
  sleep per boot or use the maintained host wake.
- Stall: `SIGSTOP` and `SIGCONT` to `malcontent-timerd`.
- For 008: while the sign-in screen had the seat the child's session was
  inactive. So no stretch should be open while a parent approves at the
  station. Confirm it there.
- For 011: the product's PAM profile must take effect before LightDM opens
  the session, and `systemd-user` must skip Malcontent. Check the order in
  Mint's `common-account`. Check whether `malcontent-timerd` delays a
  normal shutdown by 10 s.
- For 012: confirm `RuntimeMaxUSec=infinity` on a limited child's fresh
  session with the product installed. Repeat expiry, sleep across a grant's
  end and the midnight logout case.
- For 013: lock a limited child's desktop before the recorder releases its
  sleep delay (recommended, it closes both windows and ignores the child's
  setting), or accept up to 5 s before sleep and about 50 ms after resume
  as on Plasma. Accept the loss of an open stretch at power loss, or record
  it at intervals. Drop or keep the cap clearing that cannot work.
- Open: a real sleep with `lock-on-suspend` off, a console login by the
  child, a logind restart with a stretch open, a wall-clock change and the
  installed worker binding.

### 008 — Request station from the sign-in screen

Results are live on VM 91 unless marked source, fixture, proposed or open.
They come from one boot of the restored baseline. Builds: LightDM
1.32.0+mint1, Slick Greeter 2.2.15, Cinnamon 6.8.7, Muffin 6.8.9, polkitd
127, MATE Polkit 1.26.1, AccountsService 23.13.9, GNOME Kiosk 50.0 on
Mutter 50.1, GNOME Session 50.1 and Malcontent 0.14.0, with 002's 27
packages installed. The product was not installed. Its
[layout reader](../broker/oh_no_parent_control/display_config.py) and
[station parser](../kiosk/oh_no_parent_control_kiosk/display_config.py)
were copied unchanged into the guest and run as probes.

Fixtures, all guest-only: a station-like account made the way provisioning
makes it (`useradd --create-home --user-group --shell /usr/sbin/nologin`,
`passwd --delete`, AccountsService `CacheUser` and `SetXSession`), one
Wayland session entry, a gate script, a GNOME Session definition with
`Kiosk=true`, user units for an inert GTK4 form and the MATE agent, a
session check run by `pam_exec`, one PAM line that skips Malcontent for the
station, a sample polkit action with a rule copied from the product's, an
AT-SPI reader, a root uinput keyboard and the guarded typing of 003.
Temporary passwords for two child fixtures and one parent fixture stayed in
root-only files in the guest. Each was typed once after two matching reads
of the intended account, the challenge and a focused, empty masked field.
Every session was ended and `stop` passed the restoration audit. This gives
no installed worker qualification.

**Proposed route.** The existing station design works on Mint with LightDM.

| Step | Route on Mint | Live result |
| --- | --- | --- |
| Account | As provisioning creates it today | Hidden until `CacheUser` (`SystemAccount` true, `Saved` false). Afterwards listed by a **fresh** sign-in screen. The one already open did not add it in 60 s. |
| Entry without a password | Select the station, then Log In | Selecting it authenticated at once (empty password, stock `nullok`). A focused “Login as” button waited. Enter started the session. |
| Command | A listed Wayland entry saved as the station's desktop | LightDM ran `/usr/sbin/lightdm-session` with the gate. The gate started `gnome-session --session NAME`. |
| Session | logind class `user`, type `wayland`, `seat0`, own VT, service `lightdm` | Desktop name equal to the entry. Leader is LightDM's process that authenticated. |
| Inside | Station user manager, GNOME Session target, `org.gnome.Kiosk@wayland.service`, the form unit, the agent unit | All active. Xwayland, portals and AT-SPI ran. `XDG_CURRENT_DESKTOP=GNOME-Kiosk:GNOME`, `SHELL=/usr/sbin/nologin`. |
| Exit | The form quits and its unit triggers `gnome-session-shutdown.target` | LightDM logged “Active display server stopped, starting greeter”. The sign-in screen was ready in under 1 s with the station remembered and a Log In button. No session started until Enter. |
| Second entry | Log In again | Worked each time. 16 s after an exit no station process or runtime directory was left. 5 s after an exit the station's user manager was still running (logind's stop delay) when the next entry began. |

- LightDM needs no `SwitchToGreeter` before logout. The existing
  [station logout](../kiosk/oh_no_parent_control_kiosk/session_logout.py)
  calls it only for SDDM and Plasma Login Manager. That stays right.
- One user unit had failed in the station session that was inspected:
  `org.freedesktop.IBus.session.GNOME.service`. GNOME Kiosk had started
  IBus itself. No effect seen. Check it with the product's units in 011.
- The sign-in screen logged that it could not read the station's avatar
  file (home mode 750).

#### No PAM text for the station

| PAM account step for the station | Result at the sign-in screen |
| --- | --- |
| Stock `libpam-malcontent` profile | Its text “User … has no time limits enabled” reached the sign-in screen. **The session started as soon as the selection landed on the station, with no Enter.** After exit a new session started about 1 s later. The account list was never reached. |
| Malcontent skipped for the station | Log In button, as in the route above |

- Source, Slick Greeter 2.2.15 `greeter-list.vala`: any PAM message that is
  not an error sets `auth_interaction_seen`, and a finished authentication
  then logs in at once.
- The product's [PAM profile](../data/pam-configs/oh-no-parent-control-session-limits)
  already skips Malcontent for the station, and packaging disables the
  stock profile (source). On Mint this is required for exit, not only for
  limits.
  No other module may print a message for the station.

#### Nothing else opens for the station

The session check was a fixture: `pam_exec` as the first session line of
`/etc/pam.d/lightdm` and `lightdm-autologin`, followed by `pam_deny`. It
admitted the station only for service `lightdm`, type `wayland` and the
station's entry. It refused any other account that asked for that entry.
On refusal it put the station's saved desktop back. At that step the
service was `lightdm`, or `lightdm-autologin` for automatic sign-in, and
the PAM environment carried the session type and the desktop name.

| Attempt | Stock Mint | With the fixture checks |
| --- | --- | --- |
| Another desktop picked in the menu for the station | “Cinnamon (Default)”: **full Cinnamon X11 opened as the station.** LightDM saved the choice. | “Cinnamon (Wayland)”: refused. No Cinnamon process. Saved desktop repaired. |
| Station's saved desktop left on Cinnamon | Not tried separately | Refused. No logind session. Sign-in screen back in 0.7 s. The next untouched Log In opened the station. |
| Station entry hidden with `NoDisplay=true` | Not tried | The entry left the menu for every account. The sign-in screen then asked for `cinnamon` for the station. Refused. **The entry must stay listed.** |
| An ordinary child picks the station entry | Not tried | Refused before any session. LightDM had already saved the entry as the child's desktop. |
| The same with the gate only | Not tried | A real Wayland session for the child for 0.7 s. The gate exited with 2. The sign-in screen returned with a password field. |
| Automatic sign-in set to the station | Stock PAM refused the no-login shell. LightDM then logged “Failed to start session, starting greeter” 3,225 times in 20 s at 96% CPU, showed nothing and ignored a stop request (004's second limit). | With a linked shell path the stock line let it pass. The check refused once. The sign-in screen was up in 0.4 s. |
| A child runs `su` to the station, also with `-s /bin/sh` and `-c`, or `login` | The empty password was accepted and a PAM session opened. Then “This account is currently not available.” No shell. | Not tried |
| SSH with an empty password | Denied | Not tried |
| The station changes its own saved desktop | Allowed | With the product's rule copied: “Not authorized” |

- The ordinary child never got the station identity. After the child's
  saved desktop was cleared, the same child signed in to stock Cinnamon.
- The menu is reachable for every account (“Session Options”). It lists
  “Cinnamon (Default)”, “Cinnamon (Wayland)”, “Default Xsession” and the
  station entry. So a refusal is a refused operation. Only the
  `NoDisplay` case is a missing choice.
- Source: the product's counterpart is its PAM module in
  [station-only mode](../data/pam-configs/oh-no-parent-control-kiosk-only)
  plus the [session gate](../tools/session_gate.c) and the
  [polkit rule](../data/polkit-1/rules.d/00-oh-no-parent-control-session.rules).
  None of them ran here.

Keys in the station and on a child's stock Cinnamon X11 desktop:

| Keys | Station | Cinnamon control |
| --- | --- | --- |
| Super | The form received the key. No new process or window. | Menu opened |
| Super+A | The form's field received “a” | Not tried |
| Alt+F2 | No dialog. The compositor took F2. | “Run a Command” |
| Ctrl+Alt+T | The form received T. No terminal. | Terminal started |

#### Parent approval

A root probe stood in for the broker. It called `CheckAuthorization` the
way the [broker](../broker/oh_no_parent_control/authorization.py) does:
subject `system-bus-name` of a station-owned process, details
`approver-user` and `polkit.message`, interaction allowed. The sample
action asks for `auth_admin` in all three defaults, like the product's.
Nothing acted on the result. Results are `(authorized, challenge)`.

| Case | Prompt in the station | Result |
| --- | --- | --- |
| Stock rules | A list of all three administrators: the provisioning administrator and both parents. None preselected. | Cancel: `(false, false)`, dismissed |
| Copied rule, parent chosen | One account only: “Password for” the parent's login name. Focused, empty masked field. The broker's text on top. | Waiting |
| Cancel | Closed | `(false, false)` with `polkit.dismissed` |
| Wrong password | Stayed open: “Your authentication attempt was unsuccessful. Please try again.” Field empty again. PAM logged a failure for the parent. | Still waiting |
| Right password | Closed | `(true, false)` |
| Same check again at once, no interaction | None | `(false, true)`. `pkcheck --list-temp` in the station was empty. **Nothing reusable.** |
| No parent in the request | “Password for root:”. The rule returned an empty list and polkit fell back to root, which is locked. | Cancel: dismissed |
| An ordinary account as the subject | None | `(false, false)`, `polkit.result=no`, at once |
| Agent stopped | None | `(false, true)` at once |
| Agent killed during a prompt | Closed | `(false, false)`, not dismissed. The unit restarted and the next request prompted. |
| Agent failing from station start | None. The form stayed. The unit gave up after five tries. | `(false, true)`. Once the agent was started in the same session, a request prompted. |
| A child's desktop kept in the background | In the station only. None in the child's session. | Right password: `(true, false)`, then `(false, true)` |

- Owner: the agent was the station's own process in its own user unit.
  polkit named the station's session as the operator and the station as the
  owner of the calling process. The password went to the socket-started
  `polkit-agent-helper@.service`, whose instance name carries the agent's
  process and the station's UID.
- The MATE dialog says “Authentication as the super user is required” for
  a single account that is not the caller. The field label shows the
  login name, not the display name.
- After the approvals the station exited to the account list and a second
  entry gave a fresh form, a new agent process and a working prompt.
- Failed form start: the unit failed, `OnFailure` ended the session 2.3 s
  after it began and the sign-in screen waited with the Log In button. No
  desktop and no loop.
- Child kept (twice, once across an approval): the child's Wayland session
  stayed `online`, inactive and locked with the same leader while the
  station ran and after it left. This confirms 007's point: no stretch is
  open while a parent approves.

#### Display

| Step | Result |
| --- | --- |
| Interface in Cinnamon Wayland | `org.cinnamon.Muffin.DisplayConfig` at `/org/cinnamon/Muffin/DisplayConfig`, same calls as Mutter's. Logical layout. |
| Scale 1 to 1.25 at 1920×1080, persistent | Cinnamon asked “Keep these display settings?” with Revert focused. Unanswered for 20 s: reverted, no file. Kept with Tab and Enter: saved. |
| Saved file | `~/.config/cinnamon-monitors-wayland.xml`, owned by the child, mode 664, 566 bytes, `<monitors version="2">`, no `<layoutmode>`, scale `1.25`, rate `74.99884033203125` |
| Product reader, unchanged | Empty text. It looks for `monitors.xml` or `kwinoutputconfig.json`. The station would report “absent” and keep its screen. |
| Product parser on that text against GNOME Kiosk | `applied`: method 2, scale 1.25, mode `1920x1080@74.998`, no layout property |
| `ApplyMonitorsConfig` on `org.gnome.Mutter.DisplayConfig` | Accepted. GNOME Kiosk kept it at once and wrote the station's `monitors.xml` with `<layoutmode>logical</layoutmode>`. |
| Same text again | `unchanged`, no call |
| Exit and new entry | The station started at 1.25. `unchanged`. |
| Saved scale 1.5 | `applied` and saved |
| Another monitor serial, or a mode the screen lacks | `unmatched`, no call |
| Scale 0.75, which only Muffin offers | Planned, then refused by Mutter: “Scale 0.75 not valid for resolution 1920x1080”. Screen and saved file unchanged. |
| Scale `1.666667` | Refused the same way. Mutter wants its own exact value. |

- Source, Muffin 6.8.9: `meta-monitor-manager-kms.c` names the Wayland
  file `cinnamon-monitors-wayland.xml`. The default, used on X11, is
  `cinnamon-monitors.xml`. The store writes format version 2 and the scale
  at full precision.
- The file passes the reader's rules: home, `.config` and a regular file
  all owned by the child, under 64 KiB. **The reader needs this one more
  file name for Mint.** The parser needs no change.
- Rates: Muffin reports every mode about 0.0005 Hz above Mutter, for
  example 74.99884 against 74.99834 and 60.0005 against 60.0. All 19 modes
  differed by 0.00049–0.00051. The parser's 0.001 tolerance matched them
  all, with a margin of two. Mode names differ too. The parser matches
  size and rate, never the name.
- Scales: shared values were bit-identical (1.25, 1.5,
  1.6666666269302368, 1.75, 2.0). Muffin also offers 0.75, 0.8, 1.6 and
  1.8. Mutter offers 1.3333 where Muffin does not. A Muffin-only scale
  ends in the refused call above, which the station already reports as
  failed while keeping its screen.
- Not exercised: the X11 file, two monitors, rotation and real hardware.

#### Reproduction for 012 and open points

- Entry: select the station in the list, check the focused “Login as”
  button twice, press Enter. Exit through the form.
- Approval probe: `CheckAuthorization` with `((sa{sv})sa{ss}us)`, flag 1,
  from a detached root unit. Read the dialog on the station's AT-SPI bus.
- Display: `GetCurrentState` and `ApplyMonitorsConfig` on the session bus
  as the session's owner. In Cinnamon, confirm with Tab and Enter after
  checking that “Keep changes” has the focus. An AT-SPI click on that
  button did nothing.
- A checkout file reaches the guest with `tools/test-vm --vm '91' exec
  --input-file 'PATH' -- COMMAND`.
- For 010: the prompt's wording and the login name in its label.
- For 011: the product's PAM profiles must be active before LightDM opens
  a session. Check that the stock Malcontent profile is off and that no
  module prints for the station. Check the IBus unit, the new account on
  a fresh sign-in screen and removal of the entry, rule and account.
- For 012, with the product installed: real confined entry through the
  product's PAM module and gate, an authentic approval by the broker for
  an eligible parent, refusal of an ineligible one, and return to the
  account list with and without a kept child. Repeat the stale desktop,
  the menu choice and the ordinary account picking the station entry.
- For 013:
  1. Refuse a general station session at the PAM session step and put the
     saved desktop back (recommended), or rely on the gate alone.
  2. When another account picks the station entry, refuse before the
     session and clear that account's saved choice (recommended). With
     the gate alone a parent's next sign-in asks for the entry again
     until they pick Cinnamon in the menu.
  3. Make a new station appear by restarting LightDM when nobody is
     signed in, or accept that it appears with the next sign-in screen.
  4. Add the Muffin file name to the reader and keep the 0.001 rate
     tolerance (recommended), or convert Muffin rates first.
  5. Report a station automatic sign-in as a configuration fault, or
     leave stock LightDM's loop as it is.
- Open: the product's own authorization, approver checks and station
  confinement on Mint, a console login by the station on a text VT, and
  the installed worker binding.

### 009 — Apps Mint can block and close

Results are live on VM 91 unless marked source, fixture, proposed or open.
They come from one maintenance run with one reboot. Builds: Cinnamon 6.8.7,
cinnamon-desktop 6.8.4, Nemo 6.8.7, Muffin 6.8.9, Flatpak 1.16.6,
Malcontent 0.14.0, fapolicyd 1.3.6, systemd 259.9, dbus-daemon 1.16.2,
AccountsService 23.13.9, kernel 7.0.0-56, with 002's 27 packages installed.
The product was not installed. Four of its modules were copied unchanged
into the guest and run as probes: the
[catalogue](../broker/oh_no_parent_control/catalog.py), the
[running-app matcher](../broker/oh_no_parent_control/app_termination.py),
the [execution policy](../broker/oh_no_parent_control/execution_policy.py)
and its [refusal probe](../broker/oh_no_parent_control/execution_refusal_probe.py).

Fixtures, all guest-only: small programs that print a tag and wait (a
target, a near name ending in `-helper`, a soft and a hard sample, a shell
wrapper that `exec`s a payload, launcher IDs with `+` and `_`, a 242-character
ID, a personal launcher and a personal `NoDisplay=true` override), a real
type 2 AppImage, a per-user Flatpak rebuilt from the system fixture, and a
temporary allow-all fapolicyd fallback. The first child fixture ran Cinnamon
Wayland and the second stock X11. Both signed in through 003's guarded
typing, three deliveries in all. Temporary passwords for the two child
fixtures stayed in root-only files in the guest. Every owned rule, filter,
PAM line, mount and process was removed, the formerly blocked samples
started again for both children, and `stop` passed the restoration audit.
This gives no installed worker qualification.

**Decision.** Mint can block and close apps with the product's existing
means: fapolicyd for native programs and AppImages, the Malcontent app
filter for Flatpak, and the UID-checked executable match for closing. One
change is specific to Cinnamon: the name of its launch units. Cinnamon and
Nemo hide nothing, so a blocked launcher stays in the menu and only
execution settles the question.

#### Catalogue

| Question | Result |
| --- | --- |
| Product list for the first child | 118 launchers: 84 with a script target, 30 ELF, 4 Flatpak |
| Second child and a parent | 116 each, identical |
| Only in the first child's list | The personal launcher, the AppImage launcher (suggested pattern `~/Applications/onpc-poc-app-*.AppImage`) and the per-user Flatpak (`app/ID/x86_64/stable`) |
| Personal `NoDisplay=true` override | Removed that launcher from the first child's list only |
| Cinnamon's own menu list (`Cinnamon.AppSystem`) | 106. Every entry is in the product list. Flatpak entries carry the ID `NAME.desktop:flatpak`. |
| In the product list, hidden by Cinnamon | 12: nine `OnlyShowIn=KDE;`, one `OnlyShowIn=MATE;`, two `NotShowIn=…X-Cinnamon;` |
| Shared targets | 11 groups: `cinnamon-settings` 32 launchers, `soffice` 5, `mintstick` 4, **`/usr/bin/pkexec` 4** |
| IDs | 75 of 118 contain a hyphen. No stock ID has a character outside `[A-Za-z0-9._-]`. |

- The four `pkexec` launchers (`lightdm-settings`, `mintsources`,
  `mintsysadm-users`, `mintsysadm`) start with `Exec=pkexec …`. The
  catalogue resolves them to `/usr/bin/pkexec`. Blocking one would deny
  `pkexec` to the child. The catalogue already skips `env`, `sh`, `bash`,
  `flatpak` and `snap` as generic launchers (source).
- No file of Cinnamon or Nemo refers to Malcontent or the app filter.

#### Launch routes and identities

Each started process had all four UIDs equal to its child's. Unit paths are
below `user@UID.service` unless stated.

| Route | Unit of the started program |
| --- | --- |
| Menu: Super, type the name, Enter. Panel launchers and the window list make the same call (`open_new_window`, source). | `app.slice/app-cinnamon-ID-PID.scope`, with the launcher ID as written, for example `app-cinnamon-onpc-poc-direct-5129.scope` |
| Autostart | `app-cinnamon-ID-PID.scope` of the autostart entry |
| Run dialog, Alt+F2 | `app-cinnamon-COMMAND-PID.scope`, named by the command's file name: `onpc-direct`, or `onpc-poc-app-1.2.3-x86_64.AppImage` |
| Terminal | The terminal (a Python program): `app-cinnamon-org.x.velocitty-PID.scope`. Its shell and commands: `vte-spawn-UUID.scope`. |
| Nemo window opened from the menu | Nemo: `app-cinnamon-nemo-PID.scope`. A program, an AppImage and a launcher file started from it stayed in Nemo's unit. For a shell script Nemo asked first and started nothing. |
| Nemo window opened through `org.freedesktop.FileManager1` | That name belongs to `nemo-desktop`. The window's process and everything started from it sat in `app-cinnamon-nemo-autostart-PID.scope`. |
| Desktop icons | `nemo-desktop` ran in both sessions and held a desktop window on Wayland. Icons are on. The desktop folder was empty. Activation not exercised. |
| Launcher with `DBusActivatable=true` (font viewer; five stock launchers, none with a systemd service) | `session.slice/dbus.service`. Parent is `dbus-daemon`. No unit of its own. |
| Flatpak from the menu or a command, system and per-user | Flatpak's own `app-flatpak-APPID-INSTANCE.scope`. `flatpak ps` as the child gave instance, application, architecture and branch. |
| AppImage | Payload `/tmp/.mount_…/usr/bin/…` with `APPIMAGE` and `APPDIR`, in the launcher's unit. Its FUSE helper (executable is the `.AppImage` file, parent 1) stayed in the **session scope** from the menu and the run dialog, and in Nemo's unit from Nemo. |
| 242-character ID | No unit. The program stayed in `session-N.scope`. |
| Second child, stock X11: menu, run dialog, D-Bus launcher, Flatpak | The same names |

- Source, Cinnamon 6.8.7 `cinnamon-global.c`: the launch callback skips a
  launch without a PID, which is the D-Bus case, and names the unit by the
  launcher ID or else the executable. cinnamon-desktop 6.8.4
  `gnome-systemd.c` builds `app-cinnamon-%s-%d.scope`: strip a leading `/`,
  transliterate to ASCII, turn `/` into `-` and every character outside
  `-._0-9a-zA-Z` into `_`, drop `.desktop`. `util.js` `trySpawn` passes the
  command's file name. The format string is in the installed library. Nemo
  and GIO contain no such code.

#### Matcher against the live identities

The matcher accepts `app-ID-…` and `app-gnome-ID-…` with every `-` of the
ID written as `\x2d` (source). Cinnamon writes `app-cinnamon-` and keeps the
hyphens. So the unit route matched nothing on Mint, and the executable match
did all the work. The variant column is a probe: executable match plus
`app-cinnamon-NAME-DIGITS.scope` with Cinnamon's own name rule.

| Case | Unchanged matcher | Probe variant |
| --- | --- | --- |
| ELF target from menu, run dialog, terminal, Nemo or D-Bus | Selected by executable | Same |
| Target and near name both running | `terminate` closed 1. The near name stayed. | Not needed |
| Same program in both children's sessions | Closed the first child's only. The second child's stayed and still counted as running for that child. | Not needed |
| Wrapper from the menu (process is the payload) | Not running. Closed 0. **Payload stayed.** | Selected |
| Stock script launcher from the menu (terminal, runs as `python3.14`) | Not selected | Selected, with its shell |
| Wrapper from the run dialog, from Nemo, or its launcher file in Nemo | Not selected | Not selected |
| IDs `…col+a` and `…col_a`, both running | `terminate` for the `+` ID closed 1. The other stayed. | The unit name alone selects **both** (`app-cinnamon-onpc-poc-col_a-PID`) |
| AppImage, exact path or version wildcard | Both selected 2 of 2: helper by executable, payload by `APPIMAGE` inside the child-owned FUSE mount. `terminate` with the wildcard closed 2. | Not needed |

- Trusted fallback: the UID-checked executable match with descendants and
  pidfds. It needed no help from the desktop and held on every route for
  ELF targets and AppImages.
- Proposed: accept the `cinnamon-` prefix with Cinnamon's name rule and a
  numeric suffix. Without it, a running app with a script target, 84 of
  118 here, cannot be closed, although its start is refused.
- A unit name is written by the child's own session. It can only select
  that child's processes. IDs that differ only in characters outside the
  set share a name, and a too long ID gets no unit.
- Left open by design: a script started from the run dialog, a terminal,
  Nemo or D-Bus, and a wrapper's payload started directly. These fall
  under [ONPC-CORE-APPS-009](Specification.md#application-access).
- Blocking Nemo itself would, with the variant, also close what was
  started from its window.
- After a killed AppImage, three dead `/tmp/.mount_…` entries stayed in
  the mount table. Not specific to Mint.

#### fapolicyd decisions

The product's `FapolicydPolicy` wrote its two rule files for the first
child: four exact targets and the AppImage wildcard. Mint's fapolicyd
accepted them, including the `ftype=` list. Each attempt started in a fresh
process after the UID change.

| Attempt | First child | Second child or parent |
| --- | --- | --- |
| No child rules | All ran | All ran |
| Run the hard, soft or personal sample | `EPERM` | Ran |
| Open the hard sample for reading | `EPERM` | Read |
| Run the wrapper script, or `sh` on it | `EPERM` | Ran |
| Run the wrapper's payload directly | Ran. Not a catalogue target. | Not tried |
| Run the near name and an unblocked sample | Ran | Not tried |
| AppImage 1.2.3: run, read | `EPERM`, `EPERM` | Not tried |
| AppImage 9.9.9, copied in after the rule: run, read | `EPERM`, `EPERM` | Not tried |
| Another program and a text file in that folder | Ran, read | Not tried |
| Menu launcher of the hard sample, wrapper and AppImage; run dialog | No process | Menu: ran |
| Menu list | Still shows the blocked launcher | Not relevant |

- Log line: `rule=3 dec=deny_syslog perm=execute auid=UID pid=N
  exe=/usr/bin/cinnamon : path=… ftype=application/x-executable trust=0`.
- `reconcile` (write, `fagenrules`, `fapolicyd-cli --reload-rules`) took
  0.07–0.11 s. `confirm_blocked` took 0.07–0.12 s.
- Temporary access: with the soft rule lifted the soft sample ran from
  the menu. Restoration took 0.30 s in all: rule 0.07 s, confirmation
  0.07 s, `terminate` 0.15 s (closed 1). The menu relaunch gave no process
  and a direct start `EPERM`. The second child's copy kept running.

| Reload while the first child retried the hard sample | Result |
| --- | --- |
| `fapolicyd-cli --reload-rules` | 109 of 109 refused |
| `fapolicyd-cli --update` | No start allowed |
| `systemctl restart fapolicyd` | Returned after 1.0 s. **Every start was allowed for 39 s.** Refusal then came back by itself. |

- During that window `confirm_blocked` gave up after its 10 s (“blocked
  applications are not refused yet”). The stock unit is `Type=forking`
  with a 90 s start limit. The daemon's trust update logged “Computing
  hashes for 3694 packages”. One daemon run of 101 s used 24 s of CPU and
  peaked at 3.5 GB, as systemd counts it.
- Source: the product's
  [readiness drop-in](../data/systemd/fapolicyd.service.d/oh-no-parent-control-readiness.conf)
  keeps the unit starting until a real refusal, for up to 180 s. Mint's
  39 s fits. It did not run here.

#### Flatpak policy

The filter was set as the broker sets it: root `Properties.Set` of
`com.endlessm.ParentalControls.AppFilter` `AppFilter` to `(false, LIST)`
on the child's AccountsService object. Each run used the launcher's own
command line in the child's session.

| Step | First child | Second child |
| --- | --- | --- |
| Empty filter | Ran | Ran |
| System Hard, system Soft and the per-user app listed | Each: exit 1, “Running app/…/x86_64/stable is not allowed by the policy set by your administrator” | Ran Hard and Soft |
| An unlisted system app | Ran | Not tried |
| Menu launcher of Hard | No instance. Still in the menu. | Not tried |
| Soft entry removed | Ran | Not tried |
| Soft entry restored (0.06 s) | Running instance stayed. A new start was refused. `terminate` closed 1 in 0.08 s. Relaunch refused. | Ran |
| `accounts-daemon` restarted | Filter kept. Refused. | Ran |
| Filter cleared | Ran | Not tried |

- Closing: `flatpak ps` and `flatpak kill INSTANCE` as the child. The
  instance's processes were gone after 0.1 s.
- **Young instance.** On an instance started 1–2 s earlier, `terminate`
  raised “blocked Flatpak instances are still running”, for a system and a
  per-user app. The processes were gone after 0.1 s, but `flatpak ps`
  listed the instance for another 2.0–2.9 s. Source, Flatpak 1.16.6
  `flatpak-instance.c`: a dead instance is kept until its `.ref` file is
  3 s old. Instances older than 5 s closed cleanly, twice. This is Flatpak,
  not Mint.

#### Restoring a soft block on return

Fixture: one temporary `pam_exec` line after `@include common-account` in
`/etc/pam.d/lightdm`, `[success=ok default=ignore]`. Its root hook ran the
product's steps with the product's modules: filter, `reconcile`,
`confirm_blocked`, `terminate`. The first child's Wayland session waited
locked behind the second child's desktop, with the native and the Flatpak
soft sample running under temporary access. The first child then returned
through the sign-in screen.

| Time from hook start | Event |
| --- | --- |
| 130 ms | Probe's Python modules loaded. A running broker has no such cost. |
| 164 ms | Flatpak filter restored |
| 255 ms | fapolicyd rules restored |
| 321 ms | Refusal confirmed |
| 525 ms, 603 ms | Flatpak sample gone, native sample gone |
| 612 ms | `terminate` returned 2. Hook ended. |
| 654 ms | logind `Unlock` for the kept session |
| 657 ms | Lock hint off. A direct start by the child: `EPERM`. |
| 773 ms | Session active |

- The return ran one account step and nothing later, as in 006. The work
  took 0.48 s and ended 42 ms before the unlock.
- After the return the menu started neither sample. The second child could
  still start the soft sample.
- Bound: one VM without graphics acceleration. It is no bound for the
  design.

#### Snap

Mint 27 has no `snap` command, no `/snap` and no `/var/lib/snapd`.
`/etc/apt/preferences.d/nosnap.pref` pins `snapd` at −10 for every release
and apt offers no candidate. The pin was left alone. The
[existing exception](Snap_Limitation.md#e2e-scope-decision) keeps its scope.
On stock Mint no Snap app can appear in the list.

#### Reproduction for 012 and open points

- Samples: a C program that prints a tag and calls `pause()`, launchers in
  `/usr/share/applications` and the child's `~/.local/share/applications`,
  an AppImage from the official type 2 runtime plus a squashfs, and a
  per-user Flatpak from `flatpak build-export` and `flatpak --user
  install`. The shared fixture program needs `--instance primary`.
- Identity: `/proc/PID/exe`, the `Uid` line, `cgroup`, `APPIMAGE` and
  `APPDIR` from `environ`, and `flatpak ps
  --columns=instance:full,application:full,arch:full,branch:full`.
- Menu by keyboard: Super, then read the menu applet through
  `org.Cinnamon.Eval` until it is open. Type the name. Check the search
  text and the selected launcher's ID twice, then Enter. The applet is in
  `imports.ui.appletManager.definitions`, and `Cinnamon` is
  `imports.gi.Cinnamon` there. Run dialog: Alt+F2, check that
  `Main.runDialog` is open and empty, type, check the text twice, Enter.
- Nemo: `ShowItems` on `org.freedesktop.FileManager1` selects a file.
  Check twice that the focused window is Nemo on that folder and that the
  icon view's AT-SPI selection holds exactly that name. Then Enter.
- Start every run and read check from a process forked after the UID
  change, as the refusal probe does. Do not read the error from `head`:
  Mint's prints “Permission denied” for `EPERM`.
- Start a Flatpak at least 5 s before closing it.
- A probe must end every monitor it starts. A left `gdbus monitor` held a
  guest command open until the 600 s limit.
- For 010: what the child sees when a blocked launcher starts nothing.
- For 011: the installed readiness wait after a fapolicyd restart and at
  boot, the product's own fallback and canary, package steps that restart
  fapolicyd, and removal of rules and filter.
- For 012, with the product installed: block, soft approval and closure on
  return through the broker, for a stock script app, an ELF app, the
  AppImage wildcard and both Flatpak kinds, with the other child untouched.
- For 013:
  1. Accept Cinnamon's unit name in the matcher (recommended), or leave
     running script apps open on Mint.
  2. Treat `pkexec` as a generic launcher (recommended), or resolve its
     argument, or accept the shared block.
  3. After `flatpak kill`, verify by the instance's processes or retry
     past 3 s (recommended), or keep the list check.
  4. Leave blocked launchers in the Cinnamon menu, as
     [ONPC-CORE-APPS-007](Specification.md#application-access) asks for
     blocked use only, or add a visible refusal (010).
  5. Keep listing the 12 launchers Cinnamon hides (harmless), or filter
     them by desktop.
- Open: the installed worker binding, a sign-in during the 39 s after a
  restart, desktop icon activation and real hardware.
