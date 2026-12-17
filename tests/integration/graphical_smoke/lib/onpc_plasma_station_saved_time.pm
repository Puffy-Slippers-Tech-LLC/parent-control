package onpc_plasma_station_saved_time;
# E2E-076 saved time on Kubuntu: matches plasma_station_saved_time.PLAN stage
# for stage. The controller owns every observation, wait and station action.
use strict;
use warnings;
use onpc_gdm ();
use onpc_journey ();
use onpc_parent ();
use onpc_password ();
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
    onpc_progress::operation('Saving, pausing and using Riley’s approved time at the SDDM station');
    my ($exchange, $invocations, $challenges, $request) = @_;
    die 'plasma-station-saved-time:plan' unless @_ == 4 && ref($exchange) eq 'CODE'
        && ref($invocations) eq 'ARRAY' && ref($challenges) eq 'HASH' && ref($request) eq 'ARRAY'
        && join(',', @$request) eq 'child,parent,300,0';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'kubuntu-plasma-station-saved-time',
        review => 0);
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    $journey->{kiosk_request} = $request;
    onpc_gdm::reattach_functional();
    my @choices = ('fixture-child', 'fixture-parent', 300, 0);

    # Jamie gives 30 daily minutes, H Hard and S Soft; Riley opens the work.
    onpc_sddm::sign_in($journey, 'parent');
    _select($journey);
    $journey->seen($_) for qw(allowance-configured saved-settings apps-page hard hard-row soft soft-row
        parent-logout);
    onpc_plasma_lifecycle::enter($journey, 'child', 'child');
    $journey->seen($_) for qw(work-command work-opened work-submit work-submitted work-capture hard-refused
        soft-refused);
    onpc_plasma_lifecycle::leave($journey, 'child-leave');

    # Request & Use Later saves 15 minutes with soft apps.
    onpc_sddm::enter_station($journey->scope('save'));
    $journey->seen($_) for qw(save-child save-tab save-read);
    my $save = $journey->scope('save');
    $save->{kiosk_request} = ['child', 'parent', 900, 1];
    $save->seen('request-tab');
    onpc_request_flow::prepare($save, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', 900, 1,
        'kiosk');
    $save->consume_observation('approval-open', $save->seen('approval-open'));
    onpc_password::enter_kiosk_mate_password($save, 'bound-request');
    $save->consume_observation('approval-success', $save->seen('approval-success'));
    $journey->seen($_) for qw(saved-read saved-reread);

    # Five more minutes to use now: cancelled at the prompt, then approved.
    my $cancel = $journey->scope('cancel');
    $cancel->{kiosk_request} = $request;
    $cancel->seen('request-tab');
    onpc_request_flow::prepare($cancel, 'new', 'open', 'observed', @choices, 'kiosk');
    $cancel->consume_observation('prompt', $cancel->seen('prompt'));
    $cancel->seen($_) for qw(tab read);
    $journey->seen('request-tab');
    onpc_request_flow::prepare($journey, 'new', 'open', 'observed', @choices, 'kiosk');
    onpc_request_flow::approve($journey, @choices, 'automatic');

    # Pause timer while Riley is away.
    onpc_sddm::enter_station($journey->scope('pause'));
    $journey->seen($_) for qw(pause-child pause-tab pause-read pause-reread pause-timer paused-reread
        paused-cancel paused-returned);

    # Jamie reads the saved minutes and takes the daily time away.
    onpc_plasma_lifecycle::enter($journey, 'parent', 'zero');
    _select($journey->scope('zero'));
    $journey->seen($_) for qw(zero-balance zero-allowance zero-saved-settings);
    onpc_plasma_lifecycle::leave($journey, 'zero-leave', 1);

    # Riley's password is refused.
    onpc_sddm::sign_in($journey, 'child', 'denied', undef, 'time-denied');
    $journey->seen('denied-locked');

    # Use saved time once; Riley returns to the same desktop.
    onpc_sddm::enter_station($journey->scope('use'));
    $journey->seen($_) for qw(use-child use-tab use-read use-saved use-returned);
    onpc_plasma_lifecycle::enter($journey, 'child', 'final');
    $journey->seen($_) for qw(soft-app-command soft-app-opened soft-app-submit soft-app-submitted
        soft-app-close soft-app-closed final-work-opened final-work-submit final-work-submitted
        final-hard-refused);
    $journey->finish();
}

1;
