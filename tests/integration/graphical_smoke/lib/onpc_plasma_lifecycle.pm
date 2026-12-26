package onpc_plasma_lifecycle;
# E2E-022 lifecycle histories on Plasma, at Kubuntu's SDDM and Fedora KDE's
# Plasma Login Manager. Each run_* matches the Plasma plan of its case module
# stage for stage; the controller owns every observation, wait, suspend and reboot.
use strict;
use warnings;
use onpc_app_rows ();
use onpc_gdm ();
use onpc_journey ();
use onpc_parent ();
use onpc_progress ();
use onpc_request_flow ();
use onpc_sddm ();

my @app_rules = (['A', 'match-precise', 'allowed'], ['H', 'match-hard-precise', 'permanent'],
    ['S', 'match-soft-wildcard', 'conditional']);

# Matches journey_blocks.sddm_desktop.
sub enter {
    my ($journey, $role, $name) = @_;
    $journey->seen("$name-entry-guard");
    onpc_sddm::sign_in($journey, $role, $name, undef, 'desktop');
}

# Matches journey_blocks.plasma_leave, with `$logout` true for its sign-out.
sub leave {
    my ($journey, $name, $logout) = @_;
    $journey->seen("$name-$_") for $logout ? 'logout' : qw(lock return);
}

# Matches kubuntu_sddm_sign_in.parent_window.
sub parent_window {
    my ($journey, $child) = @_;
    onpc_sddm::sign_in($journey, 'parent');
    $journey->seen($_) for qw(parent-command parent-window);
    $journey->consume_observation('parent-selected', onpc_parent::select_child($journey, $child,
        $journey->seen('child-picker-opened'), 'child-picker-opened', 'child-choice-highlighted',
        'parent-selected'));
}

# A real station grant under `$prefix`, bound to its own request choices.
sub _grant {
    my ($journey, $role, $seconds, $soft) = @_;
    $journey->{kiosk_request} = [$role, 'parent', $seconds, $soft];
    onpc_sddm::station_grant($journey, $role eq 'child' ? 'fixture-child' : 'existing-fixture-child',
        $seconds, $soft);
}

# One history at a Plasma login manager, bound to its `$expected` station request.
sub journey {
    my ($history, $expected, $exchange, $invocations, $challenges, $request, $provider) = @_;
    die 'plasma-lifecycle:plan' unless @_ == 7 && ref($exchange) eq 'CODE' && ref($invocations) eq 'ARRAY'
        && ref($challenges) eq 'HASH' && ref($request) eq 'ARRAY' && join(',', @$request) eq $expected
        && $provider =~ /\A(?:sddm|plasmalogin)\z/;
    my $journey = onpc_journey->new(exchange => $exchange, review => 0,
        prefix => ($provider eq 'sddm' ? 'kubuntu-' : 'fedora-') . $history);
    $journey->{provider} = $provider;
    $journey->{kiosk_request} = [@$request];
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    return $journey;
}

# Parent selects `$child` again in the open Parent window, under `$prefix`.
sub _select {
    my ($journey, $prefix, $child) = @_;
    my $section = $journey->scope($prefix);
    $section->consume_observation('parent-selected', onpc_parent::select_child($section, $child,
        $section->seen('child-picker-opened'), 'child-picker-opened', 'child-choice-highlighted',
        'parent-selected'));
}

# Matches app_restart_active.parent_visit: a fresh entry and a new Parent window on Jordan.
sub parent_visit {
    my ($journey, $name) = @_;
    enter($journey, 'parent', $name);
    $journey->seen("$name-$_") for qw(parent-command parent-window);
    _select($journey, $name, 'existing');
}

# app_restart_active.plasma_setup. `$mode` adds the history's own stages.
sub _active_setup {
    my ($journey, $mode) = @_;
    parent_window($journey, 'existing');
    onpc_app_rows::named_app_set($journey, 'desktop', 'open', 'retained', 'existing', [@app_rules], 'rules',
        'parent');
    _select($journey, 'riley-setup', 'child');
    $journey->seen('riley-time');
    $journey->seen('riley-policy-before') if $mode eq 'reboot';
    _select($journey, 'jordan-setup', 'existing');
    $journey->seen($_) for qw(no-grant jordan-time);
    $journey->seen('prepared-policy') if $mode eq 'idle';
    leave($journey, 'setup-leave');
    onpc_sddm::enter_station($journey->scope('seed-station'));
    $journey->seen($_) for qw(seed-riley-select seed-riley-parent seed-station-cancel seed-station-returned);
    enter($journey, 'child', 'seed-riley');
    $journey->seen("seed-riley-form-$_") for qw(launch approver custom text apps read cancel returned);
    if ($mode eq 'reboot') {
        $journey->seen($_) for qw(layout-saved riley-animation-set riley-animation-read riley-before-app-command
            riley-before-app-opened riley-before-app-submit riley-before-app-submitted);
    }
    leave($journey, 'seed-riley-leave', 1);
    if ($mode eq 'reboot') {
        enter($journey, 'parent', 'riley-policy-entry');
        _select($journey, 'riley-policy-select', 'child');
        $journey->seen('riley-policy-after');
        _select($journey, 'riley-policy-finish', 'existing');
        leave($journey, 'riley-policy-leave');
    }
    _grant($journey->scope('request'), 'other-child', $mode eq 'idle' ? 600 : 1200, 1);
    unless ($mode eq 'idle') {
        enter($journey, 'parent', 'issued-return');
        $journey->seen('issued-policy');
        leave($journey, 'issued-leave');
    }
    enter($journey, 'other-child', 'original-entry');
    $journey->seen('original-countdown');
    $journey->seen($_) for $mode eq 'reboot' ? qw(jordan-animation-set jordan-animation-read) : ();
    $journey->seen("original-$_") for qw(command opened submit submitted capture);
    $journey->seen("jordan-$_") for qw(launch custom text apps read cancel returned);
    leave($journey, 'original-leave');
    onpc_sddm::enter_station($journey->scope('capture-station'));
    $journey->seen($_) for qw(capture-jordan capture-riley-select capture-riley capture-cancel capture-returned);
    unless ($mode eq 'idle') {
        enter($journey, 'parent', 'before-parent');
        $journey->seen('before-policy');
    }
}

# app_restart_active.plasma_return, from the Parent window on Jordan.
sub _active_return {
    my ($journey, $mode) = @_;
    my $fresh = $mode eq 'reboot';
    _select($journey, 'returned-jordan', 'existing');
    $journey->seen('returned-policy');
    _select($journey, 'returned-riley', 'child');
    $journey->seen('returned-riley-settings');
    _select($journey, 'final-jordan', 'existing');
    leave($journey, 'returned-parent-leave', 1);
    onpc_sddm::enter_station($journey->scope('returned-station'));
    $journey->seen('returned-riley');
    $journey->seen('returned-display') if $fresh;
    $journey->seen($_) for qw(returned-jordan-select returned-jordan returned-cancel returned-greeter);
    enter($journey, 'child', 'returned-riley-entry');
    $journey->seen('returned-riley-animation') if $fresh;
    $journey->seen("returned-riley-form-$_") for qw(launch read cancel returned);
    $journey->seen("riley-after-app-$_") for $fresh ? qw(command opened submit submitted) : ();
    leave($journey, 'returned-riley-leave', 1);
    unless ($mode eq 'idle') {
        parent_visit($journey, 'final-parent');
        $journey->seen('final-policy');
        leave($journey, 'final-parent-leave', 1);
    }
    enter($journey, 'other-child', 'returned-jordan-entry');
    $journey->seen('returned-jordan-animation') if $fresh;
    $journey->seen("returned-jordan-form-$_") for qw(launch read cancel returned);
    if ($fresh) {
        $journey->seen("new-allowed-$_") for qw(command opened submit submitted);
    } else {
        $journey->seen("resume-$_") for qw(opened submit submitted);
        $journey->seen($_) for $mode eq 'idle' ? () : qw(original-close original-closed);
    }
    unless ($mode eq 'idle') {
        $journey->seen('hard-command');
        $journey->seen("soft-$_") for qw(command opened submit submitted);
        $journey->seen('final-countdown');
    }
}

# suspend_wake_active.plasma_suspend_plan: Jordan wakes with the same approved
# time, work and both forms' remembered choices.
sub run_suspend_wake_active {
    onpc_progress::operation('Waking the child with the same approved time, work and saved choices');
    my $journey = journey('suspend-wake-active', 'other-child,parent,1200,1', @_);
    _active_setup($journey, 'suspend');
    leave($journey, 'boundary-parent-leave');
    enter($journey, 'other-child', 'boundary-child');
    $journey->seen($_) for qw(boundary-countdown suspend wake-session wake-return);
    enter($journey, 'other-child', 'wake-child');
    $journey->seen($_) for qw(returned-session wake-countdown wake-resume-opened wake-resume-submit
        wake-resume-submitted);
    leave($journey, 'wake-leave');
    enter($journey, 'parent', 'boundary-parent');
    _active_return($journey, 'suspend');
    $journey->finish();
}

# app_restart_active.plasma_reboot_plan: after the restart everyone enters
# fresh to the same approved time, saved choices and Riley's station layout.
sub run_reboot_active {
    onpc_progress::operation('Restarting the computer with the same approved time and saved choices');
    my $journey = journey('reboot-active', 'other-child,parent,1200,1', @_);
    _active_setup($journey, 'reboot');
    # The controller restarts the computer from Parent's unlocked desktop.
    $journey->seen('reboot-requested');
    $journey->consume_observation('reboot-greeter', $journey->invoke('reboot-greeter'));
    enter($journey, 'parent', 'boundary-parent-entry');
    $journey->seen("boundary-parent-launch-$_") for qw(parent-command parent-window);
    _active_return($journey, 'reboot');
    $journey->finish();
}

# idle_active_expired.plasma_idle_plan: Jordan returns early from idle, the ten
# minutes then run out and only a real approval brings back the same work.
sub run_idle_active_expired {
    onpc_progress::operation('Returning early from idle, then recovering after the same deadline');
    my $journey = journey('idle-active-expired', 'other-child,parent,1200,1', @_);
    _active_setup($journey, 'idle');
    enter($journey, 'other-child', 'early-child');
    $journey->seen($_) for qw(early-idle early-countdown early-resume-opened early-resume-submit
        early-resume-submitted);
    leave($journey, 'early-leave');
    enter($journey, 'parent', 'early-parent');
    _active_return($journey, 'idle');
    $journey->seen($_) for qw(tour-countdown expiry-wait expiry-lock expired-return);
    parent_visit($journey, 'expired-parent');
    $journey->seen('expired-policy');
    leave($journey, 'expired-parent-leave');
    $journey->seen('denied-child-entry-guard');
    onpc_sddm::sign_in($journey, 'other-child', 'denied-child', undef, 'time-denied');
    $journey->seen('denied-retained');
    onpc_sddm::enter_station($journey->scope('recovery-station'));
    $journey->seen('recovery-jordan');
    my @choices = ('existing-fixture-child', 'fixture-parent', 1200, 1);
    my $recovery = $journey->scope('recovery');
    $recovery->{kiosk_request} = ['other-child', 'parent', 1200, 1];
    onpc_request_flow::prepare($recovery, 'new', 'open', 'observed', @choices, 'kiosk');
    onpc_request_flow::approve($recovery, @choices, 'automatic');
    enter($journey, 'parent', 'recovered-parent');
    $journey->seen('recovered-policy');
    leave($journey, 'recovered-parent-leave');
    enter($journey, 'other-child', 'recovered-child');
    $journey->seen($_) for qw(recovered-countdown recovered-resume-opened recovered-resume-submit
        recovered-resume-submitted recovered-hard-command recovered-soft-command recovered-soft-opened
        recovered-soft-submit recovered-soft-submitted);
    $journey->finish();
}

# suspend_wake_expired.plasma_sleep_plan: Riley's ten-minute grant runs out while
# the computer sleeps; Riley's lock screen refuses until a real approval.
sub run_suspend_wake_expired {
    onpc_progress::operation('Letting child time expire during sleep and approving recovery of the same work');
    my $journey = journey('suspend-wake-expired', 'child,parent,1200,0', @_);
    parent_window($journey, 'child');
    onpc_app_rows::named_app_set($journey, 'desktop', 'open', 'retained', 'child', [@app_rules], 'rules',
        'parent');
    $journey->seen($_) for qw(profile-before profile-zero);
    leave($journey, 'setup-leave');
    _grant($journey->scope('profile-request'), 'child', 600, 1);
    enter($journey, 'child', 'original-entry');
    $journey->seen($_) for qw(original-countdown original-command original-opened original-submit
        original-submitted original-capture);
    leave($journey, 'original-leave');
    enter($journey, 'parent', 'before-parent');
    $journey->seen('before-policy');
    leave($journey, 'boundary-parent-leave');
    enter($journey, 'child', 'boundary-child');
    $journey->seen($_) for qw(boundary-activity boundary-countdown expiry-wait suspend-countdown suspend
        wake-session);
    onpc_sddm::locker_unlock($journey, 'wake', 'time-denied');
    $journey->seen($_) for qw(return-greeter retained-after);
    enter($journey, 'parent', 'expired-parent');
    $journey->seen('expired-policy');
    leave($journey, 'expired-parent-leave');
    _grant($journey, 'child', 1200, 0);
    enter($journey, 'parent', 'recovered-parent');
    $journey->seen('recovered-policy');
    leave($journey, 'recovered-parent-leave');
    enter($journey, 'child', 'recovered-child');
    $journey->seen($_) for qw(recovered-countdown resume-opened resume-submit resume-submitted hard-denied
        soft-denied retained-work original-close original-closed allowed-command allowed-opened
        allowed-submit allowed-submitted);
    $journey->finish();
}

1;
