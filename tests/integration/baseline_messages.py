"""Shared operator descriptions for baseline help and confirmation warnings."""

SNAPSHOT = 'onpc_baseline'
APP_SNAPSHOT_STEP = 'Delete all onpc-[version] app snapshots, including onpc-v[version], after confirmation or --y.'
FINAL_STEPS = (
    'Prepare the current online app snapshot through prepare-appsnapshot shared code.',
    'Restore onpc_baseline, leaving the VM powered off.',
    'Keep the exclusive VM lock throughout all preparation steps.',
)
MODE_STEPS = {
    'auto': (
        'Require the VM to be off and an existing accepted onpc_baseline.',
        APP_SNAPSHOT_STEP,
        'Restore onpc_baseline and boot the VM.',
        'Run the no-app prerequisite setup.',
        'Update guest packages and Flatpaks, refresh installed Snaps if snap_is_healthy is true, and reboot if required.',
        'Shut down the VM and validate preparation.',
        'Replace the old onpc_baseline with a new onpc_baseline snapshot.',
    ),
    'manual': (
        'Require the VM to be off.',
        APP_SNAPSHOT_STEP,
        'Boot the VM from its current state.',
        'Run the no-app prerequisite setup.',
        'Shut down the VM and validate preparation.',
        'Take a new onpc_baseline snapshot, replacing the existing one if present.',
    ),
}


APP_STEPS = (
    'Restore onpc_baseline and boot the VM once to install the missing apps for its tags.',
    'If apps were added, replace onpc_baseline through the manual mode steps.',
)


def steps(*items):
    return '\n'.join('  - ' + step for step in items)


def mode_message(mode, installapps=False, *, baseline_only=False):
    if baseline_only:
        return (mode + ' mode with --baseline-only:\n'
                + steps(*MODE_STEPS[mode], 'Refresh host VM identity pins after baseline preparation.'))
    return (mode + ' mode' + (' with --installapps' if installapps else '') + ':\n'
            + steps(*MODE_STEPS[mode], *(APP_STEPS if installapps else ()), *FINAL_STEPS))


def installapps_message(overwrite_baseline):
    first = ('Require the VM to be off and an existing accepted onpc_baseline.', APP_STEPS[0])
    if overwrite_baseline:
        return 'installapps --overwrite-baseline:\n' + steps(
            *first, 'If no apps were added, restore onpc_baseline, keep both snapshots and stop.',
            APP_STEPS[1], *FINAL_STEPS)
    return 'installapps:\n' + steps(*first, 'Start the VM and leave it running; snapshots stay unchanged.')


def help_message():
    return ('Choose tools/prepare-vm --mode auto or tools/prepare-vm --mode manual.\n\n'
            'Launcher/session work: include --y to suppress y/n confirmation.\n'
            'Use --vm NAME, ID, a comma-separated list, all-enabled (default), or all.\n'
            'Manual work: omit --y to keep confirmation. All safety checks still apply.\n'
            'Add --installapps to install the apps for the VM tags before the app snapshot.\n\n'
            + '\n\n'.join(mode_message(mode) for mode in MODE_STEPS))
