package onpc_plasma_expiry_station;
# E2E-076 on Kubuntu: matches plasma_expiry_station.PLAN stage for stage. The
# controller owns every observation, wait and the natural lock.
use strict;
use warnings;
use onpc_gdm ();
use onpc_journey ();
use onpc_parent ();
use onpc_plasma_lifecycle ();
use onpc_progress ();
use onpc_request_flow ();
use onpc_sddm ();

# Parent selects Riley in the open Parent window.
sub _select {
    my ($journey) = @_;
    $journey->seen($_) for qw(parent-command parent-window);
    $journey->consume_observation('parent-selected', onpc_parent::select_child($journey, 'child',
        $journey->seen('child-picker-opened'), 'child-picker-opened', 'child-choice-highlighted',
        'parent-selected'));
}

sub run {
    onpc_progress::operation('Letting Riley’s time run out on Plasma and returning to the same work');
    my ($exchange, $invocations, $challenges, $request) = @_;
    die 'plasma-expiry-station:plan' unless @_ == 4 && ref($exchange) eq 'CODE' && ref($invocations) eq 'ARRAY'
        && ref($challenges) eq 'HASH' && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,1200,0';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'kubuntu-plasma-expiry-station', review => 0);
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    $journey->{kiosk_request} = $request;
    onpc_gdm::reattach_functional();
    my @choices = ('fixture-child', 'fixture-parent', 1200, 0);

    # Jordan's work waits behind a lock; Jamie gives Riley no daily time.
    onpc_plasma_lifecycle::enter($journey, 'other-child', 'peer');
    $journey->seen("peer-work-$_") for qw(command opened submit submitted capture);
    onpc_plasma_lifecycle::leave($journey, 'peer-leave');
    onpc_sddm::sign_in($journey, 'parent');
    _select($journey);
    $journey->seen($_) for qw(allowance-configured saved-settings);
    onpc_plasma_lifecycle::leave($journey, 'setup-leave');

    # The first grant; Jamie reads its end and signs out.
    my $grant = $journey->scope('grant');
    $grant->{kiosk_request} = ['child', 'parent', 900, 0];
    onpc_sddm::station_grant($grant, 'fixture-child', 900, 0);
    onpc_plasma_lifecycle::enter($journey, 'parent', 'deadline');
    $journey->seen('deadline-balance');
    onpc_plasma_lifecycle::leave($journey, 'deadline-leave', 1);

    # Riley's work, untouched until the desktop locks itself.
    onpc_plasma_lifecycle::enter($journey, 'child', 'child');
    $journey->seen($_) for qw(panels-removed work-command work-opened work-submit work-submitted work-capture
        expiry-wait expiry-lock);
    onpc_sddm::locker_unlock($journey, 'expired', 'time-denied');
    $journey->seen('expired-return');

    # Jordan, zero readings, a cancelled approval and a real one.
    onpc_plasma_lifecycle::enter($journey, 'other-child', 'peer-return');
    $journey->seen("peer-resume-$_") for qw(opened submit submitted);
    onpc_plasma_lifecycle::leave($journey, 'peer-final', 1);
    onpc_plasma_lifecycle::enter($journey, 'parent', 'zero-parent');
    _select($journey->scope('zero-parent'));
    $journey->seen('zero-balance');
    onpc_plasma_lifecycle::leave($journey, 'zero-leave');
    onpc_sddm::enter_station($journey->scope('zero'));
    $journey->seen($_) for qw(zero-child zero-tab zero-read);
    my $cancel = $journey->scope('cancelled');
    $cancel->{kiosk_request} = $request;
    $cancel->seen('request-tab');
    onpc_request_flow::prepare($cancel, 'new', 'open', 'observed', @choices, 'kiosk');
    $cancel->consume_observation('prompt', $cancel->seen('prompt'));
    $cancel->seen($_) for qw(tab read);
    $journey->seen('request-tab');
    onpc_request_flow::prepare($journey, 'new', 'open', 'observed', @choices, 'kiosk');
    onpc_request_flow::approve($journey, @choices, 'automatic');

    # Jamie gives daily time; Riley returns to the same work.
    onpc_plasma_lifecycle::enter($journey, 'parent', 'running');
    $journey->seen($_) for qw(running-balance daily-thirty daily-balance);
    onpc_plasma_lifecycle::leave($journey, 'running-leave');
    onpc_plasma_lifecycle::enter($journey, 'child', 'returned');
    $journey->seen($_) for qw(returned-panels returned-work-opened returned-work-submit returned-work-submitted);
    onpc_plasma_lifecycle::leave($journey, 'returned-leave');

    # Daily time charged, held, and charged once more across the timer's end.
    onpc_plasma_lifecycle::enter($journey, 'parent', 'charged');
    $journey->seen($_) for qw(charged-balance held-balance);
    onpc_plasma_lifecycle::leave($journey, 'charged-leave');
    onpc_plasma_lifecycle::enter($journey, 'child', 'final');
    $journey->seen($_) for qw(final-panels final-work-opened final-work-submit final-work-submitted after-grant
        after-work-opened after-work-submit after-work-submitted);
    onpc_plasma_lifecycle::leave($journey, 'after-leave');
    onpc_plasma_lifecycle::enter($journey, 'parent', 'resumed');
    $journey->seen('resumed-balance');
    $journey->finish();
}

1;
