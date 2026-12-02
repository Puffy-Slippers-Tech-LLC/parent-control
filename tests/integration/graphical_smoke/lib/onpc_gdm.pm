package onpc_gdm;
use strict;
use warnings;
use onpc_progress ();
use testapi ();
use onpc_journey ();
use onpc_password ();

# Declared repeated GDM entry. The controller binds each stage to its public
# operation; the password leaf separately consumes two same-challenge proofs.
sub sign_in_challenge {
    onpc_progress::operation('Signing in through the declared graphical challenge');
    my ($journey, $id, $list_stage, $focused_stage, $desktop_stage) = @_;
    die 'gdm:challenge-binding' unless @_ == 5;
    submit_challenge($journey, $id, $list_stage, $focused_stage);
    return $journey->invoke($desktop_stage);
}

sub submit_challenge {
    my ($journey, $id, $list_stage, $focused_stage, @wrong) = @_;
    die 'gdm:challenge-binding' unless ref($journey) eq 'onpc_journey'
        && ref($journey->{challenges}{$id}) eq 'ARRAY';
    die 'gdm:console' unless testapi::current_console() eq 'sut';
    my $list = $journey->invoke($list_stage);
    my $focused = $journey->highlight_choice($list, $list_stage, $focused_stage);
    $journey->consume_observation($focused_stage, $focused);
    testapi::send_key('ret');
    onpc_password::enter_gdm_challenge($journey, $id, @wrong);
    testapi::send_key('ret');
}

# One wrong password for the child, then the ordinary return to the account list.
sub reject_child_password {
    onpc_progress::operation('Submitting one wrong password for [Child user]');
    my ($journey, $prefix) = @_;
    die 'gdm:wrong-password-binding' unless @_ == 2 && defined($prefix) && $prefix =~ /\A[a-z][a-z0-9-]*\z/;
    submit_challenge($journey, $prefix, "$prefix-installed-greeter", "$prefix-child-focused", 'wrong');
    return return_from_time_denial($journey, map { "$prefix-denied-$_" } qw(return-ready return-state returned));
}

sub named_login {
    onpc_progress::operation('Entering the declared account through a fresh challenge');
    my ($journey, $prefix, $role) = @_;
    die 'gdm:named-login' unless @_ == 3 && ref($journey) eq 'onpc_journey'
        && defined($prefix) && $prefix =~ /\A[a-z][a-z0-9-]*\z/
        && defined($role) && ($role eq 'parent' || $role eq 'child')
        && ref($journey->{challenges}{$prefix}) eq 'ARRAY'
        && $journey->{challenges}{$prefix}[0] eq $role;
    my $focused = $role eq 'parent' ? 'parent-focused' : 'child-focused';
    my $desktop = sign_in_challenge($journey, $prefix,
        "$prefix-installed-greeter", "$prefix-$focused", "$prefix-desktop");
    $journey->consume_observation("$prefix-desktop", $desktop);
}

# GDM02's functional credential binding. Prompt qualification is the caller's
# immediately following GDM03 checkpoint; account focus alone authorizes no secret.
sub choose_account {
    onpc_progress::operation('Selecting the intended greeter account');
    my ($journey, $account, $list, $list_stage, $focused_stage) = @_;
    my %bindings = (
        parent => 'installed-greeter/parent-focused',
        'other-child' => 'installed-greeter/standard-focused',
    );
    die 'gdm:selection-binding' unless @_ == 5 && ref($journey) eq 'onpc_journey'
        && exists($bindings{$account}) && join('/', $list_stage, $focused_stage) eq $bindings{$account};
    die 'gdm:console' unless testapi::current_console() eq 'sut';
    my $focused = $journey->highlight_choice($list, $list_stage, $focused_stage);
    $journey->consume_observation($focused_stage, $focused);
    testapi::send_key('ret');
}

# DESK11: GDM may return by itself or renew the child challenge. Cancel only
# a freshly observed prompt and independently require the usable account list.
sub return_from_time_denial {
    onpc_progress::operation('Returning normally from the rejected child prompt');
    my ($journey, $ready_stage, $state_stage, $returned_stage) = @_;
    die 'gdm:denial-return-binding' unless @_ == 4 && ref($journey) eq 'onpc_journey'
        && defined($ready_stage) && defined($state_stage) && defined($returned_stage)
        && $ready_stage ne $state_stage && $state_stage ne $returned_stage
        && $ready_stage ne $returned_stage;
    die 'gdm:console' unless testapi::current_console() eq 'sut';
    my $ready = $journey->invoke($ready_stage);
    my $ready_state = $ready->{gdm_return_state} // '';
    die 'gdm:denial-return-ready' unless $ready_state eq 'account-list'
        || $ready_state eq 'rejected-prompt' || $ready_state eq 'child-prompt';
    $journey->consume_observation($ready_stage, $ready);
    testapi::send_key('esc') unless $ready_state eq 'account-list';
    my $state = $journey->invoke($state_stage);
    my $return_state = $state->{gdm_return_state} // '';
    die 'gdm:denial-return-state' unless $return_state eq 'account-list' || $return_state eq 'child-prompt';
    $journey->consume_observation($state_stage, $state);
    # GDM can already show an empty child prompt in the first observation.
    # Base a second Escape on a fresh prompt observation after the first Escape.
    testapi::send_key('esc') if $ready_state ne 'account-list' && $return_state eq 'child-prompt';
    return $journey->invoke($returned_stage);
}

# REQUEST01: one intended station selection and independent public form entry.
# Shared by station consumers; wrong-account exercises are never prerequisites.
sub enter_station {
    onpc_progress::operation('Entering the request station through the greeter');
    my ($journey, $prefix) = @_;
    die 'gdm:station-binding' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && defined($prefix) && $prefix =~ /\A(?:cancel-|escape-|initial-|renewed-)?\z/;
    die 'gdm:console' unless testapi::current_console() eq 'sut';
    my $list_stage = $prefix . 'station-list';
    my $focused_stage = $prefix . 'station-focused';
    my $list = $journey->seen($list_stage);
    my $focused = $journey->highlight_choice($list, $list_stage, $focused_stage);
    $journey->consume_observation($focused_stage, $focused);
    testapi::send_key('ret');
    my $branch = $journey->seen($prefix . 'station-branch');
    die 'gdm:unresolved-session-choice' unless
        ($branch->{station_destination} // '') eq
            ($prefix eq 'initial-' || $prefix eq 'renewed-' ? 'initial-request-window' : 'default-request-form');
    return $branch;
}

sub functional_selection {
    onpc_progress::operation('Checking greeter account selection');
    my ($journey) = @_;
    die 'gdm:arguments' unless @_ == 1 && ref($journey) eq 'onpc_journey';
    my $prompt = select_prompt($journey, 'parent', 'prompt');
    dismiss_observed_prompt($journey, $prompt);
}

# GDM01/02 ordinary-account qualification. Each list reply is consumed once,
# and each Escape follows its own fresh nonsecret prompt observation. The
# second cycle must start from a separately acquired complete list.
sub navigation_qualification_with_prefix {
    onpc_progress::operation('Checking the declared greeter navigation sequence');
    my ($exchange, $prefix) = @_;
    die 'gdm:arguments' unless @_ == 2 && ref($exchange) eq 'CODE'
        && ($prefix eq 'gdm-navigation' || $prefix eq 'gdm-product-free');
    my $journey = onpc_journey->new(
        exchange => $exchange, prefix => $prefix, review => 0);
    reattach_functional();

    for my $cycle ('initial', 'repeated') {
        my $list_stage = "$cycle-list";
        my $focused_stage = "$cycle-focused";
        my $list = $journey->seen($list_stage);
        my $focused = $journey->highlight_choice(
            $list, $list_stage, $focused_stage);
        $journey->consume_observation($focused_stage, $focused);
        testapi::send_key('ret');
        my $prompt = $journey->seen("$cycle-prompt");
        $journey->consume_observation("$cycle-prompt", $prompt);
        testapi::send_key('esc');
        $journey->seen("$cycle-returned");
    }
    $journey->finish();
}

sub navigation_qualification {
    onpc_progress::operation('Qualifying ordinary greeter account navigation');
    my ($exchange) = @_;
    die 'gdm:arguments' unless @_ == 1 && ref($exchange) eq 'CODE';
    navigation_qualification_with_prefix($exchange, 'gdm-navigation');
}

sub product_free_qualification {
    onpc_progress::operation('Qualifying product-free greeter account navigation');
    my ($exchange) = @_;
    die 'gdm:arguments' unless @_ == 1 && ref($exchange) eq 'CODE';
    navigation_qualification_with_prefix($exchange, 'gdm-product-free');
}

sub credential_qualification {
    onpc_progress::operation('Checking fixture login through the intended password prompt');
    my ($exchange, $declared, $challenges) = @_;
    my @stages = qw(initial-list initial-focused initial-prompt initial-returned
        login-list login-focused recipient-qualified recipient-rechecked authenticated);
    die 'gdm:credential-plan' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && join('/', @$declared) eq join('/', @stages)
        && ref($challenges) eq 'HASH' && keys(%$challenges) == 1
        && ref($challenges->{'parent-login'}) eq 'ARRAY'
        && join('/', @{$challenges->{'parent-login'}}) eq
            'parent/recipient-qualified/recipient-rechecked';
    my $journey = onpc_journey->new(
        exchange => $exchange, prefix => 'gdm-credentials', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    reattach_functional();
    my $list = $journey->invoke('initial-list');
    my $focused = $journey->highlight_choice($list, 'initial-list', 'initial-focused');
    $journey->consume_observation('initial-focused', $focused);
    testapi::send_key('ret');
    my $prompt = $journey->invoke('initial-prompt');
    $journey->consume_observation('initial-prompt', $prompt);
    testapi::send_key('esc');
    $journey->invoke('initial-returned');
    sign_in_challenge($journey, 'parent-login', 'login-list', 'login-focused', 'authenticated');
    $journey->finish();
}

# GDM01/02/03/04/08/09 qualification. The worker never receives or submits a
# credential. Every prompt proof is consumed before Escape, and the two empty
# intended-recipient checks are separate controller observations of one prompt.
sub recipient_qualification {
    onpc_progress::operation('Qualifying the greeter password recipient');
    my ($exchange) = @_;
    die 'gdm:arguments' unless @_ == 1 && ref($exchange) eq 'CODE';
    my $journey = onpc_journey->new(
        exchange => $exchange, prefix => 'gdm-recipient', review => 0);
    reattach_functional();

    my $wrong = $journey->seen('wrong-list');
    my $wrong_focused = $journey->highlight_choice(
        $wrong, 'wrong-list', 'wrong-focused');
    $journey->consume_observation('wrong-focused', $wrong_focused);
    testapi::send_key('ret');
    my $refusal = $journey->seen('wrong-recipient-refused');
    die 'gdm:wrong-recipient-proof' unless ref($refusal) eq 'HASH'
        && keys(%$refusal) == 1
        && ($refusal->{observed} // '') eq 'wrong-recipient-refused';
    $journey->consume_observation('wrong-recipient-refused', $refusal);
    testapi::send_key('esc');

    $journey->seen('wrong-returned');
    my $intended = $journey->seen('intended-list');
    my $intended_focused = $journey->highlight_choice(
        $intended, 'intended-list', 'intended-focused');
    $journey->consume_observation('intended-focused', $intended_focused);
    testapi::send_key('ret');

    my $proof;
    for my $stage ('recipient-qualified', 'recipient-rechecked') {
        $proof = $journey->seen($stage);
        die 'gdm:recipient-proof' unless ref($proof) eq 'HASH'
            && keys(%$proof) == 1 && ($proof->{observed} // '') eq $stage;
    }
    $journey->consume_observation('recipient-rechecked', $proof);
    my $prompt = $journey->seen('intended-prompt');
    die 'gdm:prompt-proof' unless ref($prompt) eq 'HASH'
        && keys(%$prompt) == 1 && ($prompt->{observed} // '') eq 'intended-prompt';
    $journey->consume_observation('intended-prompt', $prompt);
    testapi::send_key('esc');
    $journey->seen('intended-returned');
    $journey->finish();
}

# GDM02, fixed Parent/prompt binding. No secret recipient is authorized here.
sub select_prompt {
    onpc_progress::operation('Opening the intended account prompt');
    my ($journey, $account, $destination) = @_;
    die 'gdm:arguments' unless @_ == 3 && ref($journey) eq 'onpc_journey'
        && $account eq 'parent' && $destination eq 'prompt';
    die 'gdm:console' unless testapi::current_console() eq 'sut';
    my $focused = $journey->highlight_choice($journey->seen('gdm'), 'gdm', 'focused');
    $journey->consume_observation('focused', $focused);
    testapi::send_key('ret');
    return $journey->seen('selected');
}

# GDM09 accepts the explicitly supplied, freshly acknowledged prompt. The
# controller owns ordering/freshness; this block has no prior-test dependency.
sub dismiss_observed_prompt {
    onpc_progress::operation('Dismissing the observed password prompt');
    my ($journey, $prompt) = @_;
    return _dismiss_observed_prompt($journey, $prompt, 'gdm-select-parent', scalar @_);
}

sub dismiss_product_free_prompt {
    onpc_progress::operation('Dismissing the product-free password prompt');
    my ($journey, $prompt) = @_;
    return _dismiss_observed_prompt(
        $journey, $prompt, 'gdm-product-free-select-parent', scalar @_);
}

sub _dismiss_observed_prompt {
    my ($journey, $prompt, $operation, $count) = @_;
    die 'gdm:arguments' unless $count == 2 && @_ == 4
        && ref($journey) eq 'onpc_journey';
    die 'gdm:prompt-observation' unless ref($prompt) eq 'HASH'
        && ref($prompt->{ui}) eq 'HASH'
        && ($prompt->{ui}->{operation} // '') eq $operation
        && ($prompt->{ui}->{outcome} // '') eq 'passed'
        && ($prompt->{ui}->{interface} // '') eq 'ApplicationUI+external-provider';
    die 'gdm:console' unless testapi::current_console() eq 'sut';
    $journey->consume_observation('selected', $prompt);
    testapi::send_key('esc');
    return $journey->seen('dismissed');
}

# Retired image-based entry points remain refused. Use the shared functional
# entry above with its scoped provider adapter; new provider IDs cannot revive
# a geometry-based account-selection route.
sub wait_list {
    onpc_progress::operation('Waiting for the greeter account list');
    die "gdm:provider-id-required\n";
}

sub select_parent {
    onpc_progress::operation('Selecting [Parent user] in the greeter');
    die "gdm:provider-id-required\n";
}

sub dismiss_prompt {
    onpc_progress::operation('Dismissing the password prompt');
    die "gdm:provider-id-required\n";
}

sub return_from_serial {
    onpc_progress::operation('Returning to graphics after serial logout');
    die "gdm:provider-id-required\n";
}

sub return_after_reboot {
    onpc_progress::operation('Waiting for the greeter after reboot');
    die "gdm:provider-id-required\n";
}

sub reattach_after_setup {
    onpc_progress::operation('Reconnecting graphics after setup');
    die "gdm:provider-id-required\n";
}

sub reattach_functional {
    onpc_progress::operation('Reconnecting the graphical console');
    die "gdm:arguments\n" if @_;
    my $current = testapi::current_console();
    die "gdm:console\n" if defined($current) && $current ne 'sut';
    # disable closes VNC but leaves the console activated. The documented
    # reboot reset makes select_console activate it again and obtain fresh pixels.
    testapi::reset_consoles();
    testapi::select_console('sut');
    die "gdm:reconnect\n" unless (testapi::current_console() // '') eq 'sut';
}

# Retired image acquisition cannot authorize selection or secret input.
sub inspect_installed_parent {
    onpc_progress::operation('Checking the Parent sign-in prompt');
    die "gdm:provider-id-required\n";
}

# Select the fixed visible child-role fixture without submitting its password.
# The separate prompt acquisition is still pre-authentication and cannot
# authorize later secret input by itself.
sub inspect_installed_standard {
    onpc_progress::operation('Checking the standard-account sign-in prompt');
    die "gdm:provider-id-required\n";
}

sub _return_from_serial {
    die "gdm:provider-id-required\n";
}

1;
