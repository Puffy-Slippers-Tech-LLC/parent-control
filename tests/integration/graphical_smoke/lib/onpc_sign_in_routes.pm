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
# The controller performs each system stage; Parent visits reuse the GDM
# challenge and PARENT leaves. Only VT6 receives keys here.
my %accounts = (parent => 'onpc-parent-jamie', 'other-child' => 'onpc-child-jordan');

sub _journey {
    my ($exchange, $prefix, $declared, $challenges) = @_;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => $prefix, review => 0);
    if (defined($declared)) {
        $journey->declare_invocations($declared);
        $journey->declare_challenges($challenges);
    }
    return $journey;
}

# Jamie signs in through GDM, edits Jordan's limit in Parent and signs out.
sub parent_visit {
    my ($journey, $prefix, @edits) = @_;
    onpc_gdm::reattach_functional();
    onpc_gdm::named_login($journey, $prefix, 'parent');
    onpc_parent::named_management($journey, $prefix, 'existing');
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

sub desktop_choice_case {
    onpc_progress::operation('Checking that a child with screen time limits can use only GNOME');
    my ($exchange, $declared, $challenges) = @_;
    die 'desktop-choice:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = _journey($exchange, 'desktop-choice-case', $declared, $challenges);
    $journey->seen($_) for qw(capability jordan-plasma jordan-saved-plasma);
    parent_visit($journey, 'enable', qw(enable-limit enable-notice));
    $journey->seen($_) for qw(jordan-saved-default jordan-gnome jordan-plasma-refused
        jordan-xfce-refused jordan-sway-refused riley-plasma riley-sway);
    parent_visit($journey, 'disable', 'disable-limit');
    $journey->seen($_) for qw(jordan-plasma-again jamie-xfce);
    $journey->finish();
}

sub console_refusal_case {
    onpc_progress::operation('Checking that a child with screen time limits cannot sign in outside GDM');
    my ($exchange, $declared, $challenges) = @_;
    die 'console-refusal:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = _journey($exchange, 'console-refusal-case', $declared, $challenges);
    parent_visit($journey, 'enable', 'enable-limit');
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
    my $journey = _journey($exchange, 'desktop-sign-in');
    $journey->seen($_) for qw(capability riley-plasma riley-saved-plasma jamie-gnome
        jamie-xfce jamie-plasma-visit);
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
