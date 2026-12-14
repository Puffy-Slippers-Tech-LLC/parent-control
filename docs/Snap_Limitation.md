# Snap app-limit limitations and options

The [scope decision](#e2e-scope-decision) dates from 2026-11-05. This document
owns the known limitation and investigation findings. The 2026-12-13
[Snap enforcement implementation](SystemDesign/Snap-Enforcement.md) adds a
separate kernel policy and checks it at sign-in.
[Broader acceptance](SystemDesign/Snap-Enforcement.md#conditions-for-shipping) is
pending. Hosts without trusted per-app labels and packages with unverified
payloads remain outside the supported block and closure path.

## Observed behavior before the change

Parent can discover Snap launchers, save Allowed/Hard/Soft choices and read those
choices back. Allowed command launch, normal input, captured activity and a
separate second window were qualified with the repository's Snap fixtures on
Fedora 44. Saving a block is not proof that execution is blocked or an existing
app has closed. Launcher filtering can work while execution remains possible.

| Boundary | Established result | Limit of the evidence |
| --- | --- | --- |
| Fedora running-app closure | The captured Hard fixture stayed alive after Parent saved Hard and returned to the original child session. The installed terminator found no matching Snap label. | SELinux was enforcing, the payload was `unconfined_t`, and the kernel lacked AppArmor. Declared strict installation did not provide the required AppArmor identity. |
| Fedora fresh launch | With Hard still saved, the actual fixture payload ran through `snap run` and the public Snap command after the original process was closed. A new payload also remained alive through the normal desktop command mechanism. | Engineering probes establish process admission; they do not qualify a usable new window or every Snap package. |
| Kubuntu 26.04 Plasma | A fresh Firefox process started after sign-in with a soft-app grant while the child's Hard rule was present. | [VM 51 probes](#kubuntu-vm-51) establish the enforcement failure and two possible interception points. Running-app closure needs separate qualification. |
| Ubuntu strict Snaps | Strict Snap confinement normally provides per-app AppArmor identities, a stronger basis for running-process discovery. | Our installed closure and blocked-launch results were not qualified on Ubuntu. The shared command-path rule design still has a gap. |
| Soft blocks and approvals | Saved conditional choices and approval state are separate from actual Snap enforcement. | The failed qualification stopped in the Hard branch. Soft denial, restoration and approval-driven closure have no passing acceptance from that attempt. Do not infer either success or a live-tested failure matrix. |
| Classic Snaps | VS Code's official Snap uses `--classic`. | Strict-Snap isolation and identity assumptions cannot automatically be transferred to classic payloads; inspect their actual identity before making a guarantee. |

The tested versions preserved `/snap/bin/<command>` or
`/var/lib/snapd/snap/bin/<command>` as the app-filter identity. These commands
are symlinks to the shared Snap launcher, not necessarily the app payload.
Malcontent compares launcher command paths. The former execution rules also
used that public path, while fapolicyd resolves event symlinks to their targets.
An alternate route is therefore not covered merely by saving that launcher
path. Copying the symlink/shared launcher is not necessarily a working copy of
the app; copying is not needed for the demonstrated bypass.

See [catalogue identity](../broker/oh_no_parent_control/catalog.py),
[execution rules](../broker/oh_no_parent_control/execution_policy.py),
[process termination](../broker/oh_no_parent_control/app_termination.py).
The Snap qualification failed at
`snap-policy-closure.hard-prior-window-closure`; the formal furthest checkpoint
is `snap-policy-closure.hard-policy-saved-and-child-returned`. Later maintenance
experiments supplied diagnostic evidence only.

## Kubuntu VM 51

On 2026-12-13 the kiosk requested 60 seconds with soft apps at 11:24:06
local time. The broker wrote the filter at 11:24:09 and approved the grant at 11:24:10.
Entry preserved the active grant at 11:24:19. A fresh child Firefox process
started at 11:24:21. The saved permanent choice, AccountsService blocklist and
compiled UID-specific open and execute denials all identified
`/snap/bin/firefox`. It resolved to `/usr/lib/snapd/snapd`.

The kernel reported `snap.firefox.firefox (enforce)` on the running executable
`/snap/firefox/8763/usr/lib/firefox/firefox`. Enforcing fapolicyd 1.3.6 omitted
SquashFS from `watch_fs` and used mount marks. Even the ext4 profile directory
was on a different mount inside Firefox's namespace from the watched host root.
The guest had snapd 2.78, kernel 7.0.0-48-generic, AppArmor and BPF active in
the LSM list, and kernel BTF available.

Separate, temporary fanotify permission probes restricted denials to the
version commands started for the experiment. The child's Firefox version
check succeeded before and after denial. Both a file mark and a parent-directory
mark observed the child's own UID opening the per-command seccomp profile from
`snap-confine`. The directory run also received kernel pidfds.

| Temporary decision | Observed result |
| --- | --- |
| Deny the Firefox profile open for the test child | Both `/snap/bin/firefox --version` and `snap run firefox --version` exited 1 with a seccomp open refusal, before the application command chain. |
| Permit profile loading and deny only execution of the Firefox binary | The labelled launch reached the SquashFS file, received a kernel refusal and exited 126. |
| Apply the Firefox profile decision with other commands and accounts | The child's GeckoDriver and Thunderbird and a second user's Firefox returned versions with exit 0. Firefox and GeckoDriver shared the desktop startup script. |

Closing the probe descriptors removed the marks. These command checks establish
selectivity for the sampled operations. A graphical grant replay, a refresh, a
production enforcement backend and process closure each need their own evidence.

## Why a user-owned group is insufficient

Live experiments used the child's real user-manager D-Bus connection:

- The child placed an unrelated owned process into a correctly named
  `snap.<package>.<app>-<UUID>.scope`.
- The child moved the captured running Snap payload into another scope. Its
  PID/start time and executable remained unchanged and it stayed alive.

Matching the exact UID, full tag and UUID does not repair either weakness.
Scope matching can select unrelated work or miss the real app after migration.
A read-only Snap mount identifies a package, not necessarily one app within a
multi-app package. Neither fact replaces the kernel-applied per-app identity
required by the current [security contract](Threat-Model.md#assets-and-authorities).
These were systemd cgroup scopes, not Unix process groups.

## Remaining execution-control obstacles

The package-monitoring experiments did not establish selective enforcement:

- Normal monitoring did not stop the blocked payload. Package-directory rules
  alone were insufficient; squashfs monitoring was not enabled by default.
- Enabling filesystem marks failed in enforced `fapolicyd_t`. An
  enforced/permissive/enforced comparison isolated a domain restriction, but
  the exact missing permission and supported repair remain unproved.
- With temporary diagnostic monitoring working, the blocked package's metadata
  access could be intercepted. However, both the blocked and Allowed Snap then
  failed at the shared `snap-exec` helper under stock untrusted-execute policy.
  Device attribution at that event was unavailable. This was not selective
  package enforcement or a successful fix.

Temporary rules, domain exceptions and configuration changes were restored;
owned workers stopped and baseline restoration finished. No saved VM state,
maintenance ownership or temporary exception is a prerequisite for future work.
Any further hash-attribution probe belongs only to an explicitly requested
Snap-remediation investigation. Uncommitted diagnostic adapters and replay
helpers were discarded at the developer's request; this document retains the
findings, while active Allowed Snap coverage remains implemented separately.

## Established approaches and what we could adopt

The following describes upstream documentation reviewed on 2026-11-05, not
qualification of those products on our VMs.

| Approach or product | How it works | Possible adoption and remaining limits |
| --- | --- | --- |
| [Malcontent](https://gitlab.freedesktop.org/pwithnall/malcontent/-/blob/main/README.md) | Stores app filters; participating desktops, stores and launchers query and apply them. Flatpak can refuse a launch through its integrated check. Upstream explicitly does not claim mandatory access control. | Retain our existing integration for discovery/filtering and supported launch checks. It does not supply a universal Snap admission gate or running-app termination identity. |
| [Timekpr-nExT PlayTime](https://git.launchpad.net/timekpr-next/tree/README.md?h=master) | Monitors per-user processes against administrator-defined executable patterns and, optionally, command lines. At restriction it terminates matches and kills persistent matches; relaunches are detected and terminated again. See its [implementation](https://git.launchpad.net/timekpr-next/tree/server/user/playtime.py?h=master). | A practical fallback could combine validated child UID and verified package-specific executable paths, with names/arguments as supporting evidence. Cgroup migration alone would not defeat this matching. It remains detect-and-kill: execution precedes detection; narrow patterns miss helpers, broad patterns kill allowed work, and names/arguments are weaker identity. |
| [fapolicyd](https://github.com/linux-application-whitelisting/fapolicyd/blob/v2.0.1/doc/fapolicyd.rules.5) | Mediates monitored file access/execution using rules including UID, path, device and file hash. | Extend our existing backend to the actual payload rather than its public symlink. Hashes can cover unchanged copies at other paths, provided events are intercepted; updates change hashes and shared interpreters/helpers complicate app isolation. Snap monitoring and Allowed-app preservation remain unresolved. Admission still needs separate existing-process closure. |
| [Snap AppArmor confinement](https://snapcraft.io/docs/explanation/security/security-policies/) | Kernel-applied profiles identify/constrain strict Snap apps on a supporting system. | Prefer this identity where actually available. The profile is not our Hard/Soft policy; policy integration and live qualification are still required. Fedora findings and classic apps prevent a universal assumption. |
| Root-controlled launch and containment | A privileged owner admits launches into a boundary the child cannot modify or escape through the user manager. | A possible redesign, not an implemented fix. It must cover alternate launches, descendants, user-bus requests and shared runtimes. Merely setting a cgroup name or making its filesystem read-only does not prevent a privileged manager from moving processes on the child's behalf. |
| [ThreatLocker Linux application control](https://threatlocker.kb.help/threatlocker-as-an-essential-eight-maturity-model-mitigation-strategy/) | Documents kernel-level application control and [built-in Snap application definitions](https://threatlocker.kb.help/linux-built-ins-2025/). | A credible commercial evaluation candidate and example of curated application identities. Definitions do not prove per-child Hard/Soft semantics, immediate closure, exact distro support or bypass resistance. No integration or purchase is selected. |
| [DriveLock Linux application control](https://www.drivelock.help/versions/2025_2/web/en/complete/content/linuxagent/concepts/con_lin_systemreqac.htm) | Documents fanotify-based execution control and squashfs support; its Linux rules include [hash-based allowlisting](https://www.drivelock.help/versions/2024_1/pdf/en/DriveLock_ProductDocumentation_2024-1_EN.pdf). | Another admission-control example, not proof of our Snap semantics. It explicitly excludes coexistence with other fanotify-based security products; it is not an add-on to install beside our existing backend. |
| [Airlock Digital](https://www.airlockdigital.com/practical-allowlisting-and-execution-control) | Enterprise Linux execution control; its published support page says Snap packages execute unrestricted. | Not an established solution to this requirement without newer vendor confirmation and qualification. |

Microsoft documents [VS Code's classic installation](https://code.visualstudio.com/docs/setup/linux).
Snap documents [classic versus strict confinement](https://snapcraft.io/docs/explanation/security/classic-confinement/).
Classic confinement is another reason to avoid treating all Ubuntu Snaps as
strict-label fixtures.

## Support boundary

The broker rejects new blocks it cannot verify. Existing rules with unresolved
coverage use the app-policy warning path. Package-wide controls would change
multi-app semantics, and global disablement would affect other accounts.
See the [support and acceptance criteria](SystemDesign/Snap-Enforcement.md#conditions-for-shipping).

## E2E scope decision

[System case 323](../tests/integration/README.md#firefox-at-desktop-entry)
checks the preinstalled Firefox Snap on Ubuntu and Kubuntu through a real child
sign-in, launches in that desktop and closure of an open browser. This offline
engineering coverage is independent of the eight graphical cases below.

Cases **88, 90, 94, 95, 96, 97, 239 and 242** retain their inventory IDs,
pending status and no executable bindings. They cover command/grid Hard/Soft
denial, captured-app closure and child-overlay/kiosk access. Their recipes are
future remediation targets, not expected failures to make pass or prerequisites
for unrelated cases. Do not reproduce the known enforcement failure or request
another product choice during ordinary E2E work.

Allowed command/grid launch and use remain implemented separately, including
case **86**. Saved Allowed/Hard/Soft choices and public catalogue readback remain
valid assertions; a saved block or hidden launcher does not establish execution
denial. Other app cases use their declared native, Flatpak or game fixtures.
A generic app-block assertion never implicitly adds a Snap matrix.

Reactivate these cases only during explicitly requested Snap remediation,
after qualifying their fixtures and launch routes against the
[supported product contract](SystemDesign/Snap-Enforcement.md#conditions-for-shipping).
Keep native and Flatpak assertions, process ownership checks and normal
handling of unrelated failures in force.
