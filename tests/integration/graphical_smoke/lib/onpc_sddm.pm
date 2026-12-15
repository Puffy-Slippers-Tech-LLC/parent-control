package onpc_sddm;
use strict;
use warnings;
use onpc_gdm ();
use onpc_journey ();
use onpc_parent ();
use onpc_password ();
use onpc_progress ();
use testapi ();

my %usernames = (parent => 'onpc-parent-jamie', child => 'onpc-child-riley',
    'other-child' => 'onpc-child-jordan');

sub _consume_input_receipt {
    my ($journey, $stage) = @_;
    my $receipt = $journey->invoke($stage);
    die 'sddm:input-receipt' unless keys(%$receipt) == 1;
    $journey->consume_observation($stage, $receipt);
    die 'sddm:console' unless (testapi::current_console() // '') eq 'sut';
}

# Stock SDDM exposes a manual username field with focus and text readback.
# The controller opens it and independently checks both input recipients.
sub sign_in {
    onpc_progress::operation('Signing in through the declared SDDM challenge');
    my ($journey, $role) = @_;
    die 'sddm:sign-in-binding' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && !$journey->{review} && defined($role) && !ref($role) && exists($usernames{$role});
    my $id = "$role-login";
    my $binding = $journey->{challenges}{$id};
    die 'sddm:sign-in-binding' unless ref($binding) eq 'ARRAY'
        && join('/', @$binding) eq "$role/$role-recipient/$role-recipient-rechecked";
    die 'sddm:console' unless (testapi::current_console() // '') eq 'sut';

    _consume_input_receipt($journey, "$role-greeter");
    # Wake the greeter's auto-hidden controls with one nonprinting key.
    testapi::send_key('shift');
    _consume_input_receipt($journey, "$role-username");
    # The Qt field exposes no editable text interface.
    testapi::type_string($usernames{$role});
    _consume_input_receipt($journey, "$role-username-set");
    testapi::send_key('ret'); # Moves focus to the password field.
    onpc_password::enter_sign_in_challenge($journey, $id, 'sddm');
    testapi::send_key('ret');
    return $journey->seen("$role-desktop");
}

sub fixture_desktop {
    onpc_progress::operation('Signing in to the declared fixture desktop');
    my ($exchange, $invocations, $challenges) = @_;
    die 'sddm:fixture-entry-plan' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($challenges) eq 'HASH' && keys(%$challenges) == 1;
    my ($id) = keys(%$challenges);
    die 'sddm:fixture-entry-role' unless $id =~ /\A(child|other-child)-login\z/;
    my $role = $1;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'fixture-desktop', review => 0);
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    $journey->consume_observation("$role-desktop", sign_in($journey, $role));
    $journey->finish();
}

sub run {
    onpc_progress::operation('Qualifying administrator and limited child SDDM sign-in');
    my ($exchange, $invocations, $challenges) = @_;
    my @expected = qw(parent-greeter parent-username parent-username-set
        parent-recipient parent-recipient-rechecked child-greeter child-username
        child-username-set child-recipient child-recipient-rechecked);
    die 'sddm:plan' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($invocations) eq 'ARRAY' && join('/', @$invocations) eq join('/', @expected)
        && ref($challenges) eq 'HASH' && keys(%$challenges) == 2;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'sddm-sign-in', review => 0);
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);

    onpc_gdm::reattach_functional();
    $journey->consume_observation('parent-desktop', sign_in($journey, 'parent'));
    $journey->seen($_) for qw(parent-command parent-window);
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen($_) for qw(allowance-configured saved-settings parent-logout);
    $journey->consume_observation('child-desktop', sign_in($journey, 'child'));
    $journey->finish();
}

1;
