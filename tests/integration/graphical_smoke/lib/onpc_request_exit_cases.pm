package onpc_request_exit_cases;
use strict;
use warnings;
use onpc_progress ();
use onpc_gdm ();
use onpc_parent ();
use onpc_password ();
use onpc_desktop_session ();
use onpc_app_rows ();
use onpc_request_flow ();
use onpc_request_exit ();
use onpc_journey ();

sub _reopen_kiosk_request {
    my ($journey) = @_;
    onpc_gdm::enter_station($journey, 'cancel-');
    for my $stage (qw(open-request-tab open-remembered)) {
        $journey->consume_observation($stage, $journey->seen($stage));
    }
}

sub _open_overlay_request {
    my ($journey) = @_;
    $journey->invoke($_) for qw(open-entry-launch open-entry-tab open-entry-form);
}

sub run_kiosk {
    onpc_progress::operation('Preparing a kiosk request and taking its declared exit');
    my ($exchange, $declared, $challenges, $request) = @_;
    die 'kiosk-exit:arguments' unless @_ == 4 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'kiosk-request-exit-case', review => 0);
    $journey->{kiosk_request} = $request;
    die 'kiosk-exit:request' unless onpc_password::request_exit_approval($journey, 'kiosk');
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $selected = onpc_parent::open_for_child($journey, 'gdm', 'fresh', 'new', 'child');
    $journey->consume_observation('parent-selected', $selected);
    onpc_request_flow::daily_station_entry($journey);
    my $cancel = $journey->scope('cancel-exit');
    onpc_request_flow::prepare($cancel, 'open', 'open', 'default',
        'fixture-child', 'fixture-parent', 75, 1, 'compact');
    $cancel->seen($_) for qw(cancel-action cancel-returned);
    my $close = $journey->scope('close-exit');
    _reopen_kiosk_request($close);
    onpc_request_exit::escape($close);
    _reopen_kiosk_request($journey);
    for my $stage (qw(open-exclude-soft open-estimate)) {
        $journey->consume_observation($stage, $journey->seen($stage));
    }
    onpc_request_flow::approve($journey, 'fixture-child', 'fixture-parent', 75, 0, 'immediate');
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    $journey->consume_observation('countdown', $journey->seen('countdown'));
    $journey->finish();
}

sub run_overlay {
    onpc_progress::operation('Exiting the child overlay and resuming the original activity');
    my ($exchange, $declared, $challenges, $request) = @_;
    die 'overlay-exit:arguments' unless @_ == 4 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'overlay-request-exit-case', review => 0);
    $journey->{overlay_request} = $request;
    die 'overlay-exit:request' unless onpc_password::request_exit_approval($journey, 'overlay');
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->consume_observation('allowance-configured', $journey->seen('allowance-configured'));
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    my $activity = onpc_app_rows::native_activity_entry($journey, 'activity', 'command');
    my $cancel = $journey->scope('cancel-exit');
    _open_overlay_request($cancel);
    onpc_request_flow::prepare($cancel, 'open', 'open', 'default',
        'fixture-child', 'fixture-parent', 75, 1, 'overlay');
    $cancel->seen($_) for qw(cancel cancel-returned);
    onpc_app_rows::native_activity_resume($cancel, 'resumed');
    my $close = $journey->scope('close-exit');
    _open_overlay_request($close);
    onpc_request_exit::escape($close);
    onpc_app_rows::native_activity_resume($close, 'resumed');
    _open_overlay_request($journey);
    for my $stage (qw(open-exclude-soft open-estimate)) {
        $journey->consume_observation($stage, $journey->seen($stage));
    }
    onpc_request_flow::overlay_approve($journey, 'immediate');
    onpc_app_rows::native_activity_resume($journey, 'resumed');
    $journey->seen('countdown');
    onpc_app_rows::native_finish_app($activity);
    $journey->finish();
}
1;
