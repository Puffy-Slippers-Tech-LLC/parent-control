package onpc_active_grant_disable;
use strict;
use warnings;
use onpc_progress ();
use onpc_journey ();
use onpc_gdm ();
use onpc_parent ();
use onpc_app_rows ();
use onpc_plasma_lifecycle ();
use onpc_request_flow ();
use onpc_desktop_session ();
use onpc_sddm ();
use onpc_text ();

sub run {
    onpc_progress::operation('Qualifying active-grant disable transitions');
    my ($exchange, $declared, $challenges, $binding, $provider, $request) = @_;
    die 'active-grant-disable:arguments' unless @_ == 6 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH'
        && defined($binding) && ($binding eq 'engineering' || $binding eq 'public')
        && ($provider eq 'gdm' && !defined($request) || $binding eq 'engineering'
            && $provider eq 'plasmalogin' && ref($request) eq 'ARRAY'
            && join(',', @$request) eq 'child,parent,1200,1');
    my $plasma = $provider eq 'plasmalogin';
    my $journey = onpc_journey->new(exchange => $exchange,
        prefix => 'active-grant-disable-' . $binding, review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    if ($plasma) {
        $journey->{provider} = $provider;
        $journey->{kiosk_request} = $request;
        onpc_plasma_lifecycle::parent_window($journey, 'child');
        $journey->seen('allowance-configured');
    } else {
        $journey->consume_observation('allowance-configured', onpc_parent::set_allowance(
            $journey, 'gdm', 'parent', 'fresh', 'new', 'child', 0, 0, 1));
    }
    $journey->seen('apps-page');
    for my $edit (['H', 'match-hard-precise', 'permanent', 'hard'],
                  ['S', 'match-soft-wildcard', 'conditional', 'soft']) {
        onpc_app_rows::edit_policy($journey, onpc_app_rows::fixture_app($edit->[0]),
            @$edit[1 .. 3], [], 1);
    }
    onpc_text::replace_text($journey, 'catalogue-clear', 'setup-clear');
    $journey->seen('saved-policy');
    if ($plasma) {
        onpc_plasma_lifecycle::leave($journey, 'setup-leave', 1);
        onpc_sddm::station_grant($journey, 'fixture-child', $request->[2], $request->[3]);
        onpc_plasma_lifecycle::enter($journey, 'child', 'child-entry');
    } elsif ($binding eq 'engineering') {
        # End Parent's background polling before the probe restarts the broker.
        my $leave = $journey->scope('setup-leave');
        onpc_desktop_session::log_out($leave, $leave->seen('desktop'));
    } else {
        $journey->seen($_) for qw(setup-switch setup-greeter);
    }
    unless ($plasma) {
        my $seconds = $binding eq 'engineering' ? 1200 : 600;
        onpc_request_flow::obtain_time($journey, 'default', 'fixture-child', 'fixture-parent', $seconds, 1, 'automatic');
        onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'success', 'child-entry');
    }
    $journey->seen('child-countdown');
    onpc_app_rows::native_activity_entry($journey, 'activity', 'command', 'child', 0);
    if ($binding eq 'engineering') {
        $journey->finish();
        return;
    }
    $journey->seen($_) for qw(child-switch child-greeter);
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'parent-return');
    $journey->consume_observation('supplied-parent-retained', onpc_parent::open_for_child(
        $journey, 'desktop', 'same-user', 'retained', 'child', 'supplied', 0));
    $journey->seen($_) for qw(granted-policy disabled disabled-saved disabled-policy
        parent-switch disabled-greeter);
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'retained', 'success', 'child-return');
    onpc_app_rows::native_activity_resume($journey, 'resumed');
    $journey->finish();
}
1;
