"""Category dispatch, with no caller-selected commands, makefiles or interpreters."""

from dataclasses import dataclass
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import test_launcher as host
import test_activity


@dataclass(frozen=True)
class SubcategorySpec:
    name: str
    vm_tags: str | None = None


@dataclass(frozen=True)
class CategorySpec:
    description: str
    leaf: bool = True
    implemented: bool = True
    scope: str = 'host'
    vm_tags: str | None = None
    subcategories: tuple[SubcategorySpec, ...] = ()

    def __post_init__(self):
        if self.scope not in ('host', 'vm'):
            raise ValueError('test category scope must be host or vm')
        names = [child.name for child in self.subcategories]
        if len(names) != len(set(names)):
            raise ValueError('duplicate test subcategory')
        for value in (self.vm_tags, *(child.vm_tags for child in self.subcategories), *names):
            if value is not None and (not isinstance(value, str)
                    or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', value)):
                raise ValueError('invalid test routing token')


# Register readiness and coverage ownership beside the public command. New
# implemented leaves automatically join both all and fix-tests; aliases,
# diagnostics and pending commands never become extra test coverage.
CATEGORIES = {
    'unit': CategorySpec('selected unit, property, contract and harness tests in balanced module batches'),
    'component': CategorySpec('private-D-Bus pytest; quoted test_*.py patterns'),
    'ui': CategorySpec('selected GTK and nested-Shell tests in qualified UI buckets; no other host suites'),
    'child-node': CategorySpec('tests/child/**/*.test.mjs or *.test.js'),
    'child-gjs': CategorySpec('tests/child/**/*_test.js'),
    'static': CategorySpec('shell, gjs, or all (default)'),
    'backend': CategorySpec('read-only graphical backend package/API prerequisite check'),
    'source': CategorySpec('established syntax, traceability and source guards'),
    'publish': CategorySpec('independent DEB and RPM publishing checks with resource-aware parallel scheduling; no publication', leaf=False),
    'publish-deb': CategorySpec('local DEB source integrity, clean sbuild and Lintian; no publication'),
    'publish-rpm': CategorySpec('local COPR recipe, clean Fedora RPM build, lint and dependencies; no publication'),
    'fixture-runtime': CategorySpec('all established fixture runtime pytest cases'),
    'traceability': CategorySpec('stage (default) or final requirement checks', leaf=False),
    'coverage': CategorySpec('unit and private-D-Bus Python coverage in a new private directory', leaf=False),
    'check': CategorySpec('the current make check aggregate', leaf=False),
    'component-all': CategorySpec('the current make check-component aggregate', leaf=False),
    'fixtures': CategorySpec('build, verify PATH; native-runtime also supports prepare; --kind native-runtime --target ubuntu|fedora; recover TRANSACTION retries exact interrupted producer cleanup', leaf=False),
    'artifacts': CategorySpec('two fresh package/fixture builds and reproducibility; build, prepare (verified reuse), verify PATH, compare FIRST SECOND'),
    'graphical-worker': CategorySpec('contained host graphical-worker transfer, exit and interruption checks; no VM'),
    'package-notice': CategorySpec('host-native APT/dpkg notice lifecycle in private chroots; Ubuntu/Debian hosts only'),
    'system': CategorySpec('installed lifecycle, security and registered standalone checks; separate 287/288/320 upgrades by default; --id N[,N...] or --area/--test focuses selection; optional --artifacts; --previous-artifacts, --list', scope='vm'),
    'e2e': CategorySpec('all runnable E2E cases by default; --subcategory NAME; --id N[,N...] selects exact coverage IDs; --list; optional --artifacts (otherwise built automatically)', scope='vm',
                        subcategories=(SubcategorySpec('general', vm_tags='general'),
                                       SubcategorySpec('e2e-heavy', vm_tags='heavy'))),
    'fast': CategorySpec('reserved for the make test-fast target', leaf=False, implemented=False, scope='vm'),
    'all': CategorySpec('complete established regression (default with no arguments); metadata-only VM backing verification; --continue-on-errors disables stop on first error', leaf=False),
    'all-verify': CategorySpec('compatibility alias for all; metadata-only VM verification; --continue-on-errors disables stop on first error', leaf=False),
    'host': CategorySpec('all host tests, publishing and two reproducibility builds; no VM; host + vm = all', leaf=False),
    'vm': CategorySpec('all VM tests: system and e2e; no host suites; host + vm = all', leaf=False, scope='vm'),
    'host-builds': CategorySpec('compatibility alias for host; optional --serial-builds for scheduling comparison', leaf=False),
}

AGGREGATES = ('all', 'all-verify', 'host', 'host-builds', 'vm')
PUBLISH_CATEGORIES = ('publish-deb', 'publish-rpm')
PHASES = ('host', 'system', 'e2e')
COMPLETE = (*PHASES, 'vm')
HELP_ARGV = (['--help'], ['-h'])
INSPECTION_FLAGS = ('--help', '-h', '--list', '--collect-only')


def subcategory_aliases(inventory=None):
    """Public shorthand names derive from the owning category's metadata."""
    children = ({name: spec.get('subcategories', {}) for name, spec in inventory.items()}
                if inventory is not None else
                {name: [child.name for child in spec.subcategories]
                 for name, spec in CATEGORIES.items()})
    return {(child if child.startswith(name + '-') else name + '-' + child): (name, child)
            for name, names in children.items() for child in names}


def expand_subcategory(argv):
    alias = subcategory_aliases().get(argv[0]) if argv else None
    return [alias[0], '--subcategory', alias[1], *argv[1:]] if alias else list(argv)

# Final ordered smoke dispatches deriving from KioskEntryQualification. Keep
# this finite: a new wrapper or a product-free branch gains no fixture grant.
# The composition regression independently resolves inheritance and overrides.
INSTALLED_E2E_FIXTURE_SELECTORS = frozenset({'check_fixture_e2e_installed'} | {
    'check_e2e_' + suffix for suffix in '''
    access_choices accessibility_input_trace active_grant_disable allowance allowance_boundaries allowance_presets
    app_activity app_restart app_row_observations approval_flow attachment_items attachment_preview
    attachments auth_prompt auth_result basic_locale_auth baseline_app_effects baseline_auth_pause baseline_journey
    catalogue catalogue_search challenges child_isolation child_saved_work repeated_saved_work chinese_native_auth choices_overlay_to_kiosk confinement_usability
    compose_observation_around_one_caller_input countdown countdown_minutes countdown_ticks countdown_session_availability cross_surface
    compose_approval_and_return_to_the_child
    compose_a_named_app_rule_set
    prepare_a_daily_balance_that_outlasts_a_soft_exception
    custom_save_trace desktop_keyring desktop_session diagnostic_export document_open
    edit_and_save_an_open_synthetic_document eligible_kiosk_fixtures feedback_block_semantics
    feedback_collection feedback_formats feedback_length feedback_link_semantics feedback_privacy
    feedback_read feedback_rejection feedback_reset feedback_states file_chooser files format
    fresh_child_allowed fresh_desktop fullscreen_request game_fixture game_activity game game_fullscreen game_permission riley_game_permission retained_game_denial gdm_navigation gdm_recipient grant_only_profile jordan_daily_access suspend
    give_repeated_public_operations_distinct_stages independent_network_management kiosk_approval
    kiosk_admission_contention kiosk_approved_flow kiosk_configuration_recovery kiosk_eligible_choices kiosk_entry kiosk_feedback_confinement kiosk_fixtures unexpected_product_report
    kiosk_fresh_return kiosk_approval_return kiosk_identity_helper kiosk_language kiosk_language_restoration kiosk_lease_variation kiosk_multiple kiosk_no_child kiosk_notification_wellbeing kiosk_optional_artwork
    kiosk_preferences_confinement kiosk_rejection kiosk_reminder_binding kiosk_routing_variation kiosk_service_recovery kiosk_service_route kiosk_service_variation kiosk_valid_duration kiosk_whats_new
    license_viewer locale_discovery_auth lock_recipient lock_surface lock_during_pending_overlay_approval match_editor match_save_cancel mate_prompt
    switch_user_during_pending_overlay_approval
    sign_out_during_pending_overlay_approval
    close_the_overlay_during_pending_approval
    close_the_station_during_pending_approval
    named_child_custom_saves native_app native_desktop_new_window native_desktop_usable native_files_usable native_file_routes native_denial native_space_path qualify_native_fixtures_with_spaces_and_commas native_fixtures snap_fixtures flatpak_fixtures flatpak flatpak_command_usable flatpak_retained_work flatpak_grid snap_command_usable snap_grid native_grid_usable natural_expiry shared_target_launchers
    native_desktop_route observe_native_policy_denial_and_existing_window_closure
    qualify_versioned_appimage_pattern_assets
    open_a_customer_document_or_archive operate_public_connectivity_controls
    operate_the_countdown_context_menu overlay_approval overlay_approved_exit overlay_browser_links
    overlay_choices overlay_language overlay_license overlay_prompt overlay_rejection panel_language_refresh
    overlay_reminder_editing overlay_translated_approval overlay_valid_choices parent_dialog_language parent_hebrew_policy
    parent_language parent_language_isolation parent_privacy parent_rtl parent_save parent_save_trace
    parent_search_launch parent_support parent_website policy policy_legend public_desktop_selection
    read_an_expanded_time_explanation read_overlay_about_and_links read_parent_information_links
    read_restricted_station_about reminder_child_station_binding reminder_fullscreen_preference request_choices request_duration
    request_exit request_flow request_preset_controls retained_app_visits retained_entry retained_parent retained_unlock
    manage_from_the_second_parent_s_own_window
    retained_unlock_success review_a_rejected_parent_rule_s_report revocation revoke_cancel
    riley_native_grid saved_time_controls set_an_allowance_for_a_named_child set_fresh_thirty_minute_allowance
    desktop_sign_in console_sign_in
    set_jordan_thirty_minute_allowance shell_panel shell_search shell_search_results station_shortcuts terminal_provider
    text time_explanation time_profiles_daily time_profiles_grant time_profiles_dominant toggle trace trace_stable_state unlock
    wait_a_bounded_real_interval_under_the_attempt_guard window_switch
    natural_reminder_observation fullscreen_reminder_visibility
    '''.split()})

# Asset-bearing product-free smoke boundaries; GDM-only intentionally selects
# no runtime input. Keep this separate from installed snapshot consumers.
PRODUCT_FREE_E2E_FIXTURE_SELECTORS = frozenset({'check_fixture_e2e_product_free'} | {
    'check_e2e_' + suffix for suffix in '''
    product_free_entry upgrade_assets chinese_language_assets desktop_language
    package_authority package_command customer_reboot restart_notice
    unrelated_reboot_request package_upgrade update_no_action activation_process activation_session activation_reboot chinese_kiosk_lifecycle chinese_current_install
    '''.split()})


def suite_inventory(categories=(), *, inventory=None):
    """The exact, ordered granular partition consumed by all and fix-tests.

    Arguments are explicit. The shared UI launcher enforces its host-only
    marker boundary for aggregate, focused and direct execution.

    Composite selections expand to implemented leaves in inventory order. An
    already discovered inventory may be supplied by reconnectable consumers;
    its explicit argument arrays remain authoritative.
"""
    if inventory is None:
        from regression_ui import HOST_ARGS
        leaves = {kind: spec for kind, spec in CATEGORIES.items() if spec.leaf and spec.implemented}
        import platform
        if platform.freedesktop_os_release()['ID'] not in ('ubuntu', 'debian'):
            leaves.pop('package-notice', None)
        order = [*(kind for kind in ('unit', 'ui') if kind in leaves),
                 *(kind for kind in leaves if kind not in ('unit', 'ui', 'system', 'e2e')),
                 *(kind for kind in ('system', 'e2e') if kind in leaves)]
        inventory = {kind: {'description': leaves[kind].description,
                            'scope': leaves[kind].scope,
                            **({'vm_tags': leaves[kind].vm_tags} if leaves[kind].vm_tags is not None else {}),
                            **({'subcategories': {child.name: {
                                **({'vm_tags': child.vm_tags} if child.vm_tags is not None else {})}
                                for child in leaves[kind].subcategories}} if leaves[kind].subcategories else {}),
                            'args': list(HOST_ARGS) if kind == 'ui' else []}
                     for kind in order}
    if not categories:
        return inventory
    selected = set()
    narrowed = {}
    aliases = subcategory_aliases(inventory)
    for category in categories:
        if category in ('all', 'all-verify'):
            selected.update(inventory)
        elif category in ('host', 'host-builds'):
            selected.update(name for name, spec in inventory.items() if inventory_scope(name, spec) == 'host')
        elif category == 'vm':
            selected.update(name for name, spec in inventory.items() if inventory_scope(name, spec) == 'vm')
        elif category in inventory:
            selected.add(category)
        elif category == 'publish':
            selected.update(name for name in PUBLISH_CATEGORIES if name in inventory)
        elif category in aliases:
            name, child = aliases[category]
            narrowed.setdefault(name, set()).add(child)
        else:
            raise ValueError(f'unknown or unsupported inventory category: {category}')
    if not selected and not narrowed:
        raise ValueError('no categories selected')
    result = {}
    for name, spec in inventory.items():
        if name in selected:
            result[name] = spec
        elif name in narrowed:
            children = narrowed[name]
            if children == set(spec['subcategories']):
                result[name] = spec
            elif len(children) == 1:
                result[name] = dict(spec, args=[*spec['args'], '--subcategory', next(iter(children))])
            else:
                raise ValueError(f'combine subcategories by selecting their parent: {name}')
    return result


def inventory_scope(name, spec):
    """Return the scope declared by the current runner inventory."""
    scope = spec['scope']
    if scope not in ('host', 'vm'):
        raise ValueError('test inventory scope must be host or vm')
    return scope


def system_check_selection(args):
    """Return a named installed check, independently of coordinator options."""
    return next((argument.removesuffix('.py') for argument in args
                 if re.fullmatch(r'check_[a-z][a-z0-9_]*(?:\.py)?', argument)), None)


def execution_selections(root, selections):
    """Expand complete leaves and prepare inputs for upgrade cases chosen by ID.

    Other focused routes retain their original guards.
    """
    result = []
    for kind, args in selections:
        focused = args[1].split(',') if kind == 'system' and len(args) == 2 and args[0] == '--id' else None
        if kind != 'system' or (args and focused is None):
            result.append((kind, list(args)))
            continue
        import runpy
        from upgrade_history import FROM_OPTION
        registry = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                                      'tests/integration/system_case_ids.py'))
        upgrades = {str(identifier): source for identifier, source in registry['UPGRADE_HISTORIES'].items()}
        if focused is None:
            result.append((kind, []))
        elif current := [identifier for identifier in focused if identifier not in upgrades]:
            result.append((kind, ['--id', ','.join(current)]))
        result.extend((kind, ['--id', identifier, '--upgrade-inputs', *([FROM_OPTION + source] if source else [])])
                      for identifier, source in upgrades.items() if focused is None or identifier in focused)
        if focused is None:
            listing = runpy.run_path(str(root / 'tests/integration/system_checks.py'))
            names = listing['runnable'](root / 'tests/integration')
            if not names:
                raise ValueError('system inventory contains no registered checks')
            result.extend((kind, [name]) for name in names)
    return result


def repair_inventory(root, requested, *, inventory=None):
    """Expand repair selections using the runner's categories and parser."""
    requested = [arg for arg in requested if arg != '--reverse']
    inventory = suite_inventory(inventory=inventory)
    if not requested:
        return inventory
    if len(requested) == 1 or requested[0] in AGGREGATES:
        return suite_inventory(requested, inventory=inventory)
    try:
        groups = selections(root, requested)
    except ValueError as error:
        try:
            return suite_inventory(requested, inventory=inventory)
        except ValueError:
            raise error
    if not any(options for _, options in groups) and any(arg.startswith('-') for arg in requested):
        raise ValueError('runner coordinator options cannot select a repair run')
    selected = {}
    for category, options in groups:
        expanded = suite_inventory([category], inventory=inventory)
        if options and category not in inventory:
            raise ValueError('aggregate repair selections do not accept options')
        if any(option in INSPECTION_FLAGS for option in options):
            raise ValueError('inspection options cannot select a repair run')
        for name, spec in expanded.items():
            value = dict(spec, args=list(options)) if options else spec
            if name in selected and selected[name] != value:
                raise ValueError(f'conflicting repair selections for {name}')
            selected[name] = value
    return {name: selected[name] for name in inventory if name in selected}


def repair_host_only_request(root, requested):
    """Repair selections use the current runner's declared scopes."""
    if host_only_request(requested):
        return True
    try:
        return all(inventory_scope(name, spec) == 'host'
                   for name, spec in repair_inventory(root, requested).items())
    except ValueError:
        # Invalid VM requests still select their VM before argument validation.
        return False


def category_arguments(argv):
    return [arg for arg in argv if arg not in (
        '--record', '--reverse', '--keep-failed-vm', '--resume', '--resume-case-only',
        '--resume-area-only') and not arg.startswith('--resume-case=')]


def execution_arguments(argv):
    """The leading coordinator option does not alter category arguments."""
    resume = '--resume' in argv
    only = '--resume-case-only' in argv
    area = '--resume-area-only' in argv
    if only and area:
        raise ValueError('--resume-case-only conflicts with --resume-area-only')
    replay = [arg.partition('=')[2] for arg in argv if arg.startswith('--resume-case=')]
    if (only or area) and not replay:
        raise ValueError(('--resume-area-only' if area else '--resume-case-only') +
                         ' requires --resume-case')
    if replay:
        from regression_events import completed_cases
        if not resume or len(replay) != 1:
            raise ValueError('--resume-case requires --resume and one case')
        completed_cases(json.dumps(replay))
    argv = category_arguments(argv)
    if not argv:
        argv = ['all']
    stop = argv[:1] == ['--stop-on-error']
    args = argv[1:] if stop else argv
    if stop and (not args or '--continue-on-errors' in args):
        raise ValueError('--stop-on-error requires categories and conflicts with --continue-on-errors')
    return args, stop


def vm_artifact_request(args):
    request = category_arguments(args)
    if request[:1] == ['--stop-on-error']:
        request = request[1:]
    return request[:3] == ['artifacts', 'prepare', '--for-vm']


def vm_request(argv):
    from vm_selection import vm_config, execution_selection, extract_execution, selected
    args, selector = vm_config.extract_selector(argv)
    vm_artifacts = vm_artifact_request(args)
    if vm_artifacts and not is_inspection(args) and selector is None:
        raise ValueError('VM artifact preparation requires one explicit --vm NAME')
    if not is_inspection(args) and args != ['--stop'] and not host_only_request(args):
        _, vms = execution_selection(selector)
        if vm_artifacts:
            if len(vms) != 1:
                raise ValueError('VM artifact preparation requires one explicit --vm NAME')
            from vm_selection import BATCH
            os.environ.pop(BATCH, None)
        if len(vms) > 1 and any(value == '--native-artifacts' or value.startswith('--native-artifacts=')
                                 for value in args):
            raise ValueError('explicit native artifacts require a single VM; use --native-inputs for a queue')
    elif selector is not None:
        extract_execution(argv)
    return args, selected() if selector is not None else None


def usage():
    """Human-readable launcher help. ``--list`` remains the JSON inventory."""
    width = max(map(len, CATEGORIES))
    inventory = suite_inventory()
    listing = '\n'.join(f'  {name:<{width}}  {CATEGORIES[name].description}' for name in inventory)
    helpers = '\n'.join(f'  {name:<{width}}  {spec.description}'
                        for name, spec in CATEGORIES.items() if name not in inventory)
    return f'''Usage: tools/run-tests [--vm NAME] [--keep-failed-vm] [--resume | --reset] [--reverse] [--record] [--watch-ssh on|off] [--watch-view on|off] [--stop-on-error] [category [args ...]] ...
       tools/run-tests --help
       tools/run-tests --list
       tools/run-tests [--vm NAME] --status
       tools/run-tests [--vm NAME] --release
       tools/run-tests --stop
       tools/run-tests --reload

With no categories, submit the all aggregate. If this launcher scope is busy
or already has waiting jobs, the command returns a queue ticket. Otherwise it
starts the controller and prints the run directory.
Select a configured VM pool without --vm. Use the original --vm NAME for
controls targeting a narrowed run. Help, listing and collection are immediate.
--status shows live progress, including background VM cases and steps, without
starting or joining a test. With --vm it also reports the last finished run.
--keep-failed-vm lets you debug the first live system or E2E failure yourself.
The owner pauses before restore. No repair agent starts. Check --status, probe
with tools/test-vm --vm NAME exec -- COMMAND and try the fix on that guest.
--release with the original VM selection waits for owned cleanup. Rerun the
test cleanly for acceptance. Specify --keep-failed-vm again on resume.
--reverse reverses cases within each category (JS: file order). Pytest and JS
files run serially. VM workers use reverse inventory order and retain lifecycle
prerequisites. Category/preparation order is unchanged. Bare --resume restores it.
Bare --resume restores the previous selection and options. Explicit selections
use current arguments and inventory, retaining readable completed case results.
Recording is off by default; --record enables VM watch video for this invocation.
Specify --record again on resume to keep recording.
Watch collection is off by default for new runs. --watch-ssh on|off controls
Watch VM command output and transfer; --watch-view on|off controls screen
capture and transfer. Case details and step updates remain visible in Watch.
ONPC: Watch can change either setting live.
Controller reload preserves omitted settings. --record requires both on;
neither can be disabled during a recording-enabled run.
Failed, interrupted and incomplete cases remain pending. Without --resume, a new
execution resets progress. Required preparation and lifecycle prerequisites still run.
--reset stops both test and repair launchers in this checkout, waits for owned
cleanup, recovers recorded resources and clears saved progress before starting
fresh. Source edits and historical logs are preserved. Conflicts with --resume,
--stop and --reload; inspection performs no reset.
--stop (also --kill) requests cooperative cancellation and returns immediately;
cleanup output stays in the run directory.
--reload requests a controller refresh at safe boundaries and returns immediately;
when idle, the flag is ignored and the request follows the normal queue rules.
VM categories read config/environment.json and select VMs with enabled equal to
the string "true" on online hosts, using each host's max_compute_unit limit. Queue
selectors skip offline VMs/hosts; direct maintenance refuses them. Each family
has one case queue: idle VMs atomically pull its next work, so every selected
case runs once per family. One VM uses the same queue as multiple workers.
--vm accepts VM names/IDs, inclusive VM ID ranges (e.g. 301-303), family names/IDs,
comma-separated mixtures, all-enabled, or all. Matching is case-insensitive.
Ranges select registered IDs within the bounds and allow gaps. Families expand
to their eligible VMs. Overlapping entries select each VM once.
Every selection skips offline VMs/hosts. Each VM group filters the original --vm
pool by its vm_tags. Ready VMs take eligible work longest first across selected
groups using each case's latest completed timing from this checkout. Equal timings
and cases without history follow inventory order, with untimed work after timed
work. Each attempt reserves compute through its own cleanup. Effective VM tags
follow parent_config inheritance and per-VM overrides.
Missing category tags default to general; subcategory tags override their parent.
E2E has --subcategory general (vm_tags general) and e2e-heavy (vm_tags heavy).
E2E also runs selected cases 22 and 30 in GNOME Classic on families prepared for it.
Both launchers also accept e2e-general and e2e-heavy as category names.
Combining a parent category with its subcategory selects the complete parent once.
Lunar and Minecraft cases, --qualify-lunar-profile, --qualify-lunar-launch-quit, --qualify-lunar-autostart, --qualify-lunar-denial, --qualify-lunar-login-denial, --qualify-minecraft-entry-exit and --qualify-minecraft-access belong to e2e-heavy.
--qualify-lunar-tray is an alias for --qualify-lunar-launch-quit.
VM owning_branch restrictions always apply: empty or omitted owning_branch allows any branch;
otherwise only the exact current Git branch can check out that VM.
Each invocation resolves IDs
from the current file; changing IDs needs no tool refresh or baseline replacement.
Host-only tests and declaration listing need no VM.

Inspection
  --help, -h   this usage, including how all breaks down into pieces
  --list       ordered JSON granular inventory: descriptions and explicit args
               Iterating these selections covers exactly all, without aliases.
  --stop-on-error  leading option: cancel selected work at the first reported
                   failure, preserving parallel scheduling and owned cleanup

Complete categories (combine in any order; host runs before VM work)
  host         all host/dev-machine work, including publishing, two package
               builds and reproducibility; no VM. The executing host's
               host_test_concurrency sets the branch limit (default 4).
  system       installed-system VM tests
  e2e          ready GUI-driven VM scenarios
  vm           all VM work: system + e2e; no host suites

  all = host + vm
  vm = system + e2e

  tools/run-tests host
  tools/run-tests vm --vm NAME
  tools/run-tests host vm --vm NAME           (same as all)
  tools/run-tests system e2e --vm NAME
  tools/run-tests e2e --vm NAME
  tools/run-tests host system --vm NAME
  tools/run-tests host system e2e --vm NAME    (same as all)

  tools/run-tests publish                     independent DEB/RPM jobs; parallel when resources allow
  tools/run-tests publish-deb                 DEB prerequisites and results only
  tools/run-tests publish-rpm                 RPM prerequisites and results only

  Each VM retains its report; configured queues retain a combined result summary.
  --record opts VM execution into recording the shared watch layout, including all
  active VMs in this runner's queue and their SSH output, with or without ONPC: Watch open.
  Latest category-ID-VMs.webm files live in output/test-runs/recordings/.
  VM names follow numeric config IDs; no timestamp, age or size rotation.
  system --id N[,N...] selects persistent IDs shown by system --list.
  Bare system runs 287 and 288 for each eligible source release on each VM family,
  and 320 from v2.0. Families whose minimum version is newer skip that source.
  system --list includes the registered standalone installed checks.
  system CHECK selects a named standalone check or engineering qualification.
  E2E building blocks are not standalone registrations. A focused qualification
  basename keeps its existing guarded launch and input preparation route.
  Narrowed combined categories share one report and reuse host's package artifacts.
  Without host, VM categories prepare verified package inputs (reuse or build).
  Focused system --area AREA --test CASE also prepares inputs per VM when
  --artifacts is omitted. Each family must declare package_format (deb or rpm) in
  config/environment.json; there is no default. Host compute capacity still applies.
  Separate host and vm runs may execute in parallel, with independent locks,
  sessions and cancellation. Combined host/VM runs reserve both scopes.

Aggregate aliases (no suite selectors)
  all          complete established regression; default with no arguments;
               metadata-only VM backing verification
  all-verify   compatibility alias for all; metadata-only VM verification
  host-builds  compatibility alias for host
  --continue-on-errors   continue independent tests after failures
  --serial-builds        host-builds only: publish/builds after the host join

  Host includes unit (including cleanup regressions), component, ui,
  fixture-runtime, source/traceability, static, child-node, child-gjs,
  backend, graphical-worker, package-notice on Ubuntu/Debian hosts, publish,
  package builds A/B and their comparison.
  All VM operations use metadata-only verification; image contents are never
  scanned. Focused system/e2e options remain available.
  The granular inventory supplies both host's suites and every fix-tests round.
  Bare artifacts runs two builds and their reproducibility comparison.
  artifacts prepare reuses matching verified inputs or builds on a miss.
  artifacts prepare --for-vm --vm NAME selects RPM/DEB from the verified baseline.
  Add --upgrade-inputs to build the newest eligible release and main in one retained bundle.
  Use --upgrade-from=vX.Y to prepare a specific supported source release.
  artifacts prepare --for-vm --no-action-inputs prepares the named metadata-only
  upgrade pair without starting the customer journey.
  artifacts prepare --no-action-inputs --package-format deb|rpm builds the same
  finite pair for packaging diagnosis without checking or starting a VM.
  artifacts prepare --saved-grant-schema1-inputs --package-format deb|rpm builds
  the pinned saved-grant schema 1 and current packages without a VM probe.
  Add --build-target NAME (for example fedora45) for a target on another host.
  artifacts prepare --for-vm --native-inputs prepares the reviewed native dependency
  pair in retained storage; it does not install packages or qualify the live history.
  artifacts prepare --native-inputs --package-format deb|rpm prepares that finite
  pair without a VM probe; installed-baseline compatibility still needs preflight.
  system --upgrade-inputs prepares verified release-to-main inputs per attempt
  and supplies --artifacts/--previous-artifacts to the installed runner.
  System upgrade testing requires each family's min_product_version. It skips
  families whose minimum is above main. Automatic selection also skips a family
  when main is already at its minimum.
  Use --upgrade-from=vX.Y to focus the run on one supported source release.
  It requires the VM's declared format to match its verified baseline; no format defaults.
  Explicit artifact paths cannot be combined with system --upgrade-inputs.
  system --native-inputs prepares current product and finite native dependency
  inputs independently per VM, then supplies --artifacts/--native-artifacts.
  It cannot be combined with --upgrade-inputs or explicit artifact paths.
  Add --output PATH to prepare a new named input without replacing existing data.
  artifacts build --output '/REPO/output/test-runs/host/allocations/onpc-NAME'
  builds into a new named directory
  for fixed installed-check consumers; existing paths are never overwritten.
  Pending E2E variants remain excluded.

UI-only validation (same UI buckets and resource limits as host)
  tools/run-tests ui --timeout 1800s
  tools/run-tests ui 'tests/ui/test_request*.py' -q

  Runs only selected UI tests; serial owned cleanup precedes parallel work.
  Cleanup never launches regression tests or package builds.
  Compatible UI buckets use the configured host branch limit. Unknown modules stay exclusive.
  File/case selectors, -k, -m and --ignore retain the exact selected inventory.
  Default execution timeout is 1800s per bucket; explicit --timeout is preserved.
  -x/--exitfirst or positive --maxfail keeps one serial UI invocation.
  Category groups stay ordered; parallelism occurs within the UI category.
  The UI category is host-only and always excludes VM-dependent live_e2e checks.

Unit-only validation (same unit buckets and resource limits as host)
  tools/run-tests unit
  tools/run-tests unit 'tests/unit/test_test_launchers.py' --timeout 180s
  tools/run-tests unit 'tests/unit/test_regression*.py' -q

  Balances selected modules across the configured host branches; fixtures stay together.
  Unknown modules stay exclusive; reviewed fixture builds use artifact limits.
  Preserves exact file/case selectors, -k, -m and scoped ignores.
  Adds no other suites, package stages, or cleanup prerequisite inventory.
  -x/--exitfirst or positive --maxfail keeps one serial unit invocation.
  Direct tools/run-unit-tests remains serial for narrow iteration/diagnosis.

  Unit, component and UI accept --timeout DURATION before or after test paths,
  including --timeout=DURATION. The runner owns this positive, finite worker
  deadline (s/m/h/d suffixes); it is not a pytest plugin option. Parallel
  selections apply it separately to collection and each scheduled worker.
  Unit/component have no deadline by default. Direct UI defaults to 60s;
  scheduled UI buckets default to 1800s. Explicit limits replace those defaults.

Granular categories (all's partition)
{listing}

Helper commands (composites, focused checks and diagnostic operations)
{helpers}'''


def phase_arguments(argv):
    """Recognize complete phases without consuming focused category options."""
    if not argv or argv[0] not in COMPLETE or any(
            arg not in (*COMPLETE, '--continue-on-errors') for arg in argv):
        return None
    if len(argv) != len(set(argv)):
        raise ValueError('categories and flags must not be repeated')
    phases = tuple(kind for kind in PHASES if kind in argv or (kind != 'host' and 'vm' in argv))
    options = {'phases': phases}
    if '--continue-on-errors' in argv:
        options['continue_on_errors'] = True
    return options


def selections(root, argv):
    groups = _selections(root, argv)
    # A complete parent includes every narrower selection of the same leaf.
    complete = {kind for kind, args in groups if not args and CATEGORIES[kind].subcategories} if not any(
        option in INSPECTION_FLAGS for _, args in groups for option in args) else set()
    result = []
    lunar_flags = ('--qualify-lunar-launch-quit', '--qualify-lunar-tray')
    for kind, args in groups:
        if kind in complete:
            args = []
        if kind == 'e2e' and lunar_flags[1] in args:
            first = next(index for index, option in enumerate(args) if option in lunar_flags)
            args = [option for option in args if option not in lunar_flags]
            args.insert(first, lunar_flags[0])
        if (kind, args) not in result:
            result.append((kind, args))
    return result


def _selections(root, argv):
    """Split validated category/argument groups without consuming option values.

    Prefer a valid single selection (notably ``static all`` and ``unit -k
    component``). Only split at another category when the complete group is
    invalid, and validate every group before starting any work.
    """
    from vm_selection import extract_execution as extract
    argv, _ = extract(argv, required=False)
    argv, _ = execution_arguments(argv)
    names = set(CATEGORIES) | set(subcategory_aliases())
    if any(arg in subcategory_aliases() for arg in argv) and all(arg in names for arg in argv):
        groups = [(kind, list(spec['args']))
                  for kind, spec in suite_inventory(argv).items()]
        for kind, args in groups:
            validate_one(root, [kind, *args])
        return groups
    argv = expand_subcategory(argv)
    phases = phase_arguments(argv)
    if phases is not None:
        return [(kind, []) for kind in phases['phases']]
    try:
        validate_one(root, argv)
        return [(argv[0], argv[1:])]
    except ValueError as error:
        if argv[0] not in AGGREGATES:
            for index in range(1, len(argv)):
                if argv[index] not in names or argv[index] in AGGREGATES:
                    continue
                try:
                    validate_one(root, argv[:index])
                    rest = selections(root, argv[index:])
                except ValueError:
                    continue
                return [(argv[0], argv[1:index]), *rest]
        raise error


def aggregate_arguments(category, args):
    allowed = {'--continue-on-errors'}
    if category == 'host-builds':
        allowed.add('--serial-builds')
    if len(args) != len(set(args)) or any(arg not in allowed for arg in args):
        raise ValueError('aggregate accepts --continue-on-errors and host-builds --serial-builds only')


def artifact_path(value):
    path = Path(value)
    from test_storage import storage_base
    base = storage_base()
    roots = (Path('/tmp'), Path('/var/tmp'), base / 'host/allocations', base / 'privileged/allocations')
    if (not path.is_absolute() or '..' in path.parts or
            not any(path.is_relative_to(root) and len(path.parts) > len(root.parts) and
                    re.fullmatch(r'onpc-[A-Za-z0-9_.-]+', path.parts[len(root.parts)])
                    for root in roots)):
        raise ValueError('expected an absolute project test-artifact directory')
    if not path.is_dir() or any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('artifact directory is missing or contains a symlink')
    return str(path)


def python_file(root, path, *options):
    return ['/usr/bin/python3', '-B', host.confined_file(root, path), *options]


def has_artifacts(argv):
    return any(value == '--artifacts' or value.startswith('--artifacts=') for value in argv)


def vm_input_options(category, argv):
    """Keep package preparation in infrastructure, before privileged dispatch.

    Each VM worker resolves its own format through vm_artifacts' pinned-baseline
    probe. Explicit existing bundles and automatically built pairs are exclusive.
    """
    from upgrade_history import FROM_OPTION, upgrade_from
    upgrade = '--upgrade-inputs' in argv
    source = upgrade_from(argv)
    if source is not None and not upgrade:
        raise ValueError('--upgrade-from requires --upgrade-inputs')
    native = '--native-inputs' in argv
    if (upgrade or native) and system_check_selection(argv):
        raise ValueError('package history inputs cannot select a named system check')
    if native and (category != 'system' or argv.count('--native-inputs') != 1 or upgrade
                   or any(value in ('--artifacts', '--previous-artifacts', '--native-artifacts')
                          or value.startswith(('--artifacts=', '--previous-artifacts=', '--native-artifacts='))
                          for value in argv)):
        raise ValueError('native inputs require system and no upgrade or explicit artifact paths')
    if upgrade and (category != 'system' or argv.count('--upgrade-inputs') != 1
                    or any(value in ('--artifacts', '--previous-artifacts', '--native-artifacts')
                           or value.startswith(('--artifacts=', '--previous-artifacts=', '--native-artifacts='))
                           for value in argv)):
        raise ValueError('upgrade inputs require system and no explicit artifact paths')
    return [value for value in argv if value not in ('--upgrade-inputs', '--native-inputs')
            and not value.startswith(FROM_OPTION)], upgrade


def vm_preparation_flags(category, argv):
    if category == 'e2e':
        import runpy
        root = Path(__file__).resolve().parents[1]
        runner = runpy.run_path(str(root / 'tests/e2e/runner.py'))
        plan = runner['preflight'](list(argv), root=root, allow_missing_artifacts=True)
        if any('installed-release-notes-upgrade' in case['preconditions']
               for case in plan.get('cases', [])):
            return ['--upgrade-inputs']
        if any(case['case_id'] == 'E2E-026/reboot' for case in plan.get('cases', [])):
            return ['--reboot-inputs']
        if any(case['case_id'] == 'E2E-026/session' for case in plan.get('cases', [])):
            return ['--session-inputs']
        if any(case['case_id'] == 'E2E-026/process' for case in plan.get('cases', [])):
            return ['--process-inputs']
    _, upgrade = vm_input_options(category, argv)
    if upgrade:
        from upgrade_history import FROM_OPTION, upgrade_from
        source = vm_upgrade_source(Path(__file__).resolve().parents[1],
                                   source=upgrade_from(argv), skip=True)
        return None if source is None else ['--upgrade-inputs', FROM_OPTION + source]
    return ['--system-native-inputs'] if '--native-inputs' in argv else []


def vm_upgrade_source(root, *, source=None, skip=False):
    from upgrade_history import main_revision, no_upgrade_source, vm_upgrade_sources
    from vm_selection import selected

    vm = selected()
    current, versions = vm_upgrade_sources(root, vm, revision=main_revision(root), source=source)
    if versions:
        return 'v' + versions[-1]
    detail = no_upgrade_source(vm, current)
    if skip:
        print(f'system: skipped upgrade. {detail}', flush=True)
        return None
    raise ValueError(detail)


def prepared_vm_options(category, argv, directory):
    options, upgrade = vm_input_options(category, argv)
    if '--native-inputs' in argv:
        return [*options, '--artifacts=' + str(Path(directory) / 'product'),
                '--native-artifacts=' + str(Path(directory) / 'native')]
    if upgrade:
        return [*options, '--artifacts=' + str(Path(directory) / 'current'),
                '--previous-artifacts=' + str(Path(directory) / 'previous')]
    return [*options, '--artifacts=' + str(directory)]


def artifact_output(value):
    """Accept a new direct managed allocation; never replace inputs."""
    path = Path(value)
    from test_storage import allocation_parent
    if (str(path) != value or path.parent != allocation_parent() or
            not re.fullmatch(r'onpc-[A-Za-z0-9_.-]+', path.name) or
            os.path.lexists(path)):
        raise ValueError('artifact output must be a new output/test-runs/host/allocations/onpc-* directory')
    return str(path)


def allocate_artifact_output(value):
    import test_retention

    def create():
        path = Path(artifact_output(value))
        path.mkdir(mode=0o700)
        return str(path)

    return test_retention.allocate(create)


def vm_free_pair(argv):
    """Match VM-free native and product pairs; product pairs may name a build target."""
    product_pairs = ('--no-action-inputs', '--saved-grant-schema1-inputs')
    return (len(argv) in (4, 6) and argv[0] == 'prepare'
            and argv[1] in ('--native-inputs', *product_pairs)
            and argv[2] == '--package-format' and argv[3] in ('deb', 'rpm')
            and (len(argv) == 4 or argv[1] in product_pairs and argv[4] == '--build-target'))


def qualification_input_options(root, selector):
    """Read the wrapper's literal input declaration without importing its code."""
    import ast

    path = host.confined_file(root, 'tests/integration/' + selector.removesuffix('.py') + '.py')
    tree = ast.parse(Path(path).read_text())
    declarations = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == 'named_input'):
            if node.args or any(keyword.arg not in (
                    'package_source', 'fixture_source', 'upgrade_source', 'vm_source', 'no_action_source', 'process_source', 'session_source', 'reboot_source')
                    or not isinstance(keyword.value, ast.Constant)
                    or type(keyword.value.value) is not bool for keyword in node.keywords):
                raise ValueError('qualification input declaration must use literal boolean options')
            options = {keyword.arg: keyword.value.value for keyword in node.keywords}
            if len(options) != len(node.keywords):
                raise ValueError('duplicate qualification input option')
            declarations.append(options)
    if not declarations:
        return None
    if any(options != declarations[0] for options in declarations):
        raise ValueError('qualification must declare one input profile')
    return declarations[0]


def qualification_artifact_command(root, category, args):
    """Prepare every declared qualification input for the selected VM."""
    if category != 'system' or len(args) != 1 or not system_check_selection(args):
        return None
    fixture_execution_target(category, args)
    options = qualification_input_options(root, args[0])
    if options is None:
        return None
    from test_storage import named_input
    from vm_selection import arguments
    import hashlib

    output = str(named_input(**options))
    # Compare the producer and privileged consumer without logging private paths.
    print('qualification-input: prepared locator_sha256=' +
          hashlib.sha256(output.encode()).hexdigest(), flush=True)
    flags = (['--reboot-inputs'] if options.get('reboot_source') else
             ['--session-inputs'] if options.get('session_source') else
             ['--process-inputs'] if options.get('process_source') else
             ['--no-action-inputs'] if options.get('no_action_source') else
             ['--upgrade-inputs'] if options.get('upgrade_source') else [])
    if os.path.lexists(output):
        artifact_path(output)
        # Recheck format against pinned baseline provenance, even on a cache hit.
        return python_file(root, 'tools/vm_artifacts.py', *flags,
                           '--candidate', output, '--output', output, *arguments())
    directory = allocate_artifact_output(output)
    print('run-tests: output=' + directory, flush=True)
    return python_file(root, 'tools/vm_artifacts.py', *flags, '--output', directory, *arguments())


def prepare_qualification_artifacts(root, category, args, *, run, run_snapshot=None):
    """Refresh inputs once if sources changed during a completed build.

    Run after fixture preparation, immediately before dispatch. Never hand off
    an older bundle as current or retry a failed builder. Continued source edits
    refuse before the privileged consumer rather than selecting missing inputs.
    Installed qualifications prepare their starting snapshot from that bundle.
    """
    for attempt in range(2):
        command = qualification_artifact_command(root, category, args)
        if command is None:
            return 0
        prepared = Path(command[command.index('--output') + 1])
        status = run(command)
        if status:
            return status
        from test_storage import named_input
        options = qualification_input_options(root, args[0])
        if options is None:
            raise ValueError('qualification input declaration changed during preparation')
        if named_input(**options) == prepared:
            selector = system_check_selection(args)
            # The installed fixture qualification prepares both modes itself.
            if (run_snapshot is not None and selector in INSTALLED_E2E_FIXTURE_SELECTORS
                    and selector != 'check_fixture_e2e_installed'):
                from dev_privileges import check
                from vm_selection import arguments

                helper = '/usr/local/libexec/onpc-test-runner'
                check(helper)
                recipe = ['--release-notes-upgrade'] if options.get('upgrade_source') else []
                return run_snapshot(['/usr/bin/pkexec', '--disable-internal-agent', '--keep-cwd',
                    helper, '--unattended', 'appsnapshot', '--overwrite', 'false',
                    '--artifacts', str(prepared), *recipe, *arguments()])
            return 0
        if attempt == 0:
            print('qualification-input: sources changed during preparation; '
                  'preparing current inputs once', flush=True)
    raise ValueError('qualification sources kept changing during preparation; '
                     'no test was dispatched')


def fixture_execution_target(category, args):
    """Resolve only delivered fixture envelopes, without preparing any input."""
    if any(argument in INSPECTION_FLAGS for argument in args):
        return None
    if category == 'e2e' and any(option in args for option in (
            '--qualify-lunar-profile', '--qualify-lunar-launch-quit', '--qualify-lunar-tray',
            '--qualify-lunar-autostart', '--qualify-minecraft-entry-exit')):
        # FIX05 reads the supplied profile; it provisions no repository fixtures.
        return None
    provisioning = (category == 'system' and len(args) == 1
                    and args[0].removesuffix('.py') == 'check_fixture_provisioning')
    bootstrap = (category == 'system' and len(args) == 1
                 and args[0].removesuffix('.py') in (
                     'check_fixture_system_product_free', 'check_parent_setup',
                     'check_parent_input', 'check_parent_standard_input'))
    installed = (category == 'system' and len(args) == 1
                 and args[0].removesuffix('.py') == 'check_fixture_system_installed')
    installed_e2e = (category == 'system' and len(args) == 1
                     and args[0].removesuffix('.py') in INSTALLED_E2E_FIXTURE_SELECTORS)
    product_free_e2e = (category == 'system' and len(args) == 1
                       and args[0].removesuffix('.py') in PRODUCT_FREE_E2E_FIXTURE_SELECTORS)
    transfer = ((category == 'system' and len(args) == 1
                 and args[0].removesuffix('.py') == 'check_fixture_transfer')
                or category == 'e2e' and '--qualify-transfer' in args)
    serial = ((category == 'system' and len(args) == 1
               and args[0].removesuffix('.py') in ('check_graphical_serial', 'check_fixture_serial'))
              or category == 'e2e' and any(argument in (
                  '--qualify-install', '--qualify-install-refusal') for argument in args))
    recorded_serial = (category == 'system' and len(args) == 1
                       and args[0].removesuffix('.py') == 'check_fixture_recorded_serial')
    scenarios = (category == 'e2e' and not any(argument in (
        '--qualify-transfer', '--qualify-install', '--qualify-install-refusal') for argument in args))
    if not provisioning and not bootstrap and not installed and not installed_e2e and not product_free_e2e and not transfer and not serial and not recorded_serial and not scenarios and (category != 'system' or system_check_selection(args)):
        return None
    from vm_selection import selected, vm_config
    targets = vm_config.fixture_targets()
    target = targets.get(selected().name)
    if recorded_serial:
        if target is None:
            raise ValueError('fixture recorded serial target is unavailable')
        return target
    if serial:
        if target is None:
            raise ValueError('fixture serial target is unavailable')
        return target
    if transfer:
        if target is None:
            raise ValueError('fixture transfer target is unavailable')
        return target
    if product_free_e2e:
        if target is None:
            raise ValueError('fixture product-free E2E target is unavailable')
        return target
    if installed_e2e:
        if target is None:
            raise ValueError('fixture installed E2E target is unavailable')
        return target
    if scenarios:
        # Product-free and other envelopes keep their own preparation guards.
        return target
    if installed:
        if target is None:
            raise ValueError('fixture installed system target is unavailable')
        return target
    if provisioning:
        if target is None:
            raise ValueError('fixture provisioning qualification target is unavailable')
        return target
    if bootstrap and target is None:
        raise ValueError('fixture product-free system target is unavailable')
    # Other system targets keep their existing preparation/refusal boundaries.
    return target


def qualification_fixture_options(root, category, args, *, control=None, environment=None):
    """Freeze the qualified target's caller-owned input before the VM lease.

    The selection is a locator, not authority: the privileged consumer repeats
    the authenticated journal and complete bundle checks before acquiring a VM.
    Only delivered preparation envelopes receive this handoff. Installed and
    other unmigrated branches retain their own refusal before fixture input.
    """
    target = fixture_execution_target(category, args)
    if target is None:
        return []
    from fixture_execution import Selection, validate_source_selection
    source_edit = (category == 'system' and len(args) == 1
                   and args[0].removesuffix('.py') in (
                       'check_fixture_system_product_free', 'check_fixture_system_installed',
                       'check_fixture_e2e_installed', 'check_fixture_e2e_product_free'))
    if control is None:
        from regression_process import Control
        with Control().installed() as owned:
            return qualification_fixture_options(root, category, args, control=owned,
                                                 environment=host.environment(root))
    # Build in an owned child: STOP must reach cold compilers/containers too.
    # Control forwards the caller retention/producer descriptors and waits for
    # its recorded child before the privileged consumer can acquire the VM.
    pending, records, source_records, invalid = b'', [], [], False
    prefix = b'fixture-execution: selection='
    source_prefix = b'fixture-execution: source-edit='
    def output(data):
        nonlocal pending, invalid
        sys.stdout.write(data.decode('utf-8', errors='replace'))
        sys.stdout.flush()
        pending += data
        while b'\n' in pending:
            line, pending = pending.split(b'\n', 1)
            selected_prefix = (prefix if line.startswith(prefix) else
                               source_prefix if line.startswith(source_prefix) else None)
            if selected_prefix is not None:
                if len(line) > 8192:
                    invalid = True
                else:
                    (records if selected_prefix == prefix else source_records).append(line[len(selected_prefix):])
        if len(pending) > 65536:
            invalid, pending = True, b''
    from vm_selection import selected
    status = control.run(python_file(root, 'tools/fixture_execution.py', '--target', target,
                                   '--fixture-path', selected().fixture_path,
                                   *(['--qualify-source-edit'] if source_edit else [])),
                         cwd=root, env=environment, output=output, timeout=600.0,
                         preserve_exit=True)
    if status == 130:
        from detached_launcher import Stopped
        raise Stopped()
    if status:
        raise ValueError('fixture preparation failed; status=' + str(status))
    if invalid or len(records) != 1:
        raise ValueError('fixture preparation returned no unique selection')
    selection = Selection.from_record(json.loads(records[0]))
    if selection.target != target:
        raise ValueError('fixture preparation returned an incompatible selection')
    if len(source_records) != (1 if source_edit else 0):
        raise ValueError('fixture preparation returned no unique source proof')
    options = ['--fixture-selection', json.dumps(selection.record(), sort_keys=True)]
    if source_edit:
        source = validate_source_selection(json.loads(source_records[0]), selection)
        options += ['--fixture-source-selection', json.dumps(source, sort_keys=True)]
    return options


def live_refresh_selection(category, args):
    return (category == 'system' and len(args) == 1
            and args[0].removesuffix('.py') == 'check_fixture_live_refresh')


def run_live_refresh(root, command, *, control, environment):
    """Keep A's host owner alive while a fixed maintenance history builds B."""
    from detached_launcher import Stopped
    from fixture_execution import Selection, validate_source_selection
    from vm_selection import selected, vm_config
    from vm_pool import arguments as checkout_arguments
    from dev_privileges import check
    targets = vm_config.fixture_targets()
    if selected().name not in targets:
        raise ValueError('fixture live refresh target is unavailable')
    check('/usr/local/libexec/onpc-test-runner')

    def build(*options):
        records, sources, pending = [], [], b''
        def output(data):
            nonlocal pending
            sys.stdout.write(data.decode('utf-8', errors='replace'))
            sys.stdout.flush()
            pending += data
            while b'\n' in pending:
                line, pending = pending.split(b'\n', 1)
                if line.startswith(b'fixture-execution: selection='):
                    records.append(line.partition(b'=')[2])
                elif line.startswith(b'fixture-execution: source-edit='):
                    sources.append(line.partition(b'=')[2])
            if len(pending) > 65536 or len(records) > 1 or len(sources) > 1:
                raise ValueError('fixture live refresh builder output is invalid')
        status = control.run(python_file(root, 'tools/fixture_execution.py', '--target', targets[selected().name],
                                        '--fixture-path', selected().fixture_path, *options),
                             cwd=root, env=environment, output=output, timeout=600.0, preserve_exit=True)
        if status == 130:
            raise Stopped()
        if status or len(records) != 1:
            raise ValueError('fixture live refresh preparation failed; status=' + str(status))
        return Selection.from_record(json.loads(records[0])), sources

    def privileged(options):
        return [command[0], '--disable-internal-agent', '--keep-cwd', command[1],
                *checkout_arguments(), '--unattended', *command[2:], *options]

    original, sources = build('--live-refresh-source')
    if len(sources) != 1:
        raise ValueError('fixture live refresh source proof is missing')
    source = validate_source_selection(json.loads(sources[0]), original)
    options = ['--fixture-selection', json.dumps(original.record(), sort_keys=True),
               '--fixture-source-selection', json.dumps(source, sort_keys=True)]
    completed, retained = False, False
    try:
        status = control.run(privileged([*options, '--fixture-refresh-phase', 'retain-a']),
                             cwd=root, env=environment, cooperative=True)
        if status:
            return status
        retained = True
        replacement, extra = build('--live-refresh-selection', json.dumps(original.record()),
                                   '--live-refresh-source-selection', json.dumps(source))
        if extra or replacement.target != original.target or replacement == original:
            raise ValueError('fixture live refresh replacement is invalid')
        status = control.run(privileged([*options, '--fixture-refresh-phase', 'replace-b',
            '--fixture-replacement-selection', json.dumps(replacement.record(), sort_keys=True)]),
            cwd=root, env=environment, cooperative=True)
        completed = status == 0
        return status
    finally:
        # A failed build or cancellation must still finish the owned restore.
        if retained and not completed:
            from test_storage import scratch_descriptors
            cleanup = ['/usr/bin/pkexec', '--disable-internal-agent', '--keep-cwd',
                       '/usr/local/libexec/onpc-test-runner', *checkout_arguments(), 'vm',
                       '--vm', selected().name, 'stop']
            status = subprocess.run(cleanup, cwd=root, env=environment,
                                    pass_fds=scratch_descriptors(), check=False).returncode
            if status:
                raise ValueError('fixture live refresh owned cleanup failed; status=' + str(status))


def make_command(root, target, assignments=()):
    makefile = host.confined_file(root, 'Makefile')
    if not re.search(r'^' + re.escape(target) + r'\s*:', Path(makefile).read_text(), re.M):
        raise ValueError('this roadmap runner is not implemented yet')
    return ['/usr/bin/make', '--no-print-directory', '--directory=' + str(root),
            '--file=' + makefile, '--', target, *assignments]


def plan(root, category, argv):
    """Validate everything before prerequisites, output creation or execution."""
    native_inputs = category == 'system' and '--native-inputs' in argv
    if category in ('graphical-worker', 'package-notice'):
        if argv:
            raise ValueError(category + ' accepts no arguments')
        import runpy
        checks = runpy.run_path(str(root / 'tests/integration/system_checks.py'))
        checks['host_check'](category)
        return [['/usr/bin/pkexec', '/usr/local/libexec/onpc-test-runner', category]], False
    if category in ('system', 'e2e'):
        from vm_selection import extract_execution as extract
        argv, _ = extract(argv, required=False)
        argv, _ = vm_input_options(category, argv)
        fixture_execution_target(category, argv)
    if category in ('publish', *PUBLISH_CATEGORIES):
        options = argparse.ArgumentParser(add_help=False, allow_abbrev=False, exit_on_error=False)
        options.add_argument('--build-target')
        options.add_argument('--architecture', default='x86_64')
        try:
            selected_options, unknown = options.parse_known_args(argv)
            if unknown:
                raise ValueError('publishing tests accept only --build-target and --architecture')
        except argparse.ArgumentError as error:
            raise ValueError('publishing tests accept only --build-target and --architecture') from error
        import build_targets
        targets = build_targets.configured(root)
        formats = ('deb', 'rpm') if category == 'publish' else (category.removeprefix('publish-'),)
        targets = [target for target in targets if target.package_format in formats
                   and (selected_options.build_target is None or target.name == selected_options.build_target)
                   and target.architecture == selected_options.architecture]
        if not targets:
            raise ValueError('no configured publishing targets match the selection')
        return [python_file(root, 'tools/publishing_checks.py', '--package-format', target.package_format,
                            '--build-target', target.name, '--architecture', target.architecture)
                for target in targets], False
    if category == 'source':
        if argv:
            raise ValueError('source checks accept no arguments')
        return [make_command(root, 'check-source')], False
    if category == 'fixture-runtime':
        _, options = host.arguments(argv, 'fixtures')
        if any(not value.startswith('-') for value in argv):
            raise ValueError('fixture runtime accepts options only')
        paths = sorted((root / 'tests/fixtures').rglob('test_*.py'))
        if not paths:
            raise ValueError('fixture runtime suite is empty')
        targets = [host.confined_file(root, path.relative_to(root)) for path in paths]
        return [['/usr/bin/python3', '-B', '-m', 'pytest', '-p', 'no:cacheprovider', *options, '--', *targets]], '--collect-only' not in options
    if category == 'backend':
        if argv:
            raise ValueError('backend readiness accepts no arguments')
        return [python_file(root, 'tests/integration/graphical_backend.py')], False
    if category in ('system', 'e2e'):
        # Validation is shared with the installed root-owned dispatcher, which
        # repeats it after pkexec. Loading this checkout copy confers no privilege.
        import runpy
        dispatcher = runpy.run_path(host.confined_file(root, 'tools/onpc-test-runner'))
        from vm_selection import arguments, selected
        # Listings feed the repair queue, so retain the bound VM's package
        # format. An unbound listing can still show the general inventory.
        vm_args = arguments() if '--list' not in argv or selected(required=False) is not None else []
        command = dispatcher['selection'](root, [category, *argv, *vm_args],
            allow_missing_artifacts=category in ('system', 'e2e') or live_refresh_selection(category, argv))
        selectors = dict(value.split('=', 1) for value in command
                         if value.startswith(('--area=', '--test=', '--id=')))
        explicit_native = any(value == '--native-artifacts' or value.startswith('--native-artifacts=')
                              for value in argv)
        native_selection = native_inputs or explicit_native
        if category == 'system' and '--list' not in argv and (
                native_selection or '--id' in selectors or '--test' in selectors):
            # Resolve the finite history before allocating or building either
            # bundle, using the installed runner's selector and inventory owner.
            sys.path.insert(0, str(root / 'tests/integration'))
            try:
                import system_runner
            finally:
                sys.path.pop(0)
            if '--id' in selectors:
                from system_case_ids import parse_recording_ids
                native_selection = native_selection or any(
                    identity.case_id == system_runner.NATIVE_UPDATE_CASE
                    for identity in parse_recording_ids(selectors['--id']))
            native_selection = native_selection or selectors.get('--test') == system_runner.NATIVE_UPDATE_CASE
        if native_selection and '--list' not in argv:
            from vm_selection import selected
            try:
                system_runner.resolve_selection(
                    selectors.get('--area'), selectors.get('--test'),
                    **({'recording_ids': selectors['--id']} if '--id' in selectors else {}),
                    qualification_failure='--qualification-failure' in argv,
                    fresh_install=any(value == '--previous-artifacts' or
                                      value.startswith('--previous-artifacts=') for value in argv),
                    native_inputs=native_inputs or explicit_native,
                    target_package_format=selected().require_package_format())
            except system_runner.Error as error:
                raise ValueError(str(error)) from error
        if '--list' in argv:
            listing = [command]
            if category == 'system' and argv == ['--list']:
                listing.append(python_file(root, 'tests/integration/system_checks.py'))
            return listing, False
        # Forward the validated E2E options, preserving a multi-case selection.
        forwarded = command[3:] if category == 'e2e' else [*argv, *vm_args]
        return [['/usr/bin/pkexec', '/usr/local/libexec/onpc-test-runner', category, *forwarded]], False
    if category in ('child-node', 'child-gjs'):
        defaults = [path.relative_to(root).as_posix() for path in sorted((root / 'tests/child').rglob('*'))
                    if (path.name.endswith(('.test.mjs', '.test.js')) if category == 'child-node'
                        else path.name.endswith('_test.js'))]
        if not argv and not defaults:
            raise ValueError('no child tests matched this category')
        paths = host.selection(root, argv or defaults, 'child')
        files = []
        for item in paths:
            if '::' in item or (root / item).is_dir():
                raise ValueError('child runners require test files or quoted filename patterns')
            valid = (item.endswith(('.test.mjs', '.test.js')) if category == 'child-node'
                     else item.endswith('_test.js'))
            if not valid:
                raise ValueError('child test filename belongs to a different runner')
            files.append(str(root / item))
        reverse = os.environ.get('ONPC_TEST_REVERSE') == '1'
        if reverse:
            files.reverse()
        if category == 'child-node':
            return [['/usr/bin/node', '--test', '--test-concurrency=1' if reverse else '--test-concurrency=2', *files]], False
        return [['/usr/bin/gjs', '-m', path] for path in files], False
    if category in ('static', 'traceability'):
        choice = argv[0] if argv else ('all' if category == 'static' else 'stage')
        if len(argv) > 1 or choice not in (('shell', 'gjs', 'all') if category == 'static'
                                         else ('stage', 'final')):
            raise ValueError('invalid check selection')
        if category == 'traceability':
            return [python_file(root, 'tools/verify_test_traceability.py', '--mode', choice)], False
        names = ('shell', 'gjs') if choice == 'all' else (choice,)
        return [python_file(root, f'tools/check_{name}.py') for name in names], False
    if category in ('check', 'component-all', 'fast', 'all', 'all-verify'):
        assignments = []
        if category == 'fast':
            parser = host.ArgumentParser(allow_abbrev=False)
            parser.add_argument('--component')
            parser.add_argument('--type')
            parser.add_argument('--list', action='store_true')
            args = parser.parse_args(argv)
            for key in ('component', 'type'):
                value = getattr(args, key)
                if value is not None:
                    # make variable values are executable syntax even without a shell.
                    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', value):
                        raise ValueError('invalid aggregate selector')
                    assignments.append(f'{key.upper()}={value}')
            if args.list:
                assignments.append('LIST=1')
        elif argv:
            raise ValueError('this aggregate accepts no arguments')
        target = {'check': 'check', 'component-all': 'check-component',
                  'fast': 'test-fast', 'all': 'test-all', 'all-verify': 'test-all-verify'}[category]
        return [make_command(root, target, assignments)], 'LIST=1' not in assignments
    if category == 'coverage':
        if argv:
            raise ValueError('coverage accepts no arguments; reports use a new private directory')
        targets = host.selection(root, ['tests/unit']) + host.selection(root, ['tests/component'], 'component')
        # Output creation happens only after successful validation in main().
        return [['/usr/bin/python3', '-B', '-m', 'pytest', '--cov=broker', '--cov=parent',
                 '--cov=kiosk', '--cov=common', '--cov=tools', '--cov-branch',
                 '--cov-report=term-missing', '--', *targets]], True
    if category in ('fixtures', 'artifacts'):
        action = argv[0] if argv else 'build'
        if category == 'fixtures' and action == 'recover':
            if len(argv) != 2 or not re.fullmatch(r'[0-9a-f]{32}', argv[1]):
                raise ValueError('fixture recovery requires one exact transaction ID')
            return [python_file(root, 'tools/fixture_producer.py', '--recover', argv[1])], False
        if category == 'fixtures' and '--kind' in argv:
            options = argv[1:] if action in ('build', 'prepare') else argv[2:]
            if (action not in ('build', 'prepare', 'verify') or len(options) != 4
                    or options[:3] != ['--kind', 'native-runtime', '--target']
                    or options[3] not in ('ubuntu', 'fedora')):
                raise ValueError('invalid native-runtime fixture operation')
            arguments = ['--target', options[3]]
            if action == 'prepare':
                return [python_file(root, 'tools/fixture_execution.py', *arguments)], False
            if action == 'verify':
                arguments += ['--verify', '--output', artifact_path(argv[1])]
            return [python_file(root, 'tools/fixture_bundle.py', *arguments)], False
        path = ('tests/fixtures/build_test_applications.py' if category == 'fixtures'
                else 'tools/build_test_artifacts.py')
        command = python_file(root, path)
        if action == 'build' and len(argv) <= 1:
            return [[*command, *(['--matrix'] if category == 'artifacts' else [])]], False
        if category == 'artifacts' and argv == ['prepare']:
            return [[*command, '--package-format', 'deb', '--reuse']], False
        if category == 'artifacts' and argv[:3] == ['prepare', '--for-vm', '--upgrade-inputs']:
            from upgrade_history import FROM_OPTION, upgrade_from
            from vm_selection import arguments
            if len(argv) == 3 or (len(argv) == 4 and upgrade_from(argv[3:])):
                source = vm_upgrade_source(root, source=upgrade_from(argv[3:]))
                return [python_file(root, 'tools/vm_artifacts.py', '--upgrade-inputs',
                                    FROM_OPTION + source, *arguments())], False
        if category == 'artifacts' and argv == ['prepare', '--for-vm', '--no-action-inputs']:
            from vm_selection import arguments
            return [python_file(root, 'tools/vm_artifacts.py', '--no-action-inputs', *arguments())], False
        if category == 'artifacts' and argv == ['prepare', '--for-vm', '--native-inputs']:
            from vm_selection import arguments
            return [python_file(root, 'tools/vm_artifacts.py', '--native-inputs', *arguments())], False
        if category == 'artifacts' and vm_free_pair(argv):
            target = []
            if len(argv) == 6:
                from build_targets import get
                target = ['--build-target', get(argv[5], package_format=argv[3]).name]
            return [[*command, *argv[1:4], *target]], False
        if category == 'artifacts' and (argv == ['prepare', '--for-vm'] or
                len(argv) == 4 and argv[:3] == ['prepare', '--for-vm', '--candidate']):
            from vm_selection import arguments
            candidate = ['--candidate', artifact_path(argv[3])] if len(argv) == 4 else []
            return [python_file(root, 'tools/vm_artifacts.py', *candidate, *arguments())], False
        if category == 'artifacts' and len(argv) == 4 and argv[:3] == ['prepare', '--for-vm', '--output']:
            from vm_selection import arguments
            return [python_file(root, 'tools/vm_artifacts.py', '--output',
                                artifact_output(argv[3]), *arguments())], False
        if category == 'artifacts' and len(argv) == 3 and argv[:2] == ['build', '--output']:
            return [[*command, '--matrix', '--output', artifact_output(argv[2])]], False
        if action == 'verify' and len(argv) == 2:
            return [[*command, '--verify', '--output', artifact_path(argv[1])]], False
        if category == 'artifacts' and action == 'verify-native' and len(argv) == 2:
            return [[*command, '--verify-native-inputs', '--output', artifact_path(argv[1])]], False
        if category == 'artifacts' and action == 'compare' and len(argv) == 3:
            return [[*command, '--compare', *map(artifact_path, argv[1:])]], False
        raise ValueError('invalid artifact operation')
    raise ValueError('unknown test category; use --help or --list')


def _main(argv=None, *, detached=False, checkpoint=None, reloading=False, upstream_run=None, accounting=None):
    from detached_launcher import Stopped
    argv = list(sys.argv[1:] if argv is None else argv)
    if '--reverse' in argv:
        os.environ['ONPC_TEST_REVERSE'] = '1'
        argv = [arg for arg in argv if arg != '--reverse']
    if is_inspection(argv):
        argv = [arg for arg in argv if arg not in ('--record', '--resume')]
    try:
        argv, _ = vm_request(argv)
    except ValueError as error:
        print('run-tests: ' + str(error), file=sys.stderr)
        return 2
    if argv in HELP_ARGV:
        print(usage())
        return 0
    if argv == ['--list']:
        print(json.dumps(suite_inventory(), indent=2))
        return 0
    if not argv:
        argv = ['all']
    if not is_inspection(argv) and not host_only_request(accounting or argv):
        from vm_selection import BATCH
        if BATCH in os.environ:
            from vm_test_queue import run
            try:
                return run(Path(__file__).resolve().parents[1], argv,
                           **({'accounting': accounting} if accounting is not None else {}),
                           **({'reloading': True} if reloading else {}),
                           **({'upstream_run': upstream_run} if upstream_run is not None else {}))
            except (ValueError, OSError) as error:
                detail = str(error) if isinstance(error, ValueError) else 'filesystem or execution failure'
                print('run-tests: ' + detail, file=sys.stderr)
                return 2
    try:
        argv, stop_on_error = execution_arguments(argv)
        if os.geteuid() == 0:
            raise ValueError('use this launcher as an unprivileged user')
        root = Path(__file__).resolve().parents[1]
        phases = phase_arguments(argv)
        if phases is not None:
            from regression import main as regression_main
            return regression_main(root, **phases, **({'checkpoint': checkpoint} if checkpoint else {}))
        if detached:
            selected = selections(root, argv)
            # --unattended selects child control, not a raw-output observer.
            # Detached owners must still publish the shared live dashboard.
            if selected[0][0] not in AGGREGATES and not any(
                    '--list' in args or '--help' in args or '-h' in args or '--collect-only' in args
                    for _, args in selected):
                from regression import main as regression_main
                return regression_main(root, selections=selected,
                                       **({'checkpoint': checkpoint} if checkpoint else {}),
                                       **({'accounting': selections(root, accounting)} if accounting is not None else {}),
                                       **({'stop_on_error': True} if stop_on_error else {}))
        category, args = argv[0], argv[1:]
        if category in subcategory_aliases():
            category, *args = expand_subcategory(argv)
        if category in AGGREGATES:
            aggregate_arguments(category, args)
            from regression import main as regression_main
            options = {'continue_on_errors': True} if '--continue-on-errors' in args else {}
            if category == 'host-builds':
                return regression_main(root, phases=('host',), serial_builds='--serial-builds' in args,
                                       **options, **({'checkpoint': checkpoint} if checkpoint else {}))
            return regression_main(root, **options, **({'checkpoint': checkpoint} if checkpoint else {}))
        if detached:
            from regression_process import host_run, category_run
            options = args[1:] if args[:1] == ['--unattended'] else args
            if category in ('unit', 'component', 'ui'):
                return host_run(root, category, options, pipe=False)
            return category_run(root, category, options, pipe=False)
        if args[:1] == ['--unattended']:
            from regression_process import host_run, category_run
            if category in ('unit', 'component', 'ui'):
                return host_run(root, category, args[1:])
            if category not in CATEGORIES:
                raise ValueError('unsupported unattended category')
            # The same cancellation channel must own artifact preparation and
            # the test. A synchronous build here would bypass the STOP listener.
            return category_run(root, category, args[1:])
        if category in ('system', 'e2e') and '--list' not in args and not system_check_selection(args):
            planned, _ = plan(root, category, args)
            if not has_artifacts(planned[0]):
                flags = vm_preparation_flags(category, args)
                if flags is None:
                    return 0
                from test_retention import allocate
                from test_storage import scratch_descriptors
                from vm_selection import arguments as vm_arguments
                directory = allocate(tempfile.mkdtemp, prefix='onpc-test-artifacts-')
                print('run-tests: output=' + directory, flush=True)
                status = subprocess.run(
                    python_file(root, 'tools/vm_artifacts.py',
                                *flags,
                                '--output', directory,
                                *vm_arguments()),
                    cwd=root, env=host.environment(root), pass_fds=scratch_descriptors(),
                    check=False).returncode
                if status:
                    return status if status > 0 else 128 - status
                args = prepared_vm_options(category, args, directory)
        if category in ('unit', 'component'):
            return host.run_host(root, category, args)
        if category == 'ui':
            # Preserve the one documented UI environment and timeout entry point.
            host.pytest_command(root, args, 'ui')
            command = [host.confined_file(root, 'tools/run-ui-tests'), *args]
            from test_storage import scratch_descriptors
            environment = host.environment(root)
            return subprocess.run(command, env=environment, pass_fds=scratch_descriptors(),
                                  check=False).returncode
        commands, _ = plan(root, category, args)
        env = host.environment(root)
        if category in ('fixture-runtime', 'coverage'):
            env = host.test_environment(root)
        if (category in ('fixtures', 'artifacts') and
                (not args or args in (['build'], ['prepare']) or
                 category == 'fixtures' and args[:3] == ['build', '--kind', 'native-runtime'] or
                 category == 'artifacts' and vm_free_pair(args))):
            from test_retention import allocate
            directory = allocate(tempfile.mkdtemp, prefix=f'onpc-test-{category}-')
            commands[0] += ['--output', directory]
            print('run-tests: output=' + directory, flush=True)
        elif category == 'artifacts' and args[:2] == ['build', '--output']:
            directory = allocate_artifact_output(args[2])
            print('run-tests: output=' + directory, flush=True)
        elif category == 'artifacts' and args[:3] == ['prepare', '--for-vm', '--output']:
            directory = allocate_artifact_output(args[3])
            print('run-tests: output=' + directory, flush=True)
        if category == 'coverage':
            from test_retention import allocate
            directory = allocate(tempfile.mkdtemp, prefix='onpc-coverage-')
            command = commands[0]
            command.insert(command.index('--'), '--cov-report=xml:' + directory + '/coverage.xml')
            env['COVERAGE_FILE'] = directory + '/.coverage'
            print('run-tests: output=' + directory, flush=True)
        if category == 'child-gjs':
            from test_retention import allocate
            directory = allocate(tempfile.mkdtemp, prefix='onpc-gjs-coverage-')
            for command in commands:
                command[1:1] = ['--coverage-prefix=' + str(root / 'child'),
                                '--coverage-output=' + directory]
            print('run-tests: output=' + directory, flush=True)
        os.chdir(root)
        from test_storage import scratch_descriptors
        for command in commands[:-1]:
            status = subprocess.run(command, env=env, pass_fds=scratch_descriptors(),
                                    check=False).returncode
            if status:
                return status if status > 0 else 128 - status
        if live_refresh_selection(category, args):
            from regression_process import Control
            with Control().installed() as control:
                return run_live_refresh(root, commands[-1], control=control, environment=env)
        commands[-1] += qualification_fixture_options(root, category, args)

        def prepare_snapshot(command):
            from regression_process import Control
            with Control().installed() as control:
                return control.run(command, cwd=root, env=env, cooperative=True)

        status = prepare_qualification_artifacts(
            root, category, args,
            run=lambda command: subprocess.run(
                command, env=env, pass_fds=scratch_descriptors(), check=False).returncode,
            run_snapshot=prepare_snapshot)
        if status:
            return status if status > 0 else 128 - status
        if commands[-1][0] == '/usr/bin/pkexec':
            from dev_privileges import check
            check(commands[-1][1])
            commands[-1].insert(1, '--keep-cwd')
            from vm_pool import arguments
            commands[-1][3:3] = arguments()
        print('run-tests: validated category starting', file=sys.stderr, flush=True)
        return subprocess.run(commands[-1], env=env, pass_fds=scratch_descriptors(),
                              check=False).returncode
    except Stopped:
        return 130
    except (ValueError, OSError) as error:
        detail = str(error) if isinstance(error, ValueError) else 'filesystem or execution failure'
        if isinstance(error, OSError) and getattr(error, '__notes__', None):
            detail = f'{type(error).__name__}: {error}'
        print('run-tests: ' + detail, file=sys.stderr)
        for note in getattr(error, '__notes__', ()):
            print(note, file=sys.stderr)
        return 2


def validate_one(root, argv):
    argv = expand_subcategory(argv)
    category, args = argv[0], argv[1:]
    if category in AGGREGATES:
        aggregate_arguments(category, args)
        return
    if args[:1] == ['--unattended']:
        args = args[1:]
    if category in ('unit', 'component', 'ui'):
        host.pytest_command(root, args, category)
    else:
        plan(root, category, args)


def validate(root, argv):
    argv, _ = vm_request(argv)
    if not argv or argv in HELP_ARGV or argv == ['--list']:
        return
    selected = selections(root, argv)
    if len(selected) > 1 and any('--list' in args or '--help' in args or '-h' in args or '--collect-only' in args
                                 for _, args in selected):
        raise ValueError('listing/help requires a single category')
    return selected


def host_only_selection(selected):
    """Installed system and E2E selections retain the VM checkout lock."""
    return bool(selected) and all(kind in CATEGORIES and kind not in ('all', 'all-verify')
                                 and CATEGORIES[kind].scope == 'host' for kind, _ in selected)


def host_only_request(argv):
    """Classify a request before validation so it reaches the right session.

    Reconnection intentionally precedes full option validation. Only complete
    phase combinations can contain more than one category; focused category
    arguments must not be mistaken for category names (for example ``-m e2e``).
    """
    from vm_selection import extract_execution as extract
    args, _ = extract(argv, required=False)
    args = args or ['all']
    args = category_arguments(args) or ['all']
    if args[:1] == ['--stop-on-error']:
        args = args[1:] or ['all']
    aliases = subcategory_aliases()
    if all(arg in CATEGORIES or arg in aliases for arg in args) and any(arg in aliases for arg in args):
        return all(inventory_scope(name, spec) == 'host'
                   for name, spec in suite_inventory(args).items())
    category = args[0]
    if args[:3] == ['artifacts', 'prepare', '--for-vm']:
        return False
    if category in COMPLETE:
        phases = [aliases.get(argument, (argument,))[0] for argument in args
                  if argument in COMPLETE or argument in aliases]
        return bool(phases) and all(phase == 'host' for phase in phases)
    if category in CATEGORIES and any(argument in aliases or
                                      argument in CATEGORIES and CATEGORIES[argument].scope == 'vm'
                                      for argument in args[1:]):
        # A valid focused host selection may contain a category word as an
        # option value. Otherwise a mixed category request owns the VM scope.
        try:
            validate_one(Path(__file__).resolve().parents[1], args)
        except ValueError:
            return False
    return host_only_selection([(category, [])])


def includes_host_request(root, argv):
    """Whether a validated request also reserves the host scope."""
    from vm_selection import extract_execution as extract
    args, _ = extract(argv, required=False)
    args, _ = execution_arguments(args or ['all'])
    if args[0] in ('all', 'all-verify') or host_only_request(args):
        return True
    phases = phase_arguments(args)
    if phases is not None:
        return 'host' in phases['phases']
    aliases = subcategory_aliases()
    if any(arg in aliases for arg in args) and all(arg in CATEGORIES or arg in aliases for arg in args):
        return any(inventory_scope(name, spec) == 'host'
                   for name, spec in suite_inventory(args).items())
    if not any(arg in CATEGORIES and CATEGORIES[arg].scope == 'host' for arg in args[1:]):
        return False
    return any(CATEGORIES[kind].scope == 'host' for kind, _ in selections(root, args))


def is_inspection(argv):
    """Return whether an invocation only requests help, listing, or collection."""
    return any(flag in argv for flag in INSPECTION_FLAGS)


def validate_repair_scope(root, argv, allowed):
    """Return whether this run is the repair session's assigned validation."""
    if argv == json.loads(allowed):
        return True
    if argv in HELP_ARGV or argv == ['--list']:
        return False
    from vm_selection import vm_config
    args, selector = vm_config.extract_selector(argv)
    if args == ['--status']:
        return False
    if args:
        category, *options = expand_subcategory(args)
        if category in ('system', 'e2e') and '--list' in options:
            return False  # The installed dispatcher validates listing options.
        if selector is None and category in ('unit', 'component', 'ui'):
            host.repair_pytest_scope(root, options, category)
            return False
        if selector is None and category in ('child-node', 'child-gjs'):
            if len(options) == 1 and (root / options[0]).is_file():
                validate_one(root, args)
                return False
        if selector is None and category in ('source', 'backend', 'static', 'traceability'):
            validate_one(root, args)
            return False
    raise ValueError('repair sessions may only run their assigned validation or a focused host check; '
                     'the outer launcher owns suite execution')


def vmhost_request(argv, vmhost, *, use_defaults):
    from detached_launcher import WORKFLOW_DIRECTORY
    from launcher_controller import public_arguments
    from test_results import VARIABLE as REPAIR_RESULTS
    from vm_selection import BATCH, VARIABLE, vm_config
    if vmhost is None:
        # A parent workflow may already own the exact targets for this run.
        inherited = os.environ.get(WORKFLOW_DIRECTORY) and (VARIABLE in os.environ or BATCH in os.environ)
        if (not use_defaults or public_arguments('run-tests') is None or inherited or any(
                key in os.environ for key in (REPAIR_RESULTS, 'ONPC_MAKE_VM', 'ONPC_E2E_VM', 'ONPC_WATCH_RUN'))):
            return argv, False
    args, selector = vm_config.extract_selector(argv)
    if host_only_request(args):
        return argv, False
    if vmhost is None and (is_inspection(args) or '--stop' in args or vm_artifact_request(args)):
        return argv, False
    if vmhost is None and selector is None:
        # Unnarrowed runs share a session scope. Resolve defaults when starting.
        return argv, True
    return vm_config.filter_vm_hosts(argv, vmhost, use_defaults=use_defaults), False


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    import watch_control
    from test_results import REPAIR_VALIDATION, VARIABLE as REPAIR_RESULTS
    from vm_selection import vm_config
    assigned = False
    try:
        if REPAIR_VALIDATION in os.environ:
            assigned = validate_repair_scope(Path(__file__).resolve().parents[1], argv, os.environ[REPAIR_VALIDATION])
            if not assigned:
                os.environ.pop(REPAIR_RESULTS, None)
        argv, vmhost = vm_config.extract_vmhost(argv)
        if '--status' in argv or '--release' in argv:
            from regression_session import session_control
            return session_control(Path(__file__).resolve().parents[1], argv, vmhost)
        argv, watch = watch_control.parse(argv)
    except (ValueError, OSError) as error:
        print('run-tests: ' + str(error), file=sys.stderr)
        return 2
    reset = '--reset' in argv
    if reset:
        argv = [arg for arg in argv if arg != '--reset']
        if any(arg == '--resume' or arg.startswith('--resume-') or arg in ('--stop', '--reload') for arg in argv):
            print('run-tests: --reset conflicts with --resume, --stop and --reload', file=sys.stderr)
            return 2
    reload = '--reload' in argv
    if reload:
        argv = [arg for arg in argv if arg != '--reload']
        if '--stop' in argv:
            print('run-tests: --reload cannot be combined with --stop', file=sys.stderr)
            return 2
    try:
        from test_checkpoint import resume_arguments
        independent = not (test_activity.descriptors() or test_activity.VARIABLE in os.environ
                           or 'ONPC_RUNNER_INVOCATION' in os.environ)
        resumed, previous = (resume_arguments(Path(__file__).resolve().parents[1], argv)
                             if independent else (argv, None))
        _, explicit_vm = vm_config.extract_selector(argv)
        reuse_selection = previous is not None and vmhost is None and explicit_vm is None
        use_defaults = independent and not reuse_selection and not reload
        if previous is not None and vmhost is not None and explicit_vm is None:
            # An explicit host filter selects current work. Omitted categories
            # come from the checkpoint, but its saved VM restriction does not.
            resumed, _ = vm_config.extract_selector(resumed)
        argv, implicit_default = vmhost_request(resumed, vmhost, use_defaults=use_defaults)
        if '--keep-failed-vm' in argv:
            args, _ = vm_config.extract_selector(argv)
            if (args.count('--keep-failed-vm') != 1 or is_inspection(args) or reload or '--stop' in args
                    or host_only_request(args) or vm_artifact_request(args) or '--continue-on-errors' in args):
                raise ValueError('--keep-failed-vm requires fail-fast system or E2E tests')
            if test_activity.descriptors() or test_activity.VARIABLE in os.environ:
                raise ValueError('--keep-failed-vm requires the public runner')
        if '--reverse' in argv:
            os.environ['ONPC_TEST_REVERSE'] = '1'
        if not implicit_default:
            vm_request(argv)
    except ValueError as error:
        print('run-tests: ' + str(error), file=sys.stderr)
        return 2
    # Inspection must never wait for, attach to, or even inspect execution
    # ownership. Its underlying command still validates its own arguments.
    if is_inspection(argv):
        return _main(argv)
    if os.geteuid() == 0:
        if reset:
            print('run-tests: --reset requires an unprivileged public invocation', file=sys.stderr)
            return 2
        return _main(vm_config.filter_vm_hosts(argv, use_defaults=True) if implicit_default else argv)
    try:
        root = Path(__file__).resolve().parents[1]
        if assigned and not host_only_request(argv):
            from detached_launcher import WORKFLOW_DIRECTORY
            import repair_hold
            import test_source
            if workflow := os.environ.get(WORKFLOW_DIRECTORY):
                repair_run = Path(workflow)
                if hold := repair_hold.read(repair_run):
                    test_source.finish_admission()
                    repair_hold.release(root, hold, join=True)
                    if (repair_run / 'cancel').exists():
                        return 130
        if test_activity.descriptors() or test_activity.VARIABLE in os.environ:
            if reset:
                raise ValueError('--reset requires an independent public invocation')
            # Internal workers inherit a verified lock, and must execute their
            # assigned category instead of observing their own parent session.
            from contextlib import nullcontext
            policy = watch_control.environment().get(watch_control.VARIABLE)
            if policy and watch:
                watch_control.save(Path(policy).parent, watch)
            with (nullcontext() if policy else watch_control.receiving({'ssh': False, 'view': False, **watch})), \
                    test_activity.activity(root):
                validate(root, argv)
                return _main(argv)
        from regression_session import main as session_main
        return session_main(root, argv, **({'watch': watch} if watch else {}),
                            **({'reload': True} if reload else {}),
                            **({'reset': True} if reset else {}),
                            **({'resume_request': previous} if reuse_selection else {}),
                            **({'implicit_default': True} if implicit_default else {}))
    except (ValueError, OSError) as error:
        detail = str(error) if isinstance(error, ValueError) else f'{type(error).__name__}: {error}'
        print('run-tests: ' + detail, file=sys.stderr)
        return 2
