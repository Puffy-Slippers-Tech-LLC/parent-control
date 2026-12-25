package onpc_clean_install;
use strict;
use warnings;
use onpc_progress ();
use onpc_journey ();
use onpc_parent ();
use onpc_gdm ();
use onpc_request_exit ();
use onpc_sddm ();

sub run {
    onpc_progress::operation('Installing and rebooting before first product use');
    my ($exchange, $declared, $challenges, $plasma) = @_;
    die 'clean-install:arguments' unless @_ == 4 && ($plasma eq '0' || $plasma eq '1') && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(
        exchange => $exchange, prefix => 'clean-install', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    if ($plasma) {
        $journey->{provider} = 'plasmalogin';
        onpc_gdm::reattach_functional();
        onpc_sddm::sign_in($journey, 'parent', 'install', undef, 'desktop');
    } else {
        onpc_parent::login_functional($journey);
    }
    for my $stage ('command-context', 'package-submitted', 'package-result', 'reboot-requested') {
        $journey->seen($stage);
    }
    if ($plasma) {
        onpc_sddm::sign_in($journey, 'parent', 'reboot', undef, 'desktop', sub {
            onpc_parent::launch($journey, $_[0], 'management', 'reboot-desktop');
        });
    } else {
        my $desktop = onpc_gdm::sign_in_challenge($journey, 'after-reboot',
            'reboot-installed-greeter', 'reboot-parent-focused', 'reboot-desktop');
        onpc_parent::launch($journey, $desktop, 'management', 'reboot-desktop');
    }
    $journey->seen('parent-platform');
    my $selected = onpc_parent::select_child($journey, 'child',
        $journey->seen('child-picker-opened'), 'child-picker-opened',
        'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    onpc_progress::operation('Reading fresh defaults and entering the request station');
    $journey->seen($_) for qw(apps-page app-rows);
    if ($plasma) {
        $journey->seen($_) for qw(switch-lock switch-return);
        onpc_sddm::enter_station($journey->scope('cancel'), undef, 'plasmalogin');
        $journey->seen('cancel-request-form');
    } else {
        $journey->seen($_) for qw(switch-user gdm-switched);
        onpc_request_exit::enter_station($journey, 'cancel');
    }
    $journey->seen('cancel-action');
    $journey->seen('cancel-returned');
    $journey->finish();
}

1;
