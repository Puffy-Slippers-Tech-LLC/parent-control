package onpc_parent;
use strict;
use warnings;
use onpc_progress ();
use testapi ();
use onpc_gdm ();
use onpc_password ();

sub login_functional {
    onpc_progress::operation('Signing in as [Parent user]');
    my ($journey) = @_;
    die 'parent:arguments' unless @_ == 1 && ref($journey) eq 'onpc_journey';
    onpc_gdm::reattach_functional();
    return sign_in($journey, 'parent', 'success');
}

# GDM07: registered fresh accounts; setup reattachment belongs to the envelope.
sub sign_in {
    onpc_progress::operation('Signing in through the greeter');
    my ($journey, $account, $expected) = @_;
    die 'parent:entry-binding' unless @_ == 3 && ref($journey) eq 'onpc_journey'
        && ($account eq 'parent' || $account eq 'other-child')
        && $expected eq 'success';
    # A composed history may authenticate another account first. Use its
    # declared single-use Parent challenge instead of the one-shot legacy route.
    if ($account eq 'parent' && ref($journey->{challenges}) eq 'HASH'
            && exists($journey->{challenges}{'parent-login'})) {
        die 'parent:entry-binding' unless $journey->{challenges}{'parent-login'}[0] eq $account;
        return onpc_gdm::sign_in_challenge($journey, 'parent-login',
            'installed-greeter', 'parent-focused', 'desktop');
    }
    my $list = $journey->seen('installed-greeter');
    my $prefix = $account eq 'parent' ? 'parent' : 'standard';
    onpc_gdm::choose_account($journey, $account, $list, 'installed-greeter', "$prefix-focused");
    # GDM05 keeps both fresh controller recipient checks and the sealed UI19 API.
    $account eq 'parent' ? onpc_password::enter_parent_gdm_password($journey)
        : onpc_password::enter_standard_gdm_password($journey);
    testapi::send_key('ret');
    return $journey->seen('desktop');
}

# SEARCH01: consume an independently observed desktop; return the empty field.
sub open_search {
    onpc_progress::operation('Opening public app search');
    my ($journey, $desktop, $surface) = @_;
    die 'parent:search-binding' unless @_ == 3 && ref($journey) eq 'onpc_journey'
        && $surface eq 'overview';
    $journey->consume_observation('desktop', $desktop);
    # A modal can consume Super-A. Require a prompt-free desktop before the
    # single opening gesture; routine search never exercises keyring dismissal.
    $journey->seen('system-prompt');
    testapi::send_key('super-a');
    return $journey->seen('app-grid');
}

# UI21: the controller focuses the ID-addressed provider field semantically and
# independently observes focus before acknowledging this stage.
sub focus_search {
    onpc_progress::operation('Focusing the app search field');
    my ($journey, $field, $surface) = @_;
    die 'parent:search-binding' unless @_ == 3 && ref($journey) eq 'onpc_journey'
        && $surface eq 'overview';
    $journey->consume_observation('app-grid', $field);
    return $journey->seen('search-focused');
}

# SEARCH03: one complete query and independent final read, without input repair.
sub enter_search_query {
    onpc_progress::operation('Entering the Parent app search query');
    my ($journey, $focused, $product) = @_;
    die 'parent:search-binding' unless @_ == 3 && ref($journey) eq 'onpc_journey'
        && $product eq 'Oh No! Parent Control';
    $journey->consume_observation('search-focused', $focused);
    testapi::type_string($product, max_interval => 20);
    return $journey->seen('search-entered');
}

# SEARCH06: explicit observed desktop; stop at the launchable result, before Enter.
sub search_whole_query {
    onpc_progress::operation('Finding Parent through public app search');
    my ($journey, $desktop, $product, $result_stage) = @_;
    die 'parent:search-binding' unless @_ == 4 && ref($journey) eq 'onpc_journey'
        && (($product eq 'Oh No! Parent Control' && $result_stage eq 'app-grid')
            || (($product eq 'ONPC Allowed Fixture' || $product eq 'ONPC Shared Target Fixture'
                    || $product eq 'ONPC Soft Fixture' || $product eq 'ONPC Hard Fixture'
                    || $product =~ /\AONPC (?:Snap|Flatpak) (?:Allowed|Hard|Soft) Fixture\z/)
                && ($result_stage eq 'app-grid' || $result_stage eq 'refusals')));
    $journey->consume_observation('desktop', $desktop);
    testapi::send_key('super-a');
    my $field = $journey->seen('search-ready');
    $journey->consume_observation('search-ready', $field);
    my $focused = $journey->seen('search-focused');
    $journey->consume_observation('search-focused', $focused);
    testapi::type_string($product);
    $journey->seen('search-entered');
    return $journey->seen($result_stage);
}

# SEARCH05: explicit discovery-test exception; never ordinary Parent setup.
sub open_from_app_grid {
    onpc_progress::operation('Finding and launching Parent from the app grid');
    my ($journey, $desktop) = @_;
    die 'parent:launch-binding' unless @_ == 2 && ref($journey) eq 'onpc_journey';
    my $result = search_whole_query($journey, $desktop, 'Oh No! Parent Control', 'app-grid');
    return launch_search_result($journey, $result, 'management');
}

# SEARCH05's commit step also accepts the fresh result proof returned after
# FIX02. The fixture checkpoint rechecks result focus before its durable reply.
sub launch_search_result {
    onpc_progress::operation('Launching the focused Parent search result');
    my ($journey, $result, $expected) = @_;
    my %stages = (
        management => ['app-grid', 'parent-window'],
        empty => ['fixture-requested', 'empty'],
    );
    die 'parent:launch-binding' unless @_ == 3 && ref($journey) eq 'onpc_journey'
        && defined($expected) && exists($stages{$expected});
    my ($before, $after) = @{$stages{$expected}};
    $journey->consume_observation($before, $result);
    testapi::send_key('ret');
    return $journey->seen($after);
}

# PARENT01: fixed public command, then independent owned-window observation.
sub launch {
    onpc_progress::operation('Opening Parent');
    my ($journey, $desktop, $expected, $desktop_stage) = @_;
    $desktop_stage //= 'desktop';
    die 'parent:launch-binding' unless (@_ == 3 || @_ == 4) && ref($journey) eq 'onpc_journey'
        && ($desktop_stage eq 'desktop' || $desktop_stage eq 'reboot-desktop'
            || $desktop_stage eq 'same-desktop' || $desktop_stage eq 'repeat-desktop'
            || $desktop_stage eq 'return-desktop')
        && ($expected eq 'management' || $expected eq 'denied' || $expected eq 'initial-language');
    $journey->consume_observation($desktop_stage, $desktop);
    # The controller executes the installed command once as this desktop user.
    # A transport failure is uncertain input; no terminal/search fallback.
    my $prefix = $desktop_stage eq 'same-desktop' ? 'same-'
        : $desktop_stage eq 'repeat-desktop' ? 'repeat-'
        : $desktop_stage eq 'return-desktop' ? 'return-' : '';
    $journey->seen($prefix . 'parent-command');
    return $journey->seen($prefix . ($expected eq 'management' ? 'parent-window'
        : $expected eq 'initial-language' ? 'initial-language' : 'management-denied'));
}

sub language_selection {
    onpc_progress::operation('Opening Preferences and selecting the declared language');
    my ($journey, $prefix) = @_;
    die 'parent:language-binding' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && $prefix =~ /^[a-z][a-z0-9-]*$/;
    for my $suffix ('open', 'choose') {
        my $stage = "$prefix-$suffix";
        $journey->consume_observation($stage, $journey->seen($stage));
    }
}

sub named_management {
    onpc_progress::operation('Opening Parent and independently selecting the declared child');
    my ($journey, $prefix, $child) = @_;
    die 'parent:named-management' unless @_ == 3 && ref($journey) eq 'onpc_journey'
        && defined($child) && ($child eq 'child' || $child eq 'existing');
    my $section = $journey->scope($prefix);
    $section->seen($_) for qw(parent-command parent-window);
    my $selected = select_child($section, $child,
        $section->seen('child-picker-opened'), 'child-picker-opened',
        'child-choice-highlighted', 'parent-selected');
    $section->consume_observation('parent-selected', $selected);
}

sub qualify_language {
    onpc_progress::operation('Qualifying installed Parent personal language selection');
    my ($exchange) = @_;
    die 'parent:language-arguments' unless @_ == 1 && ref($exchange) eq 'CODE';
    require onpc_journey;
    require onpc_lifecycle;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'parent-language', review => 0);
    my $desktop = login_functional($journey);
    $journey->consume_observation('initial-language', launch($journey, $desktop, 'initial-language'));
    for my $stage ('initial-save', 'initial-state') {
        $journey->consume_observation($stage, $journey->seen($stage));
    }
    for my $prefix ('german', 'cancel-chinese', 'chinese', 'hebrew', 'english') {
        language_selection($journey, $prefix);
        my @stages = $prefix eq 'cancel-chinese' ? ('cancel-response', 'cancel-state')
            : ("$prefix-save", "$prefix-state");
        for my $stage (@stages) {
            $journey->consume_observation($stage, $journey->seen($stage));
        }
    }
    onpc_lifecycle::reopen($journey, 'parent', $journey->seen('prior-window'), 'management');
    for my $stage ('relaunched-state', 'relaunched-open', 'relaunched-cancel', 'final-state') {
        $journey->consume_observation($stage, $journey->seen($stage));
    }
    $journey->finish();
}

sub language_presentation_roundtrip {
    onpc_progress::operation('Saving language and checking the independently reopened preference');
    my ($journey, $prefix) = @_;
    die 'parent:language-roundtrip-binding' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && $prefix =~ /^[a-z][a-z0-9-]*$/;
    language_selection($journey, $prefix);
    for my $suffix ('save', 'state', 'reopen') {
        my $stage = "$prefix-$suffix";
        $journey->consume_observation($stage, $journey->seen($stage));
    }
    for my $suffix ('cancel', 'preserved') {
        my $stage = "$prefix-$suffix";
        $journey->consume_observation($stage, $journey->seen($stage));
    }
}

# Customer changes language once and independently reads the resulting policy.
sub language_save {
    onpc_progress::operation('Changing language while preserving the saved policy');
    my ($journey, $prefix) = @_;
    die 'parent:language-save-binding' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && $prefix =~ /^[a-z][a-z0-9-]*$/;
    language_selection($journey, $prefix);
    $journey->consume_observation("$prefix-$_", $journey->seen("$prefix-$_")) for ('save', 'state');
}

sub qualify_rtl {
    onpc_progress::operation('Qualifying Parent Hebrew public text and saved language');
    my ($exchange) = @_;
    die 'parent:rtl-arguments' unless @_ == 1 && ref($exchange) eq 'CODE';
    require onpc_journey;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'parent-rtl', review => 0);
    my $desktop = login_functional($journey);
    $journey->consume_observation('initial-language', launch($journey, $desktop, 'initial-language'));
    $journey->consume_observation($_, $journey->seen($_)) for qw(initial-save initial-state);
    for my $prefix ('english-entry', 'hebrew', 'english-return') {
        language_presentation_roundtrip($journey, $prefix);
    }
    $journey->finish();
}

sub qualify_dialog_language {
    onpc_progress::operation('Qualifying inherited Parent dialog language and retained draft');
    my ($exchange) = @_;
    die 'parent:dialog-language-arguments' unless @_ == 1 && ref($exchange) eq 'CODE';
    require onpc_journey;
    require onpc_text;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'parent-dialog-language', review => 0);
    my $desktop = login_functional($journey);
    $journey->consume_observation('initial-language', launch($journey, $desktop, 'initial-language'));
    $journey->consume_observation($_, $journey->seen($_)) for
        qw(initial-save initial-state about-refused feedback-refused feedback-empty);
    onpc_text::replace_text($journey, $_) for qw(body-rtl reply-rtl);
    $journey->consume_observation('draft-seeded', $journey->seen('draft-seeded'));
    dialog_close($journey, 'draft');
    for my $language ('english', 'hebrew', 'restored') {
        language_selection($journey, $language);
        $journey->consume_observation($_, $journey->seen($_)) for ("$language-save", "$language-state");
        for my $surface ('about', 'feedback') {
            my $prefix = "$language-$surface-first";
            dialog_visit($journey, $prefix,
                $language eq 'hebrew' && $surface eq 'feedback' ? 'rtl' : 'ltr');
            $journey->consume_observation("$prefix-refused", $journey->seen("$prefix-refused"));
        }
    }
    $journey->finish();
}

sub dialog_close {
    onpc_progress::operation('Closing the owned Parent dialog and confirming its absence');
    my ($journey, $prefix) = @_;
    die 'parent:dialog-close-binding' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && $prefix =~ /^[a-z][a-z0-9-]*$/;
    $journey->consume_observation("$prefix-close", $journey->seen("$prefix-close"));
    $journey->consume_observation("$prefix-closed", $journey->seen("$prefix-closed"));
}

sub dialog_visit {
    onpc_progress::operation('Reading inherited Parent dialog text and retained draft');
    my ($journey, $prefix, $direction) = @_;
    die 'parent:dialog-visit-binding' unless @_ == 3 && ref($journey) eq 'onpc_journey'
        && $prefix =~ /^[a-z][a-z0-9-]*$/ && $direction =~ /^(ltr|rtl)$/;
    $journey->consume_observation("$prefix-open", $journey->seen("$prefix-open"));
    $journey->consume_observation("$prefix-read", $journey->seen("$prefix-read"));
    dialog_close($journey, $prefix);
}

# Opening the dialog already reads its public contents. A fresh close proof
# still owns the API close request; no second content-only checkpoint is needed.
sub dialog_use {
    onpc_progress::operation('Reading the dialog and returning to Parent');
    my ($journey, $prefix) = @_;
    die 'parent:dialog-use-binding' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && $prefix =~ /^[a-z][a-z0-9-]*$/;
    $journey->consume_observation("$prefix-open", $journey->seen("$prefix-open"));
    dialog_close($journey, $prefix);
}

sub qualify_hebrew_policy {
    onpc_progress::operation('Qualifying enabled Parent English Hebrew English policy readback');
    my ($exchange) = @_;
    die 'parent:hebrew-policy-arguments' unless @_ == 1 && ref($exchange) eq 'CODE';
    require onpc_journey;
    require onpc_allowance_boundaries;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'parent-hebrew-policy', review => 0);
    my $desktop = login_functional($journey);
    $journey->consume_observation('initial-language', launch($journey, $desktop, 'initial-language'));
    $journey->consume_observation('initial-save', $journey->seen('initial-save'));
    onpc_allowance_boundaries::select_child($journey, 'riley-setup');
    for my $stage (qw(riley-enabled riley-saved riley-allowance riley-before)) {
        $journey->consume_observation($stage, $journey->seen($stage));
    }
    for my $prefix ('english-entry', 'hebrew', 'english-return') {
        language_presentation_roundtrip($journey, $prefix);
    }
    $journey->finish();
}

sub qualify_language_isolation {
    onpc_progress::operation('Qualifying Parent Chinese language across enabled child selection');
    my ($exchange) = @_;
    die 'parent:language-isolation-arguments' unless @_ == 1 && ref($exchange) eq 'CODE';
    require onpc_journey;
    require onpc_lifecycle;
    require onpc_allowance_boundaries;
    my $journey = onpc_journey->new(exchange => $exchange,
        prefix => 'parent-language-isolation', review => 0);
    my $desktop = login_functional($journey);
    $journey->consume_observation('initial-language', launch($journey, $desktop, 'initial-language'));
    $journey->consume_observation('initial-save', $journey->seen('initial-save'));
    for my $child ('riley', 'jordan') {
        onpc_allowance_boundaries::select_child($journey, "$child-setup");
        for my $suffix ('enabled', 'saved', 'allowance', 'before') {
            my $stage = "$child-$suffix";
            $journey->consume_observation($stage, $journey->seen($stage));
        }
    }
    language_selection($journey, 'chinese');
    $journey->consume_observation('chinese-save', $journey->seen('chinese-save'));
    for my $prefix ('riley', 'jordan', 'riley-return') {
        onpc_allowance_boundaries::select_child($journey, $prefix);
        for my $suffix ('state', 'choice', 'close') {
            my $stage = "$prefix-$suffix";
            $journey->consume_observation($stage, $journey->seen($stage));
        }
    }
    onpc_lifecycle::reopen($journey, 'parent', $journey->seen('prior-window'), 'management');
    for my $prefix ('reopened-riley', 'reopened-jordan', 'reopened-riley-return') {
        onpc_allowance_boundaries::select_child($journey, $prefix);
        for my $suffix ('state', 'choice', 'close') {
            my $stage = "$prefix-$suffix";
            $journey->consume_observation($stage, $journey->seen($stage));
        }
    }
    $journey->finish();
}

# FLOW15's bounded GDM/fresh/Parent/success route. Other routes remain unsupported.
sub enter_desktop {
    onpc_progress::operation('Entering the Parent desktop');
    my ($journey, $source, $account, $entry, $expected) = @_;
    die 'parent:desktop-binding' unless @_ == 5 && $source eq 'gdm' && $account eq 'parent'
        && $entry eq 'fresh' && $expected eq 'success';
    return sign_in($journey, $account, $expected);
}

# FLOW01: fresh greeter or independently observed same-user desktop; new window.
sub open_for_child {
    onpc_progress::operation('Opening Parent for [Child user]');
    my ($journey, $source, $entry, $window, $child, $invocation, $desktop_observation) = @_;
    $desktop_observation = 1 if @_ < 7;
    if (@_ == 8) {
        my $parent = $_[7];
        die 'parent:management-binding' unless ref($journey) eq 'onpc_journey'
            && $source eq 'desktop' && $entry eq 'same-user'
            && ($window eq 'new' || $window eq 'retained')
            && ($parent eq 'parent' || $parent eq 'second-parent')
            && ($child eq 'child' || $child eq 'existing')
            && defined($invocation) && $invocation =~ /\A[a-z][a-z0-9-]*\z/
            && defined($desktop_observation) && $desktop_observation eq '1';
        my $section = $journey->scope($invocation);
        my $desktop = $section->seen('desktop');
        if ($window eq 'new') {
            launch($section, $desktop, 'management');
        } else {
            $section->consume_observation('desktop', $desktop);
            my $peer = $section->scope('refresh-peer');
            my $other = $child eq 'child' ? 'existing' : 'child';
            $peer->consume_observation('parent-selected', select_child($peer, $other,
                $peer->seen('child-picker-opened'), 'child-picker-opened',
                'child-choice-highlighted', 'parent-selected'));
        }
        my $selected = select_child($section, $child, $section->seen('child-picker-opened'),
            'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
        $section->consume_observation('parent-selected', $selected);
        return $journey->seen("$invocation-parent-retained");
    }
    if (defined($window) && $window eq 'retained') {
        die 'parent:retained-binding' unless (@_ == 6 || @_ == 7) && ref($journey) eq 'onpc_journey'
            && $source eq 'desktop' && ($entry eq 'retained' || $entry eq 'same-user')
            && ($child eq 'child' || $child eq 'existing')
            && defined($invocation) && $invocation =~ /\A[a-z][a-z0-9-]*\z/
            && defined($desktop_observation) && $desktop_observation =~ /\A[01]\z/
            && ($desktop_observation || $entry eq 'same-user');
        if ($entry eq 'retained') {
            $journey->consume_observation("$invocation-source-desktop", $journey->seen("$invocation-source-desktop"));
            $journey->seen("$invocation-source-switch");
            $journey->seen("$invocation-source-greeter");
            my $desktop = onpc_gdm::sign_in_challenge($journey, $invocation,
                "$invocation-installed-greeter", "$invocation-parent-focused", "$invocation-desktop");
            $journey->consume_observation("$invocation-desktop", $desktop);
        } elsif ($desktop_observation) {
            $journey->consume_observation("$invocation-desktop", $journey->seen("$invocation-desktop"));
        }
        # The retained operation always guards the current desktop itself.
        # DESK10's shared existing-window proof, then untouched child/page and
        # explicit Screen Limits read. No launch or child-selection repair.
        return $journey->seen("$invocation-parent-retained");
    }
    die 'parent:flow-binding' unless @_ == 5 && ref($journey) eq 'onpc_journey'
        && (($source eq 'gdm' && $entry eq 'fresh')
            || ($source eq 'desktop' && $entry eq 'same-user'))
        && $window eq 'new' && ($child eq 'existing' || $child eq 'child');
    my $same = $entry eq 'same-user';
    my $prefix = $same ? 'same-' : '';
    # New means absent before launch, not a relabelled retained window.
    $journey->seen('same-window-absent') if $same;
    my $desktop = $same ? $journey->seen('same-desktop')
        : enter_desktop($journey, $source, 'parent', $entry, 'success');
    launch($journey, $desktop, 'management', $prefix . 'desktop');
    return select_child($journey, $child, $journey->seen($prefix . 'child-picker-opened'),
        $prefix . 'child-picker-opened', $prefix . 'child-choice-highlighted', $prefix . 'parent-selected');
}

# FLOW16's finite qualified bindings. The controller maps each checkpoint to
# FLOW02 with these exact explicit inputs, then independently reads balances.
sub set_allowance {
    onpc_progress::operation('Setting the daily allowance for [Child user]');
    my ($journey, $source, $parent, $entry, $window, $child, $initial, $minutes, $final) = @_;
    if (@_ == 10) {
        my $invocation = $_[9];
        die 'parent:management-allowance-binding' unless $source eq 'desktop'
            && $entry eq 'same-user' && ($parent eq 'parent' || $parent eq 'second-parent')
            && ($child eq 'child' || $child eq 'existing') && $initial =~ /\A[01]\z/
            && ($minutes eq '30' || $initial eq '1' && $minutes eq '15') && $final eq '1';
        my $selected = open_for_child($journey, $source, $entry, $window, $child,
                                     $invocation, 1, $parent);
        $journey->consume_observation("$invocation-parent-retained", $selected);
        return $journey->seen("$invocation-allowance-configured");
    }
    die 'parent:allowance-binding' unless @_ == 9 && $parent eq 'parent'
        && $window eq 'new' && $final eq '1'
        && (($child eq 'existing' && $source eq 'gdm' && $entry eq 'fresh'
             && $initial eq '0' && $minutes eq '30')
            || $child eq 'child' && (($source eq 'gdm' && $entry eq 'fresh' && $initial eq '0'
             && ($minutes eq '0' || $minutes eq '30'))
            || ($source eq 'desktop' && $entry eq 'same-user' && $initial eq '1' && $minutes eq '15')));
    my $prefix = $entry eq 'same-user' ? 'same-' : '';
    my $selected = open_for_child($journey, $source, $entry, $window, $child);
    $journey->consume_observation($prefix . 'parent-selected', $selected);
    return $journey->seen($prefix . 'allowance-configured');
}

# FLOW13 daily-only. Initial PARENT09 must pass its zero-grant comparison before
# FLOW02 may edit policy. The controller independently checks saved settings and
# balances; DESK03 consumes a newly observed Parent desktop, never an old proof.
sub daily_time_settings {
    onpc_progress::operation('Preparing daily-only time for [Child user]');
    my ($journey, $source, $parent, $entry, $window, $child, $initial, $minutes) = @_;
    die 'parent:daily-profile-binding' unless @_ == 8 && ref($journey) eq 'onpc_journey'
        && $parent eq 'parent' && $child eq 'child' && $window eq 'new'
        && ($initial eq '0' || $initial eq '1') && ($minutes eq '1' || $minutes eq '2' || $minutes eq '4' || $minutes eq '6' || $minutes eq '10'
            || $minutes eq '30' && $initial eq '0')
        && (($source eq 'gdm' && $entry eq 'fresh')
            || ($source eq 'desktop' && $entry eq 'same-user'));
    my $selected = open_for_child($journey, $source, $entry, $window, $child);
    $journey->consume_observation($entry eq 'same-user' ? 'same-parent-selected' : 'parent-selected', $selected);
    $journey->consume_observation('profile-before', $journey->seen('profile-before'));
    $journey->consume_observation('profile-configured', $journey->seen('profile-configured'));
    return $journey->consume_observation('profile-settings', $journey->seen('profile-settings'));
}

sub daily_time_profile {
    my ($journey) = @_;
    daily_time_settings(@_);
    require onpc_desktop_session;
    return onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
}

# FLOW13: the acknowledged initial observation is the no-grant gate unless the
# caller explicitly authorizes Confirm. Fresh readback follows that mutation.
sub grant_only_time_profile {
    onpc_progress::operation('Preparing a daily allowance and extra time for [Child user]');
    my ($journey, $source, $entry, $window, $initial, $revoke, $seconds, $request_initial,
        $balance_readback, $daily_minutes, $allow_soft) = @_;
    $balance_readback = 1 if @_ == 8;
    $daily_minutes = 0 if @_ < 10;
    $allow_soft = 1 if @_ < 11;
    die 'time-profile:grant-binding' unless (@_ >= 8 && @_ <= 11) && ref($journey) eq 'onpc_journey'
        && defined($balance_readback) && $balance_readback =~ /\A[01]\z/
        && defined($allow_soft) && $allow_soft =~ /\A[01]\z/
        && defined($daily_minutes) && $daily_minutes =~ /\A(?:0|4|10|30)\z/
        && ($daily_minutes != 30 || !$initial)
        && ($initial eq '0' || $initial eq '1') && ($revoke eq '0' || $revoke eq '1')
        && $seconds =~ /\A(?:120|180|240|480|600|1200)\z/
        && ($allow_soft ? ($request_initial eq 'default' || $request_initial eq 'selected')
            : $request_initial eq 'observed')
        && (($source eq 'gdm' && $entry eq 'fresh' && $window eq 'new')
            || ($source eq 'desktop' && $entry eq 'same-user' && $window eq 'retained'));
    require onpc_request_flow;
    require onpc_desktop_session;
    if ($window eq 'new') {
        my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
            'installed-greeter', 'parent-focused', 'desktop');
        launch($journey, $desktop, 'management');
        $journey->consume_observation('parent-selected', select_child($journey, 'child',
            $journey->seen('child-picker-opened'), 'child-picker-opened',
            'child-choice-highlighted', 'parent-selected'));
    } else {
        $journey->consume_observation('profile-entry-parent-retained',
            open_for_child($journey, $source, $entry, $window, 'child', 'profile-entry'));
    }
    $journey->seen('profile-before');
    if ($revoke) {
        $journey->seen($_) for qw(profile-revoke-open profile-revoke-confirm profile-cleared);
    }
    $journey->seen($daily_minutes ? 'profile-daily' : 'profile-zero');
    $journey->seen($_) for qw(profile-window profile-switch profile-gdm);
    my $request = $journey->scope('profile-request');
    $request->{kiosk_request} = ['child', 'parent', $seconds, $allow_soft] unless $allow_soft;
    onpc_request_flow::obtain_time($request, $request_initial,
        'fixture-child', 'fixture-parent', $seconds, $allow_soft, 'automatic');
    return unless $balance_readback;
    onpc_gdm::sign_in_challenge($journey, 'profile-return',
        'profile-return-installed-greeter', 'profile-return-parent-focused', 'profile-return-desktop');
    $journey->consume_observation('profile-result-parent-retained',
        open_for_child($journey, 'desktop', 'same-user', 'retained', 'child', 'profile-result', 0));
    $journey->seen($_) for qw(profile-balance profile-final-switch profile-final-gdm);
}

sub daily_dominant_time_profile {
    onpc_progress::operation('Raising daily time while keeping the child\'s existing grant');
    my ($journey, $seconds, $minutes, $finish) = @_;
    $finish = 'gdm' if @_ == 3;
    die 'time-profile:daily-dominant-binding' unless (@_ == 3 || @_ == 4)
        && ref($journey) eq 'onpc_journey'
        && defined($finish) && ($finish eq 'parent' || $finish eq 'gdm')
        && (($seconds eq '600' && ($minutes eq '15' || $minutes eq '20'))
            || ($seconds eq '1200' && $minutes eq '40'));
    grant_only_time_profile($journey, 'gdm', 'fresh', 'new', 0, 0, $seconds, 'observed', 0, 0, 0);
    onpc_gdm::sign_in_challenge($journey, 'profile-return',
        'profile-return-installed-greeter', 'profile-return-parent-focused', 'profile-return-desktop');
    $journey->consume_observation('profile-result-parent-retained',
        open_for_child($journey, 'desktop', 'same-user', 'retained', 'child', 'profile-result', 0));
    $journey->seen($_) for qw(profile-balance dominant-configured dominant-settings);
    if ($finish eq 'gdm') {
        $journey->seen($_) for qw(dominant-switch dominant-gdm);
    }
}

# PARENT02/UI15: canonical choice inventory -> API selection -> independent result.
# The caller may already hold the inventory proof at a recorder phase boundary.
sub select_child {
    onpc_progress::operation('Selecting [Child user] from the child selector');
    my ($journey, $child, $opened, $list_stage, $highlight_stage, $selected_stage) = @_;
    my %bindings = (
        child => 'child-picker-opened/child-choice-highlighted/parent-selected',
        existing => 'child-picker-opened/child-choice-highlighted/parent-selected',
        new => 'new-child-visible/new-child-choice-highlighted/new-child-selected',
        returned => 'existing-child-picker-opened/existing-child-choice-highlighted/existing-returned',
    );
    die 'parent:selection-binding' unless @_ == 6 && ref($journey) eq 'onpc_journey'
        && exists($bindings{$child})
        && (join('/', $list_stage, $highlight_stage, $selected_stage) eq $bindings{$child}
            || ($child eq 'child' || $child eq 'existing')
            && join('/', $list_stage, $highlight_stage, $selected_stage)
                =~ /\A(?:same-child-picker-opened\/same-child-choice-highlighted\/same-parent-selected|return-child-picker-opened\/return-child-choice-highlighted\/return-parent-selected)\z/);
    $journey->consume_observation($list_stage, $opened);
    my $highlighted = $journey->seen($highlight_stage);
    $journey->consume_observation($highlight_stage, $highlighted);
    return $journey->seen($selected_stage);
}

sub login_standard_functional {
    onpc_progress::operation('Signing in as [Standard user]');
    my ($journey) = @_;
    die 'parent:arguments' unless @_ == 1 && ref($journey) eq 'onpc_journey';
    onpc_gdm::reattach_functional();
    return sign_in($journey, 'other-child', 'success');
}

# Read and dismiss the fixed-grant save refusal for the caller's selected child.
sub dismiss_save_refusal {
    onpc_progress::operation('Reading why the parent’s change has to wait');
    my ($journey, $stage) = @_;
    die 'parent:save-refusal-binding' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && defined($stage) && $stage =~ /\A[a-z][a-z0-9-]*\z/;
    return $journey->consume_observation($stage, $journey->seen($stage));
}

# Legacy appearance-based entry stays refused. Shared direct entry above
# requires two fresh recipient proofs before password input.
sub login {
    onpc_progress::operation('Signing in as [Parent user]');
    die 'parent:legacy-login-refused';
}

sub launch_from_app_grid {
    onpc_progress::operation('Launching Parent from the app grid');
    die 'parent:legacy-search-refused';
}

sub open_app_grid {
    onpc_progress::operation('Opening the app grid');
    die 'parent:legacy-search-refused';
}

sub login_standard {
    onpc_progress::operation('Signing in as [Standard user]');
    die 'parent:legacy-login-refused';
}

sub select_existing_child {
    onpc_progress::operation('Selecting [Existing child] from the child selector');
    die 'parent:legacy-picker-refused';
}

1;
