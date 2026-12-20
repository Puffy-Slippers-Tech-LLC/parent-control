package onpc_sign_in_routes;
use strict;
use warnings;
use onpc_progress ();
use onpc_journey ();
use onpc_gdm ();
use onpc_parent ();
use onpc_password ();
use testapi ();

# Command-driven desktop, SSH and text-console sign-ins (sign_in_routes.py).
# The controller selects the desktop and observes its result. Desktop entry
# and Parent visits reuse the guarded GDM challenge.
my %accounts = (parent => 'onpc-parent-jamie', 'other-child' => 'onpc-child-jordan');
my %desktop_focus = (parent => 'parent-focused', 'other-child' => 'standard-focused',
    child => 'child-focused');

sub _journey {
    my ($exchange, $prefix, $declared, $challenges) = @_;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => $prefix, review => 0);
    if (defined($declared)) {
        $journey->declare_invocations($declared);
        $journey->declare_challenges($challenges);
    }
    return $journey;
}

# Jamie signs in through GDM, edits the declared child's limit in Parent and
# signs out. Matches journey_blocks.limit_visit.
sub parent_visit {
    my ($journey, $prefix, $child, @edits) = @_;
    onpc_gdm::reattach_functional();
    onpc_gdm::named_login($journey, $prefix, 'parent');
    onpc_parent::named_management($journey, $prefix, $child);
    $journey->seen($_) for (@edits, "$prefix-logout");
}

# The controller starts the stock getty on VT6 and proves each prompt for the
# declared account before the worker types its name or its password once.
sub text_console {
    onpc_progress::operation('Signing in at the text console');
    my ($journey, $prefix, $role, $result) = @_;
    die 'sign-in:console-binding' unless @_ == 4 && exists($accounts{$role})
        && ($result eq 'refused' || $result eq 'signed-in');
    my $stage = "$prefix-login-ready";
    my $ready = $journey->seen($stage);
    my $recipient = ref($ready) eq 'HASH' ? $ready->{vt_recipient} : undef;
    die 'sign-in:console-recipient' unless ref($recipient) eq 'HASH' && keys(%$recipient) == 3
        && ($recipient->{role} // '') eq $role && ($recipient->{console} // '') eq 'tty6'
        && ($recipient->{prompt} // '') eq 'login';
    $journey->consume_observation($stage, $ready);
    # The worker may enter here with its console disabled for controller work.
    onpc_gdm::reattach_functional();
    die 'sign-in:video-policy' unless testapi::get_var('NOVIDEO', 0) eq '1';
    testapi::type_string($accounts{$role});
    testapi::send_key('ret');
    $stage = "$prefix-password-ready";
    onpc_password::enter_vt_password($journey, $stage, $journey->seen($stage), $role);
    testapi::send_key('ret');
    $journey->seen("$prefix-$result");
}

sub _desktop_journey {
    my ($exchange, $prefix) = @_;
    my $journey = _journey($exchange, $prefix);
    my $capability = $journey->seen('capability');
    $journey->consume_observation('capability', $capability);
    $journey->declare_invocations($capability->{invocations});
    $journey->declare_challenges($capability->{challenge_bindings});
    return $journey;
}

# Matches desktop_choice_case.desktop_attempt.
sub desktop_login {
    my ($journey, $prefix) = @_;
    my $challenge = $journey->{challenges}{$prefix};
    if (defined($challenge)) {
        my $focus = $desktop_focus{$challenge->[0]} // die 'sign-in:desktop-role';
        $journey->seen("$prefix-prepare");
        onpc_gdm::reattach_functional();
        onpc_gdm::submit_challenge($journey, $prefix, "$prefix-installed-greeter", "$prefix-$focus");
    }
    # With no GDM X11 support, the result stage reports the unavailable route.
    $journey->seen($prefix);
    my $returned = "$prefix-returned";
    $journey->invoke($returned) if grep { $_ eq $returned } @{$journey->{invocations}};
}

sub desktop_choice_case {
    onpc_progress::operation('Checking that a child with screen time limits can use only GNOME');
    my ($exchange) = @_;
    die 'desktop-choice:arguments' unless @_ == 1 && ref($exchange) eq 'CODE';
    my $journey = _desktop_journey($exchange, 'desktop-choice-case');
    desktop_login($journey, 'jordan-plasma');
    $journey->seen('jordan-saved-plasma');
    parent_visit($journey, 'enable', 'existing', qw(enable-limit enable-notice));
    $journey->seen('jordan-saved-default');
    desktop_login($journey, $_) for qw(jordan-gnome jordan-plasma-refused jordan-retry
        jordan-xfce-refused jordan-sway-refused riley-plasma riley-sway);
    parent_visit($journey, 'disable', 'existing', 'disable-limit');
    desktop_login($journey, $_) for qw(jordan-plasma-again jamie-xfce);
    $journey->finish();
}

sub console_refusal_case {
    onpc_progress::operation('Checking that a child with screen time limits cannot sign in outside GDM');
    my ($exchange, $declared, $challenges) = @_;
    die 'console-refusal:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = _journey($exchange, 'console-refusal-case', $declared, $challenges);
    parent_visit($journey, 'enable', 'existing', 'enable-limit');
    $journey->seen($_) for qw(ssh-jordan ssh-riley ssh-root);
    text_console($journey, 'vt-jordan', 'other-child', 'refused');
    text_console($journey, 'vt-jamie', 'parent', 'signed-in');
    $journey->finish();
}

# Live qualification of each block alone, with unlimited accounts only.
sub desktop_sign_in {
    onpc_progress::operation('Qualifying desktop sign-in by command');
    my ($exchange) = @_;
    die 'desktop-sign-in:arguments' unless @_ == 1 && ref($exchange) eq 'CODE';
    my $journey = _desktop_journey($exchange, 'desktop-sign-in');
    desktop_login($journey, 'riley-plasma');
    $journey->seen('riley-saved-plasma');
    desktop_login($journey, $_) for qw(jamie-gnome jamie-xfce);
    $journey->seen('jamie-plasma-visit');
    $journey->finish();
}

sub console_sign_in {
    onpc_progress::operation('Qualifying SSH and text-console sign-in');
    my ($exchange) = @_;
    die 'console-sign-in:arguments' unless @_ == 1 && ref($exchange) eq 'CODE';
    my $journey = _journey($exchange, 'console-sign-in');
    $journey->seen($_) for qw(ssh-riley ssh-root);
    text_console($journey, 'vt-jamie', 'parent', 'signed-in');
    $journey->finish();
}

1;
