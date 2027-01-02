package onpc_kiosk_preferences_confinement;
use strict;
use warnings;
use onpc_progress ();
use onpc_gdm ();
use onpc_parent ();
use onpc_journey ();
use onpc_plasma_lifecycle ();
use onpc_request_flow ();
use onpc_sddm ();

sub run {
    onpc_progress::operation('Qualifying station Preferences restrictions and preserved request');
    my ($exchange, $invocations, $challenges, $provider) = @_;
    die 'kiosk-preferences:arguments' unless @_ == 4 && ref($exchange) eq 'CODE'
        && defined($provider) && $provider =~ /\A(?:gdm|plasmalogin)\z/;
    my $journey = onpc_journey->new(exchange => $exchange,
        prefix => 'kiosk-preferences-confinement', review => 0);
    $journey->{provider} = $provider;
    if ($provider ne 'gdm') {
        $journey->declare_invocations($invocations);
        $journey->declare_challenges($challenges);
    }
    onpc_gdm::reattach_functional();
    if ($provider eq 'gdm') {
        $journey->consume_observation('allowance-configured', onpc_parent::set_allowance(
            $journey, 'gdm', 'parent', 'fresh', 'new', 'child', 0, 30, 1));
        for my $stage ('switch-user', 'gdm-switched') {
            $journey->consume_observation($stage, $journey->seen($stage));
        }
        onpc_gdm::enter_station($journey, '');
    } else {
        $journey->seen('parent-entry-guard');
        onpc_plasma_lifecycle::parent_window($journey, 'child');
        $journey->seen('allowance-configured');
        onpc_plasma_lifecycle::leave($journey, 'parent-leave');
        onpc_sddm::enter_station($journey);
    }
    onpc_request_flow::prepare($journey, 'open', 'open', 'default',
        'fixture-child', 'fixture-parent', 75, 1);
    for my $stage ('preferences-confined', 'form-returned', 'cancel', 'returned') {
        $journey->consume_observation($stage, $journey->seen($stage));
    }
    $journey->finish();
}
1;
