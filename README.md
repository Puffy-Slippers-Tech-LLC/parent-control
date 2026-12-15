**This README is only for developers. Product information is on the app homepage:**

[![Oh No! Parent Control logo](data/app_logo.png)](https://tech.puffyslippers.com/oh-no-parent-control/)

[Oh No! Parent Control — app homepage](https://tech.puffyslippers.com/oh-no-parent-control/)

# Developer handbook

Run commands from the repository root in a host terminal on Ubuntu 26.04 Desktop
or Fedora Workstation 44. Setup refuses unsupported environments such as a
Flatpak runtime; use the host terminal when your editor is installed as a Flatpak.

Routine authorized work runs unattended after setup. The repository-wide
[approval tools guide](docs/Approval-Tools.md) covers reads, edits, builds,
tests, diagnostics, setup and publishing, including the rare cases that need
human authorization.

## Set up a development machine

```sh
./setup.sh
```

First setup may require administrator authentication. Rerun to refresh dependencies and tooling.
Ordinary setup prepares builds and local checks without requiring VMs. To add
libvirt/QEMU and installed-test dependencies later, run `./setup.sh --vm-host-only`.
This installs host tools; baseline preparation remains a separate explicit action.

Full setup includes the offline GUI-fixture build
prerequisites: Flatpak, Snap packaging, SquashFS, Python/GTK introspection,
DejaVu fonts and XKB keyboard data. Tests report missing prerequisites and do
not install them. Fixture builds produce temporary payloads; they do not install
the product or a fixture Snap on the development host.

For VM tests and release signing, keep one private `~/.onpc-config/.envrc` per user on each
host. All checkouts, branches and worktrees read that same file directly; no
checkout-local copy or shell sourcing is needed.

If you already have a checkout-local `.envrc` or `~/.envrc`, create
`~/.onpc-config` with permissions `700` and move the file to
`~/.onpc-config/.envrc` instead of copying the example, then set file permissions
to `600`. If `~/.onpc-config/.envrc` already exists,
merge the two required assignments privately without overwriting other settings.
Checkout-local `.envrc` files are no longer read.

For a new host without existing credentials, create the file only if absent:

```sh
mkdir -p -m 700 "$HOME/.onpc-config"
cp -n './.envrc.example' "$HOME/.onpc-config/.envrc"
chmod 600 "$HOME/.onpc-config/.envrc"
```

Set `APT_PACKAGE_PRIVATE_KEY_PASSPHRASE` in `~/.onpc-config/.envrc` from password manager's “Oh No Parent Control” entry. Keep the value out of `.envrc.example` and version control. See [signing setup](docs/Publishing.md#noninteractive-signing).

Also set `TEST_ACCOUNT_PASSWORD` to your chosen password for all four VM test
accounts. Baseline preparation and E2E tests require this literal assignment
in the private `~/.onpc-config/.envrc` file; neither uses an environment-variable fallback.
You can use the same password to sign in manually. Do not commit it or put the
real value in `.envrc.example`.

Repeat the `TEST_ACCOUNT_PASSWORD` setup on **every VM host** in
[`config/environment.json`](config/environment.json), including SSH hosts such
as `myserver`. Use the account configured for the SSH alias, and set the same
chosen test-account password on every host. Remote VM operations read that
account's private file on the VM host; the local machine's credentials are not
forwarded. Merge the assignment into an existing file without overwriting its
other settings. After creating or editing the file, run on each VM host:

```sh
chmod 700 "$HOME/.onpc-config"
chmod 600 "$HOME/.onpc-config/.envrc"
```

The file must belong to that account and contain exactly one literal
`TEST_ACCOUNT_PASSWORD` assignment. Group-readable or group-writable modes such
as `0664` are refused before VM preparation starts.

For Fedora COPR publishing, copy [copr.example](config/copr.example) to
`~/.config/copr` only if that file is absent:

```sh
mkdir -p "$HOME/.config"
cp -n './config/copr.example' "$HOME/.config/copr"
chmod 600 "$HOME/.config/copr"
```

Replace the sample contents with the API Token configuration from password manager's
“Fedora / COPR Account” entry, including its expiration date. Keep the credentials
in the private `~/.config/copr` file; never put real values in `copr.example` or
version control.

| Task | Command |
| --- | --- |
| Set up or refresh a development machine | `./setup.sh` |
| Set up an Ubuntu automation server | `./setup.sh --server` |
| Set up for local package builds and installation | `./setup.sh --package` |
| Install or update ONPC Watch | `./setup.sh --watch` |

See [maintenance modes](docs/Approval-Tools.md#maintenance-modes) for targeted
setup and recovery commands.

Open **ONPC: Watch** from the VS Code Command Palette to view run status,
host UI workers and registered VMs across worktrees. Install or update the
[extension](vscode/onpc-watch/README.md) with `./setup.sh --watch`;
full setup and `--test-tools-only` also install it when a VS Code CLI is available.
Closing the tab leaves tests running.

Restart Codex after refreshing rules; trust this checkout.
Portable project settings and command approvals are tracked in `.codex/` and
arrive with every worktree. Setup installs host policies automatically. For a
server, use `./setup.sh --server`. See
[portable Codex configuration](docs/Approval-Tools.md#portable-codex-configuration)
for desktop integrations and separately provisioned credentials, signing keys
and account authentication.

## Preview while editing

| Preview | Command |
| --- | --- |
| Parent App | `tools/preview-parent` |
| Child panel and request overlay | `tools/preview-child` |
| Request station | `tools/preview-kiosk` |
| Request overlay at a chosen resolution | `tools/preview-kiosk --child-overlay` |

Add `--plasma` to the first three to see what Kubuntu users see. It opens the
surface in a container with Kubuntu's own desktop, defaults and packages. See
[Plasma previews](docs/SystemDesign/Plasma.md#development-previews).

Close the preview or press Ctrl+C to stop. Use **Change Screens** in `tools/preview-kiosk` to set resolution and scale.

The watcher has a draggable 30%/70% split. The left terminal uses VS Code Dark+
colors, wraps at its current width and scrolls vertically. It follows `fix-tests`
when active, otherwise `run-tests`, and retains the last output after completion.
Live progress redraws in place; use the mouse wheel to scroll retained log output.
On the right, **Active** follows UI or VM work automatically, splitting equally
with a draggable divider when both run. **UI** and **VM** show their respective
viewers. Hidden viewers suspend pixel copying and rendering; only small activity
metadata checks continue. The VM view retains its guarded command transcript.

Within the UI viewer, **All branches**
shows concurrent UI workers in a 2×2 grid; each worker also has its own tab with
the current test and phase. It follows `tools/run-ui-tests` and every
`tools/run-tests` selection that includes UI work, including `ui`, `host` and
`all`. Closing and reopening the viewer leaves the tests running. The viewer
receives only copied frames and cannot send keyboard, pointer or resize input
to tests. It can stay open between runs; capture starts with the UI fixture, so
already-running workers from before this feature need a new test run.

Worktrees keep their own UI Python environment and test output below the checkout
root. On an already configured host, `./setup.sh --ui-tests-only` prepares the
local environment from the pinned requirements without changing host packages
or Git configuration. Missing system prerequisites still require normal setup.

## Build and install locally

On a machine dedicated to building and installing packages, use an administrator
account and run the following from the checkout. Setup uses `sudo` for host
packages, including `make`, and prepares the required DEB and RPM builders for
your user. See [package setup](docs/Approval-Tools.md#package-setup).

```sh
./setup.sh --package
make build
make install
```

To update the source version before a build, run:

```sh
make updateversion
```

`make updateversion` prepares the latest product version from
`docs/VersionHistory.md` and builds Debian and Fedora RPM packages in parallel
on both Ubuntu and Fedora 44. Each host builds its native format directly and
the other format in a prepared container. Outputs are under
`output/deb/` and `output/rpm/`. Use `PACKAGE_FORMAT=deb|rpm|both` to select a
different scope with its prerequisites installed. `make build` rebuilds the
current version using the same selection.
`make build` is a one-line human wrapper around `tools/build_package.py`, with
host disk admission disabled. The local `updateversion`, `build-rpm`, `srpm`
and `rpm-source` Make targets are also for humans and skip that queue.
Agents and automation invoke `tools/build_package.py` directly (default: both
formats, amd64 DEB, RPM release `0.1.dev`), or use the existing build APIs/test
launchers, which retain disk admission. The script accepts `--format`,
`--architecture` and `--rpm-release` for explicit selections. Both routes check
version consistency, prerequisites and private source staging; an inherited
disk slot is preserved. This is an entry-point convention, not caller detection.
Run tests separately. See [Publishing](docs/Publishing.md) for private upgrade
testing and publication without another product-version bump, and
[Fedora packaging](docs/Fedora-Packaging.md) for prerequisites, focused commands,
local VM qualification and the COPR publishing channel.

| Task | Command |
| --- | --- |
| Install the built package on a test machine | `make install` |
| Remove the installed package | `make uninstalldeb` |
| Package the child extension separately | `make pack-extension` |
| Install the development extension for the current user | `make install-extension` |

`make install` needs only `make`, Python 3 and the system package manager, so a
test machine that shares a checkout with built packages needs no package setup.
On a test machine, copy `tools/remoteinstall` out of the development server's
SMB share and run `bash remoteinstall`: it installs missing `cifs-utils`, `make`
and `secret-tool`, mounts the share read-only and runs `make install` in the
`parent-control-test` checkout hardcoded in the script. It can remember the SMB
password in the desktop keyring (GNOME Keyring or KWallet), so later runs ask
only for `sudo`.
Follow package reboot notices. Sign out of the kiosk session before removal; removal retains saved data and logs.

## Run local tests

| Scope | Command |
| --- | --- |
| Baseline: unit/contracts, private D-Bus, syntax and source checks | `tools/run-tests check` |
| Components: private D-Bus, GTK, Node/GJS and nested Shell | `tools/run-tests component-all` |
| Static checks | `tools/run-tests static` |
| Selected UI scope in up to four branches, with cleanup prerequisites | `tools/run-tests ui -m 'not live_e2e'` |
| Focused unit, property and contract tests | `tools/run-unit-tests tests/unit/test_publish.py -q` |
| Private D-Bus tests | `tools/run-tests component 'tests/component/test_*.py' -q` |
| Focused GTK and nested-Shell tests | `tools/run-ui-tests --timeout 180s tests/ui/test_request_form_component.py -q` |
| Child JavaScript | `tools/run-tests child-node` |
| Child GJS | `tools/run-tests child-gjs` |
| Python branch coverage | `tools/run-tests coverage` |
| Requirement mappings | `tools/run-tests traceability stage` |
| Complete established regressions | `tools/run-tests --vm NAME` or `tools/run-tests all --vm NAME` |
| All host tests and package qualification, four branches, no VM | `tools/run-tests host` |
| Sequential installed-system and GUI E2E VM tests | `tools/run-tests system --vm NAME e2e` |
| Usage and `all` composition | `tools/run-tests --help` |
| Available categories | `tools/run-tests --list` |

`host + system + e2e = all`. Any combination is accepted; host runs first,
then system and E2E sequentially, sharing package inputs and one report.
`tools/run-tests host system e2e --vm NAME` is equivalent to `all`.

Match validation scope to the change: prefer `tools/run-tests ui` for UI-only
coverage and `tools/run-tests unit` for unit-only coverage, with selectors as
needed. Use `host` only when all host checks are justified. Unit/UI selections
share the aggregate's module buckets and four-branch scheduler, without adding
package stages or unrelated suites. UI retains its mandatory cleanup prerequisites.
See the [scheduling contract](tests/README.md#all-established-regressions).
Keep the direct launchers below for narrow iteration or diagnosis.

Select test files as needed. Quote patterns and parametrized test IDs:

```sh
tools/run-unit-tests tests/unit/test_publish.py -q
tools/run-ui-tests --timeout 180s tests/ui/test_request_form_component.py -q
```

Before direct Make checks that terminate processes, run the cleanup prerequisites below. Proceed only on success. Validated launchers run them automatically.

```sh
tools/run-unit-tests 'tests/unit/test_*cleanup_safety.py' tests/unit/test_graphical_lease.py -q
```

Reference: [test commands and artifacts](tests/README.md).

## Run VM and graphical E2E tests

Follow [VM setup](tests/integration/Environment.md). With the source VM off,
choose one required mode on the host:

- `tools/prepare-vm --vm NAME --mode auto`: restore an existing accepted baseline,
  boot, run no-app prerequisites, update Ubuntu packages, reboot if required,
  shut down and replace `onpc_baseline`.
- `tools/prepare-vm --vm NAME --mode manual`: boot the current guest state, run
  no-app prerequisites, shut down and create or replace `onpc_baseline`.

Both modes show a red warning and delete all versioned app
snapshots (`onpc-[version]` and `onpc-v[version]`) after confirmation or `--y`. Declining
exits without changing the guest or snapshots. Missing `--mode` or its value
shows usage help; there is no default. Every confirmed run repeats its steps.
Ordinary `./setup.sh` never prepares a baseline.

Launcher/session work uses `tools/prepare-vm --vm NAME --mode auto --y`
for authorized auto-mode refresh, or `--mode manual --y` for an explicitly
authorized manual-mode preparation. `--y` suppresses the y/n prompt and retains
the warning and every safety check. Manual work omits `--y` to keep confirmation.
Refresh the installed dispatcher with `./setup.sh --test-tools-only` when updating
from a version without this flag.

The command validates `~/.onpc-config/.envrc` first. Existing accounts keep their UIDs and homes;
their password, picture, display name, role, shell and unlocked status are reconciled with the
fixture definitions. Existing keyrings are backed up so GNOME can create ones
matching the shared password.

For manual maintenance, restore your own snapshot (for example `1 - Clean`),
make your changes, shut down the VM, and replace your snapshot as usual. Then
run `tools/prepare-vm --vm NAME --mode manual`. After confirmation, it accepts the
current disk chain of the same VM, deletes the versioned app snapshots and
replaces `onpc_baseline`. Both modes then prepare the current online app snapshot
and restore the powered-off baseline under one uninterrupted VM lease. Other
manually managed snapshots are preserved.

For an explicitly authorized replacement after manual baseline deletion, prepare
and shut down the guest, then run `./setup.sh --replace-missing-baseline`. This
retains the old controller record and validates the new guest before capture.

List available cases and build fresh package/fixture inputs:

```sh
tools/run-tests system --vm NAME --list
tools/run-tests e2e --vm NAME --list
tools/run-tests artifacts build
```

Set `ARTIFACT_DIR` to the directory reported by the build, then run the required scope:

```sh
ARTIFACT_DIR='/tmp/onpc-REPLACE-WITH-BUILD-DIRECTORY'
tools/run-tests artifacts verify "$ARTIFACT_DIR"
tools/run-tests system --vm NAME --artifacts "$ARTIFACT_DIR"
tools/run-tests system --vm NAME --artifacts "$ARTIFACT_DIR" --area authorization
tools/run-tests e2e --vm NAME --artifacts "$ARTIFACT_DIR" --scenario E2E-001
```

Keep the checkout unchanged during artifact builds and test attempts. Stop VM maintenance before starting tests. Use `tools/test-vm --vm NAME status` to inspect the pinned VM.

`make test-all VM=NAME` runs all established tests with metadata-only VM snapshot verification.

`make test-all-verify VM=NAME` is a compatibility alias for `make test-all VM=NAME`. All VM operations use metadata checks; none scans whole VM images.

Both commands show a colored progress dashboard and continuously save detailed reports under
`docs/TestAutomation/Evidence/test-all-runs/`. Ctrl+C cancels the active test
and waits for owned cleanup. New tests in established suites and E2E variants
marked ready are discovered automatically; unfinished roadmap scenarios are
excluded. See [the regression command](tests/README.md#all-established-regressions).

Use registered E2E scenarios for selected runs. The `make test-fast`,
`make test-system`, and `make test-e2e` aliases are unavailable. References:
[system tests](tests/integration/README.md), [E2E tests](tests/e2e/README.md).

## Publish an app upgrade

Prepare application changes and the newest dated release entry in
`docs/VersionHistory.md` on `main`, then run:

```sh
make test-all-verify VM=NAME
```

Commit those release inputs, create `releases/vX.Y` from main, and check out
that branch in a separate clone or linked worktree. Configure its signing
credentials, then run from the release checkout:

```sh
make publish
```

The test command includes the reusable publishing test module: source checks,
clean Ubuntu sbuild with declared tests and Lintian, plus the real COPR source
recipe, clean offline Fedora RPM build, RPM lint and runtime dependency checks.
`tools/run-tests publish` schedules independent `publish-deb` and `publish-rpm`
jobs; either can run alone, and the runner can overlap them when resources allow.
`make publish` validates the history,
commits pending release-checkout changes, signs and uploads source for the
prepared product version, and waits for the package to become
downloadable. It does not rerun the local publishing tests.
Confirm the highlighted request to pause development on a clean main checkout.
The publisher directly merges all release-branch changes into main, then
automatically cherry-picks and pushes the official version/changelog
update, then highlights **MAIN UPDATED**. Main is then clean and synchronized
with its remote; no manual Git commands are needed. Resume development while
Launchpad monitoring refreshes one terminal status line. Publishing holds only
its own checkout's publishing lock. Clean merges need no manual reconciliation;
merge conflicts stop for resolution in main before retrying.
See [Publishing](docs/Publishing.md) for one-time credentials, release review,
retained evidence, main checkout selection and retry behavior. The main pause
confirmation is the only routine publishing confirmation; credentials remain
noninteractive.

To reconnect to an ongoing publication, run the same command from its release
checkout or the reconciled main checkout:

```sh
make publish
```

## Diagnose failures

Structured logs: `/var/log/oh-no-parent-control/<component>/YYYY-MM-DD.events`.
Feedback exports render these as readable dated `.log` files alongside
`system-info.json`; legacy text logs are not collected. See
[logging and feedback](docs/SystemDesign/Logging-and-Feedback.md).

Use `tools/diagnose`; see [diagnostic commands](docs/Approval-Tools.md#system-reads). Preserve logs and failed artifacts. Redact personal information before sharing reports.

Check documentation edits with:

```sh
tools/read-only links README.md
git diff --check
```
