package onpc_sddm;
use strict;
use warnings;
use onpc_gdm ();
use onpc_journey ();
use onpc_parent ();
use onpc_password ();
use onpc_progress ();
use onpc_request_flow ();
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
# Matches journey_blocks.sddm_sign_in: an optional named entry chooses a
# desktop first and ends at its desktop, the account list after a wrong
# password or refused desktop, or that list after cancelling the entry.
# Consumes and returns the final stage's observation.
sub sign_in {
    onpc_progress::operation('Signing in through the declared SDDM challenge');
    my ($journey, $role, $name, $session, $result) = @_;
    $name //= $role;
    $result //= 'desktop';
    die 'sddm:sign-in-binding' unless (@_ == 2 || @_ == 5) && ref($journey) eq 'onpc_journey'
        && !$journey->{review} && defined($role) && !ref($role) && exists($usernames{$role})
        && $name =~ /\A[a-z][a-z0-9-]*\z/ && (!defined($session) || $session =~ /\A[a-z]+\z/)
        && $result =~ /\A(?:desktop|cancel|wrong|refused)\z/
        && ($result ne 'refused' || defined($session));
    my $id = "$name-login";
    if ($result ne 'cancel') {
        my $binding = $journey->{challenges}{$id};
        die 'sddm:sign-in-binding' unless ref($binding) eq 'ARRAY'
            && join('/', @$binding) eq "$role/$name-recipient/$name-recipient-rechecked";
    }
    die 'sddm:console' unless (testapi::current_console() // '') eq 'sut';

    $journey->seen("$name-prepare") if $result eq 'refused';
    _consume_input_receipt($journey, "$name-greeter");
    # Wake the greeter's auto-hidden controls with one nonprinting key.
    testapi::send_key('shift');
    if (defined($session)) {
        _consume_input_receipt($journey, "$name-session-focus");
        testapi::send_key('spc'); # Opens the focused session menu.
        _consume_input_receipt($journey, "$name-session");
        testapi::send_key('shift');
    }
    _consume_input_receipt($journey, "$name-username");
    # The Qt field exposes no editable text interface.
    testapi::type_string($usernames{$role});
    _consume_input_receipt($journey, "$name-username-set");
    if ($result eq 'cancel') {
        return $journey->consume_observation("$name-cancel", $journey->invoke("$name-cancel"));
    }
    testapi::send_key('ret'); # Moves focus to the password field.
    onpc_password::enter_sign_in_challenge($journey, $id, 'sddm', $result eq 'wrong' ? ('wrong') : ());
    testapi::send_key('ret');
    if ($result eq 'desktop') {
        return $journey->consume_observation("$name-desktop", $journey->seen("$name-desktop"));
    }
    $journey->seen("$name-desktop-refused") if $result eq 'refused';
    return $journey->consume_observation("$name-refused", $journey->invoke("$name-refused"));
}

# Matches journey_blocks.sddm_station_entry. The controller presses the
# station's tile once, then reads the station's request form.
sub enter_station {
    onpc_progress::operation('Opening the request station from SDDM');
    my ($journey) = @_;
    die 'sddm:station-binding' unless @_ == 1 && ref($journey) eq 'onpc_journey' && !$journey->{review};
    die 'sddm:console' unless (testapi::current_console() // '') eq 'sut';
    _consume_input_receipt($journey, 'station-greeter');
    testapi::send_key('shift');
    _consume_input_receipt($journey, 'station-open');
    my $branch = $journey->seen('station-branch');
    die 'sddm:station-destination' unless ref($branch) eq 'HASH'
        && ($branch->{station_destination} // '') eq 'default-request-form';
    return $journey->consume_observation('station-branch', $branch);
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
    sign_in($journey, $role);
    $journey->finish();
}

# Parent gives the child 30 daily minutes on Plasma.
sub _limits {
    my ($journey) = @_;
    $journey->seen($_) for qw(parent-command parent-window);
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen($_) for qw(allowance-configured saved-settings);
}

# The controller's plan owns the exact stage and challenge lists.
sub _journey {
    my ($prefix, $exchange, $invocations, $challenges, $count) = @_;
    die 'sddm:plan' unless ref($exchange) eq 'CODE' && ref($invocations) eq 'ARRAY'
        && ref($challenges) eq 'HASH' && keys(%$challenges) == $count;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => $prefix, review => 0);
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    return $journey;
}

sub run {
    onpc_progress::operation('Qualifying SDDM desktop choice, refusals, return and automatic sign-in');
    die 'sddm:plan' unless @_ == 3;
    my $journey = _journey('sddm-sign-in', @_, 8);
    sign_in($journey, 'parent');
    _limits($journey);
    $journey->seen('parent-logout');
    sign_in($journey, 'parent', 'parent-gnome', 'gnome', 'desktop');
    sign_in($journey, 'parent', 'parent-xfce', 'xfce', 'desktop');
    sign_in($journey, 'child', 'child-sway', 'sway', 'refused');
    sign_in($journey, 'child', 'child-wrong', undef, 'wrong');
    sign_in($journey, 'child', 'child-cancel', undef, 'cancel');
    sign_in($journey, 'child', 'child', 'plasma', 'desktop');
    $journey->seen($_) for qw(child-lock child-return);
    sign_in($journey, 'child', 'child-retained-wrong', undef, 'wrong');
    sign_in($journey, 'child', 'child-retained', undef, 'desktop');
    # The controller reboots after enabling automatic sign-in.
    $journey->seen('autologin-enable');
    $journey->consume_observation('autologin-list', $journey->invoke('autologin-list'));
    $journey->seen($_) for qw(autologin-refused autologin-restore);
    $journey->finish();
}

# Riley starts at zero daily time. The station approval returns to SDDM; the
# controller then reads the grant in Parent's freshly opened window.
sub run_station_approval {
    onpc_progress::operation('Qualifying a real approval from the station opened at SDDM');
    my ($exchange, $invocations, $challenges, $request) = @_;
    die 'sddm:plan' unless @_ == 4 && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,75,1';
    my $journey = _journey('kubuntu-station-approval', $exchange, $invocations, $challenges, 2);
    $journey->{kiosk_request} = $request;
    my @choices = ('fixture-child', 'fixture-parent', 75, 1);
    sign_in($journey, 'parent');
    _limits($journey);
    $journey->seen('parent-logout');
    enter_station($journey);
    onpc_request_flow::prepare($journey, 'new', 'open', 'observed', @choices, 'kiosk');
    onpc_request_flow::approve($journey, @choices, 'automatic');
    sign_in($journey, 'parent', 'return', undef, 'desktop');
    $journey->seen($_) for qw(return-parent-command return-parent-window);
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('return-child-picker-opened'),
        'return-child-picker-opened', 'return-child-choice-highlighted', 'return-parent-selected');
    $journey->consume_observation('return-parent-selected', $selected);
    $journey->seen('approved-balance');
    $journey->finish();
}

sub run_ubuntu {
    onpc_progress::operation('Qualifying SDDM selected on Ubuntu and GDM automatic sign-in');
    die 'sddm:plan' unless @_ == 3;
    my $journey = _journey('ubuntu-sddm-sign-in', @_, 1);
    # Each owned display-manager or automatic sign-in change takes effect at
    # the controller's next reboot, which also ends Parent's Plasma session.
    $journey->seen('select-sddm');
    sign_in($journey, 'parent', 'parent', 'plasma', 'desktop');
    _limits($journey);
    $journey->seen($_) for qw(restore-gdm gdm-greeter autologin-enable autologin-refused
        autologin-restore);
    $journey->finish();
}

1;
