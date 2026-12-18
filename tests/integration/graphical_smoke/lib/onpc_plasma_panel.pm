package onpc_plasma_panel;
# E2E-077 on Kubuntu: matches plasma_panel_toggle's plans stage for stage. The
# controller owns every observation, panel reading, wait and station action.
use strict;
use warnings;
use onpc_gdm ();
use onpc_journey ();
use onpc_parent ();
use onpc_plasma_lifecycle ();
use onpc_progress ();
use onpc_request_flow ();
use onpc_sddm ();

# Matches plasma_panel_toggle.parent_visit.
sub _visit {
    my ($journey, $name) = @_;
    onpc_plasma_lifecycle::enter($journey, 'parent', $name);
    $journey->seen("$name-$_") for qw(parent-command parent-window);
    my $section = $journey->scope($name);
    $section->consume_observation('parent-selected', onpc_parent::select_child($section, 'child',
        $section->seen('child-picker-opened'), 'child-picker-opened', 'child-choice-highlighted',
        'parent-selected'));
}

# Matches plasma_panel_toggle.child_return.
sub _return {
    my ($journey, $name) = @_;
    onpc_plasma_lifecycle::enter($journey, 'child', $name);
    $journey->seen("$name-$_") for qw(panel countdown);
}

# plasma_panel_toggle.PANEL_PLAN, without fixture apps or their rules, or with
# `$full` the case's PLAN: app rules, the game, both warning intervals and Pause timer.
sub run {
    my ($full, @rest) = @_;
    onpc_progress::operation('Turning Riley’s limit on, off and on again beside Riley’s running Plasma desktop');
    die 'plasma-panel:plan' unless @rest == 4;
    _run($full ? 'plasma-panel-toggle-and-request' : 'kubuntu-plasma-panel', $full, @rest);
}

sub _run {
    my ($prefix, $full, $exchange, $invocations, $challenges, $request) = @_;
    my $apps = $full;
    die 'plasma-panel:plan' unless ref($exchange) eq 'CODE' && ref($invocations) eq 'ARRAY'
        && ref($challenges) eq 'HASH' && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,600,1';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => $prefix, review => 0);
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    $journey->{overlay_request} = $request;
    onpc_gdm::reattach_functional();

    # Riley's desktop before any limit; Qt accessibility from the next sign-in.
    onpc_plasma_lifecycle::enter($journey, 'child', 'child');
    $journey->seen($_) for qw(stock-panel accessibility);
    onpc_plasma_lifecycle::leave($journey, 'child-leave');

    # On: one hour, the notice and H Hard, S Soft; Riley's panel gains the countdown.
    _visit($journey, 'enable');
    $journey->seen($_) for qw(enable-toggle enable-saved enable-allowance enable-allowance-read enable-settings
        enable-time notice);
    $journey->seen($_) for $apps ? qw(apps-page hard hard-row soft soft-row) : ();
    onpc_plasma_lifecycle::leave($journey, 'enable-leave', 1);
    _return($journey, 'on');
    onpc_plasma_lifecycle::leave($journey, 'on-leave');

    # A station grant, then Off on the running desktop and at a fresh sign-in.
    {
        # The plan binds the station grant's own stages to this request.
        local $journey->{kiosk_request} = ['child', 'parent', 1200, 0];
        onpc_sddm::station_grant($journey, 'fixture-child', 1200, 0);
    }
    _visit($journey, 'off');
    $journey->seen($_) for qw(off-time off-toggle off-saved off-settings);
    $journey->seen($_) for $apps ? qw(off-apps-page off-hard-row) : ();
    onpc_plasma_lifecycle::leave($journey, 'off-leave', 1);
    _return($journey, 'cleared');
    $journey->seen('cleared-logout');
    onpc_plasma_lifecycle::enter($journey, 'child', 'fresh-off');
    $journey->seen($_) for qw(fresh-off-panel fresh-off-countdown);
    onpc_plasma_lifecycle::leave($journey, 'fresh-off-leave');

    # On again, then Riley's panel choices.
    _visit($journey, 'again');
    $journey->seen($_) for qw(again-toggle again-saved again-settings again-time);
    onpc_plasma_lifecycle::leave($journey, 'again-leave', 1);
    _return($journey, 'back');
    $journey->seen($_) for qw(move moved-countdown menu animation-set animation-read);

    # The countdown hides on lock and behind SDDM, and returns with Riley.
    $journey->seen($_) for qw(panel-bound hide-lock locked-countdown hide-return greeter-countdown);
    onpc_plasma_lifecycle::enter($journey, 'child', 'shown');
    $journey->seen('panel-restored');

    # The request window from the countdown, raised again, then cancelled.
    $journey->seen($_) for qw(request-launch request-window open-choices open-estimate request-again
        again-estimate request-cancel request-closed cancel-countdown);
    if (!$full) {
        _approval($journey, 'first', $request);
        return $journey->finish();
    }

    # Riley's full-screen game, then each approval's warning and game-time lock.
    $journey->seen("game-$_") for qw(command opened mode move moved resume resumed);
    for my $name (qw(first second)) {
        _approval($journey, $name, $request);
        $journey->seen($_) for ("$name-locked-countdown", "$name-return");
        onpc_plasma_lifecycle::enter($journey, 'child', "$name-back");
        $journey->seen("$name-back-countdown");
    }

    # Pause timer from the overlay: the warning cancelled, then confirmed. The
    # station reads the saved time twice; Riley signs in and Jamie reads H's rule.
    $journey->seen($_) for qw(pause-launch pause-window pause-form pause-tab pause-read pause-warning pause-kept
        pause-reread pause-again pause-confirm);
    onpc_sddm::enter_station($journey->scope('saved'));
    $journey->seen($_) for qw(saved-child saved-tab saved-read saved-reread saved-cancel saved-returned);
    onpc_plasma_lifecycle::enter($journey, 'child', 'resumed');
    $journey->seen($_) for qw(resumed-countdown resumed-animation);
    onpc_plasma_lifecycle::leave($journey, 'resumed-leave');
    _visit($journey, 'rules');
    $journey->seen($_) for qw(rules-apps-page rules-hard-row);
    onpc_plasma_lifecycle::leave($journey, 'rules-leave', 1);
    $journey->finish();
}

# Matches plasma_panel_toggle.approval: Jamie approves in KDE's password prompt.
sub _approval {
    my ($journey, $name, $request) = @_;
    my $section = $journey->scope($name);
    $section->{overlay_request} = $request;
    $section->seen($_) for qw(launch window new-choices new-estimate);
    onpc_request_flow::shell_approve($section);
    $section->seen($_) for qw(closed countdown);
}

1;
