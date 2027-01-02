# Test VM prerequisites and recovery

This is an environment reference for maintenance or a replacement machine, not
a daily test sequence. Prepare the configured VM before its first test run. Ordinary
tests validate and reuse its accepted baseline; they must not rerun account preparation, capture
another baseline, download a new image, or create a replacement domain.

## Shared VM configuration

### Unattended VM provisioning

Run `tools/newvm --id IDS --vmconfig PROFILE [--vmhost HOST]`
from the checkout root, or `tools/newvm --vm SELECTOR [--vmhost HOSTS]` to
[recreate registered VMs](#recreating-registered-vms). Full provisioning requires an enabled VM profile and
host. It uses `install_iso` when the resolved profile defines it, otherwise
`iso`. Ubuntu uses its Desktop ISO with Autoinstall. The `ku26` family uses
`--vmconfig vm_config_general_ku26` and deploys the Kubuntu Desktop ISO's
filesystem on the BIOS VM's blank virtio disk, with a 4 GiB `/swap.img` like
an Ubuntu install. Kubuntu keeps the base Plasma
desktop, Firefox and the small KDE apps Kate, KCalc, KCharSelect and Gwenview,
and removes LibreOffice and the other bundled document, media,
utility, communication, and game apps.

For Linux Mint 27 Cinnamon (`m27`), use `vm_config_general_m27` or
`vm_config_heavy_m27` with `linuxmint-27-cinnamon-64bit.iso`. Mint shares
Kubuntu's Casper disk installation and swap setup. The installer checks the
Mint edition, removes the live packages listed on the ISO, and keeps Mint's
APT sources and package preferences. Disk boots check LightDM and the
Cinnamon X11 and Wayland session entries.

Fedora uses the release-matched
Everything netinstall ISO with Kickstart. The resolved family selects Workstation
or KDE Plasma Desktop. For Fedora KDE 44 and 45 (`fk44` and `fk45`), use
`vm_config_general_fk44`, `vm_config_general_fk45`, `vm_config_heavy_fk44`, or
`vm_config_heavy_fk45`. Fedora KDE uses the KDE edition identity and boots
graphically with Plasma Login Manager. It installs the base Plasma desktop,
including Dolphin, Konsole, and Discover, plus Firefox. Kickstart deselects the
KDE Applications, KDE Multimedia, KDE Personal Information Management, and
LibreOffice add-ons. It marks Plasma Setup complete because it creates the
administrator during installation.
Place one matching ISO in the selected host's existing `ISO` directory. The
Fedora installer fetches packages from the selected release's repositories.
Install media can be reused across VMs. The launcher neither downloads media nor
changes the original ISO file.

The installer uses wired DHCP, the lowercase resolved name as the guest
hostname, and `America/Los_Angeles`. It creates the administrator `edgar` with
the display name Puffy Slippers Tech LLC and the selected VM host's
`TEST_ACCOUNT_PASSWORD` from its private `~/.onpc-config/.envrc`. Ubuntu skips
the installer refresh and opts into third-party drivers. Fedora enables the
Workstation third-party repository set.

After confirmed installer shutdown, the launcher ejects the installation media
and boots from the new disk. That boot uses the same update routine as auto
preparation for native packages, installed Snaps, system Flatpaks and Flatpaks
installed by the provisioning account. It follows the
[Snap health setting](#reusable-preparation-ownership). Ubuntu, Kubuntu and Mint then boot again and remove
unused kernels after the upgraded kernel can take effect. The final update
boot verifies the installed release and shuts down. For Ubuntu GNOME and Fedora
Workstation it creates the provisioning account's GNOME Initial Setup first-login
marker and, on Ubuntu, its release upgrade marker, and sets and checks GNOME's
welcome-dialog preference before desktop login. Kubuntu and Fedora KDE verify the
Plasma Wayland session and its display manager (SDDM or Plasma Login Manager),
and suppress Plasma's Welcome Center for the provisioning account.
The launcher then runs
[manual preparation](#reusable-preparation-ownership). Ubuntu GNOME and Fedora
Workstation use `--installapps` to install [tagged apps](#tagged-third-party-apps)
and capture the baseline and current app snapshot. Kubuntu, Fedora KDE and Mint use
`--baseline-only` for a [product-free baseline](#baseline-only-maintenance).
On Kubuntu and Fedora KDE, use auto preparation for
installed checks that need the current app snapshot. To qualify installation on
Fedora KDE without GNOME, use a baseline with Plasma Login Manager selected and
both GDM and GNOME Shell absent. Baseline preparation supplies the Xfce session
and Xorg packages so the installed station check can exercise refusal of a
selected X11 session. Keep `--installapps` out of this preparation because the
general desktop fixtures include GNOME Shell. If an earlier
baseline includes either GNOME package, use the authorized
[registered VM replacement](#recreating-registered-vms)
route for a clean installation. A preparation refresh keeps packages that are
already present. The package readiness and reboot check (system 1) and the
station account classification and reboot check (system 5) support both baseline
layouts. A fresh RPM installation must preserve the starting GDM and GNOME Shell
package set and keep Plasma Login Manager selected.
Both paths refresh the test tool UUID pins and leave the guest off.

Full provisioning also needs `xorriso`, `openssl` and the existing
noninteractive test-pool and preparation grants on the selected VM host.
`./setup.sh --vm-host-only` installs its host prerequisites. Installation and
the update boots use the registered VM's compute reservation and the
host disk queue; the launcher waits for host compute capacity instead of failing. Developer filesystem shares are absent during those boots.
Each one-time boot runs on a dedicated libvirt connection. If the launcher
exits, loses its connection or times out, libvirt stops that boot. The next
ordinary start uses the persistent VM definition.
A failed install or update preserves the registered VM, disk, and any referenced
provisioning files for inspection. QEMU opens the per-VM boot files and serial
pipes from a staging directory beside the VM disk. The launcher updates its
private `serial.log` at each status check and at boot exit, keeping up to
128 KiB per boot. It reports diagnostic write errors separately from the
guest's shutdown and completion checks. A failed preparation after successful
updates can use the ordinary manual preparation recovery route. The launcher
reports the affected VM and does not automatically erase or reinstall it.

### Recreating registered VMs

`tools/newvm --vm SELECTOR [--vmhost HOSTS] [--blank] [--y]` recreates existing VMs.
It selects them exactly as `tools/fix-tests --vm` and `--vmhost` do under the
[VM selector contract](../../docs/Mandates/VM-Mandate.MD#target-selection),
including the default hosts for family and `all` selectors. Offline VMs and
hosts are skipped; use `--id` to create a blank VM there. Each VM keeps its
registry row, so its profile, host and other overrides stay the same.
Here `--vmhost` only filters the selection; it never moves a VM.
`--vm` refuses `--id` and `--vmconfig`. It always runs as a
[batch](#batches-and-interruption), even for one VM, after the same red
confirmation. The 32-ID limit applies only to `--id`.

### Deleting VMs

Run `tools/deletevm --vm SELECTOR [--vmhost HOSTS] [--y]` instead of deleting a
VM in virt-manager, which can leave its disk behind. It selects registered VMs under the
[VM selector contract](../../docs/Mandates/VM-Mandate.MD#target-selection), so
it skips offline VMs and hosts. After one red confirmation, or with `--y`, it
deletes each powered-off VM with its disk, internal snapshots, preserved
installation files, saved baseline state, app snapshot credentials, QEMU logs and
AppArmor profile, then removes its row from the invoking checkout's registry.
Commit that registry change and update the other checkouts.

Deletion uses the same checkout, layout and reference guards as
[replacement](#creating-a-blank-vm), except that unfinished test state is deleted
with its VM. A VM that was already partly deleted by hand is
finished the same way. A failed VM keeps its
registry row, so the command can be repeated.

`tools/deletevm --orphans [--vmhost HOSTS]` finds test VMs, disks,
installation files, saved state, QEMU logs and AppArmor profiles on those hosts that the invoking checkout's registry does not
list. VMs, disks and logs must have a name that a configured VM profile can
produce; the other files must belong to a VM that no longer exists. It always lists its findings and
asks before deleting, because another checkout may still register them or be
creating them. Answer no to only list them. It needs the current installed helper;
refresh the host with `./setup.sh --test-tools-only --vmhost HOST`.

### Batches and interruption

With `--id`, both modes accept one ID or a batch of at most 32: a range such as `401-409`, a
list such as `401,402,403`, or both mixed. Every VM in an `--id` batch uses the same
`--vmconfig`, `--vmhost` and `--blank` options. A batch runs one VM worker per
ID concurrently. For a new VM on an SSH host, or a recreation at its registered
destination, the host creates and installs the VM using a private copy of the
planned registry. The invoking checkout publishes the row after the host work,
merging other VM rows under its registry and source locks. If the client checkout
is busy, the row can wait to be published after provisioning. A local creation or
a move that removes a VM at a previous destination uses the guarded registry
transaction through creation. Installation uses the compute and disk queues on
the VM host. Like
`tools/prepare-vm`, a batch shows one live line per VM that ends as a green
success or red failure. It keeps each VM's detailed output in the printed log
directory. A failed VM does not stop the others.

Ctrl+C stops single and batch runs. It powers off an in-progress install or
update boot and leaves the VM and disk for inspection. An SSH host creates one VM
at a time: the VM being created or replaced finishes first, and queued VMs stop
unchanged. The client publishes any confirmed row for a
created VM after host cleanup, including after a failed or interrupted install.
On the local host, Ctrl+C can interrupt creation itself and leave an unregistered
domain and disk to inspect. A terminal Ctrl+C stops local baseline preparation
abruptly; recover by recreating the VM. On an SSH host the unprivileged launcher
cannot signal the root preparation helper, so the current baseline preparation
finishes before that VM stops.

### Creating a blank VM

Run `tools/newvm --blank --id IDS --vmconfig PROFILE [--vmhost HOST]`
from the checkout root.
This is a plain program; it invokes no coding agents. In both modes, `--id` requires
`--vmconfig` to name a profile in `config/environment.json`. The launcher uses
the family whose `parent_config` matches that profile or its closest matching
ancestor. For example, `vm_config_heavy_u26` inherits from
`vm_config_general_u26` and selects `ubuntu26.04-x86_64`. The launcher refuses
profiles with no matching family or multiple families at the closest match.
`--vmhost` overrides the profile's inherited host with a configured host.
Blank creation may target a disabled host. SSH hosts use
their configured alias and port with noninteractive SSH; no remote validation
is implied by the presence of a template.

Blank mode uses `iso` even when `install_iso` is configured. The following
hardware, replacement and registration rules apply to both modes.
Each host's absolute `virt-manager` directory must already exist. Its
`ISO` subdirectory must contain exactly one regular, nonsymlink file matching
the selected ISO filename pattern. Zero or multiple matches fail explicitly;
the program does not guess a newest image or download one.

The VM's resolved `vm_config_xml` path is relative to the checkout and supplies
the hardware template. `tools/newvm` generates the domain XML in memory and
sets `<memory>` and `<currentMemory>` from the effective `compute_unit`, using
1 GiB per unit and rounding to the nearest KiB. General profiles get 4.5 GiB and
heavy profiles get 9 GiB. The source template stays unchanged. Templates with
guest NUMA cells or memory hotplug settings are refused before provisioning
because those settings can override or conflict with the profile's RAM size.
`metadata/newvm:disk/@size-gib` supplies the sparse QCOW2 capacity (currently
80 GiB). Both supplied templates use Q35 BIOS,
unrestricted host CPU placement, virtio graphics without 3D, a preferred
display mode of 1920×1080, sound and a guest-agent channel. The local template
uses 6 vCPUs (3 cores, 2 threads per core); the myserver template uses 4 vCPUs
(4 cores, 1 thread per core). The templates start with no host filesystem exports. During baseline
preparation, `tools/prepare-vm` removes the legacy `/Data` export and its known
fstab entry. After preparation boots, it exports only the `repo_root` of the
branch named by the VM host's `guestvm_mounted_branch` in
[the environment registry](../../config/environment.json) as read-only virtiofs
tag `parent-control` and mounts it at `~/parent-control` for the `edgar`
provisioning account. The registry requires that branch to be checked out on
the same host; a host without `guestvm_mounted_branch` exports nothing. The
mount is read-only and uses `nofail` so the guest can boot when the share is
detached. The optional export requires
the configured directory on the VM host, libvirt 11.0.0 or later, and virtiofsd
1.13.0 or later. Preparation skips the export if the directory or provisioning
account is absent. It reuses matching guest configuration and refuses
conflicting records or nonempty local mount points.
Under the [shared-folder boundary](../../docs/Mandates/VM-Mandate.MD#vm-host-setup-and-baseline),
tests leave the guest mount configuration alone, and preparation never changes
host share contents or ownership.
Maintained guest modules and attempt inputs are staged
privately through their existing owners, independently of developer shares.

The new disk uses the resolved `disk_anchor`. The selected ISO is attached
with CD-ROM-first boot. The program assigns a fresh UUID and libvirt assigns
fresh network MAC addresses. Before changing anything, the launcher checks
each selected VM's registry entry, libvirt domain and configured disk path,
then asks one red confirmation for the whole request, single VM or batch.
It lists the registry entries and domains it would replace and each disk whose
data and internal snapshots it would erase, including disks with no domain.
The prompt defaults to No, including end-of-input. `--y` skips the prompt for
authorized work; every other check still applies. Confirmation
allows the ID to be reassigned to the requested name and family. If the
registered VM has a different name or host, the prompt also lists the old VM
and disk to delete. The launcher checks the old VM, creates the replacement
domain and disk, then removes the old domain and disk before publishing the
replacement entry. A name change on the same host requires a separate disk
path. A changed registry mapping, provisioning destination, disk or libvirt
domain after confirmation is refused.
Replacing an existing domain holds the host's shared VM checkout and requires
a powered-off domain with the configured disk layout and no NVRAM.
Any existing disk must be a standalone regular QCOW2 at the expected path
with no other domain or snapshot referencing it directly or through a backing
chain. The shared snapshot helper verifies that snapshots belong to that VM and disk before
removing their metadata with the old domain. External snapshot storage is refused.
Unexpected layouts and unconfirmed existing
disk files are refused, as are names colliding with another VM's ID.
Completed test/baseline state is deleted under the current VM checkout before
overwrite. Creation also deletes any state left by an already removed domain.
Interrupted work of the existing VM, unsafe files and an old UUID still used by
another domain refuse. Replacing a VM also deletes the
installation files preserved by its failed attempts. Successful creation refreshes
VM-host helpers to clear obsolete UUID pins before subsequent preparation.
Creation uses the installed development helper; refresh it on the selected
host with `./setup.sh --test-tools-only`. SSH creation also requires a configured
branch checkout on that host so the helper can resolve its trusted sources.

Blank creation leaves the VM powered off. Supply a unique positive decimal ID such as
`201`. The selected profile resolves the VM name, for example `onpc-Fedora44-201`,
and supplies settings such as `enabled`. The registry stores VM IDs as JSON
integers. The registry row contains only `id`
when it uses the family profile and inherited host. It includes `parent_config`
for a different `--vmconfig` and `host` for a host override. Each family's rows
are ordered by numeric ID. Each profile in `vm_configs` is written on one line.
Invalid IDs are refused before provisioning. Concurrent newvm calls serialize registry
publication. SSH workers merge independent updates and refuse a changed row or
destination. Local creation and moves refuse an intervening registry edit. A partial
external failure preserves the disk/domain for operator inspection and reports
the affected name/path. Confirming overwrite recreates the VM with a fresh UUID
even when the previous attempt left only a domain or only a disk, or failed
before publishing its registry entry.
After installing an OS into a blank VM, enable the host if needed and follow the
normal preparation workflow before scheduling tests. Local prerequisites are
`python3`, `qemu-img`, `virsh`, and permission to define system-libvirt domains
and write the VM directory. SSH targets need the same tools/permissions plus
working batch SSH; the program never invokes sudo or installs prerequisites.

[config/environment.json](../../config/environment.json) is the single configuration for
guest preparation, host capture, installed-system/E2E runners and VM maintenance.
Readers ignore unknown attributes at the document, host, branch, launcher,
family and VM levels, allowing new metadata without breaking existing consumers.
Required fields, recognized values, duplicate keys and identity/reference checks
remain validated.
Its tracked `hosts` array declares each host's unique `name`, `transport`
(`local` or `ssh`), string `enabled`, positive finite numeric `max_compute_unit`, and optional
positive integer `disk_concurrency` (default 1) for the shared
[host disk queue](../../docs/Mandates/VM-Mandate.MD#host-disk-queue), plus optional
absolute `backup_root` (required for backup/restore). The optional positive integer
`host_test_concurrency` (default 4) sets the
[host test branch limit](../README.md#host-test-parallelism-review).
Each VM's `host` names one
of these entries. Only one host may use `local` transport. Disk paths and backup
paths belong to the named host; disk anchors must be unique within that host.
Host or VM `enabled: "false"` means offline: all queue selections, including
explicit lists and `all`, skip such VMs. Direct maintenance refuses offline
entries before VM access. Registry discovery remains read-only and
includes offline hosts' VMs.
An already-owned stop/recovery may resolve offline metadata and finish its
identity-checked cleanup. Availability changes do not erase accepted UUID pins.

For SSH dispatch, `name` is also the alias resolved through private OpenSSH
configuration. The optional public `ssh_port` is an integer from 1 to 65535,
available on every host, including the workstation labelled `transport: local`.
When omitted, OpenSSH selects the port from its private configuration. Configure
machine-to-machine SSH separately and keep the alias's port consistent with it.
`./setup.sh --connect-server` noninteractively verifies all configured SSH aliases
and installs Watch. Open Watch from the local checkout to observe and manage
local and remote launchers together, using the registry’s hosts and branches.
It does not change SSH configuration or keys.
Keep addresses, usernames, keys, passwords and `~/.onpc-config/.envrc`
outside Git; the registry contains no SSH credentials. Remote launcher dispatch
uses each branch's `host` and `repo_root`; the controller runs in that host's
checkout, whose absolute path may differ from the laptop's. See
[launcher placement](../../docs/Execution-Plans.md#common-launcher-interface).
Host dispatch compares the launching registered Git branch's host with the
destination host; `transport` labels do not determine locality. A tool launched
on a server operates that server's VMs locally and uses SSH for other hosts,
including the workstation labelled `local`. Shared routing and noninteractive
SSH options live in `tools/host_dispatch.py`.
VM operations use the executing tool's working source. For a launcher this is
the controller checkout, including uncommitted changes. Other-host workers and
direct VM tools transfer that source into a private source directory under the
remote shared scratch owner. The source inventory reuses Git visibility,
the VM-source directory rules and the package manifest. Ignored/generated
output is excluded; ambiguous file types within the selected source directories
are included. The receiver checks every file against the manifest and never
extracts into an existing checkout. Source copies use recorded shared scratch:
descendant descriptors preserve active consumers, and the next allocation
reclaims released copies, including after abrupt owner exits. The immediate SSH
worker never deletes a source tree still needed by a privileged descendant.
Installed helpers must include the scratch-lifetime resolver; refresh them with
`./setup.sh --test-tools-only --vmhost HOST` from the controller before using this
route, or run `./setup.sh --test-tools-only` from an updated VM-host checkout.
Only storage allocation uses the host's registered checkout. VM code comes from
the transferred source, retaining the controller branch and verified destination
placement in a private receipt. That receipt grants no VM authorization: helper
authorization, baseline UUID pins and owner-serviced probe checks still apply.
`tools/prepare-vm` uses the same source transfer for other-host selections.
The first registered checkout supplies disk storage without changing its source,
index or branch. Owning-branch restrictions use the controller's logical branch.
Operational journals and bounded retention use a separate namespace keyed by
controller checkout and branch, so they survive disposable source cleanup.
VM feeds remain associated with the host's registered Watch source. Read-only
Watch discovery includes active transferred controllers' VM names and IDs even
when the host checkout's registry is older; those publications grant no VM
execution authority. Failure handoffs return the established bounded diagnostic
context to the controller for source repairs, while original VM-host evidence
keeps its existing ownership and retention.
Explicit artifact bundles are verified, copied into registered retained storage
and verified again on the VM host. Git transfer includes only current HEAD and
the artifact builder's pinned historical snapshots, preserving controller package
revision/timestamps without copying full history or private Git configuration.
VM selection, private credentials and host-local leases remain independently
validated at the destination. Preparation invokes the transferred public
launcher once per remote host with that host's confirmed selection. Each host
uses its own preparation queue, concurrency, Watch, VM reservations, disk
admission and helper refresh. Missing SSH access or prerequisites fail
without a local VM fallback or authentication retry.
Cancellation reaches the remote public launcher over a fixed SSH input channel:
queued replacements stop, active baseline work finishes and the caller waits for
owned cleanup. An SSH transport failure remains an uncertain failed operation;
inspect its retained state before retrying.

The root-owned `/usr/local/libexec/onpc-vm-host` records the executing machine's
registry host name. Initial `./setup.sh --server` derives that assignment from
its registered branch and absolute checkout path. Ordinary setup selects the
local host when no assignment exists. Later refreshes preserve the assignment;
a conflicting server assignment requires administrator repair. Existing servers
must run `./setup.sh --server` once after receiving this implementation.

An optional `kvm_halt_poll_ns` on the assigned host sets its KVM polling cap
in nanoseconds during server setup and test-helper refresh. To apply it from
another checkout, run `./setup.sh --test-tools-only --vmhost myserver`.
`myserver` uses `0` to disable host KVM halt polling and avoid spinning on
idle guest vCPUs.
Setup records the cap in `/etc/modprobe.d/oh-no-parent-control-kvm.conf` for
future module loads and applies it live through
`/sys/module/kvm/parameters/halt_poll_ns` when KVM is loaded. Setup checks the
effective module options and refuses competing values. This step runs
without VM tests, guest access or module reloads.

Public dispatch follows the executing registered branch. A transferred source
uses its verified destination placement while retaining the controller's logical
branch for VM ownership. Privileged backends independently enforce the installed
physical host identity; editing branch placement cannot turn another host's VM
into a local target. Direct privileged
VM operations still refuse a target on another host; public dispatchers must
route it before invoking those operations. Helper UUID pins and default backup
paths use the executing host. Legacy registries without
`hosts` retain their implicit local host and top-level concurrency/backup
settings; do not mix the two layouts.

Its `families` array groups equivalent VMs. Each VM's effective `compute_unit`
is a positive finite number. Host capacity and VM cost accept decimals, using
exact decimal arithmetic for admission.
Each family has a
`family` value in `BUILD_TARGET-ARCHITECTURE` or `BUILD_TARGET_ARCHITECTURE` form
(for example `fedora45-x86_64` or `ubuntu26.10_x86_64`), an explicit
`package_format` (`deb` or `rpm`), a `fixture_path`
relative to `tests/fixtures`, and a `vms` array, which may be empty before the
first VM is created. An optional string `id` is a short family selector alias:
`u26` for `ubuntu26.04-x86_64`, `u2610` for `ubuntu26.10-x86_64`, `f44` for
`fedora44-x86_64`, and `f45` for `fedora45-x86_64`.

`vm_configs` defines reusable VM settings. A profile's `parent_config` names
another profile whose properties it inherits. Each property defined by the
child replaces the same property from its parent. A family supplies the
default `parent_config` for its VMs. A VM can choose a different profile and
override any inherited VM property. The family's package and fixture settings
apply to all its VMs.

The required family-level `min_product_version` sets the oldest source release
for [product upgrade tests](README.md#product-upgrade-histories). Use a string
such as `"2.0"` without a `v` prefix. Use the first planned supported version
for a family that will gain support in a future release.

The registry expands `{property}` placeholders after applying all overrides.
For example, `{id}` fills the VM name, the resulting `{name}` fills the disk
path, and a per-VM `host` fills `{host}` in the XML path. A profile may leave
placeholders for concrete VMs to fill. Custom properties can supply placeholder
values and are expanded when a VM setting references them. Unknown parent references,
inheritance cycles, and missing or cyclic placeholders on a concrete VM fail validation.
Each VM's effective `vm_tags` is a nonempty comma-separated string of unique
tag tokens such as `"general"` or `"heavy"`. Tags route tests and do not change
guest baseline identity.
Infrastructure derives the build target and architecture from `family` and
verifies that the actual guest release matches. Ubuntu release numbers select
DEB builders and Fedora release numbers select RPM builders on `x86_64`.
Infrastructure verifies the native package header before installation. The DEB
version must carry the target's `~ubuntu<release>` suffix and the RPM release
must carry the target's `.fc<release>` tag. Both packages in an upgrade must
match. A missing or mismatched package fails the infrastructure check.
Register a new release using its family, package format and fixture directory.
Prepare its build environment and guest through the existing setup and VM
preparation routes.
Fixture directory composition follows the [fixture contract](../support/README.md#frozen-native-fixture-bundles).
VM names, VM IDs, family names and family IDs must be unique across all four kinds
of selector, ignoring case, even when an ID and name belong to the same VM or family.
Family selectors cannot start with a hyphen or contain commas or surrounding whitespace;
VM names and family IDs/names cannot be `all` or `all-enabled` in any case.
Each VM has a globally unique `name` and positive integer selector `id` of up to
63 digits, an absolute base QCOW2 `disk_anchor`, and `enabled` as the string
`"true"` or `"false"`. IDs are lookup
and ordering values; they encode no family, package or fixture behavior.
The optional per-VM `owning_branch` string reserves checkout for that exact Git branch;
omitting it or using `""` permits any branch. Queue selectors skip mismatches,
including with `all`; an explicit mismatched name/ID refuses checkout. Detached
HEAD can use only unrestricted entries. Linked worktrees use their own branch.
Test and preparation selection follow the
[VM mandate](../../docs/Mandates/VM-Mandate.MD#authority-and-operation): optional
`--vm` accepts VM names/IDs, inclusive VM ID ranges, family names/IDs,
comma-separated mixtures, `all-enabled`, or `all`.
Every value matches case-insensitively and resolves to canonical configured VM names.
Family selectors expand to eligible members; the union includes each VM only once.
Optional `--vmhost` accepts one configured host, a comma-separated list, or
`all` (case-insensitive) for every configured host. It intersects the VM selection
with the selected hosts. Host names cannot use `all` in any case. Hosts can set
`default_host` to the string `"true"` to join the shared default host filter.
The field defaults to `"false"`. See the
[VM selector contract](../../docs/Mandates/VM-Mandate.MD#target-selection).
Selection defaults to enabled
entries except `tools/prepare-vm`, which defaults to `all` in both modes,
always requiring both VM and host enabled. The host's `max_compute_unit`
limits the total reserved VM compute across launchers. Tests admit each sequential
category/subcategory's tag-matched pool separately, releasing its reservation
after owned cleanup before admitting the next group. Admission chooses a fixed
subset for that group when necessary, maximizing family coverage and then
balancing family compute before filling capacity. Other workflows retain their
launcher-lifetime reservations. The
[capacity contract](../../docs/Mandates/VM-Mandate.MD#target-selection) owns
rounding, failure diagnostics, lifetime and the independent admission guard.
Maintenance still requires one explicit
selector, matching a configured VM name or ID case-insensitively.
Workers inherit validated selections; there is no
ambient environment override for public commands. Each VM has its own exclusive
lease and retention journal. The guest hostname is the lowercase form of that name
(hostname labels, at most 63 characters). The active image can be a backing-chain
member; capture still verifies that its chain ends at the selected anchor.
Each entry has separate baseline provenance and an individually pinned UUID.
The E2E inventory selects the desktop family (`ubuntu`, `kubuntu`, `fedora` or
`fedora-kde`) separately from the package. Fedora KDE uses the same release RPM
and shared fixtures as Fedora Workstation. It runs only cases with a Fedora KDE
binding. The baseline records the verified KDE edition for that selection.
A newly registered release gains installed
qualification by running the applicable tests on its prepared guest.

Host/guest clipboard sharing is always enabled in the interactive SPICE console,
including baseline preparation, maintenance and restored app snapshots. There is
no per-VM clipboard option. Baseline preparation configures the SPICE console and
display-agent channel and installs/verifies `spice-vdagent` on both supported
guests. SPICE listens only on the VM host's `127.0.0.1`, allowing virt-manager's
SSH tunnel during preparation, maintenance and tests. Automation's VNC endpoint
remains listener-free and Watch remains read-only. Refresh existing baselines
through the preparation route to apply these prerequisites.
On Plasma, KWin shows Wayland copies to X11 apps such as `spice-vdagent` only
while an X11 window has focus, and the agent has no Wayland support yet.
Plasma guest preparation installs an autostart bridge that listens for
Klipper's D-Bus notifications with `gdbus` and forwards new clipboard text to
X11 with `xclip`. This lets SPICE announce a copy while the console still has
focus, even when switching quickly to a host window.
The watch panels remain read-only; clipboard sharing is available through the
interactive VM console.

Set a literal `TEST_ACCOUNT_PASSWORD` in the host user's private mode-0600
`~/.onpc-config/.envrc`, then run `tools/prepare-vm --vm NAME --mode manual` on the development host with the
product-free Ubuntu 26.04 VM off. Missing, empty, placeholder or unsafe
credentials fail before privilege dispatch or VM access. The old `make prepare-vm`
target, `make prepare-baseline` alias and `./setup.sh --prepare-baseline` mode
have been removed.

Preparation and test runners read `/etc/os-release` to select distribution-specific
operations and record guest identity. Ubuntu and Fedora preparation does not
require a particular OS version or Workstation variant. The
[Mint maintenance baseline](#baseline-only-maintenance) requires Mint 27 Cinnamon
on x86_64 with the Resolute package base. Dependency and package installation
checks still apply.

The required `--mode` accepts only `auto` or `manual`, with no default. Missing
options or values print help and examples. Help and the red warnings reuse the
same bullet lists of steps. Both modes refuse a VM after checkout
that is not off. Under the shared lease, a red warning describes the selected
workflow and deletion of **all versioned app snapshots**, including release-derived
names with or without the `v` prefix. By default, only an explicit `y` proceeds;
`n` or end of input exits without guest or snapshot changes. `--y` suppresses
the y/n prompt while retaining the warning and every safety check. An omitted
`--vm` selects eligible online VMs on the configured default hosts in both auto
and manual modes. Multiple VMs are confirmed together before work.
After
confirmation or `--y`, those app snapshots are deleted without recursively
deleting their children.

Under the [VM mandate](../../docs/Mandates/VM-Mandate.MD#vm-host-setup-and-baseline),
auto-mode refresh needed for authorized development or testing is preapproved,
including app-snapshot deletion and baseline replacement. Launchers and sessions
use `tools/prepare-vm --vm NAME --mode auto --y` without asking the developer
again. Manual mode still requires explicit developer authorization; authorized
launcher/session work uses `--mode manual --y`. Manual work omits `--y` to keep
confirmation. Refresh the installed dispatcher with `./setup.sh --test-tools-only`
after adding support for this flag. This standing authorization does not
bypass any VM, ownership, lease or validation check.

- `tools/prepare-vm --vm NAME --mode auto` requires an existing accepted baseline,
  restores it, boots, runs no-app prerequisites, and updates native packages
  and installed apps using the same routine as unattended provisioning.
  If a reboot is required, a second controlled boot verifies a changed boot ID
  before shutdown. The old baseline is replaced only after successful guest
  preparation and independent offline inspection.
- `tools/prepare-vm --vm NAME --mode manual` boots the current guest disk state,
  runs no-app prerequisites, shuts down and creates `onpc_baseline`, replacing
  an existing baseline if present. It does not run the system update step.

Unless [baseline-only maintenance](#baseline-only-maintenance) was selected,
both modes then build the current package as the invoking administrator, prepare
the current online app snapshot through the same implementation as
`tools/prepare-appsnapshot`, and restore `onpc_baseline`. The VM finishes off.
If the checkout version advances between package construction and app capture,
preparation rebuilds from the current checkout, with at most three build attempts.
The package/version guard still runs before any guest installation. Standalone
app preparation uses the same retry policy when building; `--overwrite false`
still reuses an existing fresh snapshot without building.
One exclusive per-VM controller lock covers the complete sequence, including
package building and the final restore. Nested controllers duplicate the held
lock descriptor in-process; ending one stage cannot release the outer lease.
Queue workers retain isolated state and the host compute limit. Helper
UUID pins refresh once after the workers finish.

Automatic updates use Ubuntu's scripting interface,
[`apt-get`](https://manpages.ubuntu.com/manpages/resolute/man8/apt-get.8.html):
refresh indexes with strict error handling, download the packages, run a
noninteractive `dist-upgrade` with a bounded package-lock wait, then `apt-get check`.
A refresh or download that fails or exceeds 15 minutes is retried as a pair, up to
three attempts that keep finished downloads, so one slow or outdated mirror cannot
fail preparation alone. Installation starts only after the download completes. Existing
locally changed configuration files are retained when no package default
resolves the choice. This updates packages from configured repositories within the
current Ubuntu release. Fedora uses DNF5 within the current release, with the
same attempts; it also leaves a mirror that stays below 50 KiB/s for 30 seconds. When
installed, Snap and Flatpak are refreshed before capture. Flatpak updates
cover the system installation and the `edgar` provisioning account when present.
`/run/reboot-required` triggers a full power cycle on Ubuntu. Kernel-only
autoremove runs after that reboot when required and after the upgrade
otherwise. APT retains its normal kernel protections. The second boot
verifies the new boot identity and prerequisite package inventory.
Update, setup or verification failure prevents baseline replacement. App
snapshots already deleted after confirmation remain deleted if later work fails.
Every confirmed invocation repeats its selected workflow, even if the previous
baseline is already current. Auto always checks for and applies available system
updates; both modes rerun no-app setup. After an interrupted attempt, shut down
the same VM before retrying. Existing guest staging and already deleted app
snapshots are safe to revisit. A snapshot created just before an interrupted
final journal write is verified before the full workflow runs again. Genuine
prerequisite, ownership, update and validation errors still fail visibly; auto
continues to require an existing baseline.

Under the shared lease, preparation stages the maintained guest modules and a
temporary root-only password file, then boots the guest with a one-shot systemd
service ordered before the display manager. The guest consumes and removes the
password file, reconciles accounts and tools, performs the selected update step,
records success (or a required reboot) and powers off.
The shared watch display uses CPU frame copies; preparation disables SPICE
OpenGL and guest 3D acceleration to keep that display compatible with QEMU.
Preparation also enables migration for a host-passthrough CPU and disables
`invtsc` so later app snapshots can save memory.
For normal ACPI S3 suspend/wake, preparation enables suspend-to-memory and
replaces software Virtio video with QEMU's standard VGA device. This avoids the
post-resume Virtio graphics queue wait that blocked the child Shell during
unlock; the shared copied display, VNC input and desktop assertions are unchanged.
Preparation sets 1920×1080 as the preferred mode on standard VGA and verifies
the setting before boot, including on VMs already using standard VGA.
Preparation also sets the action of every
[watchdog device](https://libvirt.org/formatdomain.html#watchdog-devices) to
`none` and verifies it before boot; both templates declare the same action.
Q35 always includes the chipset's `itco` watchdog, whose default action resets
the guest. Fedora loads the `iTCO_wdt` driver; after an S3 wake the watchdog
fired and Fedora guests restarted about 30 seconds later.
The action is a domain setting shared by every family; the guest's watchdog
stays as the system starts it.
The virtio balloon also enables
[`freePageReporting`](https://www.libvirt.org/formatdomain.html#memory-balloon-device),
allowing unused guest pages to return to the host instead of preserving stale
RAM bytes in online snapshots. Configured maximum/current memory stays unchanged.
The host removes the temporary service, independently inspects the guest, and
captures its baseline. The guest log remains at
`/var/lib/onpc-baseline-preparation/preparation.log`; it contains no password.
When the guest does not record success, preparation retains up to the last
16 KiB of that log in private recovery storage and reports the artifact path.
Read it through the [artifact reader](../README.md#prompt-free-test-artifact-access)
before retrying; console output keeps only diagnostic categories. Missing,
unsafe or unreadable logs and retention errors never replace the original
preparation failure.
There is no guest checkout or interactive password prompt to maintain.
Existing virtualization, product-residue, disk, snapshot and ownership guards
still apply. Preparation refuses a running source VM and never adopts a
replacement instance. An interrupted preparation can be retried once the same
guest is off; failures cannot capture an old success record.

Each VM name gets its own controller-state subdirectory. Existing unscoped
baseline records and other VMs' directories remain intact; they are never
silently adopted or retired when the configuration changes. A replaced VM with
the same configured name still fails the recorded UUID check. Ordinary runners
also require the recorded disk identities; explicit preparation can accept a
changed disk chain after manual maintenance on that same VM. Each name has an
exclusive controller lease, so different VMs may prepare in parallel. A shared
compatibility lease excludes older controllers that still own the state root
exclusively. Finish tests and stop maintenance on the same VM before preparation.
The preparation digest includes the selected VM's identity and snapshot
isolation configuration, and the loader sources. Adding another VM to the
registry leaves the selected VM's digest intact. Changes to those inputs require matching guest preparation
before a new baseline can be accepted. Host capacity, family/VM compute costs, per-VM `enabled`
flags, selector IDs and movable `fixture_path` selections are excluded: changing scheduling does not invalidate
prepared baselines or derived app snapshots.
This is development tooling: activation is the next invocation (installed UUID
pinning is refreshed by host preparation); no product activation or data migration.

## Baseline-only maintenance

For product-free OS investigation, `tools/prepare-vm --vm NAME --mode auto --baseline-only`
restores and updates the accepted guest. With explicit authorization,
`--mode manual --baseline-only` prepares the current guest instead. Both
build fixture inputs independently of the product, stop after capturing the
powered-off baseline and refresh the UUID pin. The usual
[mode and snapshot replacement rules](../../docs/Mandates/VM-Mandate.MD#vm-host-setup-and-baseline)
apply. This option excludes `--installapps`.
Use `tools/test-vm --vm NAME start` and `exec` for owned guest investigation,
then `stop` to restore the baseline.
[Maintenance commands](../../docs/Approval-Tools.md#the-configured-test-vms)

Mint 27 supports only `--baseline-only` in both modes. Its marker records
`linuxmint` version `27`. The family reuses the Ubuntu 26.04 DEB build and
`common/ubuntu/common` fixture selection. Neither determines the guest OS.
Preparation verifies the four test accounts, SSH, SPICE guest agent, Flatpak
fixtures and the shipped Cinnamon and LightDM packages. It sets Mint's
`~/.linuxmint/mintwelcome/norun.flag` for each test account and the provisioning
administrator to suppress the welcome window at login. It leaves Mint's
Snap restriction in place and skips the native fapolicyd test backend,
alternate desktops and app snapshots. Use this baseline with `tools/test-vm`
for maintenance. It does not qualify Mint for installed-product tests.

### Kubuntu sign-in testing

Use `tools/prepare-vm --vm NAME --mode auto` on the powered-off Kubuntu VM
to refresh its product-free baseline and create a current app snapshot.

Run `tools/run-tests system --vm NAME --vmhost HOST check_kubuntu_sddm_sign_in`
for the focused installed check. It uses the stock SDDM and Plasma packages,
the baseline's `at-spi2-core` and `gir1.2-atspi-2.0`, and the English (US)
greeter keyboard. The fresh installation includes APT recommendations and
checks that GNOME Kiosk's Script and Search Appliance sessions are present.
After reboot the administrator must enter Plasma without changing the
[greeter's session selection](../../docs/SystemDesign/Plasma.md#login-manager-and-desktop-pairing).
The check also chooses GNOME, Xfce, Plasma and Sway in SDDM's session menu, so
the baseline needs the general desktop apps (`tools/installapps`); Sway is
installed from its downloaded packages after the child's limit is on.
The runner keeps one SSH session open from before the administrator signs out
until just before the reboot for automatic sign-in. Ending newly opened SSH
sessions on the greeter would invalidate the packaged sign-in check's session
evidence.

`check_ubuntu_sddm_sign_in` runs on an Ubuntu general VM whose baseline holds
the downloaded SDDM packages. It installs SDDM after the product and checks
the product's activation receipt before selecting SDDM. It reboots, enters
Plasma (Wayland) from SDDM, restores GDM with exact readback and reboots again.
With SDDM still installed it checks that the effective GNOME Wayland entries
are ungated. It then sets the child's GDM automatic sign-in, reboots and checks
the refusal. GDM shows no greeter afterwards, even when the product is absent.
E2E 283 also installs SDDM temporarily and signs the limited child in to GNOME
after restoring GDM.

`check_kubuntu_station_approval` uses the same Kubuntu baseline. The parent
sets the child's daily time to zero, locks the desktop and switches users.
The check opens the station from its SDDM tile, requests 75 seconds and
approves it in the MATE prompt. After automatic return to the account list,
the parent resumes the same desktop, refreshes the grant in the open Parent
App and checks the saved settings. The parent locks and switches users again.
Cancelling at the station must show the account list again and allow the
parent to resume that same desktop.

`check_kubuntu_plasma_locker` uses the same Kubuntu baseline. The child signs
in, the panels are removed and the child locks. The parent then sets zero daily
time and signs out to the child's lock screen, which refuses. After a 20-minute
station grant the station closes and SDDM shows the account list. The parent
signs in and signs out to bring the child's original lock screen forward. The
child unlocks the same desktop, whose panels stay away. Baseline preparation
disables Plasma's idle display power-off, so the lock screen's box can be woken
after a long wait. Kubuntu app checks use the shared Ubuntu fixtures, provisioned
by the E2E runner.

`check_kubuntu_diagnostic_export` uses the same Kubuntu baseline. The parent
sets the child's daily time to zero; the child then enters a wrong password
and the right one at SDDM, and both are refused. After the parent gives 30
minutes, the child signs in, locks and returns to SDDM. The parent signs in,
fills in feedback and exports diagnostics to the fixed Downloads file; the
saved archive must record each of the child's three attempts.

For manual testing, restore `onpc_baseline`, run `make install`, keep SDDM as
the default display manager if prompted, and reboot when the package requests
it. In SDDM choose **Plasma (Wayland)** and sign in with the password of a
prepared test child with usable time. The baseline and app snapshot use the
packaged sign-in path.

Preparation rejects a baseline with the retired `onpc-test-kde-login` helper,
PAM profile or rules, or SDDM override. Restore a baseline free of the fixture,
or reprovision the VM from the stock Kubuntu image through
[the unattended provisioning route](#unattended-vm-provisioning). Then run auto
preparation to replace outdated app snapshots.

## Reusable preparation ownership

Set `snap_is_healthy` to `false` in `config/environment.json` during a Snap Store
outage. Auto preparation and unattended provisioning skip Snap seeding waits and
refreshes. Baseline preparation skips Snap fixture installation and verification,
and test launchers skip Snap fixture cases and the Snap grid diagnostic.
The [installed Firefox check](README.md#firefox-at-desktop-entry) uses the
browser already on Ubuntu and Kubuntu images and runs in either state. Native packages,
Flatpaks and other test work keep their normal requirements. Building local Snap
fixture archives is offline. Set `snap_is_healthy` to `true` when the store recovers.

New baselines record the verified `snap_prepared` capability independently of
the preparation fingerprint. A Snap-ready baseline works in either switch state.
Before admitting tests or app-snapshot preparation, the selected worker runs
the maintained `tools/prepare-vm --mode auto --y` if the read-only probe finds
stale preparation or missing enabled Snap capability. The operation refreshes
the baseline and app snapshots under the existing VM reservation, regardless of
the Snap switch when preparation is stale.

`tools/prepare-vm` owns all reusable one-time guest preparation. Tests,
qualification workers and app-snapshot preparation verify readiness and refuse
missing or stale inputs with baseline-refresh guidance. They must not install,
repair or recreate environment inputs during an attempt. Ubuntu and Fedora's
[shared clean snapshot boundary](#ubuntu-clean-snapshots) keeps movable fixture
payloads on the host, with [Fedora-specific policy checks](#fedora-clean-snapshots).
The legacy inventory below remains a recovery contract. Future native, Snap, Flatpak and game dependencies
still require shared environment preparation before use.

| Input | Owner and lifetime |
| --- | --- |
| Fixed accounts, guest dependencies, welcome/idle settings | Baseline account/tool reconciliation |
| NumLock on and no idle blanking in Plasma, NumLock at SDDM | On Ubuntu and Fedora guests, `prepare_vm.plasma_defaults` writes the system-wide Plasma defaults `/etc/xdg/kcminputrc`, `/etc/xdg/powerdevilrc` (no idle dimming or display power-off) and `/etc/xdg/kscreenlockerrc` (no idle locking). It also writes `/etc/sddm.conf.d/30-onpc-numlock.conf` on SDDM guests. An account's own Plasma setting still wins. GNOME remembers NumLock itself and its idle delay is zero, also where GNOME is a Plasma guest's second desktop. Explicit locking remains. KWin swallows the key that wakes a display it turned off. |
| Fedora graphical boot | Baseline preparation changes `multi-user.target` to `graphical.target` and verifies the result so boot pulls in the configured display manager and its policy readiness gate. Other defaults require operator resolution. |
| Fedora GNOME Classic | Baseline package reconciliation supplies `gnome-classic-session`. The [automatic E2E coverage](../e2e/README.md#gnome-classic-coverage) owns per-attempt child routing. |
| Fedora Workstation terminal shortcut | `prepare_vm.configure_terminal_shortcut` gives each fixed test account a permanent Ctrl+Alt+T custom binding to `/usr/bin/ptyxis --new-window`, with readback; other custom bindings are preserved. The shared guest dependency inventory supplies Ptyxis. Ubuntu retains its existing shortcut. Qualification only exercises the prepared binding and never configures it. |
| Stable fixture folder names across desktop-language changes | `baseline_environment.desktop_settings_files`: per-fixture `Hidden=true` XDG autostart override and empty regular systemd user-unit mask for the optional GTK folder renamer; the baseline reconciler owns placement and read-only verification |
| Stable Ubuntu package inputs during execution | `baseline_environment.automatic_update_files` masks automatic APT units. The baseline reconciler also masks the user path that launches the release notification check, which can prevent Plasma from signing out. It owns placement and read-only verification of both. |
| Native monitoring ready before GDM session startup | `baseline_environment.native_policy_files`: shared Ubuntu/Fedora display-manager ordering and a bounded public fapolicyd status handshake; reconciled and verified with the persistent environment files. The [installed-package reboot observation](README.md#installed-package-reboot-observation) temporarily withdraws this drop-in in its disposable guest. |
| GNOME Software launches without inactive-session Flatpak metadata prompts | `prepare_vm.disable_software_updates` disables automatic downloads for fixed accounts when the optional schema is installed. Fedora baseline preparation removes the legacy `gnome-software.service` mask and denies only Flatpak's system metadata authorization for inactive local sessions, including OCI summary requests at startup. The Software launcher and active-session authorization remain available. Explicit preparation updates run through the baseline lifecycle. |
| Serial getty and the 600-second console login window | [baseline_console.py](baseline_console.py); attempts only verify |
| A/H/S/N GUI binaries, shared Python/GTK runtime and four child launchers | Legacy captures: [baseline_assets.py](../fixtures/baseline_assets.py), installed by [baseline_fixtures.py](baseline_fixtures.py). Clean Ubuntu/Fedora: host-owned, pending runner qualification. |
| Static native enforcement binaries and catalogue precedence/path witnesses | The same target-specific movable fixture ownership; engineering checks only verify |
| Trusted hard/soft native witnesses | Legacy captures: `baseline_assets.TRUSTED_NATIVE`, fixture reconciler and `native_trust` provenance. Clean Ubuntu/Fedora captures contain neither payload nor exact fixture admission. |
| Supporting screen-time and retained activity | Legacy captures: `native_assets.ACTIVITY_EXECUTABLE` and its two private GUI modules retain exact file-trust identities. Clean Ubuntu/Fedora keep these movable inputs on the host. |
| Product package and installed app snapshot | Existing product-installation lifecycle; the baseline stays product-free |
| Minecraft and Lunar Client on `heavy` VMs | [Tagged third-party apps](#tagged-third-party-apps), installed only by `tools/installapps` or `prepare-vm --installapps`; FIX05 verifies without repair |
| Plasma, GNOME, Xfce and the offline Sway, SDDM and Plasma Login Manager downloads on `general` VMs | [Tagged third-party apps](#tagged-third-party-apps), installed only by `tools/installapps` or `prepare-vm --installapps`; cases install the downloads only from their local files, without network |
| Three strict system-wide Snap fixture apps and their signed `core26` base | [Finite Snap declaration](../../docs/TestAutomation/E2E-Building-Blocks.md#snap-fixture-preparation), reconciled only by `tools/prepare-vm`; FIX06 reads installed identities without repair. Copied build sources and transfer bytes are retired before capture. |
| Three system-wide Flatpak fixture apps and their repository-owned runtime | [Finite Flatpak declaration](../fixtures/flatpak_assets.py), built by the maintained artifact builder and reconciled only by `baseline_flatpaks` through `tools/prepare-vm`. Commit identities, metadata, confinement and launchers are read back without repair by FIX06. Sources and transferred bundles are retired before capture; no third-party remote or runtime search is used. |
| Private SSH identity, worker transport and evidence | Per-attempt ownership and cleanup |
| Synthetic attachment/copy/rename/save-error inputs, future binaries and launcher removal | Deliberate scenario mutations at their declared checkpoints; preserve independent-entry and cleanup checks |
| Dynamic accounts, directory-service configuration, keyring challenges and fault injection | Scenario-owned state; reusable dependencies still belong in baseline |

The following fixture reconciliation/trust rules describe legacy captures.
Fixture reconciliation verifies the entire declared set before writing. Matching
files are reused; recorded owned files may be updated atomically. Foreign files,
links, hardlinks, unsafe ancestors and changed ownership refuse. The root-owned
fixture record binds bytes, modes and owners and records interrupted placement.
An unchanged repeat performs no fixture writes; owned updates and interrupted
retries have explicit regressions. Accounts/settings preserve unrelated state.
All declaration, builder and runtime sources participate in the baseline digest,
invalidating stale baselines and their derived app snapshots. Independent offline
inspection verifies fixtures and console configuration before capture.
During an explicit refresh, layout classification accepts a structurally valid
older dependency inventory; capture inspection still requires the current
inventory and installed packages before accepting the refreshed baseline.
Trusted native fixtures additionally bind their exact payload identities, native
package/tool identities and generated trust-fragment digest to the preparation
source and fixture record. First placement uses `fapolicyd-cli --file add` for
each fixed input; owned updates use its scoped `--file update` operation.
Preparation atomically publishes only that finite trust fragment.
Durable intent permits interrupted retry without adopting foreign fragments.
Before publication, preparation enables the native file backend only in a
recognized distribution configuration and refuses unrelated inactive trust
entries. A separate durable receipt preserves the exact original/reconciled
configuration and metadata; interrupted activation is reconciled before trust
publication. The native configuration check must pass. The completed fixture
receipt binds this enabled configuration and its backend receipt as well.
No directory trust is added. On Fedora, the stock policy otherwise rejects the
deliberately untrusted A/H/S/N GUI fixtures. Two finite baseline-owned rule files
admit only their exact prepared executable bytes and the two shared Python
runtime payloads for Riley and Jordan. Runtime open admission follows the
product's early concrete denials and precedes the stock language restriction;
execute admission follows the product's late wildcard guards and precedes the
stock execute denial. These content identities also admit identical copies for
those two fixture users; they confer no future-version or copy/update coverage.
The fixtures remain absent from native trust. Preparation and read-only consumers
refuse unfamiliar native rule inventories or modified stock rule sources, and
verify the exact owned rule bytes, metadata and compiled freshness. No product
policy, provenance, grant or enforcement expectation changes. Running consumers
verify the receipt, exact bytes/metadata and loaded native trust database; they
refuse stale or substituted state rather than repairing it during a test.
Read-only restoration may inspect a recorded older Fedora baseline with neither
admission file, retaining its original preparation binding and every other
fixture check. Both files and their staging paths must be absent. This permits
owned cleanup and refresh; new attempts still require current preparation.
The guest dependency inventory declares the distribution's `fapolicyd` package
on both platforms, so its native trust tools are available on clean baselines.
Fedora Workstation preparation and verification also include Ptyxis and GNOME
Classic. Fedora KDE uses the shared Fedora dependencies and its own desktop
tools from the base installation.
Both preparation modes follow the package's native daemon dependency. The RPM
provider query for `fedora-release-common >= 45` selects the requirement for
`fapolicyd >= 2.0.2`. Preparation then updates the daemon from the guest's
repositories before preparing fixtures, even when the remaining dependencies
are already installed.
After Fedora updates, preparation reconciles the exact incompatible pair
`fapolicyd-2.0.1-1.fc44` / `file-libs-5.48-2.fc44`: the former ships a version-20
magic database, while the latter accepts only version 21. Only for that pair,
the ordinary package manager selects the distribution's signed `5.46-9.fc44`
`file`, `file-libs` and `python3-file-magic` packages. Preparation then verifies
package consistency and reads the unchanged vendor database with that reader;
the fresh-boot service/status/trust checks still govern capture. Other package
versions and unrelated updates retain their normal path. No vendor database,
trust receipt or product policy is rewritten.
Native vendor trust sources are inspected without adopting or rewriting them;
their root-owned, nonwritable service-group metadata is valid. [Native tmpfiles](https://raw.githubusercontent.com/linux-application-whitelisting/fapolicyd/main/init/fapolicyd-tmpfiles.conf)
recursively sets `/etc/fapolicyd` to the fixed `fapolicyd` group while preserving
file modes. The owned trust fragment therefore uses root ownership, mode 0600
and that exact native group from first publication; provenance binds its
metadata and the service group independently. Reconciliation of a legacy
root-group fragment requires its exact recorded bytes and all other identity
guards. Other owned fixture outputs retain exact root:root ownership.
Conflicting entries for either new
trusted target or the existing untrusted controls refuse before placement.
The folder-renamer overrides use the supported [XDG autostart precedence](https://specifications.freedesktop.org/autostart/latest/)
and [systemd empty-unit mask](https://github.com/systemd/systemd/blob/main/man/systemd.unit.xml).
They preserve existing folder contents and mappings, account/session languages
and all product-language assertions. Unknown prompts still refuse before input.
Console preparation preserves an existing supported `LOGIN_TIMEOUT` entry or
adds `LOGIN_TIMEOUT 600` when none is active. Duplicate or malformed entries
refuse; test attempts only verify the prepared setting and never add it.

Ubuntu's APT masks prevent restored boots from launching automatic package
transactions while qualification observes executable generations. They are
reconciled offline before baseline capture, without stopping a transaction or
repairing settings in a test. Preparation still performs its explicit APT/DNF
updates through the maintained auto-mode route. The existing fixture ownership,
interruption and stale-baseline checks apply to these four files.

Both baselines start fapolicyd before GDM and require its public `--check-status`
handshake before session startup. Native monitoring beginning midway through an
ELF startup can trigger the stock `pattern=ld_so` rule; a controlled product-free
Fedora probe reproduced the denial and GDM's unregistered-session exit. Service
ordering alone is insufficient for Ubuntu's Type=forking daemon, so the shared
pre-start helper retries only the native tool's exact report-wait timeout within
GDM's 180-second startup budget. Other native errors stop startup. The gate
changes no native rules or product policy, survives product removal, and is
owned by baseline preparation rather than individual cases. Existing clean
environment records can add only these two declared files; foreign destinations
still refuse. Test execution verifies prepared files and never installs the gate.

Idempotence does not suppress auto-mode system updates or the documented snapshot
replacement. It does not authorize adopting an unknown file or bypassing the
lease, provenance, ownership or product-free gates. The governing rule is the
[VM mandate](../../docs/Mandates/VM-Mandate.MD#vm-host-setup-and-baseline).

Preparation uses the shared VM executor for both single and multiple selections.
Each isolated worker holds its own selected VM reservation; occupied VM waiters
use no execution slot. Source admission precedes execution capacity, and nested
baseline/app stages borrow the same receipt. Individual failures do not stop
other queued preparation. Cancellation prevents new operations, waits for active
baseline replacement, and preserves app-snapshot cooperative cleanup and journals.
Baseline helper refresh runs once, after every worker and reservation has closed,
when at least one baseline succeeded. Preparation adds no durable scheduling state.

### Tagged third-party apps

[`tools/vm_apps.py`](../../tools/vm_apps.py) lists third-party apps per VM tag;
`heavy` VMs get Minecraft and Lunar Client for the e2e-heavy cases, whose FIX05
verifies them without repair. `general` VMs get the Plasma, GNOME and Xfce
desktops and offline downloads of Sway and the other login manager for the sign-in cases; `heavy` VMs carry only
their own tag and get none of these. `tools/prepare-vm --mode auto|manual --installapps`
adds an apps stage after the baseline: it restores `onpc_baseline` and boots once
while a guest service installs only the missing apps, then powers off. When apps
were added, manual-mode preparation accepts that guest as the new baseline.
The single app snapshot follows. `tools/newvm` passes `--installapps` for
Ubuntu GNOME and Fedora Workstation. Kubuntu and Fedora KDE use `--baseline-only`.

`tools/installapps [--vm SELECTION] [--overwrite-baseline] [--y]` runs the apps
stage alone; the selector defaults to `all`, and VMs whose tags have no apps are
skipped. By default it then starts the VM and leaves it running, with snapshots
unchanged. With `--overwrite-baseline`, added apps replace `onpc_baseline`
and the app snapshot as above, and the VM ends off; without added apps, it restores
the baseline and keeps both snapshots. The check is per app and reads the guest
itself. Removing an app from the list never uninstalls it.

Flatpaks are system-wide from Flathub. Fedora uses the Minecraft and Lunar Client
Flatpaks. Ubuntu uses the Minecraft Flatpak and Lunar's latest original AppImage,
a per-user app installed for every child account: each child gets the AppImage
in `~/Applications`, its AppImageLauncher integration and Lunar's launcher entry.
Lunar's login autostart is set only for FIX05's standard child. That route also
installs the AppImageLauncher build that FIX05 pins and sets
`kernel.apparmor_restrict_unprivileged_userns = 0`, without which Lunar fails
to start. On both platforms, each child's Lunar launcher records the
"Continue as Guest" choice as `"guestViewed": true` in its `settings/cache.json`
(`~/.lunarclient`, or the Flatpak's
`~/.var/app/com.lunarclient.LunarClient/.lunarclient`), so its sign-in screen
is skipped. Lunar Client counts as installed only when this is set as well.
After installation, Minecraft is opened once for each child, so its
first-start launcher download is part of the guest. Each child's launcher runs
on a private Xvfb display in a transient system unit, without signing in. It
counts as opened when the launcher's own
`~/.var/app/com.mojang.Minecraft/.minecraft/launcher_log.txt` records
`Main window has been opened`; stopping the unit then closes it. An exit before
that line, or no line within 30 minutes, fails the installation and prints the
log. Xvfb is installed for this.
An app counts as installed only when every child has it.

The `general` desktops are distribution packages, installed without recommends
or weak dependencies. Plasma is a Wayland session from `plasma-workspace` and
its compositor (Ubuntu `kwin-wayland`, Fedora `kwin`); on Ubuntu 26.04, whose
`plasma-workspace` lacks the session file, `plasma-session-wayland` is added.
GNOME is already present on Ubuntu GNOME and Fedora Workstation; Kubuntu gets Ubuntu's
GNOME session from `ubuntu-session` and `gnome-shell`.
Xfce is an X11 session from `xfce4-session`, `xfwm4`, `xfce4-panel` and
`xfdesktop4` (Fedora `xfdesktop`), with the Xorg server display managers start
X11 sessions with (Ubuntu `xserver-xorg`, Fedora `xorg-x11-server-Xorg`). Each
desktop counts as installed when its session file exists:
`/usr/share/wayland-sessions/plasma.desktop`, `ubuntu.desktop` (Fedora
`gnome.desktop`) or `/usr/share/xsessions/xfce.desktop`. Installing a desktop
must leave the display manager unchanged:
`/etc/X11/default-display-manager` on Ubuntu and Kubuntu, and the
`display-manager.service` link on Fedora. Otherwise the installation fails.

Sway, and the Plasma login manager that a GDM guest lacks, are downloaded, not
installed, after the desktops, so their dependencies match the finished guest.
`/var/lib/onpc-apps/sway/` holds Sway and every dependency the guest lacks,
without recommends or weak dependencies: Ubuntu downloads with
`apt-get install --download-only`, Fedora with `dnf download --resolve`, adding
`sway-config-upstream` as Sway's configuration. `/var/lib/onpc-apps/sddm/`
likewise holds `sddm` and `sddm-theme-breeze` on Ubuntu GNOME, and
`/var/lib/onpc-apps/plasmalogin/` holds the 64-bit `plasma-login-manager` on
Fedora Workstation. Kubuntu and Fedora KDE already have theirs. Each folder's `manifest.json` is
written last, atomically:
`{"format": "deb"|"rpm", "files": [{"name": ..., "sha256": ...}]}` lists every
package file. A download counts as installed while every listed file exists
with its digest; a reinstall clears the folder first. The folders are part of the
baseline. Cases install these packages only from the local files, without
recommends or weak dependencies and without network or a repository metadata
refresh. Missing or unresolvable files fail the case with baseline-refresh guidance.

Refresh the installed dispatcher with `./setup.sh --test-tools-only` before
first use.

### Ubuntu clean snapshots

Ubuntu 26.04 preparation writes marker schema 4. Its baseline and derived app
captures contain environment dependencies and settings, without movable fixture
binaries, launchers, exact fixture trust entries or copied fixture sources.
The native file backend, account pictures and recovery records remain intact.
Fedora uses the same clean boundary, with its platform-specific checks below.

Ubuntu preparation verifies native readiness in a fresh watched boot after
package updates and the final offline backend reconciliation. It uses the
packaged service to enable persistent startup and initialize its own database,
then requires an active service and a successful read-only native database dump
containing vendor package trust before accepting the capture. It never writes
database files or adds fixture admissions. First preparation, unchanged repeat,
updates and interrupted retries use the same baseline-owned step; qualification
and app preparation only verify the prerequisite.
The packaged daemon reports service startup before finishing trust loading.
Preparation uses a bounded read-only wait that requires the native status
handshake, followed by a fresh database dump before recording success. An old
readable database does not establish readiness. Only the native tool's exact
report-wait timeout is retried within that window; other failures stop immediately.
Native failures retain both output streams; service-start and readiness-timeout
failures also retain bounded journal diagnostics.

The Debian native package requires administrator-supplied rule units, as
documented by its [native policy owner](https://github.com/linux-application-whitelisting/fapolicyd/blob/main/README.md#policies).
Preparation bootstraps only the package-verified vendor `95-allow-open.rules`
unit. This open-only rule leaves execution at the native default and adds no
product policy or fixture admission. A separate durable receipt owns exact
bytes, native-group metadata and interrupted publication. Unknown rules, legacy
policy, unexplained compiler output or changed vendor semantics refuse without
overwriting them. The packaged service owns rule compilation and database files.

An explicit auto-mode refresh restores the accepted old baseline before migration.
Retirement first verifies the complete recorded legacy inventory and source
digest. Durable intents permit exact interrupted deletion and temporary source
staging recovery. Ambiguous, substituted or foreign files refuse; unrelated
files and avatar/recovery data are preserved. Product-free captures refuse
retained installation input trees, including archives with opaque payloads.
Legacy marker inspection and recorded stop/restoration remain supported.

`prepare_vm.preparation_files()` and its source projection bind runtime
dependencies, persistent environment declarations, shared product inputs and
clean lifecycle/backend policy. Fixture declarations, compiled payloads and
fixture-only builder bodies do not invalidate clean snapshots. Dependency,
shared lifecycle, installation recipe and product content changes still do.

App preparation transfers only the product package, installation manifest and
frozen installation-helper closure. It preserves installation, reboot,
verification and private online-credential publication. Unqualified runner
envelopes refuse clean captures before input; environment-only maintenance,
watch and baseline credential/display checks retain their explicit routes.

List registered checks with `tools/run-tests system --list`.
`tools/run-tests system --vm onpc-Ubuntu26.04 check_fixture_snapshots`
audits actual clean baseline/app captures, retained checkout and archived input
trees, independent byte readback, source/product invalidation and owned final
restoration. Both restored captures must also have an active native service and
a readable database, preserve vendor trust and contain no fixture trust rows.
Every original vendor row and its count must survive app preparation. Added
`debdb` rows are accepted only for exact files reported by the native package
manager for packages installed or updated by the public app installation; other
additions and package removals refuse. Retained results bind those package versions.
Invoke authorized baseline refresh separately; this check never
refreshes a baseline or grants provisioning, runner or customer acceptance.
Its retained-source inventory excludes the shared staged-retirement declaration.
Older captures may preserve the inert configuration from before the registry
rename only when the check verifies its exact historical bytes, size and private
root ownership in both the baseline and restored app capture. Other unexpected
files or changed historical configurations still refuse; the audit deletes nothing.

`tools/run-tests system --vm onpc-Ubuntu26.04 check_fixture_provisioning`
qualifies the shared provisioner in three separate watched attempts: refusal of
a foreign destination, a minimal trusted-hard runtime on the clean baseline,
and the native/activity/trusted/mechanical union on the installed app capture.
It verifies exact native activation, intentionally untrusted controls, runtime
use, unchanged vendor/product policy and repeated verification without writes.
Native startup and update completion are observed before database reads through
the [shared provisioning boundary](../support/README.md#attempt-owned-fixture-provisioning).
The completed history restores the baseline and independently leaves the VM off.
This Ubuntu infrastructure qualification enables no ordinary runner envelope
and supplies no customer or Fedora acceptance.

Ubuntu's delivered [product-free system preparation](README.md#ubuntu-product-free-system-preparation)
now provisions its selected trusted-hard witness over owned SSH after a clean
baseline boot. The three Parent bootstrap aliases share that boundary.
Ubuntu's [installed-system preparation](README.md#ubuntu-installed-system-preparation)
explicitly restores an offline app capture before fresh bootstrap and hard-only
provisioning. Other envelopes remain separately gated; snapshot checks
and provisioning checks do not substitute for their runner qualifications.

### Fedora clean snapshots

Fedora preparation and derived app captures use schema 4 with explicit
platform identity. They share the fixture-independent source projection, lean
product installation closure, exact legacy retirement and recovery boundary
above. Legacy Fedora schema-3 records remain readable for recovery. Preparation
preserves accounts, credentials, desktop settings, native dependencies and
enforcing SELinux; unmigrated runner envelopes still refuse clean captures.

Fedora retains its RPM-authenticated stock native policy rather than Ubuntu's
open-only bootstrap. The packaged compiler and fresh-boot service initialize
the clean baseline. Both current compiler output and its previous-output backup
are audited. Only complete receipt-bound legacy fixture admissions and their
proven generated outputs may be retired before compilation; ambiguous files
refuse. A bounded clean-output witness in the existing retirement record preserves
authenticated stock backups across package updates and interrupted retries.
Completed clean captures may retain the exact older retirement inventory from
before the H executable moved into `Whitespace/` and Jordan gained the Alias
launcher. Reconstruction also excludes the GUI runtime files added later,
before reversing the earlier fixture additions. Readback preserves that receipt
and requires every historical and current fixture path to be absent, with the
original owner/mode checks intact; it does not authorize migration or deletion
from that older inventory.

`tools/run-tests system --vm 'f44,f45' check_fixture_snapshots`
qualifies actual clean baseline/app captures, retained source and archived input
trees, fixture-only identity independence, genuine dependency/shared lifecycle
invalidation, product-package identity and watched restoration. It verifies
enforcing SELinux, active native service, readable `rpmdb` trust, every original
vendor row and exact package-owned additions. Native source bytes, metadata,
compiled output and the public rule-file listing must agree. The listing supplies
no daemon-generation acknowledgement.

For the installed capture, the required canary and final fallback are bound to
the actual RPM's file metadata. Optional generated rule units must contain only
the exact empty-policy header and use the independently resolved broker `wheel`
group or native service group. The early originally-unenforced fallback remains
absent for this active baseline; see the
[product policy owner](../../docs/SystemDesign/Applications.md#live-filter-and-execution-rules).
The RPM identity probe changes a private actual archive byte, matching its
conservative exact-archive identity; that copy is never installed. Ubuntu uses
a valid private DEB repack containing changed product-file bytes.

Fedora and renewed Ubuntu snapshot qualification passed, together with separate
auto-mode refresh, standalone Fedora reuse/stop and owned cleanup. The old Fedora
baseline was restored by auto preparation; no pending legacy execution owner
needed live stop recovery. Host regressions retain legacy stop/restoration coverage.
This supplies snapshot infrastructure acceptance only. Fedora's separate
[provisioning qualification](../support/README.md#attempt-owned-fixture-provisioning)
now passed on these clean captures, including enforcing labels, exact admissions,
untrusted runtime controls and interrupted-stage recovery, with renewed Ubuntu
proof. Fedora's [installed-system preparation](README.md#fedora-installed-system-preparation)
uses explicit offline app restoration, fresh SSH bootstrap and hard-only
provisioning with enforcing labels and exact native readback. Fedora's
[installed E2E preparation](README.md#fedora-installed-e2e-preparation) additionally
qualifies online resume/credential rebind and explicit offline Kiosk attachment,
with the same clean captures and exact native/SELinux verification. Other runner
envelopes remain gated pending their own qualification.

### Verified finite native transaction inputs

The native dependency input route is separate from released **product** upgrade
inputs. Prepare a new retained bundle with
`tools/run-tests artifacts prepare --for-vm --native-inputs --vm NAME`;
reverify it with `tools/run-tests artifacts verify-native 'RETURNED-DIRECTORY'`.
For host input preparation without a baseline probe, use
`tools/run-tests artifacts prepare --native-inputs --package-format deb|rpm`;
this still requires the later installed-baseline compatibility preflight.
The existing baseline probe selects the declared DEB/RPM format without starting,
restoring or changing the VM. Missing or stale baseline preparation refuses.
`--upgrade-inputs` continues to mean earlier/current product packages.
The [builder](../../tools/build_test_artifacts.py) also exposes
`--native-inputs --package-format deb|rpm --output DIRECTORY` and
`--verify-native-inputs --output DIRECTORY` for callers already owning a
registered shared-storage allocation; direct building confers no retention.

[`native_transaction_inputs.py`](../../tools/native_transaction_inputs.py)
owns only the reviewed Ubuntu 26.04 `bubblewrap:amd64`
`0.11.1-1` → `0.11.1-1ubuntu0.3` and Fedora 44
`xdg-dbus-proxy.x86_64` `0:0.1.6-4.fc44` → `0:0.1.9-1.fc44` pairs.
Its finite selection pins download locations, native identities, package hashes
and measured executable identity. No alternate version or companion package is
chosen. `native-inputs.json` schema 1 records that selection, both packages and
their control/dependency inventories, measured ELF SHA-256/size/owner/mode,
native verification receipts and the hashes of all retained input files.
`binding_sha256` identifies its canonical content excluding that field itself.
Ubuntu additionally records each measured GNU build ID and authenticates the
retained Packages index through its signed InRelease and the locally trusted
Ubuntu keyring. Fedora verifies native signatures and payload digests using the
pinned Fedora 44 key in an isolated scratch database; system trust is unchanged.
The retained metadata and key bytes remain part of the verified bundle.

Matching published preparation repeats only verify. An interrupted preparation
or copy can resume only its recorded directory and pending file identities;
foreign files, links, hardlinks, writable or replaced inputs and source changes
refuse. A changed finite declaration requires a new allocation rather than
overwriting a published bundle. Scratch uses the shared storage owner; the
retention session owns bundles, and the attempt owns its frozen copy and receipts.

[`stage_native_assets()`](system_runner.py) freezes the verified pair in an
owned attempt input directory and binds the native manifest to the exact
`selected-inputs.json` digest and accepted baseline provenance. Its durable
applicability intent precedes copying, so interrupted retry cannot adopt another
selection or baseline. `verify_native_assets()` rechecks that binding and the
native bundle without repair. The installed runner's
[retained-session native history](README.md#retained-session-native-dependency-update)
composes these routes with target-specific product inputs.

[`native_transaction.preflight()`](native_transaction.py) consumes a verified
manifest and performs read-only checks against the actual installed package set.
It retains exact providers/reverse-dependency inputs, offline single-package
plans, package health/holds, matching external trigger owners/definitions and
the native completion branches below. Ubuntu simulates baseline → old, then old → new
using a private temporary status view in the caller's owned workspace, removed
after each plan. Fedora tests each complete single-RPM replacement
without resolving or downloading other packages. Unreviewed matching triggers,
missing dependencies, extra changes and incompatible state refuse with baseline
refresh guidance. Its receipt binds both native and selected input identities to
baseline provenance; `verify_receipt()` repeats the native probes and checks the
retained state. Neither API establishes an old generation or runs scripts.

Reusable native packages/tools belong to the normal baseline dependency
reconciler and preparation digest. The accepted baseline still receives its
normal auto-mode updates. The later attempt explicitly owns any deliberate old
transaction **before product admission**, ordinary trigger completion and
configuration/reboot. Product installation stays on `make install`; recheck the
old native identity afterward before retaining generation A. Never silently
downgrade the baseline or repair dependencies in a consumer. Prevent automatic
updates from racing the finite transaction through the prepared settings.
On Ubuntu the measured input is the native `/usr/bin/bwrap` source copied to
private `/usr/libexec/oh-no-parent-control-kiosk-bwrap`, rather than the private
wrapper at `/usr/bin/bwrap`; Fedora measures the direct proxy executable.
Actual transaction scripts/triggers, retained mappings, stale-manager refusal,
lease exclusion, reexec and fresh-boot recovery are qualified by the matching
[installed update receipts](../README.md#core-installation-and-runtime-compatibility).
Input verification alone supplies no installed transaction acceptance; changed
helpers/inputs require the affected complete history again.

#### Fedora 44 reviewed external triggers

The finite proxy payload touches `/usr/bin`, `/usr/lib/.build-id` and
`/usr/share/man`. The accepted baseline's additional owners are
`filesystem-0:3.18-52.fc44.x86_64`, `glibc-common-0:2.43-9.fc44.x86_64` and
`man-db-0:2.13.1-3.fc44.x86_64`. `RPM_TRIGGER_REVIEW` pins the complete native
header arrays, including nonmatching registrations and expanded script bytes;
the existing receipt retains the exact definitions, matching payload paths and
index-to-script associations. Unknown owners, changed definitions, malformed
associations and missing expected actions refuse. Owner names alone grant nothing.

The authoritative sources are Fedora's immutable
[filesystem spec](https://src.fedoraproject.org/rpms/filesystem/raw/cf9061fec83ccac5a1ef2359b7a91e39f0c406f6/f/filesystem.spec)
and [expanded filename table](https://src.fedoraproject.org/rpms/filesystem/raw/cf9061fec83ccac5a1ef2359b7a91e39f0c406f6/f/sbin-filenames),
[glibc spec](https://src.fedoraproject.org/rpms/glibc/raw/8e9e7eb6e4f312296c6fc451b8e0ca1049725391/f/glibc.spec)
and [man-db spec](https://src.fedoraproject.org/rpms/man-db/raw/000ef4d2090cfd61db5320f4eaf04401a0163d6c/f/man-db.spec).
RPM's [file-trigger contract](https://rpm.org/docs/6.0.x/manual/file_triggers.html)
and [native flags](https://github.com/rpm-software-management/rpm/blob/rpm-6.0.2-release/include/rpm/rpmds.h)
define `65536` as install and `262144` as post-uninstall. Registration indexes
select script arrays; the registration and script arrays have different lengths.

- Filesystem uses embedded Lua file triggers at indexes 0/1 for `/usr/bin`.
  Its index 2 and transaction trigger cover other paths and do not match this
  payload. The reviewed branch has `/usr/sbin -> bin` and `/sbin -> usr/sbin`:
  both registered scripts return immediately. The per-package post-uninstall
  iterator skips erase actions for files replaced by the incoming RPM, so
  `/usr/bin/xdg-dbus-proxy` does not invoke that script during either replacement.
  Preflight binds each phase's incoming/outgoing paths and this non-execution
  reason. Require the applicable install script, refuse an unexpected extra
  execution and verify unchanged link identities/targets; unmerged layouts need
  a separate review. RPM's pinned
  [file iterator](https://github.com/rpm-software-management/rpm/blob/rpm-6.0.2-release/lib/rpmtriggers.cc#L288)
  filters skipped per-package file actions; its transaction post-uninstall
  registrations are queued separately from the outgoing header before erasure.
- Glibc-common's embedded Lua transaction triggers at indexes 0/1 have priority
  2000000 and match `/lib`, `/lib64`, `/usr/lib`, `/usr/lib64`. Build-ID files
  therefore match even without a shared-library payload. Both scripts invoke
  bare `ldconfig`. Preflight binds its actual search-path resolution, main glibc
  provider and executable bytes. Completion requires fresh loader-cache
  timestamps within the transaction, a valid `ldconfig -p` result and unchanged
  loader entries. Unchanged cache bytes are valid:
  [glibc's exact cache writer](https://sourceware.org/git/?p=glibc.git;a=blob_plain;f=elf/cache.c;hb=9cda6fc96a)
  still replaces the cache. Inode inequality alone is insufficient across two calls.
- Man-db uses shell transaction triggers at indexes 0/1, priority 1000000.
  They request the cache service through systemd-run. Both the request and
  [service](https://src.fedoraproject.org/rpms/man-db/raw/000ef4d2090cfd61db5320f4eaf04401a0163d6c/f/man-db-cache-update.service)
  mask failures, so native status or service success alone cannot prove completion.
  Bind the exact enabled configuration, service, effective drop-ins and
  `/etc/man_db.conf` mapping of `/usr/share/man` to `/var/cache/man`; require
  bounded fresh PID-1 journal start/done jobs, matched by invocation, job, boot
  and monotonic time, plus a fresh manual-cache database
  and independent `whatis --exact xdg-dbus-proxy -M /usr/share/man` success.
  The two native requests may coalesce or produce two complete executions.
  Reject unmatched, duplicate, extra or failed jobs. Do not require retained
  `ExecMain*` properties after the idle service is collected: systemd explicitly
  [discards that runtime state while preserving journal records](https://www.freedesktop.org/software/systemd/man/latest/systemd.unit.html#Unit%20Garbage%20Collection).

The current reviewed engine is RPM 6.0.2. All six registration associations remain
pinned; each actual replacement requires five executions, with the filesystem
post-uninstall non-execution bound to the replaced path. The normal single-RPM
transaction uses `-vv` to retain every expected Lua entry and shell start/exec/matching successful
wait, refusing missing, duplicate or additional trigger executions.
[RPM's script runner](https://github.com/rpm-software-management/rpm/blob/rpm-6.0.2-release/lib/rpmscript.cc)
does not log Lua exits; the
[transaction result](https://github.com/rpm-software-management/rpm/blob/rpm-6.0.2-release/lib/transaction.cc)
propagates script failure. Require that result and each independent completion
observation. The receipt also binds rpm, shell, systemd and man-db executable
providers/bytes. Private before-state, native output and completion records use
the existing redacted failure/reboot collector. Safe typed preflight reasons
survive the guest command route without exporting private path/argument suffixes.
These engineering checks alone grant no installed acceptance. Both complete
case 289 histories with matching input/helper bindings passed in the
[accepted update receipts](../README.md#core-installation-and-runtime-compatibility).

## Resources

| Resource | Contract |
| --- | --- |
| Libvirt connection and domain | `qemu:///system`; `name` in the shared config; guest hostname is its lowercase form |
| Host/guest preparation checkout | The checkout containing the invoked `tools/prepare-vm`; maintained guest modules are staged privately inside the VM. Installed helpers validate the invoking checkout at runtime through the [embedded resolver](../../tools/dev_checkout.py), rather than retaining an installation-time checkout path. VM UUID pins remain separately bound to finalized baseline provenance. |
| Disk-chain anchor | `disk_anchor` in the shared config; resolve and validate the actual active chain. |
| Retained product-free baseline | Internal `onpc_baseline` snapshot, captured while off, without VM memory; name defined by `SNAPSHOT` in [prepare_baseline.py](prepare_baseline.py). Runners also accept `onpc-baseline` and `oh-no-parent-control-baseline`; explicit preparation replaces them with `onpc_baseline`. |
| Controller state | Root-private `/Data/virt-manager/oh-no-parent-control-baseline-state/<configured-name>/` |
| Provenance and active attempt | Immutable finalized `phase.json`; separate mutable `system-run.json`. |
| Guest preparation record | Root-owned mode-0600 `/etc/oh-no-parent-control-test-baseline.json` |

The shared config is the sole definition of the VM name. To rename the same
pinned guest, use `tools/test-vm --vm NAME rename --new-name LABEL` while it is off and
idle, then update the config's `name`, refresh test tools, and run auto-mode
baseline preparation. The guarded rename keeps disk paths and snapshot contents,
attests historical snapshot domain names, and moves the existing private provenance tree.
Its rollback records preserve original metadata; unfinished records block tests.

The controller binds the domain, disk/backing identities, snapshot metadata and
preparation evidence. Do not substitute preview UIDs for actual guest UIDs.
Fixed test-account definitions live in
`common/oh_no_parent_control_ui/test_identities.py`; real account identities and
roles are verified in the guest. Keep passwords out of records and diagnostics.

Host setup is orchestrated only by `setup.sh`; its scoped dependency module is
`tools/setup_dependencies.sh`. Dependency versions are also recorded in
[../test-tools-ubuntu-26.04.txt](../test-tools-ubuntu-26.04.txt), and
[../ui/requirements.txt](../ui/requirements.txt). Missing tooling is a
prerequisite failure, not permission for a test to install host packages.
The shared [guest tool inventory](guest_test_dependencies.py) is installed by
the host's `tools/prepare-vm` during its controlled guest boot.
Dependencies are OpenSSH server, pytest, `spice-vdagent`, `fapolicyd`, OpenLDAP server/client
and SSSD LDAP/NSS packages, including their package-manager-resolved dependencies.
Ubuntu additionally declares `libpam-cgfs` so native LXC session callbacks are
present during installation and confined manager teardown. The package's default
`cgfs` profile must remain enabled in both shared session stacks. The
[first-configuration history](README.md) verifies the effective rules before
installation, after successful retry and after reboot; package presence alone
does not establish this coverage. Missing or altered rules refuse that history
with baseline-refresh guidance. Tests never enable the profile to repair their
own prerequisites. This input passed the complete native installation/retry/reboot
and confinement histories on Ubuntu, with Fedora regression acceptance retained;
see [accepted installation receipts](../README.md#core-installation-and-runtime-compatibility).
Other PAM variants use the separate `system_pam_variants.py` histories.
Preparation normalizes official Ubuntu archive URLs to HTTPS, verifies installed
minimum qualified versions, accepts newer security/maintenance versions,
generates missing SSH host keys, enables SSH, and checks root public-key
authentication and password authentication for the prepared diagnostic account.
The offline inspection records the public SSH host key in the finalized baseline
for [controlling a manually started VM](../README.md#controlling-a-manually-started-vm).
Repeats with matching packages skip APT refresh and installation. Failed
prerequisites prevent a new success record.

Remote desktop testing is excluded from active scope. It requires no provider
dependency or readiness workflow. Separate SSH and LDAP/NSS
account-testing dependencies remain unchanged.

Account preparation is repeatable: existing test accounts retain their UIDs and
homes, and absent administrator-group memberships need no removal. Each run
reconciles and verifies the configured picture, display name, shell, roles and
unlocked status, and sets the shared password from the host user's `~/.onpc-config/.envrc` on all
four accounts. When the `edgar` provisioning account exists, preparation also
sets and verifies its picture to the company icon `data/company_icon-128.png`.
Every picture is stored as `/var/lib/AccountsService/icons/<user>`, the only
system location where Plasma looks for it.
Failed runs can be retried after resolving the
reported prerequisite; the product-free guest guards still apply.

Existing login keyrings are preserved under unique
`~/.local/share/onpc-keyring-backup-*/keyrings` directories during preparation.
Their encrypted contents remain available, while GNOME can create an active
keyring matching the new password on the next login. Account UIDs and homes are
retained; missing accounts are created. Repeating preparation without an
intervening login creates no additional keyring backup.

E2E reads the same `~/.onpc-config/.envrc` password, verifies it against the prepared accounts
without writing to the guest, and uses it for login. Missing configuration fails
before build/VM work; a password that differs from the baseline is refused with
an instruction to run preparation again. E2E never rotates account passwords or
resets keyrings. See
[credential staging](../e2e/README.md#credential-staging-and-password-capture-boundary).

LDAP/SSSD fixture state remains absent: Ubuntu requests OpenLDAP's supported
no-configuration installation; Fedora preserves the RPM's default configuration
and reserves separate fixture configuration/database paths. Both disable automatic
directory-service startup and refuse active services or fixture collisions.
Existing configuration is never deleted. Remote identities are created only by
the selected test through Ubuntu's `dpkg-reconfigure` or Fedora's `slapadd`
configuration import, followed by the same LDAP public APIs and real SSSD NSS
enumeration. Fedora confines slapd to loopback/LDAPI, preserves enforcing SELinux,
and clones the active authselect profile for the NSS change, retaining its PAM
stack and features; fixture teardown restores the original product profile.
Installed NSS libraries alone do not
create remote users. Product installation and its dependencies, run markers, policy mutations, assertions and real installation/
expiry reboots remain runtime work.

Current preparation records use schema **4** with explicit platform identity and
the expected tool inventory. Readers retain legacy Ubuntu schema **2**, Fedora
schema **3** and earlier Ubuntu schema-4 records for recovery. The source digest
includes the shared inventory module and clean lifecycle/environment projection. Offline inspection
independently verifies the platform's dpkg/RPM installed status and refuses existing LDAP/SSSD
fixture configuration. Missing/wrong-version tools and schema-1 account-only
baselines are refused; lease acquisition checks the preparation source digest
before disk audits, journal writes or VM mutation. Tests no longer repair them
by installing tools. This
test-environment change needs a prepared and accepted product-free baseline;
there is no product-data migration or package activation (`none`).

**Existing accepted baseline:** either explicit preparation mode replaces it.
The VM must already be off; preparation fails instead of shutting it down.
Auto restores the old baseline; manual keeps the current disk state. Both
retain the old baseline until preparation and offline inspection succeed.
Ownership checks and incomplete-attempt
refusals still apply, and the old journal is archived. Ordinary `./setup.sh`
never invokes baseline preparation. Tests continue to reuse the accepted baseline.

**Manual snapshot maintenance:** restore any snapshot you manage (such as
`1 - Clean`), perform maintenance, shut down, and delete/retake your snapshot.
Then run `tools/prepare-vm --vm NAME --mode manual`. The command uses the current guest disk state
without choosing or restoring any snapshot. A changed active image or backing
chain on the same recorded VM is accepted automatically, provided the chain
still ends at the configured anchor. The automation baseline and all versioned
app snapshots are replaced/deleted; other manually managed snapshots are
preserved. Previous provenance is archived before baseline replacement.
The warning requires confirmation. The VM-off, same-UUID, idle-controller and product-free checks remain
prerequisites.

For an explicitly requested replacement environment, consult the maintained
`prepare_vm.py`, `baseline_guest.py` and `prepare_baseline.py` guards.
Run ordinary `./setup.sh` on a replacement host first to install dependencies
and policies. Baseline preparation remains explicit and is never called
automatically by tests to repair a missing baseline.

Guest preparation suppresses GNOME's first-login wizard and Shell tour for all
four accounts, and new-VM installation for the provisioning account, through
the shared `guest_updates.py` routine. It creates the GNOME Initial Setup
first-login marker and, on Ubuntu, the installed release's upgrade marker as
the respective account. Wherever Plasma's Welcome Center is installed, on any
distribution, the same module also sets each account's `plasma-welcomerc` so it
opens neither at first login nor after Plasma upgrades. It does not enroll
accounts in optional services. This test tooling change requires a fresh
explicit preparation before tests; it needs no package activation or product
data migration.

## Reset boundary and host preservation

For explicitly authorized maintenance, use the
[pinned VM commands](../../docs/Approval-Tools.md#the-configured-test-vms)
(`tools/test-vm --vm NAME status`, `start`, `reboot`, `send-key`, `screenshot`, `stop`,
`reset`). They share this controller's lock and provenance and never accept
another domain, URI, disk, XML or snapshot. A maintenance attempt must be stopped
before starting a system/E2E run. Routine test runs continue through their
existing guarded controllers; raw `virsh` commands bypass these contracts.

Shutdown and reboot use the shared guarded SSH transport under the
[VM lifecycle mandate](../../docs/Mandates/VM-Mandate.MD#owned-maintenance-and-execution).
Baseline maintenance bootstraps attempt-owned SSH access without installing the
product; its private credentials remain bound to that run, VM and baseline.
Online app maintenance reuses its verified saved identity. Off/boot observations
and final baseline audits remain mandatory after a successful SSH request.

Only the guarded runner may perform a normal test reset under its exclusive
lease, outside a complete independent attempt. It restores the retained
baseline, removes host transfer channels before boot while retaining the private
SPICE display-agent channel for automatic resolution matching and always-enabled
clipboard sharing (file transfers remain disabled),
executes real guest operations, collects evidence, restores the baseline/prior
persistent domain configuration, and leaves the VM off. It creates no new
snapshot, overlay or cloned VM. Reboot inside a journey changes the real boot
identity and preserves the preceding steps' state.

For multi-case E2E invocations, the exclusive lease spans the suite. Each case
still starts from the accepted baseline. The final worker power-off callback
force-reverts directly to its off state; no graceful shutdown wait or second
restore separates cases. Baseline metadata and targeted offline guest audits bracket the
suite, while live ownership and isolation checks remain active throughout.
Final acceptance requires the closing audit and actual lease release. No
case may continue after a failure. See [suite controller](../e2e/suite_lease.py).

External firmware/TPM state outside the recorded snapshot contract is refused.

## VM disaster recovery

The [`backupvm`](../../tools/backupvm) and
[`restorevm`](../../tools/restorevm) commands read `backup_root` from
[`config/environment.json`](../../config/environment.json). Run them as the unprivileged
local administrator after ordinary `./setup.sh` on a replacement host, or
`./setup.sh --test-tools-only` to refresh existing development helpers.
They accept the same `--vm` names, IDs, comma-separated lists, `all-enabled`
and `all` selectors as baseline preparation. Their default is **all** eligible
online VMs on the configured default hosts. IDs resolve from the current registry
on every invocation.

```sh
tools/backupvm
tools/backupvm --vm '1,2'
tools/restorevm
tools/restorevm --vm '1'
```

Backup restores each VM's existing accepted baseline, deletes all versioned app
snapshots and the baseline snapshot, then archives the resulting powered-off,
product-free guest. It does not update packages or run baseline/app preparation.
One exclusive VM lease covers restoration, deletion and copying. Shut down selected
VMs completely before invocation; disable their libvirt autostart and finish any
owned maintenance/test attempt. Baseline provenance is verified before mutation
and retained as historical evidence. A durable preparation journal permits retry
after snapshot deletion; snapshot-free archives have no active baseline record.
An unfinished backup blocks ordinary preparation and execution until the same
backup route completes. Retries recheck unfinished test and maintenance ownership
before restoring or deleting snapshots.

Archive copying is strictly serial. Each VM has
one complete backup directly in `backup_root/NAME/`, with independent sparse
disk-chain copies, inactive domain XML, snapshot hierarchy/current snapshot,
referenced persistent network definitions, private baseline provenance and any
saved-memory credential record. `complete.json` binds the manifest checksum.
Copies are checked against their source hashes before
publication. Full payload checksums are specific to disaster
archives; ordinary test disk verification remains metadata-only. A replacement
is built in a private temporary folder directly under `backup_root`, then
atomically exchanged with the VM folder. Partial copies never replace the
previous complete backup. The superseded copy and temporary folder are removed
using recorded filesystem identities; interrupted publication/cleanup resumes
on retry. There are no date/version folders or retained successful generations.
Failed copying cleans its recorded temporary files. Unknown or replaced entries
are preserved and reported as a failure in red, with a nonzero exit status.
Success is reported only after every selected VM completes.

`backup_root` must be a dedicated root-private directory, not a shared folder
containing unrelated backups. The configured default is
`/Data/virt-manager/backups/onpc`; the tool creates it with owner/group root and
mode `0700`, including beneath a setgid parent. Existing shared folders are
refused without changing their ownership, permissions or contents.
Legacy generation archives remain readable by restore; backup refuses to
discard an untracked legacy hierarchy and requires a new dedicated root.

Restore processes selected VMs serially, validating each archive before changing
its VM. Missing libvirt domains and disks are recreated; an existing domain must
have the archived UUID, matching registered disk layout, and be powered off
without autostart or managed-save state. Disk paths must not be shared with
another domain.
Foreign storage references are checked again after staging each payload and
before publishing it, and before redefining the restored domain.
Names/anchors must match the current registry; selector IDs, scheduling flags
and unrelated checkout edits remain current. The archive also
contains the source registry for reference, without overwriting current config.
Changing `backup_root` on a replacement host does not invalidate guest preparation.
Original disk owners/groups must exist on the replacement host; ownership is
mapped by account names. Missing referenced networks are restored; conflicting
existing networks are refused rather than overwritten. An otherwise equivalent
named network on a fresh host keeps its current UUID.

Missing images belonging to other inactive domains do not block serial recovery
after a multi-VM disk loss. Their domain/snapshot XML and every readable backing
link are still checked for shared paths. Missing storage of an active foreign
domain and symlinked paths are refused. Restore journals network creation intent
and UUIDs before defining missing networks; interrupted retries finish their
archived activation and autostart settings. Equivalent pre-existing networks
retain their current runtime settings. A changed network UUID or definition
refuses the retry. Older journals can acquire this plan; in the metadata phase,
an exact archived network UUID/definition is reconciled to its saved runtime
settings. Equivalent networks with another UUID keep their current settings.

Restore retains displaced files and previous domain/snapshot definitions under
its private journal. A matching interrupted restoration resumes the same generation,
UUID and filesystem identities; damaged or superseded recovery journals are retained
before a new transaction begins. Ordinary preparation/execution refuses an
unfinished restore. It recreates snapshot metadata through libvirt's redefine
API without creating/reverting snapshots, rebinds baseline directory/disk inode
identities, verifies the preserved internal baseline proof, and leaves the VM
off. After the entire archive selection succeeds, the launcher calls
`tools/prepare-vm --vm SELECTION --mode auto --y`. Snapshot-free restored guests
first acquire an accepted baseline through the shared reconciliation code, then
receive automatic baseline updates and the current app snapshot. Preparation
keeps one VM lease throughout and finishes with the baseline restored and VM off.
Its queue refreshes helper UUID pins once. Preparation failures are reported
separately from successful archive restoration. No product is installed on the host.
Snapshot-free bootstrap authority binds the restored disk identities and change
timestamps, domain XML and snapshot inventory to the completed restore journal.
Changing that guest before bootstrap refuses automatic preparation; rerun
`tools/restorevm` to establish verified restored state again. Older completed
journals without this binding also require restoration before bootstrap.

For explicit disaster recovery, the verified restored VM and archive are the
authority for local bookkeeping. Corrupt/stale baseline records do not prevent
replacement of registered destinations. Local provenance or saved credentials
absent from the archive are durably moved aside; restored historical test-run and
maintenance-owner records are also retired, never converted into passing results
or adopted as current owners. Their bytes and displaced destinations remain
available for diagnosis. Required archived rename attestations remain available
for snapshot verification. Retirement and baseline rebinding can resume after
interruption. Active domains, held leases, foreign storage references, unsafe
paths and conflicting identities still refuse restoration.

A completed restore binds the exact rebound baseline state to its original logical
hash. Shared preparation, execution and maintenance consumers use this binding,
so preserved app-snapshot/guest-memory provenance survives host inode changes.
Changed baseline state receives a new hash; ordinary disk identity, snapshot proof
and preparation freshness checks remain mandatory. A subsequent archive preserves
the logical hash across repeated recovery.

Preparation-source freshness still applies after recovery and is reconciled by
the automatic preparation follow-up. External snapshot
files, firmware/TPM state and unsupported disk layouts are refused under the
existing VM boundaries. Backups cannot restore host dependencies, arbitrary
unregistered machines or unrelated checkout files. Preserve backup storage
outside any host corruption domain you need to survive.

Host-safe refusal, corruption, interruption/retry and provenance reconciliation
coverage lives in
[`test_vm_backup_cleanup_safety.py`](../unit/test_vm_backup_cleanup_safety.py).

## Interrupted or invalid state

Preserve `phase.json`, `system-run.json`, snapshot metadata, run evidence and
source logs. Read the stage/category and recorded identities before considering
recovery. Do not delete a journal, force-stop a guessed process, or recreate a
snapshot to make a refusal disappear. The active-attempt record is not the
baseline record and must not overwrite it.

`snapshot:metadata-missing` means libvirt has no snapshot matching either
supported baseline name. A finalized journal does not recreate that metadata,
and ordinary tests cannot repair its absence. Retain the disk and journal;
recovery needs the original metadata from a verified backup and reconciliation
with the saved disk proof, or explicit baseline replacement. An
unrelated snapshot is not a substitute for the recorded baseline.

To replace a baseline, prepare and shut down the guest, then run
`tools/prepare-vm --vm NAME --mode manual`; manual deletion is unnecessary. Refresh an older
installed setup dispatcher first with `./setup.sh --test-tools-only`.
The retained `./setup.sh --replace-missing-baseline` recovery mode handles an
already deleted baseline without replacing an existing one. It requires unchanged
source identities, no remaining baseline metadata or internal disk record, and no
incomplete test attempt. Under the shared controller lock it retains the original
journal as `retired-<operation>.json` before beginning a new capture. Guest
validation and disk verification still apply. Retries resume the new operation
or preserve its finalized snapshot. Explicit preparation replaces a finalized
snapshot after confirmation. Development activation is on the next invocation after helper refresh;
no product service or saved-data change is involved.

An incomplete prior system run prevents a new run. Use only a supported,
identity-verified recovery path for that recorded attempt; if recovery is not
implemented for its state, diagnose and repair the controller before reuse.
Baseline preparation automatically invokes shared recovery for a powered-off
unfinished test attempt before beginning preparation. Recovery revalidates the
recorded identities and preserves evidence. Auto mode also recovers a matching
powered-off maintenance owner through the shared guarded stop path before
preparing the baseline. Manual mode takes the retirement path below, preserving
the current disk state.
Explicit manual baseline preparation can supersede a powered-off maintenance
attempt, including a never-started preparation phase with a null domain ID,
when its private `vm-control.json` matches the journal, UUID, accepted baseline
and snapshot metadata. Disk-chain
identities must still match. An existing baseline must match the owner's exact
snapshot digest and the accepted internal disk proof. A missing baseline can be
replaced only when both its libvirt metadata and internal disk record are absent;
an orphan record is refused. No old disk or configuration is
restored. Only after confirmation, successful guest preparation and independent
inspection are the original run and ownership records archived and the attempt
closed with outcome `superseded`. This supplies no test acceptance credit.
Unproven ownership, changed snapshot proofs and busy controllers still refuse
preparation without discarding the journal. Ordinary runners require completed
journals after their supported startup recovery.
Shared test cleanup also accepts a never-started `cleanup-requested` attempt
with a null domain ID only while the VM is off. It verifies the recorded run,
configuration, source identities and baseline proof before restoring the outer
baseline and original configuration, or auditing an already restored guest.
It never boots or adopts an unrecorded running instance.
Shared preparation recovery also stops matching maintenance owners, including
never-started phases while off. An interrupted online restore with no recorded
instance ID additionally requires the exact private saved-snapshot credentials,
baseline and isolation proof; its observed instance ID is checked again under
the exclusive lease. Replaced instances and changed proofs refuse recovery.
Changed/replaced identities prevent recovery from mutating a replacement.
Explicit preparation after a completed operation accepts manual disk maintenance
on the same VM as described above. A preparation
interruption may be reconciled by the preparation controller only within its
recorded original operation; this is not permission to recapture an accepted
baseline. Normal test failure cleanup does not turn a failed attempt into a
pass.

For the narrow case of a VNC graphical attempt whose journal is
`cleanup-requested` and whose exact recorded domain instance is still running,
use `tools/run-tests system --vm NAME check_graphical_recovery`.
It accepts no arguments, runs isolated safety prerequisites, reacquires the
exclusive lock and verifies the journal, live run/domain identity, source layout,
baseline identity and snapshot/backing proof before using ordinary lease cleanup.
It cannot boot, provision, create a baseline, recover another phase, or operate
on an already-off/replaced instance. Recovery evidence is retained separately
under `/tmp/onpc-graphical-recovery-*`; original failure evidence is unchanged.

For the same `cleanup-requested` interruption in an installed-system attempt,
use `tools/run-tests system --vm NAME check_system_recovery`. It uses the same
exclusive lock and journal/domain/baseline checks, requires the recorded running
SPICE instance, and performs only ordinary lease cleanup. Neither recovery route
can adopt the other display kind. Evidence is retained separately under
`/tmp/onpc-system-recovery-*`. An interrupted suite remains incomplete and needs
a fresh full run after successful recovery. This development test helper
activates on invocation (`none`); it changes no product or saved application data.

Read product logs at
`/var/log/oh-no-parent-control/<component>/YYYY-MM-DD.log` and journals without
editing or deleting them. If sandbox access is denied, request the minimum
read-only escalation. See [README.md](README.md) for runtime artifact locations
and [E2E building blocks](../../docs/TestAutomation/E2E-Building-Blocks.md) for command scope.
