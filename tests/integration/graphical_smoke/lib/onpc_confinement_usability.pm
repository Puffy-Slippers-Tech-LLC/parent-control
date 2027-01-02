package onpc_confinement_usability;
use strict;
use warnings;
use onpc_progress ();
use onpc_journey ();
use onpc_gdm ();
use onpc_parent ();
use onpc_plasma_lifecycle ();
use onpc_request_flow ();
use onpc_sddm ();
use onpc_desktop_session ();

sub parent_return {
    my ($journey, $prefix) = @_;
    if (($journey->{provider} // 'gdm') eq 'gdm') {
        onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', "$prefix-parent");
    } else {
        onpc_plasma_lifecycle::enter($journey, 'parent', "$prefix-parent");
    }
    $journey->consume_observation("$prefix-supplied-parent-retained", onpc_parent::open_for_child(
        $journey, 'desktop', 'same-user', 'retained', 'child', "$prefix-supplied", 0));
}

sub enter_request_tab {
    my ($journey, $prefix) = @_;
    if (($journey->{provider} // 'gdm') eq 'gdm') {
        onpc_gdm::enter_station($journey, 'cancel-');
    } else {
        onpc_sddm::enter_station($journey);
    }
    $journey->seen("$prefix-request-tab");
}

sub leave_parent {
    my ($journey, $prefix) = @_;
    if ($journey->{provider} eq 'gdm') {
        $journey->seen("$prefix-$_") for qw(switch greeter);
    } else {
        onpc_plasma_lifecycle::leave($journey, "$prefix-leave");
    }
}

sub daily_station_setup {
    my ($journey) = @_;
    if ($journey->{provider} eq 'gdm') {
        $journey->consume_observation('parent-selected', onpc_parent::open_for_child(
            $journey, 'gdm', 'fresh', 'new', 'child'));
        onpc_request_flow::daily_station_entry($journey);
    } else {
        $journey->seen('parent-entry-guard');
        onpc_plasma_lifecycle::parent_window($journey, 'child');
        $journey->seen($_) for qw(limit-enabled save-enabled allowance-15-select allowance-15-read time-explanation-read);
        onpc_plasma_lifecycle::leave($journey, 'setup-parent');
        onpc_sddm::enter_station($journey->scope('setup'));
    }
}

sub run {
    onpc_progress::operation('Checking passwordless requests, denial, approval and fresh reentry');
    my ($exchange, $declared, $challenges, $provider) = @_;
    die 'confinement-usability:arguments' unless @_ == 4 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH' && $provider =~ /\A(?:gdm|sddm|plasmalogin)\z/;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'confinement-usability', review => 0);
    $journey->{provider} = $provider;
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    daily_station_setup($journey);
    for my $outcome ('rejection', 'cancel') {
        my $request = $journey->scope($outcome);
        if ($outcome eq 'rejection') {
            onpc_request_flow::prepare($request, 'open', 'open', 'default', 'fixture-child', 'fixture-parent', 75, 1, 'compact');
        } else {
            enter_request_tab($request, 'open');
            $request->seen('open-estimate');
        }
        onpc_request_flow::reject($request, $outcome, 'fixture-child', 'fixture-parent', 75, 1);
        $request->seen($_) for qw(exit returned);
        parent_return($journey, $outcome);
        $journey->seen("$outcome-balance");
        leave_parent($journey, $outcome);
    }
    enter_request_tab($journey, 'new');
    my $seconds = 75;
    if ($provider eq 'gdm') {
        $journey->seen('new-estimate');
    } else {
        $seconds = 1200;
        onpc_request_flow::continued_request($journey, 'kiosk', 75, $seconds);
    }
    onpc_request_flow::approve($journey, 'fixture-child', 'fixture-parent', $seconds, 1, 'automatic');
    parent_return($journey, 'approved');
    $journey->seen('approved-balance');
    leave_parent($journey, 'approved');
    my $reentry = $journey->scope('reentry');
    enter_request_tab($reentry, 'open');
    $reentry->seen($_) for qw(open-estimate exit returned);
    parent_return($journey, 'restore');
    $journey->seen($_) for qw(revoke-open revoke-warning revoke-confirm revoked-balance
        restore-allowance restore-disabled restore-saved restore-settings restore-balance);
    $journey->finish();
}

sub optional_artwork {
    onpc_progress::operation('Requesting time with missing optional scenery and restoring it');
    my ($exchange, $declared, $challenges, $provider) = @_;
    die 'kiosk-optional-artwork:arguments' unless @_ == 4 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH'
        && $provider =~ /\A(?:gdm|plasmalogin)\z/;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'kiosk-optional-artwork', review => 0);
    $journey->{provider} = $provider;
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    daily_station_setup($journey);
    my $seconds = $provider eq 'gdm' ? 75 : 1200;
    onpc_request_flow::prepare($journey, 'new', 'open', 'default', 'fixture-child', 'fixture-parent',
        $seconds, 1, $provider eq 'gdm' ? ('compact') : ());
    onpc_request_flow::approve($journey, 'fixture-child', 'fixture-parent', $seconds, 1, 'automatic');
    parent_return($journey, 'approved');
    $journey->seen('approved-balance');
    leave_parent($journey, 'approved');
    my $reentry = $journey->scope('reentry');
    enter_request_tab($reentry, 'open');
    $reentry->seen($_) for qw(open-estimate exit returned);
    $journey->finish();
}

sub service_recovery {
    my ($exchange, $declared, $challenges, $provider, $agent, $request) = @_;
    onpc_progress::operation($agent ? 'Recovering a child request after the password agent stops'
        : 'Recovering a request after one owned broker outage');
    die 'kiosk-service-recovery:arguments' unless @_ == 6 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH' && ref($request) eq 'ARRAY'
        && $provider =~ /\A(?:gdm|sddm|plasmalogin)\z/;
    my $plasma = $provider ne 'gdm';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'kiosk-service-recovery', review => 0);
    $journey->{provider} = $provider;
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    if ($plasma) {
        $journey->seen('parent-entry-guard');
        onpc_plasma_lifecycle::parent_window($journey, 'child');
    } else {
        $journey->consume_observation('parent-selected', onpc_parent::open_for_child(
            $journey, 'gdm', 'fresh', 'new', 'child'));
    }
    $journey->seen($_) for qw(limit-enabled save-enabled allowance-15-select allowance-15-read time-explanation-read);
    if ($plasma) {
        onpc_plasma_lifecycle::leave($journey, 'setup-parent');
        onpc_sddm::enter_station($journey->scope('setup'));
    } else {
        $journey->seen($_) for qw(setup-parent-closed switch-user gdm-switched);
        onpc_gdm::enter_station($journey, '');
    }
    $journey->seen($_) for qw(request-form child-selected approver-selected selections-read);
    if ($agent) {
        my $request = $journey->scope('fault');
        $request->seen($_) for qw(new-duration new-text-focus new-text-selected
            new-text-read new-apps new-estimate);
        $journey->seen('agent-prompt-open');
    }
    $journey->seen($_) for qw(kiosk-diagnostic-error kiosk-diagnostic-exit outage-returned);
    if ($plasma) {
        parent_return($journey, 'outage');
    } else {
        onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'outage-parent');
        onpc_parent::named_management($journey, 'outage-supplied', 'child');
    }
    $journey->seen('outage-balance');
    leave_parent($journey, 'outage');
    enter_request_tab($journey, 'new');
    my $seconds = 75;
    if ($plasma) {
        $seconds = 1200;
        $journey->{kiosk_request} = $request;
        onpc_request_flow::prepare($journey, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent',
            $seconds, 1, 'kiosk');
    } else {
        $journey->seen($_) for qw(new-duration new-text-focus new-text-selected new-text-read new-apps new-estimate);
    }
    onpc_request_flow::approve($journey, 'fixture-child', 'fixture-parent', $seconds, 1, 'automatic');
    parent_return($journey, 'approved');
    $journey->seen('approved-balance');
    $journey->finish();
}
1;
