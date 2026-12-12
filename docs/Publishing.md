# Publish an app upgrade

Prepare and test the candidate on `main` before publishing. Fill the next draft
in [`VersionHistory.md`](VersionHistory.md), adding the heading if needed, then run:

```sh
make updateversion
```

This needs no version parameter. It reads the newest history version (including an
undated draft), updates `data/app.json` and the Debian changelog for private
builds, and builds every configured target/architecture combination: Ubuntu
26.04, Ubuntu 26.10, Fedora 44 and Fedora 45 on x86_64. An exact matching host builds natively;
other targets use their prepared containers or matching Fedora Mock chroots.
`PACKAGE_FORMAT=deb|rpm|both` overrides this selection. Both
formats share one frozen source snapshot when built together. For product 1.3, the private Debian version is
`1.3+local1~ubuntu26.04.1`; RPM uses Version `1.3` and the configured `RPM_RELEASE`
(default `0.1.dev`). Outputs are in `output/FORMAT/BUILD_TARGET/ARCHITECTURE/`.
The selected builders' prerequisites must already be installed; a failure in either
fails the command and retains successful artifacts. Metadata remains prepared
if a build fails. Run `./setup.sh --package` to install the host's build
prerequisites before retrying a build that failed for lack of those tools.
Repeated runs rebuild the same product version, refresh changed private release
notes, and do not duplicate unchanged changelog entries. An already prepared
official version keeps its existing Debian revision. Older history versions
are refused. `make build` rebuilds the current metadata without selecting a
version; `make build PACKAGE_FORMAT=deb` selects only Debian.
These local package Make targets are human entry points and skip host disk
admission. Agents and automation use `tools/build_package.py` directly in its
default queued mode; see the [build entry-point contract](Approval-Tools.md).

On a supported **test computer** with official 1.2 installed, retain its settings
and install the private 1.3 candidate from this checkout with its build output:

```sh
make install
```

On Ubuntu this selects the exact built Debian version from the changelog and
uses APT; on Fedora it selects the latest built product RPM and uses DNF.
These are thin package-manager wrappers. All provisioning, migration, activation
and notices belong to the packages' dependencies and lifecycle scripts, shared
with channel installation. Do not remove or purge 1.2 before this upgrade.
Check retained settings, readiness and the reported activation requirements as
described under [Upgrade acceptance](#upgrade-acceptance). Restore the test
computer's pre-upgrade snapshot to repeat 1.2→1.3; reinstalling 1.3 tests a
different transition. Local installation exercises package upgrade behavior;
it does not exercise Software Updater discovering a release in a channel index.
Do not install the product on the development host just to build packages.

Run all local tests from the development checkout before publishing:

```sh
make test-all-verify
```

Finalize the history date and notes, rerun `make updateversion` and applicable
tests if inputs changed, then commit the release inputs on `main`, including
`data/app.json`, `debian/changelog` and the dated history entry.
Create `releases/vX.Y` from that commit and check it out in a
checkout separate from `main`. An existing linked worktree can switch from its
day-to-day branch to `releases/vX.Y` for publication and switch back afterward.
For example, for version 1.3:

```sh
git branch 'releases/v1.3' 'main'
# In the existing linked worktree:
git switch 'releases/v1.3'
```

An independent clone is also supported: push the prepared release branch, then
clone/check out that branch in the release enlistment. Configure its local
signing credentials as described below. Linked worktrees locate the checkout
holding `main` automatically. For an independent clone, configure the main
development checkout once (otherwise the publisher asks for its path):

```sh
git config --local 'onpc.publishMainCheckout' '/absolute/path/to/main-checkout'
```

From the release checkout, run:

```sh
make publish
```

It takes no parameters and publishes the latest dated product version in
[`VersionHistory.md`](VersionHistory.md) end to end. Before a fresh release, it
incorporates `make updateversion`: prepares `data/app.json` and the private Debian
changelog, then builds both local package formats through queued disk admission.
It commits those updates with pending release-checkout changes and requires its
`releases/vX.Y` branch to match the history entry. Private 1.3 is published as
official 1.3. It allocates only
the unused Debian/PPA revision, ordinarily `1.3+ppa1~ubuntu26.04.1`, which sorts
above `1.3+local1~ubuntu26.04.1`. The revision is unused in every Ubuntu series,
and each configured Ubuntu release uses it with its own suffix, for example
`1.3+ppa1~ubuntu26.10.1`, which sorts above the 26.04 package for computers
upgraded to 26.10. Each Ubuntu release uploads its own signed source to the
Launchpad PPA for its series. For 26.04 that is the release commit; for any
other series it is a signed child commit that changes only the newest changelog
entry's version and series, with its own signed source tag. Each Fedora target
is a separate COPR build of the shared signed product commit in
`puffyslipperstechllc/oh-no-parent-control`, currently `fedora-44-x86_64` and
`fedora-45-x86_64`. Each completion requires matching built packages,
repository indexes and downloaded checksums for that target. The publisher
refuses a project whose chroots do not match this matrix; project configuration
remains an operator responsibility.
Running it is the release decision: it creates signed source and tags in the
public Git repository and submits missing target releases. Editing or
testing the publishing tool does not authorize a live release.

### Independent release targets

`make publish` releases every configured target: Ubuntu 26.04 and 26.10
through Launchpad, and Fedora 44 and 45 through COPR. All targets follow the
same rules. They are submitted together, and each is then an independent
release.

Before committing, building, signing or submitting, the publisher checks each
service for the prepared **product version**, for example `v1.4`. Packaging
revisions do not permit publishing that product again. Any local failure stops
everything: a failed local package build, source verification, signing, push
or pre-check blocks all submissions.

| Remote state | Action |
| --- | --- |
| Published and repository/package verification succeeds | Print `v1.4 ubuntu26.04 is already published to Launchpad PPA` or `v1.4 fedora44 is already published to COPR`; skip submission. |
| Submitted, queued, building or waiting for repository metadata | Monitor the existing submission without another upload. |
| No submission or uncertain local submission record | Submit only when both the remote check and local record establish absence. An attempted submission with no visible result remains monitor-only. |
| Failed, rejected or unreadable status | Block all new submissions if the affected target has no local record of a submission request. Monitor locally initiated attempts independently. |

The publisher checks every service state, the applicable account and package
prerequisites, each Ubuntu series' upload acceptance and the integrity of every
signed source before sending any submission. It pushes the release branch and
all signed tags in one atomic push and verifies public access to the exact
sources before any service receives a build.
Declining the main-pause confirmation stops the whole workflow.

Each target is then submitted separately: one COPR build per Fedora chroot,
then one Launchpad upload per Ubuntu series. Each submission is recorded before
it is sent, so a rerun never repeats it, even when its result is uncertain. If
an interruption occurs between submissions, the next run monitors the recorded
ones and submits only the missing targets.
Once submitted, a server-side failure affects only its own target: submission,
build and repository failures are reported per target, monitoring continues for
the others, and the main and release checkout updates still complete.
`make publish` then exits nonzero naming the failed targets.

Discovery recognizes a verified published product before considering newer
rebuilds. Otherwise monitoring retains the exact submitted DEB revision or COPR
build ID. An unrelated newer failure cannot replace the attempt being monitored.
After submission, unfinished main/release Git bookkeeping resumes separately
from package preparation. It never auto-commits release edits, requires old
upload archives, or repeats a submission. A missing retained Git checkout or a
local conflict is reported as incomplete local recovery while every target is
still monitored; the journal stays unfinished until that recovery succeeds.

COPR uses its SCM `make srpm` method, pinned to the verified signed product
commit. The request leaves the optional spec field unset because `.copr/Makefile`
renders the spec from the template. The remote recipe builds RPM Release `1`; ordinary local `make build`
keeps its development counter. No local SRPM upload or separate `copr-cli`
installation is needed. The caller-owned, mode-0600 `~/.config/copr` supplies
the API login/token for the authentication check and the submissions.
Both requests refuse redirects and automatic authentication retries. Anonymous
repository downloads follow HTTPS redirects to COPR's public Pulp content and
artifact hosts. Project settings and webhooks remain operator-managed.

Run `tools/publish.py --preflight-rpm` from the development checkout to check
the live project identity and chroots, authenticate the configured token, and
ask COPR whether the authenticated account can submit builds to the project.
The command only reads COPR and exits. It needs no release branch or signed tag.
For a missing RPM release, `make publish` performs the account check before
source preparation and retains the result for the COPR submissions. A failed
account check blocks all submissions.
Monitoring an existing submission uses public reads.

Each release has its own `onpc-publish/vX.Y/` directory under the checkout's
private Git directory. `channels.json` records every target and `state.json`
tracks the signed sources and each Ubuntu upload. In the retained release
directory, each Ubuntu release keeps its source checkout, signed upload and
`dput` configuration in a subdirectory named after its target. The publisher
saves COPR's submission intent before each POST and its build ID after acceptance.
An uncertain response never causes an automatic second submission. An
unidentified source build also blocks submission until its identity is resolved.
After correcting a request that COPR rejected with HTTP 400, run
`tools/publish.py --retry-rejected-rpm` from the release checkout. This command
checks and monitors only the rejected COPR targets. Before submitting, it checks for an existing build,
verifies the recorded signed commit, and records the new submission intent.
For a lost COPR submission response, public SCM configuration can bind the
stored exact commit and recipe to a build ID, even if source generation failed
before COPR learned the package name/version.
COPR success requires the matching successful build, binary package identity,
repository primary metadata and a downloaded RPM with matching size/checksum.
Pulp repository paths omit the build ID, so the publisher matches the full RPM
identity reported by COPR for each chroot. If multiple builds report the same
identity, the publisher refuses to verify that RPM through Pulp.
The channel lock is checkout-local. Wait for the publisher to exit before
switching branches. Keep retries for each version in the checkout that started
it. The lock does not serialize independent clones or third-party clients.

Main receives a `channels-monitor.json` reference. Main and `--status` monitor
every target without uploads or journal writes. On a `releases/vX.Y` branch,
`--status` checks that version. Older journals that grouped targets as `deb`
and `rpm` remain readable. A target that has not been submitted is reported as
such; read-only monitoring cannot submit it. Missing temporary DEB artifacts do not
prevent public status checks. Fedora acceptance remains required before release;
publishing support does not establish platform qualification.

The publisher highlights the main checkout and asks you to confirm that it is
clean and development is paused. Keep main paused until the highlighted
**MAIN UPDATED** message appears. The next development version is ready in
main and the configured branches, and the release checkout is finalized.
Resume development or launch VM tests while publication monitoring continues.

You may make additional changes in the release checkout after branching from
main. On `make publish`, the publisher stages and commits all pending tracked
and untracked changes, respecting Git ignore rules. After the pause confirmation,
it merges the exact release input commit directly into main, fast-forwarding
when possible or creating a signed merge commit when both branches advanced.
This works with linked worktrees and independent clones. It preserves main-only
commits and never force-updates main. Retries reuse the reconciled history.
Uncommitted main changes must be preserved or committed before confirmation.
If Git cannot merge the changes, publication stops with the merge state in main;
resolve and commit that merge, or abort it and reconcile the conflicting edits,
then rerun `make publish`.

To reconnect to an ongoing publication, run the same command from its release
checkout or the reconciled main checkout:

```sh
make publish
```

Before displaying `MAIN UPDATED`, publishing durably records a monitoring
reference in main's private Git directory. Main status checks prefer this
reference over any older local release journal and follow the release journal's
progress. Each newer release replaces the reference; resuming an older release
cannot replace a newer reference. Any legacy local journal is preserved.
On main, `make publish` only monitors publication. Starting or resuming the
full publishing workflow requires a `releases/vX.Y` branch in the separate
release checkout. When that checkout already has a running publisher,
`make publish` connects to read-only publication monitoring instead.
If the release checkout is removed or reused, main still checks the exact
version recorded at handoff through the public endpoints.

Without a monitoring reference, it checks the exact version in the latest local
release journal, including a completed release. Without either record it selects
the newest source version for
resolute in the PPA. It immediately checks publication, prints green success and
exits if verified, or continues polling with the same checks as `make publish`.
A recorded attempt that has not reached the upload step reports an error; this
monitor cannot upload it. Direct `tools/publish.py --status` remains available
for read-only monitoring from any branch.

[`tools/publish.py`](../tools/publish.py) is the single publishing entry point.
Its supporting source-verification and signing modules live in
[`tools/publishing/`](../tools/publishing/). The Debian installation helper
[`packaging/package_activation.py`](../packaging/package_activation.py) determines
restart/reboot requirements for installed files; it is not a publishing command.

## Release history and source inputs

Prepare application changes and the new history entry on `main` before creating
the release branch. Additional release-checkout changes are committed
automatically before reconciliation and source preparation. The publisher
includes staged edits, unstaged edits, additions and deletions in that commit;
it preserves checkout Git configuration and uses the configured noninteractive
publisher signer. Ignored files, including `.envrc` and local build output, are
neither added nor copied into the release clone.

Once a push or upload has started, the frozen inputs of that unfinished attempt
cannot change. Pending new changes are preserved and refused until the recorded
release is reconciled. Before any public write, corrected inputs may be committed
automatically and start a fresh attempt while retaining the old evidence.

Use this format, with at least two entries:

```markdown
## v1.1 — 2026-09-11
### Bug Fixes
- **Parent App:** Fixed an issue on small screens.

## v1.0 — 2026-09-10
### New Features
- Initial release.
```

The publisher updates `data/app.json` to the newest history version before
committing a fresh candidate. The second entry is the
preceding product release. All history versions must be
unique and descend in `x.y` order. Dates must be valid `YYYY-MM-DD` dates and the
new entry must contain a change bullet. Section headings and the newest entry's
notes become the Debian/PPA changelog, with Markdown styling removed.

`make updateversion` sets the app version to the newest history version, accepting
an undated top heading such as `## v1.3 -` for private builds. All older headings
must be dated. An undated draft without a change bullet gets a default development
entry in the Debian changelog. Publication requires dated headings and a change
bullet in the latest entry. Fresh publication performs the same version preparation
and local builds automatically; unchanged interrupted attempts resume without
rebuilding, and monitoring remains read-only.
The official Debian version adds
the next unused PPA suffix: product `1.1` ordinarily becomes
`1.1+ppa1~ubuntu26.04.1`. The publisher checks Launchpad history, including deleted
and superseded sources, fetched public tags, and the existing Debian changelog.
It never replaces tags, force-pushes, or reuses an accepted upload version.

## Unattended operation and approvals

On an already configured development machine, manual execution needs no
administrator approvals. `make publish` asks for explicit confirmation of the
main development pause before reconciling main and preparing the source upload.
Pending release changes may already have been committed locally. Declining or
EOF stops the run before changing main, signing release tags, pushing or uploading.
A retry asks again until the main
update has been durably completed; monitoring an already completed main update
does not ask you to pause again. Status checks have no such prompt. The
publisher runs as the publishing user and invokes neither Polkit nor
`sudo`. Git/SSH and GnuPG run without
interactive prompts. Missing credentials or prerequisites produce a red error;
the publisher never launches setup or falls back to a password dialog.

When an assistant runs it, authorize the single `make publish` process outside
the sandbox at launch if the platform requires approval. Its child commands do
not request additional approvals. This does not override an organization deny
rule or other platform policy. Local test permissions do not grant publication.

Full `./setup.sh` on Ubuntu installs the clean builder and the other one-time
prerequisites. Use the recorded
publisher key, configure GitHub SSH authentication and its known host key, and
set the signing passphrase as a literal assignment in the user's private
`~/.onpc-config/.envrc`, as described under [Noninteractive signing](#noninteractive-signing).
Single-quote values containing dollar signs or backticks. The signer parses the
assignment without executing `.envrc`, sends the value to GnuPG through a private
pipe, and removes signing secrets from build, test, Git and upload environments.
The configured checkout and authenticated agent must also be ready for the
existing [`$commit` workflow](../.agents/skills/commit/SKILL.md), which propagates
the development commit. Setup/account provisioning is separate from routine publishing.

## Local publishing tests

`make test-all` and its compatibility alias `make test-all-verify` use metadata-only
VM checks with no whole-image scans. They invoke the
same [`tools/publishing_checks.py`](../tools/publishing_checks.py) utility through
`tools/run-tests publish`. `tools/run-tests host` includes both jobs too.
`publish` schedules independent `publish-deb` and `publish-rpm` jobs through the
runner's resource admission, allowing them to run concurrently when CPU, memory
and I/O headroom permit. Either can also run alone, for example
`tools/run-tests publish-rpm`. Each owns its prerequisites, source snapshot,
logs, result and resume state. Neither depends on the other's result or tools:
RPM needs Podman and no Debian builder; DEB needs sbuild/Lintian and no Podman.
Normal runner stop-on-error and cancellation rules still apply.
Each category checks every configured target of its format, with a separate
snapshot, build and result per target/architecture pair. Use
`tools/run-tests publish-rpm --build-target fedora45 --architecture x86_64`
to select one combination. These commands perform no signing,
pushes, uploads or publication API requests. It needs no publisher credentials.

The separate `artifacts` category builds every configured target/architecture
combination twice and compares each package and fixture payload for
reproducibility. Its matrix manifest requires every configured combination;
one format's success cannot satisfy another target. VM consumers select their
matching member into an independently owned artifact allocation.
Within each matrix, distro-independent fixtures are built once per architecture
and copied into its members; the two matrices still build those fixtures independently.

Each job checks its host build prerequisites and version consistency, then freezes
the `PACKAGE_SOURCE_FILES` allowlist in the Makefile into a private snapshot in
the shared test storage. This includes product code, runtime assets,
licenses, Debian metadata and required build helpers. It excludes development
docs, `tests/`, previews, agent configuration and internal tools. Uncommitted
product edits are included; unrelated edits and their whitespace do not block
packaging. Copying rejects changes to the selected inputs during the snapshot.
The snapshot uses the same private metadata preparation as `make updateversion`,
including an undated next-version draft. After a release it retains the existing
official metadata. The real checkout is unchanged. Publication still requires
dated release history and allocates the unused PPA revision from remote history.

Fedora validation runs the actual `.copr/Makefile` with its SCM helper inputs in
a disposable rootless container matching each Fedora build target. A separate fresh Fedora environment
installs Mock's standard `@buildsys-build` group and resolves `BuildRequires`
from that SRPM. It rebuilds the SRPM as an unprivileged user with network access
disabled and `%check` enabled, then checks the resulting RPMs with `rpmlint`.
Lint exceptions match only the existing custom PAM module, administrator-only
launcher mode, interpreter-invoked lifecycle files, independent trust-measured
copies and named dynamic/integration library dependencies. Other lint errors
fail; warnings remain in the retained log.
DNF resolves and downloads the product's runtime dependency closure into an
empty disposable root without installing the product or running scriptlets.
Missing dependencies, failed builds, lint errors and missing artifacts fail the
publishing category. Logs, source artifacts and RPMs use the same retained run;
the attempt's temporary builder image is removed by its exact image ID.
This requires rootless Podman (`./setup.sh --package`) and network access
for Fedora images and dependency resolution. The prepared development builder
is not used, so its installed packages cannot mask missing build dependencies.
COPR uses Mock and may generate sources on a newer Fedora builder host; this
local check reduces cloud build failures but does not qualify the remote service,
project credentials, signing, repository publication or installed VM behavior.

It builds unsigned source, verifies upload manifests and archive contents against
the snapshot, runs source Lintian, builds that DSC in clean amd64 `sbuild` for the target's Ubuntu series
with package checks enabled and build network disabled, then runs binary Lintian.
`packaging/check_package.py` validates the selected source formats and release
metadata without requiring development files. The full unit/component suite
runs separately through `make check` and `make test-all`.
The package-input regression builds real source and binary archives with internal
canary files alongside product inputs, including a similarly named user service.
It checks that those files are excluded and customer licenses and manuals remain
installed. Product service installation uses an explicit list even for direct
local builds from the development checkout.
The builder uses unprivileged user namespaces. Failures return nonzero to either
entry point. Source, logs and `result.json` are retained in the printed test/build
directories, and aggregate output appears in the normal `test-all` report.
When invoked by an aggregate, these directories follow its
[last-three-runs retention](../tests/README.md#aggregate-output-retention),
including failed builds. Standalone publishing checks and actual release
operations keep their existing evidence policy.

The local builds performed by fresh `make publish` runs are separate from these
clean publishing checks. Run the checks again when release inputs change.
Signed upload integrity, credentials, remote version uniqueness and
publication-state checks remain part of delivery.

## Publication and completion

The publisher validates prerequisites and credentials in the release enlistment,
creates an isolated `/tmp/onpc-release-*` staging checkout, preserves the prepared
product version, updates the Debian changelog with its allocated PPA revision,
and signs the release commit and both version tags. It then:

1. Builds and signs the source upload, verifies the publisher signatures and
   SHA-256 manifests, and checks archived bytes, symlinks and executable modes
   against the signed Git tree. Source uploads use the same product/build
   allowlist as local packaging tests. Integrity verification rejects omitted
   package inputs and any archived files outside that allowlist.
2. Atomically pushes the release commit to its recorded `releases/vX.Y` branch
   and the signed tags,
   verifies public access to the tagged source, and uploads only source artifacts.
3. Automatically brings the release metadata to main, builds and commits its
   next development version, and propagates main to every configured development
   branch. The highlighted **MAIN UPDATED** message releases the development pause.
4. Waits for the exact source, successful amd64 build, binary publication, and
   PPA `Packages.gz` index. It downloads the indexed binary and verifies its size
   and SHA-256 before reporting success in green.
5. Fast-forwards the unchanged release checkout to the release commit,
   including the new app version, changelog and history. Concurrent local edits
   are preserved and reported instead of overwritten. A newer remote main does not prevent release preparation or
   delivery; an existing remote release branch must be an ancestor of the
   prepared inputs, and pushes remain ordinary non-forced fast-forwards.

The PPA must enable only amd64, matching the test module's clean builder. Source
integrity evidence, artifact hashes and `release.json` remain in the reported
release directory. Local publishing tests catch packaging and package-check
failures but cannot guarantee Launchpad availability, account acceptance,
or all installed-app behavior. They do not certify graphical/VM acceptance,
privacy-page content, or human asset/license review; complete applicable release
review before publishing.

The clean builder's `build.log` captures launcher output; detailed package/test
output is retained in its `output/` directory as an sbuild `.build` log. Build
failures report both locations. Package checks run from the reduced unpacked
source archive without `.git`, docs or the development test suite.

Build A/B artifact source fingerprints cover the same package allowlist. Their
fixture payload is a separate test artifact with its own verified digest, never
part of the product package. E2E package preflight compares the package inputs
while retaining a separate full test-input identity for acceptance evidence.

## Bring release metadata back to main

After the source push and every submission, the publisher fast-forwards a temporary
clone of the confirmed main checkout and cherry-picks the signed release metadata.
It then increments the minor version, for example from `2.0` to `2.1`, and adds an
empty, undated heading above the dated release. The same version preparation used
by `make updateversion` updates `data/app.json` and generates a private Debian
changelog entry. The publisher commits the three files and applies both commits
to main through a normal push and fast-forward of the clean local checkout. The
queued builder then builds that exact development revision from main.

The publisher verifies the released tag locally for upgrade discovery and uses
`$commit` to propagate the development commit to the configured branches on
`origin` from detached worktrees. The release checkout stays on its release branch.
Uncommitted main work, an active Git operation, the wrong checkout or remote,
diverged histories or a cherry-pick conflict stop the main update. Conflicts in
preparation remain in the retained temporary checkout.

The green **MAIN UPDATED** message appears once the development build and
propagation finish and local main is clean and agrees with `origin/main`. Main
can then run VM tests against the new version while the release checkout keeps
monitoring delivery. The pause covers source preparation, signing, upload,
the next-version build and branch propagation.

The journal records the main checkout, candidate commit and update phase before
pushing or fast-forwarding. Interrupted updates reuse that exact candidate and
recognize an accepted push, local fast-forward or completed propagation. Once
the main update is recorded complete, publication retries preserve any new main
development. If main changes while the candidate is being applied, the publisher
preserves the work and reports the conflict before unlocking main.

Before preparing the next release, fill and date the draft on main, run
`make updateversion`, complete private upgrade testing, commit the release inputs,
and create the next release branch. If Launchpad rejects a source or a
build fails, resolve that failure with a newer product release as described
below; preserve the submitted version and tags.

## Retry and recovery

A publishing-only lock in the invoking checkout's private Git directory
(`git rev-parse --absolute-git-dir`) prevents concurrent publishers in that
checkout. The release's `onpc-publish/vX.Y/state.json` records the checkout identity,
publishing branch, exact source, version, artifacts and phase. Linked worktrees
use their own Git directories, so their journals and publishing locks are
independent of main's. Independent clones also own separate journals and locks.
The main pause is your confirmed coordination with the publisher. Git takes its
ordinary locks when updating refs and indexes, and `$commit` takes the shared
repository lock during propagation. Main is updated during the confirmed handoff
and available for development during monitoring.

Use the same branch and checkout to resume a release. The checkout can publish
later versions while retaining older journals. A different clone has no
knowledge of an uncertain upload: do not
restart the same release there or copy/delete the journal to bypass recovery.
The atomic non-forced branch/tag push prevents competing prepared attempts
from replacing published refs, but local locks do not coordinate independent
clones. Use `make publish` from main after an interruption to resume monitoring,
including after updating the publishing tool or changing local files, HEAD,
or release notes while remaining on main. It only reads the journal and public endpoints; it does
not build, sign, push, upload, update the journal, or fast-forward the checkout.
It can also run alongside a publisher, monitoring the release selected at startup.
The main checkout can monitor the handed-off release after `MAIN UPDATED`;
its monitoring reference is separate from both checkouts' publishing journals.
Missing temporary build artifacts do not prevent status checks.

For the full publishing workflow, run `make publish` again in the same release
checkout on its recorded branch with its original committed inputs after an
interruption or a repaired local prerequisite. This resumes the
recorded workflow, including checkout finalization. Preserve the printed `/tmp` evidence
directories until completion. Before submission, missing or altered frozen
artifacts stop the run. After submission, public monitoring does not need the
upload archives; local Git handoff/finalization still needs its retained source
checkout and any recorded main-update candidate. Missing local recovery inputs
do not authorize a fresh submission.
If application fixes are committed or history changes before any public push
was attempted, the next run retains the previous evidence and prepares a fresh
attempt automatically. A durable `push-started` record prevents this replacement
once a source push may have reached the server.

The journal records `upload-started` **before** invoking `dput`. After that point,
an interrupted or failed upload is treated as uncertain: reruns only monitor it
and never upload it again automatically. Status reads tolerate transient service
errors and poll every 30 seconds for up to 24 hours per invocation. A confirmed
build failure is a red error, not a success or an automatic source rewrite.
Each pending check reports its local timestamp with timezone, elapsed monitoring time,
remaining condition and retry delay. In a terminal, repeated polls of the same
status update inline; a changed status starts a new line. Progress is green and
errors are red. The line is shortened to the terminal width to avoid wrapping;
redirected output retains ordinary full log lines. The final status line is
preserved on success, failure or interruption. Source acceptance/publication, build
creation/queue/building, binary publication, and package-index propagation have
distinct messages; a completed build is not reported as still pending. Network
errors identify the check that could not be read, without printing response
bodies or private error details. Public reads request HTTP cache revalidation.
Success requires the exact source version, successful amd64 build, matching
binary publication, package-index entry, and downloaded package checksum to
agree. A timeout includes the last observed condition. After editing monitoring
code, stop the old command and run `make publish` from main to load the changes.
Read-only monitoring accepts a changed checkout.

If no source appears, inspect Launchpad and the publisher's rejection email.
Resolve confirmed rejection or failed builds before starting a corrected release;
preserve the journal and published source tags as evidence. Do not clear the
journal merely to retry an uncertain upload. A failed source push can be retried
with the same signed refs; no tags are recreated. If the release checkout changed
during publication, preserve that work and restore the recorded release inputs
and branch before resuming local completion. Development on main is independent.
The command does not discard work or roll back public releases.

Before every upload, verify a clean binary build with its declared tests,
inspect the final installed licenses/notices and both front-end About displays,
and confirm that the public privacy page matches the feedback disclosure in
[Compliance.md](Compliance.md). Determine current host/UI/VM acceptance from
[E2E building blocks](TestAutomation/E2E-Building-Blocks.md), recording unresolved coverage rather
than treating historical rehearsal results as acceptance.

## Upgrade acceptance

`make updateversion` prepares the product version for private upgrade testing
before publication. `make publish` incorporates that preparation and local build
for the latest dated history entry, then selects the official Debian/PPA revision.
Every release, including a
packaging correction, needs a newer product entry in `VersionHistory.md`.
The publisher chooses an unused PPA revision and creates both signed tags.
Published tags and accepted upload versions are never reused or replaced.

Run `make test-all` or `make test-all-verify` for each new source candidate to
perform source verification and a complete clean binary build. Previously
compiled application output is not reused by the tests. The builder
supports each configured Ubuntu release with a known series name in
`tools/build_targets.py`, currently 26.04/resolute and 26.10/stonking, on amd64;
other architectures need an explicit tooling extension. Setup need not be repeated for each version.

For installed-user upgrades, additionally verify the previous supported
release upgrading to the candidate, including retained parental settings,
saved-data migration and retries, broker readiness, and the expected activation
level. Test direct upgrades across skipped releases when supported. Follow
[Data migration](SystemDesign/Data-Migration.md) before incompatible reader or
writer changes and [Package update activation](#package-update-activation) for restart,
session renewal and reboot requirements. A normal update does not automatically
require the first installation's reboot.

The [guarded VM runner](../tests/integration/README.md#running-the-current-installed-suite)
has a `--previous-artifacts` route for changed-payload reinstall/reboot checks.
Its current assertions require a reboot and do not establish general
older-version upgrade, no-reboot update or saved-settings migration acceptance.
Use it only for its documented scope; implement missing guarded upgrade cases
when needed and report any remaining release coverage gap. A successful clean
package build alone does not certify those installed-state transitions.

## Bundled asset release checks

These checks belong to the assistant's existing compliance review during
release preparation. The assistant inspects changed assets, checks the final
package for the required license texts and notices, and updates
`debian/copyright` and notices as needed. That file remains the canonical
package license record. Compute any needed file hashes from the release
checkout and include them in release evidence; do not maintain a duplicate
hash table or ask the publisher to collect hashes, repeat the creation
confirmation below, or maintain a separate asset checklist.

Preserve the bundled Quill BSD-3-Clause license, Monocraft SIL OFL-1.1
license and author notice, and Thunderbird branding/MPL-2.0 attribution and
trademark reservation. Review changed assets against their upstream sources
and the canonical records in `debian/copyright`.

Retained source identifiers for future asset reviews:

- **Quill 2.0.3:** [official npm metadata](https://registry.npmjs.org/quill/2.0.3)
  and [tagged source](https://github.com/slab/quill/tree/v2.0.3). The retained
  review matched the four bundled editor files to the npm distribution and
  verified the archive against the registry's SHA-512 integrity value.
- **Monocraft:** upstream commit
  `e498bf70aeb25b4bdcff1e44d878fb2cb4f7c2a9`, files
  `dist/Monocraft-ttf/Monocraft.ttf` and `LICENSE`, is the
  [reviewed source](https://github.com/IdreesInc/Monocraft/tree/e498bf70aeb25b4bdcff1e44d878fb2cb4f7c2a9).
- **Thunderbird preview icon:** the [upstream image](https://hg.mozilla.org/comm-central/raw-file/tip/mail/branding/thunderbird/default128.png)
  is a moving reference. The image reviewed on 2026-09-06 has SHA-256
  `64214367f8f8633e3a5be46b18d2bb608d7a76a45cdc5373a5da875013c6d600`.
  Preserve the unmodified icon and its accompanying branding notice in
  corresponding source.

Recheck changed assets and update these identifiers when their sources change;
the retained review does not certify replacements.

The publisher confirmed ChatGPT creation of the product/company logos, kiosk
backgrounds, preview avatars and timer artwork on 2026-09-06. Retain this
provenance record; it does not certify subsequently changed or added assets
or determine copyright protection. No generation-history collection is a
routine release task.

## Recorded publisher details

These are public release metadata, also recorded in
[`tools/publishing/source.py`](../tools/publishing/source.py). Update both places if
the publishing identity changes. Never store a private key, passphrase, access
token, private administrative email, or decrypted confirmation link here.

| Setting | Value |
| --- | --- |
| Publisher display name | `Puffy Slippers Tech LLC` |
| Public Git/changelog email | `dev@tech.puffyslippers.com` |
| Launchpad URL owner / upload identifier | `puffyslipperstechllc` |
| PPA name | `oh-no-parent-control` |
| PPA | <https://launchpad.net/~puffyslipperstechllc/+archive/ubuntu/oh-no-parent-control> |
| Upload target | `ppa:puffyslipperstechllc/oh-no-parent-control` |
| Publisher OpenPGP fingerprint | `4449F02C3E57F8215261A57958109B593907EFDE` |
| Public source | <https://github.com/Puffy-Slippers-Tech-LLC/parent-control> |
| Git remote | `git@github.com:Puffy-Slippers-Tech-LLC/parent-control.git` |
| Ubuntu series / supported architecture | `resolute`, `stonking` / `amd64` |
| Product version | Read from `data/app.json` at release time |

The display name is not the Launchpad URL owner. The PPA archive signing key
is also distinct from the publisher's source-upload key. Verify prerequisites
and repair only concrete failures. Always query current PPA history before
choosing a version.

## Noninteractive signing

**Never prompt for the signing passphrase, open a passphrase dialog, or ask for
clipboard readiness or another “go ahead,” including on retries.** Read
`APT_PACKAGE_PRIVATE_KEY_PASSPHRASE` from the user's private
`~/.onpc-config/.envrc` inside the signing process. Manual configuration is described in the
[README](../README.md#set-up-a-development-machine); `setup.sh` does not populate
this value.

Configure `~/.onpc-config/.envrc` once per user on each host before invoking the
publisher; all checkouts and worktrees share it. The publisher's isolated
staging clone invokes the release enlistment's signer by absolute path; it does not
copy `~/.onpc-config/.envrc` into staging, package source, or release evidence. Gitignore alone
does not exclude a file from `dpkg-source` archives.
Keep the private key in GnuPG's key store and only the passphrase in `~/.onpc-config/.envrc`.

The publisher configures its GnuPG adapter for batch/loopback operation and
supplies the passphrase through a private file descriptor. The value is loaded
only in the signer and kept out of build/test environments, command arguments,
tool output, logs, reports and tracked files. Do not read `~/.onpc-config/.envrc` through a tool
that returns its contents to the conversation. A missing, empty, placeholder or
rejected value produces a redacted configuration error, with no prompt fallback.

This supplies credentials for already-authorized signing; it does not replace
any outstanding publication decision. Sandbox approval boundaries still apply.

Run the local publishing tests to build and inspect source and binary packages
before publishing. The publisher builds and authenticates the signed source
upload. Source archive exclusions are controlled by
`debian/source/options`. Review unexplained Lintian warnings, package contents
and licensing as part of release readiness; do not add blanket overrides.
See [Local PPA validation](Local-PPA-Validation.md) for build evidence and limits.

If a problem is found after upload, investigate and publish a corrected newer
product release. Deleting a PPA publication does not roll back installed packages
or make its version reusable. Preserve the recorded journal and artifacts.

## Confirm publication and deliver the upgrade

The publisher automatically verifies source/build/binary publication and the
downloadable package's indexed size and SHA-256, then records its evidence in
the release report. A source upload or successful build alone is not completion.
Access publisher email only with authorization if rejection details are needed.

After green success, existing PPA subscribers can upgrade with:

```sh
sudo apt update
sudo apt install --only-upgrade oh-no-parent-control
```

Release communications should state the expected activation from the candidate's
manifest comparison: no action, process restart, session renewal, or reboot.
Include user-facing migration requirements and verified coverage limits.

For new Ubuntu 26.04/amd64 computers, provide:

```sh
sudo apt update
sudo apt install software-properties-common
sudo add-apt-repository universe
sudo add-apt-repository ppa:puffyslipperstechllc/oh-no-parent-control
sudo apt update
sudo apt install oh-no-parent-control
```

First installation requires a reboot before using child or kiosk sessions.
Existing-user upgrades follow the activation contract below.

## Package update activation

Each Debian package contains `/usr/share/oh-no-parent-control/package-activation.json`. The file lists each activation-relevant installed file, its SHA-256 digest, and the action needed when that file changes. It is generated from the staged package by `packaging/package_activation.py`; it must never be edited by hand.

The install-stage manifest is provisional: `debian/rules` regenerates it through
the [debhelper hook](https://manpages.debian.org/unstable/debhelper/dh.1.en.html#OVERRIDE_AND_HOOK_TARGETS)
`execute_before_dh_md5sums`, after shebang rewriting and ELF stripping. Hashing
only at install time produced digests for unstripped native probe binaries,
not the shipped bytes. `test_final_package_hook_refreshes_stripped_binary_digests`
exercises real stripping, the final hook and its declared debhelper ordering.
Qualification also compares every activation digest against files extracted
from the final Debian package. This package
activation manifest is separate from test-artifact source provenance.

During installation or upgrade, the shared pre-installation script records that
an activation comparison is pending and, for upgrades, saves the currently
installed manifest. It publishes that original comparison durably before the
pending marker. An interrupted unpack/configure retry preserves the original
manifest or its deliberate absence; the already-unpacked candidate must never
replace that origin. A retained first-install marker also preserves an absent
origin across retries. Substituted bookkeeping paths refuse before mutation.
Successful configuration consumes the comparison; a later unchanged reinstall
captures a new origin and requires no new reboot.

After unpacking, configuration compares the saved manifest with the new one.
Added, changed and removed files all count. The pending marker prevents a later
`dpkg --configure` retry from inventing a reboot requirement. A package without
a prior manifest requires a reboot, which is conservative for first installation
and migration from releases that predate this mechanism.

Debian builds omit version-only ELF package notes, use a stable debug source
path and strip without automatic debug-symbol packages. Ubuntu's automatic
extraction otherwise reseeds build IDs with the package version. Unchanged native
helpers therefore retain their bytes and linker content IDs across package
version changes; the activation manifest still hashes their full shipped contents.

### Activation levels

The table below describes the **current shipped classifier**. The kiosk
[activation and renewal owner](SystemDesign/Lifecycle.md#package-activation-and-session-renewal)
records the remaining C09c1 update/reentry work. That task must justify activation
from actual changed consumers and preserve safe owned renewal and usable entry;
documentation reconciliation changes no package action or regression assertion.

| Level | Package action | Reboot marker |
| --- | --- | --- |
| `none` | Nothing | No |
| `process-restart` | Reload systemd and D-Bus, then restart the broker | No |
| `session-renewal` | Reassert child activation through broker startup; the next child or kiosk GNOME session uses updated payloads | No |
| `reboot` | Normal Ubuntu reboot-required marker is created | Yes |

`reboot` covers changes to PAM stack configuration or login-manager/pre-session integration that must activate at a clean login-manager boundary, and the resident Wellbeing recovery helper described below. This includes SDDM's greeter configuration and PAM profiles, the locker PAM template and its listening socket. The SDDM session command requires `session-renewal`. The login-check helper, common account profiles, locker worker service and per-attempt executables take effect at the next invocation (`none`). The Plasma system-bus include, broker drop-in and tmpfiles policy require `process-restart`. Other system GNOME extension payloads, kiosk session units, and GNOME session descriptors are `session-renewal`, because an existing graphical session cannot load their replacement safely but the machine does not need to reboot. For this activation level, the package starts the broker, which reasserts extension activation for enabled managed children; a new Shell session loads the updated immutable system payload. Broker code, its systemd unit, and its D-Bus contract are `process-restart`. The packaged fapolicyd fallback rule is also `process-restart`: broker startup regenerates the UID-scoped deny rules and asks fapolicyd to load the resulting aggregate before the broker begins serving requests. Polkit action definitions and administrator-selection rules are `none` because polkitd monitors both directories and loads their changes for subsequent authorization requests. A request-flow update can still require a broker restart or session renewal through its changed broker and child payload files. The display-manager/fapolicyd systemd drop-ins and executable canary are also `reboot`: changes to their fail-closed boot ordering or probe contract need a fresh login-manager boundary.

The Wellbeing recovery helper starts at `default.target` independently of the
Shell extension. Lingering or another login can retain its old process across
GNOME logout/login, so session renewal cannot guarantee activation. Changes to
`wellbeingService.js`, its shared `wellbeingLogic.mjs`, the child recovery schema
(including `gschemas.compiled`), its user unit, `default.target.wants` link or
session D-Bus activation file are `reboot` on both package formats. This uses
the existing reboot-required mechanism and preserves recovery without extension
activation. The Shell-only `wellbeingSuppression.js` remains `session-renewal`.
Installed systemd/dconf recovery and native GNOME 50 banner timing remain
unqualified by the host Node and private-bus component regressions.

The compiled `pam_oh_no_parent_control.so` module is `reboot`: it now applies
the kiosk execution boundary to the persistent user manager as well as GDM.
A graphical logout/login can reuse the old manager. Confinement policy,
preparation/integration helpers, native kiosk launchers and their service
drop-ins also require reboot. The `session-limit-check` executable is `none`
because PAM executes it afresh for each authentication. The
`execution-policy-ready` executable is also `none`: it checks enforcement
during fapolicyd startup and exits, leaving no resident helper to replace.
Its replacement is used on the next service start. Logging and sanitized error
reporting changes in these two nonresident helpers do not change enforcement or boot
ordering and must not request a reboot. Reassess activation if a future change
requires an already-completed readiness check to be repeated; changing that
contract is different from replacing the helper's diagnostics.

Existing v1.1 manifests remain valid: changed files use the new package's
classification, while removed files retain their previous requirement. No
package-version exception or saved-data migration is needed.

The uninstall helper is `none`: it is invoked only while removing the package
and cannot affect an installed update. It is therefore intentionally excluded
from the activation digest manifest even though it is shipped in the package.
The maintainer-script removal guard and execution-policy baseline likewise
activate in the install/remove lifecycle (`none`); they add no running service,
session integration, or saved-preference schema change.

The package never clears `/run/reboot-required` or removes package names from `/run/reboot-required.pkgs`: either may have been created by Ubuntu or another package. It adds its own package name when this package's comparison finds the `reboot` level or after package removal.

For that level, `postinst` invokes Ubuntu's
`/usr/share/update-notifier/notify-reboot-required` package hook with this
package's name. The runtime dependencies include `update-notifier` (the desktop
indicator) and `update-notifier-common` (the hook). Ubuntu owns the restart icon,
tooltip, notification timing, and user notification preferences. The package
does not launch a desktop process from the root maintainer script. If the hook
defers marker creation for Livepatch, `postinst` still records the reboot needed
by our PAM/display-manager integration. Configuration retries avoid duplicate
entries and retain the activation comparison if the hook fails.
On Debian-family systems, `make install` locates the built `.deb`, refreshes APT package indexes, and
copies the package to a temporary `/tmp` file readable by APT's `_apt` user.
It runs ordinary `apt install --reinstall <deb>` on that copy and removes it after
APT exits. This supports checkouts under private home directories without
disabling APT's download sandbox. This staging is specific to installation of a
local build: a published PPA installation downloads the package through APT into
APT-managed storage and never reads the developer checkout. The Makefile change
is part of published source packages, while no binary-package payload or
maintainer-script change is applicable to this path-access condition: APT must
open a local `.deb` before it can unpack or run any code from that package. A
manually downloaded published `.deb` passed to APT from a private directory has
the same caller-side constraint; moving or copying it to an APT-readable path is
necessarily done before package installation.
Guarded VM setup invokes the same `make install` entry point using a frozen
Makefile and `INSTALL_PACKAGE=/absolute/path/to/artifact`. This selects an exact
current or previous DEB/RPM without rebuilding it; the installer verifies the
product identity and retains dependency resolution and reinstall behavior.
The frozen Makefile participates in the installed snapshot's recipe identity.
`make uninstalldeb` runs
`apt remove oh-no-parent-control`. The refresh fails if any configured repository
cannot update, so installation does not retry removed dependency versions from
stale indexes.
Both use only the package payload, installed maintainer scripts, and package
manager integration. They must never add checkout-side setup, cleanup, notices,
or success messages. Installation forces reinstallation of the supplied local
package even when its version is already installed, so rebuilding with the same
version replaces the installed payload. Running frontends must be closed and
reopened to load updated code.
APT installation output is deferred until dpkg finishes configuration and
triggers. `preinst` generates the package-owned
`/etc/dpkg/dpkg.cfg.d/99-oh-no-parent-control-notice`, using dpkg's documented
[`post-invoke` hook](https://manpages.debian.org/unstable/dpkg/dpkg.1.en.html#OPTIONS).
APT starts a new dpkg process for configuration after unpacking, so that
process reads the hook even on the first installation. An APT hook shipped
as a conffile would be too late for the already-running APT process; a dpkg
conffile would likewise become available too late during configuration.

After successful configuration, `postinst` calls the packaged
`/usr/libexec/oh-no-parent-control-package-notice --configured`, which queues a
private completion marker in `/run` when a frontend holds the dpkg lock.
The post-invoke hook reads dpkg's public status fields and waits until this
package is installed and no package remains unconfigured, broken, or awaiting
triggers. It consumes the marker and prints the green PASS line, immediately
followed by the kiosk reboot reminder when this package has an outstanding
reboot request. This places both lines after dependency configuration and
triggers for ordinary APT installs, including `make install`. Failed
configuration retries clear stale completion markers; unrelated later
transactions do not repeat a consumed PASS message. Other independently
configured APT hooks can still emit their own output after dpkg returns.

Direct `dpkg --install` may unpack and configure in a single process, which
cannot load its newly generated hook. Without a frontend lock, `postinst`
therefore retains immediate PASS/reboot output. Removal, purge, and aborted
installation remove the generated hook only if its contents still match;
administrator replacements are preserved. The inline hook checks for the
helper before calling it, so removal of the executable payload is harmless.
The notice helper and generated dpkg configuration activate on invocation
(`none`), are excluded from activation digests, and introduce no saved-data
migration. All of this behavior ships in the `.deb`.

This follows [Ubuntu's package reboot-notification guidance](https://discourse.ubuntu.com/t/ubuntu-deb-package-maintainer-scripts-hooks-triggers-tips-tricks/36174).
The notification wiring activates during package configuration (`none`); it
does not itself change the reboot classifications or saved application data.

The broker remains a static, D-Bus-activated unit. Migration stops it even for an
unchanged reinstall, so successful configuration normally requests a broker start;
`process-restart` and `session-renewal` instead request a restart to reassert
policy if a client already activated it. The maintainer script consults
`policy-rc.d` before invoking systemd directly, because `deb-systemd-invoke`
skips inactive static units. A policy denial defers activation; a policy error
or service startup failure fails configuration. Activation comparison markers
are retained on failure for a configuration retry. Debhelper's automatic starts
and upgrade restarts are disabled to avoid a second activation attempt.
These maintainer-script changes activate during package configuration (`none`);
they introduce no boot integration or saved-data migration.

The exception is activation of Ubuntu's newly enabled child file-trust backend
while fapolicyd is running. Configuration succeeds, requests a reboot, and defers
the broker under a volatile guard; reboot loads the backend and verifies the
exact shipped trust records before graphical login. The package handles
same-boot retries and earlier failed configurations through an owned activation
receipt. See [trust activation](SystemDesign/Lifecycle.md#startup-sign-in-and-update-lifecycle).
The additional fapolicyd startup check ships in its existing drop-in and is
classified `reboot`; it introduces no preference-schema migration.

The Fedora-only `oh-no-parent-control-execution-policy-ready.service` is also
`reboot`: it owns the same fail-closed display-manager startup boundary without
adding an `ExecStartPost` command to the Fedora fapolicyd unit.
Its early canary rule template, `00-oh-no-parent-control-canary.rules`, also
uses `reboot` because it defines the boot readiness contract.

### Maintaining classifications

The padded kiosk account icon (`kiosk_account_icon.png`) activates during
package configuration (`none`). Provisioning points fresh accounts at this
packaged file and preserves retained account icon metadata. Its 128×128
transparent canvas contains centered artwork 102 pixels wide (about 80% fill),
leaving about 6.5 pixels per side in a 64-pixel login avatar. GDM supplies the
circular container; the artwork's transparent margins keep it inside that crop.
It introduces no saved-data migration or session payload change.

Regenerate it from the full-resolution launcher artwork, preserving proportions:

```sh
convert 'data/app_logo_gnome_launcher.png' -trim +repage -filter Lanczos -resize '102x102' -gravity center -background none -extent '128x128' -strip 'data/kiosk_account_icon.png'
```

Removal changes PAM and login-manager integration too. `postrm remove` records
the Ubuntu reboot requirement. The packaged
`/etc/apt/apt.conf.d/99zz-oh-no-parent-control-reboot-notice` uses APT's
[documented `DPkg::Post-Invoke` hook](https://manpages.debian.org/unstable/apt/apt.conf.5.en.html)
to print a removal-specific terminal notice after dpkg and its triggers.
It activates on the next APT invocation (`none`), is excluded from activation
digests, requires no data migration,
and is shared by ordinary APT removal and `make uninstalldeb`.
The command is inline so removal of the executable payload cannot break it.
The conffile remains after ordinary remove, reminding on later transactions
until reboot clears the request or purge removes the hook. Direct dpkg
removal uses Ubuntu's reboot markers without this APT terminal notice.
`postrm` uses the update-notifier hook if present, with a direct marker fallback when
the dependency is missing, fails, or defers notification. Retry does not duplicate
the package entry. A later `postrm purge` does not invent another reboot request;
APT purge of an installed package already runs the removal phase first.

The retired GDM hook template at `usr/share/oh-no-parent-control/gdm-presession` keeps its previous
`reboot` classification for comparisons with older packages. The generated fallback rule's template at
`usr/share/oh-no-parent-control/99-oh-no-parent-control-allow.rules` remains
`process-restart`. The Polkit rule moved to `usr/share/polkit-1/rules.d` remains
`none`. Ownership records, PAM baseline capture, cleanup guards, and the removal
notice activate in the package lifecycle (`none`). They do not change any saved
preference schema and need no data migration. These packaging changes target
clean installations; they do not adopt untracked installations or accounts.

The native admission gate and witness (`oh-no-parent-control-execution-probe-gate`
and `oh-no-parent-control-execution-probe-witness` under `/usr/libexec`) are
`process-restart`, together with the probe Python adapters and broker runtime
directory declaration. They do not change the boot canary or display-manager
ordering. Their [qualification limits](SystemDesign/Applications.md#pre-exec-admission-for-a-causal-witness)
remain separate from this activation classification.

The `onpc-execution-probe-.service.d/oh-no-parent-control-timeout.conf` system
drop-in supplies the four-second queued-job timeout shared by native probes and
the fixed boot canary. It is `reboot`, because it changes that boot probe's
execution bounds. The production install map includes its final-byte digest;
`test_packaged_probe_dropin_bounds_queued_jobs` and
`test_probe_queue_timeout_add_change_remove_uses_boot_boundary` cover delivery
and activation changes, including removal.

`activation_for()` in `packaging/package_activation.py` is the complete, reviewed mapping from installed path to activation level. `ACTIVATION_MANIFEST_PATHS` in the `Makefile` selects the corresponding installed files for hashing. When adding, moving, or removing a packaged integration file, update both and add a focused unit test in `tests/unit/test_package_activation.py`. Classify by the installed path, not its source directory.

For a normal UI or broker update, do not assign `reboot` merely for caution: the manifest comparison must be able to avoid a reboot prompt. New PAM stack configuration, GDM, or pre-session integration must be classified as `reboot` before it ships. Distinguish those integration changes from replacing a module or short-lived helper that already has a supported activation boundary.

Saved-data migration happens before this activation comparison and has its own retry and failure contract. The migration runner is therefore classified `none`: `postinst` invokes it unconditionally rather than as a later activation action. See [Data migration](SystemDesign/Data-Migration.md#package-lifecycle).
