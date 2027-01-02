package onpc_kiosk_entry;
use strict;
use warnings;
use testapi ();
use onpc_gdm ();
use onpc_journey ();
use onpc_progress ();
use onpc_sddm ();

sub run {
    onpc_progress::operation('Entering and reading the request station');
    my ($exchange, $provider, $invocations) = @_;
    die 'kiosk-entry:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && defined($provider) && $provider =~ /\A(?:gdm|plasmalogin)\z/;
    my $journey = onpc_journey->new(
        exchange => $exchange, prefix => 'kiosk-entry', review => 0);
    onpc_gdm::reattach_functional();

    if ($provider eq 'gdm') {
        onpc_gdm::enter_station($journey, '');
    } else {
        $journey->{provider} = $provider;
        $journey->declare_invocations($invocations);
        onpc_sddm::enter_station($journey);
    }
    $journey->seen('request-form');
    for my $stage ('cancel', 'returned') {
        $journey->consume_observation($stage, $journey->seen($stage));
    }
    $journey->finish();
}

1;
