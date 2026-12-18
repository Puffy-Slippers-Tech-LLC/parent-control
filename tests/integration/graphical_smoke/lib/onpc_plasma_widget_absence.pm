package onpc_plasma_widget_absence;
# E2E-078 and E2E-079 on Kubuntu: matches plasma_widget_absence's plans stage
# for stage. The controller owns every observation, widget fault, wait and the
# natural lock.
use strict;
use warnings;
use onpc_gdm ();
use onpc_journey ();
use onpc_parent ();
use onpc_plasma_lifecycle ();
use onpc_progress ();
use onpc_request_flow ();
use onpc_sddm ();

# Parent selects Riley in a new Parent window.
sub _select {
    my ($journey) = @_;
    $journey->seen($_) for qw(parent-command parent-window);
    $journey->consume_observation('parent-selected', onpc_parent::select_child($journey, 'child',
        $journey->seen('child-picker-opened'), 'child-picker-opened', 'child-choice-highlighted',
        'parent-selected'));
}

# Matches plasma_widget_absence.parent_visit.
sub _visit {
    my ($journey, $name) = @_;
    onpc_plasma_lifecycle::enter($journey, 'parent', $name);
    _select($journey->scope($name));
}

# Matches plasma_widget_absence.refused.
sub _refused {
    my ($journey, $name) = @_;
    $journey->seen("$name-$_") for qw(hard-refused soft-refused);
}

sub run {
    my ($variant, $exchange, $invocations, $challenges, $request) = @_;
    die 'widget-absence:plan' unless @_ == 5 && ref($exchange) eq 'CODE' && ref($invocations) eq 'ARRAY'
        && ref($challenges) eq 'HASH' && ref($request) eq 'ARRAY'
        && ($variant eq 'uninstalled' && join(',', @$request) eq 'child,parent,600,1'
            || $variant eq 'crashed' && join(',', @$request) eq 'child,parent,1200,0');
    my $journey = onpc_journey->new(exchange => $exchange, review => 0,
        prefix => $variant eq 'crashed' ? 'kubuntu-limits-after-widget-crash' : 'kubuntu-limits-without-widget');
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    return $variant eq 'crashed' ? _crashed($journey, $request) : _uninstalled($journey, $request);
}

sub _uninstalled {
    my ($journey, $request) = @_;
    onpc_progress::operation('Using Riley’s limits on Plasma with the countdown widget uninstalled');
    $journey->{overlay_request} = $request;

    # Accessibility for the next sign-in; the applet's files are hidden while
    # everyone is signed out.
    onpc_plasma_lifecycle::enter($journey, 'child', 'child');
    $journey->seen($_) for qw(accessibility child-logout signed-out isolate);

    # Limits off, S opens. Jamie turns them on with an hour, H Hard and S Soft.
    onpc_plasma_lifecycle::enter($journey, 'child', 'off');
    $journey->seen($_) for qw(off-absent soft-app-command soft-app-opened soft-app-submit soft-app-submitted);
    onpc_plasma_lifecycle::leave($journey, 'off-leave');
    _visit($journey, 'enable');
    $journey->seen($_) for qw(enable-toggle enable-saved enable-allowance enable-allowance-read enable-settings
        enable-time apps-page hard hard-row soft soft-row);
    onpc_plasma_lifecycle::leave($journey, 'enable-leave', 1);
    onpc_plasma_lifecycle::enter($journey, 'child', 'on');
    $journey->seen($_) for qw(on-absent enable-warning soft-app-closed);
    _refused($journey, 'on');
    $journey->seen("work-$_") for qw(command opened submit submitted capture);
    onpc_plasma_lifecycle::leave($journey, 'on-leave');
    onpc_plasma_lifecycle::enter($journey, 'other-child', 'peer');
    $journey->seen("peer-app-$_") for qw(command opened submit submitted);
    onpc_plasma_lifecycle::leave($journey, 'peer-leave', 1);

    # The request window by command; Jamie approves in KDE's prompt. Game time
    # ends with the desktop locked; Riley returns from SDDM.
    onpc_plasma_lifecycle::enter($journey, 'child', 'request');
    $journey->seen($_) for qw(request-absent request-launch request-form new-choices new-estimate);
    onpc_request_flow::shell_approve($journey);
    $journey->seen($_) for qw(request-closed approved-hard-refused soft-use-command soft-use-opened soft-use-submit
        soft-use-submitted soft-end-wait soft-end-lock soft-end-return);
    onpc_plasma_lifecycle::enter($journey, 'child', 'back');
    $journey->seen($_) for qw(back-absent back-soft-closed);
    _refused($journey, 'back');

    # Pause timer by command, the station's saved time and a fresh sign-in.
    $journey->seen($_) for qw(pause-launch pause-form pause-tab pause-read pause-reread pause-warning
        pause-confirm);
    onpc_sddm::enter_station($journey->scope('saved'));
    $journey->seen($_) for qw(saved-child saved-tab saved-read saved-reread saved-cancel saved-returned);
    onpc_plasma_lifecycle::enter($journey, 'child', 'resumed');
    $journey->seen($_) for qw(resumed-absent resumed-overlay-launch resumed-overlay-form resumed-tab resumed-read
        resumed-cancel resumed-closed);
    _refused($journey, 'resumed');
    $journey->seen('restore');
    $journey->finish();
}

sub _crashed {
    my ($journey, $request) = @_;
    onpc_progress::operation('Keeping Riley’s limits on Plasma after the countdown’s shell crashes');
    $journey->{kiosk_request} = $request;
    my @choices = ('fixture-child', 1200, 0);

    # Accessibility for the next sign-in; Jordan's work; Jamie gives no daily time.
    onpc_plasma_lifecycle::enter($journey, 'child', 'child');
    $journey->seen($_) for qw(accessibility child-logout);
    onpc_plasma_lifecycle::enter($journey, 'other-child', 'peer');
    $journey->seen("peer-work-$_") for qw(command opened submit submitted capture);
    onpc_plasma_lifecycle::leave($journey, 'peer-leave');
    onpc_sddm::sign_in($journey, 'parent');
    _select($journey);
    $journey->seen($_) for qw(allowance-configured saved-settings apps-page hard hard-row soft soft-row);
    onpc_plasma_lifecycle::leave($journey, 'setup-leave');

    # A station grant; Jamie reads its end. Riley's fresh desktop has the countdown.
    my $limit = $journey->scope('limit');
    $limit->{kiosk_request} = $request;
    onpc_sddm::station_grant($limit, @choices);
    onpc_plasma_lifecycle::enter($journey, 'parent', 'deadline');
    $journey->seen('granted-balance');
    onpc_plasma_lifecycle::leave($journey, 'deadline-leave', 1);
    onpc_plasma_lifecycle::enter($journey, 'child', 'working');
    $journey->seen($_) for qw(working-panel working-countdown);
    $journey->seen("work-$_") for qw(command opened submit submitted capture);
    $journey->seen('working-hard-refused');

    # The shell crashes with its restart held; the desktop locks at the grant's end.
    $journey->seen($_) for qw(restart-hold shell-crash crashed-work-opened crashed-work-submit
        crashed-work-submitted crashed-soft-refused expiry-wait expiry-lock);
    onpc_sddm::locker_unlock($journey, 'expired', 'time-denied');
    $journey->seen($_) for qw(expired-absent expired-return);

    # Jordan's work, Jamie's zero reading, the station's approval and Riley's
    # return; the shell restarts.
    onpc_plasma_lifecycle::enter($journey, 'other-child', 'peer-return');
    $journey->seen("peer-resume-$_") for qw(opened submit submitted);
    onpc_plasma_lifecycle::leave($journey, 'peer-final', 1);
    _visit($journey, 'ended');
    $journey->seen('ended-balance');
    onpc_plasma_lifecycle::leave($journey, 'ended-leave');
    onpc_sddm::station_grant($journey, @choices);
    onpc_plasma_lifecycle::enter($journey, 'parent', 'running');
    $journey->seen('running-balance');
    onpc_plasma_lifecycle::leave($journey, 'running-leave', 1);
    onpc_plasma_lifecycle::enter($journey, 'child', 'returned');
    $journey->seen($_) for qw(returned-absent returned-work-opened returned-work-submit returned-work-submitted
        returned-soft-refused restart-release released-panel released-countdown released-signals);
    onpc_plasma_lifecycle::leave($journey, 'released-leave');
    $journey->finish();
}

1;
