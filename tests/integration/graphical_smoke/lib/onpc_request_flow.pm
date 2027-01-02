package onpc_request_flow;
use strict;
use warnings;
use onpc_progress ();
use onpc_gdm ();
use onpc_parent ();
use onpc_text ();
use onpc_journey ();
use onpc_password ();
use onpc_desktop_session ();
use onpc_app_rows ();
use onpc_request_exit ();
use onpc_about ();
use onpc_allowance_boundaries ();
use onpc_plasma_lifecycle ();
use onpc_sddm ();
use testapi ();

sub overlay_license {
    onpc_progress::operation('Qualifying overlay About information and license clickability');
    my ($exchange, $declared, $challenges, $links) = @_;
    $links //= 'license';
    die 'overlay-license:arguments' unless (@_ == 3 || @_ == 4) && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    die 'overlay-about:links' unless $links eq 'license' || $links eq 'browser-links' || $links eq 'information';
    my $prefix = $links eq 'license' ? 'overlay-license' : $links eq 'browser-links'
        ? 'overlay-browser-links' : 'overlay-information';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => $prefix, review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen('wrong-entry-refused');
    $journey->seen('allowance-configured');
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    overlay_entry($journey, 'direct', 'command');
    prepare($journey, 'open', 'open', 'default',
        'fixture-child', 'fixture-parent', 75, 1, 'overlay');
    my $entry = $journey->seen('missing-about-refused');
    # Fresh wrong-stage proof must refuse before opening any window.
    my $wrong = onpc_journey->new(exchange => $exchange, prefix => 'overlay-license-wrong', review => 0);
    $wrong->{last_observation} = {stage => 'missing-about-refused', reply => $entry};
    my $accepted = eval { onpc_about::overlay_license($wrong, $entry, 'open-estimate', '', $links); 1 };
    die 'overlay-license:wrong-proof-accepted' if $accepted;
    die 'overlay-license:wrong-proof-refusal' unless $@ =~ /journey:stale-observation/;
    my $returned = onpc_about::overlay_license($journey, $entry, 'missing-about-refused', '', $links);
    onpc_about::overlay_license($journey, $returned, 'form-returned', 'independent-', $links);
    $journey->seen('cancel');
    $journey->seen('returned');
    $journey->finish();
}

sub overlay_browser_links {
    onpc_progress::operation('Qualifying overlay website and privacy clickability');
    die 'overlay-browser-links:arguments' unless @_ == 3;
    return overlay_license(@_, 'browser-links');
}

sub overlay_information {
    onpc_progress::operation('Qualifying all offered overlay information links and unchanged choices');
    die 'overlay-information:arguments' unless @_ == 3;
    return overlay_license(@_, 'information');
}

sub overlay_prompt {
    onpc_progress::operation('Qualifying real Shell prompts and preserved request results');
    my ($exchange, $declared, $challenges, $approval) = @_;
    die 'overlay-prompt:arguments' unless (@_ == 3 || @_ == 4 && $approval =~ /\A(?:approval|rejection|approval-immediate|approval-translated|flow-rejection|flow-cancel)\z/) && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange,
        prefix => !$approval ? 'overlay-prompt' : $approval =~ /^flow-/ ? 'overlay-approval-flow'
            : $approval =~ /^approval/ ? 'overlay-approved-exit' : 'overlay-rejection', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen('allowance-configured');
    $journey->seen('wrong-account-refused');
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    if (!$approval) {
        # Share installation and login, while every request opens its own form
        # and obtains a fresh Shell challenge before its single Cancel input.
        for my $request ('first', 'second') {
            my $section = $journey->scope($request);
            $section->invoke('direct-launch');
            # A positive daily balance opens Approved time on reentry.
            $section->invoke('direct-request-tab') if $request eq 'second';
            $section->invoke('direct-form');
            $section->seen('wrong-surface-refused');
            prepare($section, 'open', 'open', $request eq 'first' ? 'default' : 'selected',
                'fixture-child', 'fixture-parent', 75, 1, 'overlay');
            shell_cancel($section, 'shell-cancel-ready', 'shell-dismissed');
            $section->seen($_) for qw(form-returned cancel returned);
        }
        $journey->finish();
        return;
    }
    my $activity;
    if ($approval && $approval ne 'rejection') {
        $activity = onpc_app_rows::native_activity_entry($journey, 'activity', 'command');
    }
    overlay_entry($journey, 'direct', 'command');
    $journey->seen('wrong-surface-refused');
    prepare($journey, 'open', 'open', 'default', 'fixture-child', 'fixture-parent', 75, 1, 'overlay');
    if ($approval && $approval eq 'approval-translated') {
        onpc_parent::language_selection($journey, 'hebrew');
        $journey->seen($_) for ('hebrew-save', 'translated-estimate');
    }
    if ($approval && $approval ne 'rejection') {
        overlay_reject($journey, substr($approval, 5)) if $approval =~ /^flow-/;
        overlay_approve($journey, $approval eq 'approval-immediate' || $approval eq 'flow-cancel'
            ? 'immediate' : 'automatic');
    } else {
        shell_reject($journey, 'rejection');
        $journey->seen('form-returned');
        $journey->seen('cancel');
    }
    $journey->seen('returned') unless $approval && $approval ne 'rejection';
    if ($approval && $approval ne 'rejection') {
        onpc_app_rows::native_read_activity($activity, 'returned');
        $journey->seen('countdown') if $approval eq 'approval-translated';
        onpc_app_rows::native_finish_app($activity);
    }
    $journey->finish();
}

sub overlay_lock_case {
    return overlay_interruption_case('lock', @_);
}

sub overlay_switch_case {
    return overlay_interruption_case('switch', @_);
}

sub overlay_signout_case {
    return overlay_interruption_case('signout', @_);
}

sub overlay_close_case {
    return overlay_interruption_case('close', @_);
}

sub overlay_interruption_case {
    my $action = shift;
    onpc_progress::operation('Checking cancelled access and fresh approval after the child returns');
    my ($exchange, $declared, $challenges) = @_;
    die 'overlay-lock:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH'
        && ($action eq 'lock' || $action eq 'switch' || $action eq 'signout' || $action eq 'close');
    my $journey = onpc_journey->new(exchange => $exchange, prefix => "overlay-$action-case", review => 0);
    $journey->{overlay_request} = ['child', 'parent', 75, 1];
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    onpc_parent::set_allowance($journey, 'gdm', 'parent', 'fresh', 'new', 'child', 0, 30, 1);
    my $apps = [['A', 'match-precise', 'allowed'], ['H', 'match-hard-precise', 'permanent'],
                ['S', 'match-soft-wildcard', 'conditional']];
    onpc_app_rows::named_app_set($journey, 'desktop', 'same-user', 'retained', 'child', $apps, 'rules');
    onpc_gdm::sign_in_challenge($journey, 'fresh',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    $journey->seen('child-session-before');
    for my $role ('H', 'S') {
        onpc_app_rows::native_blocked_app($journey->scope($role eq 'H' ? 'initial-hard' : 'initial-soft'), $role);
    }
    my $activity = onpc_app_rows::native_activity_entry($journey, 'activity', 'command', 'child')
        if $action eq 'switch';
    overlay_entry($journey, 'direct', 'command');
    prepare($journey, 'open', 'open', 'default', 'fixture-child', 'fixture-parent', 75, 1, 'overlay');
    if ($action eq 'lock') {
        overlay_lock($journey, 'interruption');
    } elsif ($action eq 'close') {
        overlay_close($journey, 'interruption');
    } else {
        overlay_switch($journey, 'interruption', $action eq 'signout' ? 'fresh' : 'retained');
    }
    if ($action eq 'signout' || $action eq 'close') {
        $journey->seen('child-session-after');
        $journey->invoke($_) for qw(reopen-launch reopen-tab reopen-form);
    } else {
        $journey->seen('form-returned');
    }
    $journey->seen($_) for qw(cancel cancel-returned);
    onpc_parent::open_for_child($journey, 'desktop', 'retained', 'retained', 'child', 'return');
    $journey->seen($_) for qw(balance-returned returned-apps);
    onpc_app_rows::saved_rows($journey, $apps, 'returned');
    onpc_desktop_session::enter_desktop($journey, 'desktop', 'child', 'retained', 'success', 'child-return', 'parent');
    $journey->seen('child-session-returned');
    for my $role ('H', 'S') {
        onpc_app_rows::native_blocked_app($journey->scope($role eq 'H' ? 'cancelled-hard' : 'cancelled-soft'), $role);
    }
    $journey->invoke($_) for qw(recovery-launch recovery-tab recovery-form);
    $journey->{overlay_request}[2] = 900;
    prepare($journey, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', 900, 1, 'overlay');
    overlay_approve($journey, 'automatic');
    $journey->seen('countdown');
    if ($activity) {
        onpc_app_rows::native_activity_resume($journey, 'resumed');
        onpc_app_rows::native_finish_app($activity);
    }
    onpc_app_rows::native_blocked_app($journey->scope('approved-hard'), 'H');
    my $soft = $journey->scope('approved-soft');
    onpc_app_rows::native_usable_app($soft, 'command', $soft->seen('desktop'), 'child', 'S');
    $journey->seen($_) for qw(soft-close soft-closed);
    onpc_parent::open_for_child($journey, 'desktop', 'retained', 'retained', 'child', 'final');
    $journey->seen('approved-balance');
    $journey->finish();
}

sub pending_overlay_lock {
    return pending_overlay_interruption('lock', @_);
}

sub pending_overlay_switch {
    return pending_overlay_interruption('switch', @_);
}

sub pending_overlay_signout {
    return pending_overlay_interruption('signout', @_);
}

sub pending_overlay_close {
    return pending_overlay_interruption('close', @_);
}

sub pending_station_close {
    onpc_progress::operation('Closing a pending station request and returning without added time');
    my ($exchange, $declared, $challenges) = @_;
    die 'pending-station-close:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'pending-station-close', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    onpc_parent::set_allowance($journey, 'gdm', 'parent', 'fresh', 'new', 'child', 0, 30, 1);
    $journey->seen($_) for qw(switch-user gdm-switched);
    onpc_gdm::enter_station($journey, '');
    prepare($journey, 'open', 'open', 'default', 'fixture-child', 'fixture-parent', 75, 1, 'compact');
    station_close($journey);
    onpc_gdm::enter_station($journey, 'cancel-');
    $journey->seen($_) for qw(reopened-form cancel cancel-returned);
    onpc_gdm::sign_in_challenge($journey, 'return',
        'return-installed-greeter', 'return-parent-focused', 'return-desktop');
    onpc_parent::open_for_child($journey, 'desktop', 'same-user', 'retained', 'child', 'return', 0);
    $journey->seen('balance-returned');
    $journey->finish();
}

sub station_close_case {
    onpc_progress::operation('Cancelling a station request and approving fresh time for the intended child');
    my ($exchange, $declared, $challenges) = @_;
    die 'station-close:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'station-close-case', review => 0);
    $journey->{kiosk_request} = ['child', 'parent', 75, 1];
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    # Jordan's untouched policy and request choices are independent witnesses;
    # only Riley's request is ever submitted.
    onpc_parent::open_for_child($journey, 'gdm', 'fresh', 'new', 'existing');
    $journey->seen($_) for qw(peer-allowance peer-settings peer-apps-page peer-apps);
    my $select = sub {
        my ($prefix, $child) = @_;
        my $scope = $journey->scope($prefix);
        onpc_parent::select_child($scope, $child, $scope->seen('child-picker-opened'),
            'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    };
    $select->('selected', 'child');
    $journey->seen('allowance-configured');
    my $apps = [['A', 'match-precise', 'allowed'], ['H', 'match-hard-precise', 'permanent'],
                ['S', 'match-soft-wildcard', 'conditional']];
    onpc_app_rows::named_app_set($journey, 'desktop', 'same-user', 'retained', 'child', $apps, 'rules');
    onpc_gdm::enter_station($journey, '');
    $journey->seen('peer-choices-before');
    prepare($journey, 'open', 'open', 'observed', 'fixture-child', 'fixture-parent', 75, 1, 'kiosk');
    station_close($journey->scope('interruption'));
    onpc_gdm::enter_station($journey, 'cancel-');
    $journey->seen($_) for qw(reopened-request-tab reopened-form peer-choices-returned selected-restored cancel cancel-returned);
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'return');
    onpc_parent::open_for_child($journey, 'desktop', 'same-user', 'retained', 'child', 'return', 0);
    $journey->seen($_) for qw(balance-returned returned-apps);
    onpc_app_rows::saved_rows($journey, $apps, 'returned');
    $select->('peer-returned', 'existing');
    $journey->seen($_) for qw(peer-returned-settings peer-returned-balance peer-returned-apps-page peer-returned-apps);
    $select->('selected-returned', 'child');
    my $parent = $journey->scope('cancelled-parent');
    onpc_desktop_session::switch_user($parent, $parent->seen('desktop'), 'desktop');
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'success', 'cancelled-child');
    for my $role ('H', 'S') {
        onpc_app_rows::native_blocked_app($journey->scope($role eq 'H' ? 'cancelled-hard' : 'cancelled-soft'), $role);
    }
    onpc_parent::open_for_child($journey, 'desktop', 'retained', 'retained', 'child', 'preapproval');
    $journey->seen('preapproval-balance');
    $parent = $journey->scope('recovery-parent');
    onpc_desktop_session::switch_user($parent, $parent->seen('desktop'), 'desktop');
    onpc_gdm::enter_station($journey->scope('recovery'), '');
    $journey->seen($_) for qw(recovery-request-tab recovery-form);
    $journey->{kiosk_request} = ['child', 'parent', 900, 1];
    prepare($journey, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', 900, 1, 'kiosk');
    approve($journey, 'fixture-child', 'fixture-parent', 900, 1, 'automatic');
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'retained', 'success', 'approved-child');
    $journey->seen('countdown');
    onpc_app_rows::native_blocked_app($journey->scope('approved-hard'), 'H');
    my $soft = $journey->scope('approved-soft');
    onpc_app_rows::native_usable_app($soft, 'command', $soft->seen('desktop'), 'child', 'S');
    $journey->seen($_) for qw(soft-close soft-closed);
    onpc_parent::open_for_child($journey, 'desktop', 'retained', 'retained', 'child', 'final');
    $journey->seen('approved-balance');
    $select->('peer-final', 'existing');
    $journey->seen($_) for qw(peer-final-settings peer-final-balance peer-final-apps-page peer-final-apps);
    $journey->finish();
}

# The fixed kiosk request's existing AUTH01 proofs authorize only one normal
# surface close here. No password or agent Cancel is delivered.
sub station_close {
    my ($journey) = @_;
    die 'pending-station-close:binding' unless @_ == 1 && ref($journey) eq 'onpc_journey';
    die 'pending-station-close:replay' if $journey->{station_close_started} || $journey->{invocation_failed};
    $journey->{station_close_started} = 1;
    my $ok = eval {
        $journey->consume_observation($_, $journey->seen($_))
            for qw(approval-open approval-qualified approval-rechecked approval-close new-returned);
        1;
    };
    unless ($ok) {
        $journey->{invocation_failed} = 1;
        die $@;
    }
}

sub pending_overlay_interruption {
    my $action = shift;
    onpc_progress::operation('Leaving and returning to the child during a pending parent approval');
    my ($exchange, $declared, $challenges) = @_;
    die 'pending-lock:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH'
        && ($action eq 'lock' || $action eq 'switch' || $action eq 'signout' || $action eq 'close');
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'pending-overlay-' . $action, review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    onpc_parent::set_allowance($journey, 'gdm', 'parent', 'fresh', 'new', 'child', 0, 30, 1);
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    $journey->seen('child-session-before');
    overlay_entry($journey, 'direct', 'command');
    prepare($journey, 'open', 'open', 'default', 'fixture-child', 'fixture-parent', 75, 1, 'overlay');
    if ($action eq 'lock') {
        overlay_lock($journey, 'interruption');
    } elsif ($action eq 'close') {
        overlay_close($journey, 'interruption');
    } else {
        overlay_switch($journey, 'interruption', $action eq 'signout' ? 'fresh' : 'retained');
    }
    if ($action eq 'signout' || $action eq 'close') {
        $journey->seen('child-session-after');
        overlay_entry($journey, 'reopen', 'command');
    } else {
        $journey->seen('form-returned');
    }
    $journey->seen($_) for qw(cancel returned);
    onpc_parent::open_for_child($journey, 'desktop', 'retained', 'retained', 'child', 'return');
    $journey->seen('balance-returned');
    $journey->finish();
}

# FLOW17 app-close uses only the normal product surface close operation.
# Consume the pending prompt proof before dispatch; failures prohibit replay.
sub overlay_close {
    onpc_progress::operation('Closing the child request while parent approval is pending');
    my ($journey, $prefix) = @_;
    die 'pending-close:binding' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && defined($prefix) && $prefix =~ /\A[a-z][a-z0-9-]*\z/;
    die 'pending-close:replay' if $journey->{overlay_close_started} || $journey->{invocation_failed};
    $journey->{overlay_close_started} = 1;
    my $ok = eval {
        my $section = $journey->scope($prefix);
        $section->consume_observation('pending-approval', $section->seen('pending-approval'));
        $section->seen($_) for qw(close dismissed closed);
        1;
    };
    unless ($ok) {
        $journey->{invocation_failed} = 1;
        die $@;
    }
}

# FLOW17 Switch User keeps the approval pending until the shared session command.
# The root journey owns retained GDM credentials; the prompt grants none.
sub overlay_switch {
    onpc_progress::operation('Switching users and returning to the child after cancelled approval');
    my ($journey, $prefix, $entry) = @_;
    $entry //= 'retained';
    die 'pending-switch:binding' unless (@_ == 2 || @_ == 3) && ref($journey) eq 'onpc_journey'
        && ($entry eq 'fresh' || $entry eq 'retained')
        && defined($prefix) && $prefix =~ /\A[a-z][a-z0-9-]*\z/;
    die 'pending-switch:replay' if $journey->{overlay_switch_started} || $journey->{invocation_failed};
    $journey->{overlay_switch_started} = 1;
    my $ok = eval {
        onpc_desktop_session::enter_desktop($journey, 'pending-overlay', 'child',
            $entry, 'success', $prefix);
        my $section = $journey->scope($prefix);
        $section->seen('dismissed');
        1;
    };
    unless ($ok) {
        $journey->{invocation_failed} = 1;
        die $@;
    }
}

# FLOW17 lock consumes a fresh prompt proof. It never cancels the prompt itself
# or grants password authority for that approval; the child's unlock is separate.
sub overlay_lock {
    onpc_progress::operation('Returning through the child lock screen and observing cancelled approval');
    my ($journey, $prefix) = @_;
    die 'pending-lock:binding' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && defined($prefix) && $prefix =~ /\A[a-z][a-z0-9-]*\z/;
    die 'pending-lock:replay' if $journey->{overlay_lock_started} || $journey->{invocation_failed};
    $journey->{overlay_lock_started} = 1;
    my $ok = eval {
        my $section = $journey->scope($prefix);
        onpc_desktop_session::lock($section, $section->seen('pending-approval'), 'pending-approval');
        onpc_desktop_session::unlock_success($section, 'unlock-session');
        $section->seen('dismissed');
        1;
    };
    unless ($ok) {
        $journey->{invocation_failed} = 1;
        die $@;
    }
}

sub overlay_language_history {
    onpc_progress::operation('Preserving the child request and saved activity across Hebrew approval and English restoration');
    my ($exchange, $declared, $challenges) = @_;
    die 'overlay-history:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'overlay-approved-exit', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen('allowance-configured');
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    my $activity = onpc_app_rows::native_activity_entry($journey, 'activity', 'command');
    overlay_entry($journey, 'direct', 'command');
    prepare($journey, 'open', 'open', 'default', 'fixture-child', 'fixture-parent', 75, 1, 'overlay');
    $journey->seen('english-form');
    onpc_parent::language_selection($journey, 'hebrew');
    $journey->seen($_) for ('hebrew-save', 'hebrew-form', 'translated-estimate');
    overlay_approve($journey, 'automatic');
    onpc_app_rows::native_read_activity($activity, 'returned');
    $journey->seen('approved-countdown');
    overlay_entry($journey, 'reopened', 'command');
    onpc_parent::language_selection($journey, 'english');
    $journey->seen($_) for ('english-save', 'restored-form', 'cancel', 'cancel-returned');
    onpc_app_rows::native_read_activity($activity, 'restored');
    $journey->seen('restored-countdown');
    onpc_app_rows::native_finish_app($activity);
    $journey->finish();
}

sub overlay_approve {
    onpc_progress::operation('Approving the prepared overlay and observing its declared exit');
    my ($journey, $exit) = @_;
    die 'overlay-flow:exit' unless @_ == 2 && defined($exit)
        && ($exit eq 'automatic' || $exit eq 'immediate');
    shell_approve($journey, $exit);
    return $journey->seen('returned');
}

sub approval_return {
    onpc_progress::operation('Approving time and returning to the same child and saved work');
    my ($exchange, $declared, $challenges, $binding, $entry) = @_;
    die 'overlay-return:binding' unless @_ == 5 && ref($binding) eq 'ARRAY'
        && @$binding == 4 && ($entry eq 'new' || $entry eq 'open')
        && $binding->[0] =~ /\A(?:child|other-child)\z/
        && $binding->[1] =~ /\A(?:parent|other-parent)\z/
        && $binding->[2] =~ /\A(?:30|60|75|120|150|180|300|900)\z/
        && ($binding->[3] == 0 || $binding->[3] == 1);
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'overlay-approval-return', review => 0);
    $journey->{overlay_request} = $binding;
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, $binding->[0] eq 'child' ? 'child' : 'existing',
        $journey->seen('child-picker-opened'), 'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen('allowance-configured');
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    my $recipient = $binding->[0] eq 'child' ? 'child' : 'standard';
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', "fresh-$recipient-focused", 'fresh-desktop');
    my $activity = onpc_app_rows::native_activity_entry($journey, 'activity', 'command');
    $journey->seen('before-countdown');
    $journey->seen('independent-launch') if $entry eq 'open';
    prepare($journey, $entry, $entry, 'observed',
        $binding->[0] eq 'child' ? 'fixture-child' : 'existing-fixture-child',
        $binding->[1] eq 'parent' ? 'fixture-parent' : 'other-fixture-parent',
        $binding->[2], $binding->[3], 'overlay');
    overlay_approve($journey, 'automatic');
    $journey->seen('countdown');
    onpc_app_rows::native_read_activity($activity, 'returned');
    onpc_app_rows::native_finish_app($activity);
    $journey->finish();
}

sub panel_request_case {
    onpc_progress::operation('Requesting time from the panel with the chosen parent and app access');
    my ($exchange, $declared, $challenges, $binding) = @_;
    die 'panel-request:binding' unless @_ == 4 && ref($binding) eq 'ARRAY'
        && @$binding == 4 && join(',', @$binding) =~ /\Achild,(?:parent,300,0|other-parent,300,1)\z/;
    my $approver = $binding->[1] eq 'parent' ? 'fixture-parent' : 'other-fixture-parent';
    my ($seconds, $included) = @$binding[2, 3];
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'panel-request-case', review => 0);
    $journey->{overlay_request} = $binding;
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    onpc_app_rows::named_app_set($journey, 'gdm', 'fresh', 'new', 'child', [
        ['A', 'match-precise', 'allowed'], ['H', 'match-hard-precise', 'permanent'],
        ['S', 'match-soft-wildcard', 'conditional']], 'rules');
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'rules-return');
    onpc_parent::grant_only_time_profile($journey, 'desktop', 'same-user', 'retained',
        0, 0, 1200, 'default', 1, 30);
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'success', 'child-entry');
    my $soft = $journey->scope('soft-use');
    onpc_app_rows::native_usable_app($soft, 'command', $soft->seen('desktop'), 'child', 'S');
    $journey->seen('soft-capture');
    $journey->seen($_) for qw(panel-ready panel-launch);
    prepare($journey, 'open', 'open', 'observed', 'fixture-child', $approver, $seconds, $included, 'overlay');
    overlay_approve($journey, 'automatic');
    # Either approval keeps the soft-app time left: the game stays open and a
    # new soft launch works. The panel counts that time down to the lock.
    $journey->seen($_) for qw(soft-retained soft-close soft-finished countdown hard-denied);
    my $relaunch = $journey->scope('soft-relaunch');
    onpc_app_rows::native_close_app($relaunch,
        onpc_app_rows::native_usable_app($relaunch, 'command', undef, 'child', 'S'));
    $journey->seen('repeat-ready');
    my $later = $journey->scope('later');
    $later->{overlay_request} = $binding;
    prepare($later, 'new', 'new', 'observed', 'fixture-child', $approver, $seconds, $included, 'overlay');
    shell_cancel($later, 'shell-cancel-ready', 'shell-dismissed');
    $later->seen($_) for qw(preserved cancel returned);
    $journey->finish();
}

sub flatpak_temporary_access {
    onpc_progress::operation('Changing Jordan\'s temporary app access through three parent approvals');
    my ($exchange, $declared, $challenges, $route, $kind, $surface) = @_;
    die 'temporary-access:arguments' unless @_ == 6 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH'
        && ($kind eq 'flatpak' && ($route eq 'command' && $surface eq 'kiosk'
                                  || $route eq 'grid' && $surface eq 'overlay')
            || $kind eq 'native' && (($route eq 'grid' || $route eq 'desktop') && $surface eq 'overlay'
                                    || ($route eq 'command' || $route eq 'files') && $surface eq 'kiosk'));
    my $journey = onpc_journey->new(exchange => $exchange,
        prefix => $kind eq 'native' ? ($surface eq 'kiosk' ? "native-$route-kiosk-temporary-access"
                                                                       : "native-$route-temporary-access")
            : $route eq 'grid' ? 'flatpak-grid-temporary-access' : 'flatpak-temporary-access', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    $journey->consume_observation('allowance-configured', onpc_parent::set_allowance(
        $journey, 'gdm', 'parent', 'fresh', 'new', 'existing', 0, 30, 1));
    $journey->seen($_) for qw(saved-settings apps-page allowed-save allowed-row hard-save hard-row soft-save soft-row);
    my $leaving = $journey->scope('leave-parent');
    onpc_desktop_session::switch_user($leaving, $leaving->seen('desktop'));
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'other-child', 'fresh', 'success', 'initial');
    my $allowed = $journey->scope('allowed');
    $allowed->seen('place') if $route eq 'desktop';
    onpc_app_rows::native_usable_app($allowed, $route, $allowed->seen('desktop'), 'other-child',
                                   $kind eq 'native' ? undef : 'A', $kind);
    $allowed->seen('cleanup') if $route eq 'desktop';
    $journey->seen('allowed-dismiss') if $route eq 'files';
    $journey->seen('allowed-capture');
    my $blocked = sub {
        my ($section, $role, $launch_route) = @_;
        $section->seen('place') if $launch_route eq 'desktop';
        if ($kind eq 'native') {
            onpc_app_rows::native_blocked_app($section, $role, $launch_route);
        } else {
            onpc_app_rows::flatpak_blocked_app($section, $role, $launch_route);
        }
        $section->seen('cleanup') if $launch_route eq 'desktop';
    };
    $blocked->($journey->scope('initial-hard'), 'H', $route);
    $journey->seen('initial-hard-dismiss') if $route eq 'files';
    $blocked->($journey->scope('initial-soft'), 'S', $route);
    $journey->seen('initial-soft-dismiss') if $route eq 'files';
    for my $row (['first', 'parent', 0], ['included', 'other-parent', 1], ['replacement', 'parent', 0]) {
        my ($name, $approver, $soft) = @$row;
        # Sam's game time lasts through Jamie's later exclusion, which keeps it.
        my $seconds = $soft ? 900 : $kind eq 'native' ? 30 : 300;
        my $request = $journey->scope($name);
        my $parent = $approver eq 'parent' ? 'fixture-parent' : 'other-fixture-parent';
        if ($surface eq 'overlay') {
            $request->{overlay_request} = ['other-child', $approver, $seconds, $soft];
            $request->seen('independent-launch');
            prepare($request, 'open', 'open', 'observed', 'existing-fixture-child', $parent, $seconds, $soft, 'overlay');
            overlay_approve($request, 'automatic');
        } else {
            $request->{kiosk_request} = ['other-child', $approver, $seconds, $soft];
            my $leave = $request->scope('leave-child');
            onpc_desktop_session::switch_user($leave, $leave->seen('desktop'));
            onpc_gdm::enter_station($request, '');
            prepare($request, 'open', 'open', 'observed', 'existing-fixture-child', $parent, $seconds, $soft, 'kiosk');
            approve($request, 'existing-fixture-child', $parent, $seconds, $soft, 'automatic');
            # Desktop challenges belong to the enclosing journey, not this request.
            onpc_desktop_session::enter_desktop($journey, 'gdm', 'other-child', 'retained',
                                               'success', $name . '-retained');
        }
        $request->seen('countdown');
        if ($name eq 'replacement') {
            # The included S stays open. Close it so the new S launch has its window.
            $request->seen($_) for qw(soft-retained soft-close soft-finished);
        }
        $request->seen($_) for qw(allowed-preserved allowed-submit allowed-submitted allowed-original);
        $blocked->($request->scope('hard'), 'H', $route);
        $request->seen('hard-dismiss') if $route eq 'files';
        if ($name ne 'first') {
            my $activity = $request->scope('soft');
            $activity->seen('place') if $route eq 'desktop';
            onpc_app_rows::native_usable_app($activity, $route, $activity->seen('desktop'),
                                           'other-child', 'S', $kind);
            $activity->seen('cleanup') if $route eq 'desktop';
            $request->seen('soft-dismiss') if $route eq 'files';
            $request->seen('soft-capture');
        } else {
            $blocked->($request->scope('soft'), 'S', $route);
            $request->seen('soft-dismiss') if $route eq 'files';
        }
    }
    onpc_desktop_session::enter_desktop($journey, 'desktop', 'parent', 'retained',
                                       'success', 'final', 'other-child');
    $journey->seen($_) for qw(final-apps final-allowed-row final-hard-row final-soft-row);
    $journey->finish();
}

sub kiosk_fresh_return {
    onpc_progress::operation('Approving a station request and returning to the chosen child');
    my ($exchange, $declared, $challenges, $binding, $entry, $child_entry) = @_;
    $child_entry //= 'fresh';
    die 'kiosk-fresh-return:binding' unless (@_ == 5 || @_ == 6) && ref($binding) eq 'ARRAY'
        && @$binding == 4 && ($entry eq 'new' || $entry eq 'open')
        && ($child_entry eq 'fresh' || $child_entry eq 'retained')
        && $binding->[0] =~ /\A(?:child|other-child)\z/
        && $binding->[1] =~ /\A(?:parent|other-parent)\z/
        && $binding->[2] =~ /\A(?:30|60|75|120|150|180|240|300|600|900|1200|7200)\z/
        && ($binding->[3] == 0 || $binding->[3] == 1);
    my $journey = onpc_journey->new(exchange => $exchange, prefix => "kiosk-$child_entry-return", review => 0);
    $journey->{kiosk_request} = $binding;
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, $binding->[0] eq 'child' ? 'child' : 'existing',
        $journey->seen('child-picker-opened'), 'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen('allowance-configured');
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    if ($child_entry eq 'retained') {
        onpc_desktop_session::enter_desktop($journey, 'gdm', $binding->[0], 'fresh', 'success', 'initial');
        onpc_app_rows::native_activity_entry($journey, 'activity', 'command', $binding->[0]);
        $journey->seen($_) for qw(child-switch-ready child-switch child-greeter);
        # Daily usage stops while the child is away. Read the actual balance
        # after activity preparation without changing policy or the grant.
        onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'balance');
        $journey->seen($_) for qw(balance-read station-desktop station-switch station-greeter);
    }
    onpc_gdm::enter_station($journey, '') if $entry eq 'open';
    prepare($journey, $entry, $entry, 'observed',
        $binding->[0] eq 'child' ? 'fixture-child' : 'existing-fixture-child',
        $binding->[1] eq 'parent' ? 'fixture-parent' : 'other-fixture-parent',
        $binding->[2], $binding->[3], 'kiosk');
    approve($journey, $binding->[0] eq 'child' ? 'fixture-child' : 'existing-fixture-child',
        $binding->[1] eq 'parent' ? 'fixture-parent' : 'other-fixture-parent',
        $binding->[2], $binding->[3], 'automatic');
    onpc_desktop_session::enter_desktop($journey, 'gdm', $binding->[0], $child_entry, 'success', $child_entry);
    $journey->seen('countdown');
    if ($child_entry eq 'retained') {
        onpc_app_rows::native_activity_resume($journey, 'resume');
        onpc_app_rows::native_read_activity($journey, 'activity-returned');
        $journey->seen($_) for qw(activity-close activity-closed);
    }
    $journey->finish();
}

# Two fixed saved-time slices; the controller owns every public result.
sub saved_time {
    onpc_progress::operation('Qualifying the shared saved-time controls');
    my ($exchange, $declared, $challenges, $binding, $surface) = @_;
    die 'saved-time:binding' unless @_ == 5 && ref($exchange) eq 'CODE'
        && ($surface eq 'kiosk' || $surface eq 'overlay')
        && ref($binding) eq 'ARRAY' && join(',', @$binding) eq 'child,parent,600,0';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => "saved-time-$surface", review => 0);
    $journey->{kiosk_request} = $binding;
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, 'child',
        $journey->seen('child-picker-opened'), 'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen('allowance-configured');
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    if ($surface eq 'overlay') {
        prepare($journey, 'new', 'new', 'observed', 'fixture-child', 'fixture-parent', 600, 0, 'kiosk');
        approve($journey, 'fixture-child', 'fixture-parent', 600, 0, 'automatic');
        onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'success', 'fresh');
        $journey->seen('countdown');
        overlay_entry($journey, 'direct', 'command');
        $journey->seen($_) for qw(approved-tab running-read pause-open pause-cancelled
                                  pause-reopen pause-confirmed locked);
        $journey->finish();
        return;
    }
    onpc_gdm::enter_station($journey, '');
    $journey->seen($_) for qw(disabled-read child-selected allowance-tab allowance-read allowance-use allowance-returned);
    onpc_gdm::enter_station($journey->scope('defer'), '');
    $journey->seen($_) for qw(defer-child request-tab rest-of-day);
    prepare($journey, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', 600, 0, 'kiosk');
    $journey->consume_observation('approval-open', $journey->seen('approval-open'));
    onpc_password::enter_kiosk_mate_password($journey, 'bound-request');
    $journey->consume_observation('approval-success', $journey->seen('approval-success'));
    $journey->seen($_) for qw(saved-read use-saved use-returned);
    onpc_gdm::enter_station($journey->scope('after'), '');
    $journey->seen($_) for qw(after-child after-tab after-read after-cancel after-returned);
    $journey->finish();
}

sub pause_before_saved_approval {
    my ($journey) = @_;
    local $journey->{kiosk_request} = ['child', 'parent', 300, 1];
    $journey->seen($_) for qw(blocked-request-tab blocked-choices
        pause-first-explanation blocked-approved-tab running-after-explanation pause-to-save paused-reread);
}

sub saved_time_retained_unlock {
    onpc_progress::operation('Saving running time at the kiosk and unlocking the retained child desktop');
    my ($exchange, $declared, $challenges, $binding) = @_;
    die 'saved-time-retained-unlock:binding' unless @_ == 4 && ref($exchange) eq 'CODE'
        && ref($binding) eq 'ARRAY' && join(',', @$binding) eq 'child,parent,300,1';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'saved-time-retained-unlock', review => 0);
    $journey->{kiosk_request} = $binding;
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();

    onpc_app_rows::named_app_set($journey, 'gdm', 'fresh', 'new', 'child', [
        ['A', 'match-precise', 'allowed'], ['S', 'match-soft-wildcard', 'conditional']], 'rules');
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'setup-return');
    onpc_parent::grant_only_time_profile($journey, 'desktop', 'same-user', 'retained', 0, 0, 1200, 'default', 0);
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'success', 'fresh');
    onpc_app_rows::native_activity_entry($journey, 'activity', 'command', 'child');
    my $soft = $journey->scope('soft');
    onpc_app_rows::native_usable_app($soft, 'command', $soft->seen('desktop'), 'child', 'S');
    onpc_app_rows::native_read_activity($journey, 'soft-capture');

    $journey->consume_observation('child-switch-ready', $journey->seen('child-switch-ready'));
    $journey->seen($_) for qw(child-switch child-greeter retained-before);
    onpc_gdm::enter_station($journey->scope('running'), '');
    $journey->seen($_) for qw(running-child approved-tab running-read running-reread);
    pause_before_saved_approval($journey);
    $journey->seen('request-tab');
    prepare($journey, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', 300, 1, 'kiosk');
    $journey->consume_observation('approval-open', $journey->seen('approval-open'));
    onpc_password::enter_kiosk_mate_password($journey, 'bound-request');
    $journey->consume_observation('approval-success', $journey->seen('approval-success'));

    $journey->seen($_) for qw(saved-read saved-cancel saved-returned saved-retained-locked enter-locked);
    onpc_desktop_session::enter_desktop($journey, 'locked', 'child', 'lock', 'time-denied', 'denial');
    $journey->seen($_) for qw(denial-return-greeter denial-returned retained-after-save);
    onpc_gdm::enter_station($journey->scope('reuse'), '');
    $journey->seen($_) for qw(reuse-child reuse-tab reuse-read use-saved use-returned);

    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'retained', 'success', 'retained');
    $journey->seen($_) for qw(countdown recovery-identity);
    onpc_app_rows::native_activity_resume($journey, 'resume-soft');
    onpc_app_rows::native_read_activity($journey, 'soft-retained');
    $journey->invoke('natural-expiry');
    onpc_desktop_session::verify_locked_input($journey, 'lock-input-ready', 'lock-result');
    onpc_desktop_session::enter_desktop($journey, 'locked', 'child', 'lock', 'time-denied', 'expired');
    $journey->seen($_) for qw(expired-return-greeter expired-returned retained-after-expiry);

    onpc_gdm::enter_station($journey->scope('after'), '');
    $journey->seen($_) for qw(after-child after-tab after-read after-cancel after-returned);
    $journey->finish();
}

sub saved_time_fresh_login {
    onpc_progress::operation('Saving kiosk time across reboot and using it at a fresh child login');
    my ($exchange, $declared, $challenges, $binding) = @_;
    die 'saved-time-fresh-login:binding' unless @_ == 4 && ref($exchange) eq 'CODE'
        && ref($binding) eq 'ARRAY' && join(',', @$binding) eq 'child,parent,600,1';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'saved-time-reboot-fresh-login', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();

    onpc_app_rows::named_app_set($journey, 'gdm', 'fresh', 'new', 'child', [
        ['A', 'match-precise', 'allowed'], ['S', 'match-soft-wildcard', 'conditional']], 'rules', 'parent');
    $journey->seen($_) for qw(profile-before profile-zero);
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    $journey->seen('initial-no-child');
    onpc_gdm::enter_station($journey->scope('initial'), '');
    $journey->seen($_) for qw(initial-child initial-tab initial-read);

    my $defer = sub {
        my ($prefix, $seconds) = @_;
        my $section = $journey->scope($prefix);
        $section->{kiosk_request} = ['child', 'parent', $seconds, 1];
        $section->seen('request-tab');
        prepare($section, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', $seconds, 1, 'kiosk');
        $section->consume_observation('approval-open', $section->seen('approval-open'));
        onpc_password::enter_kiosk_mate_password($section, 'bound-request');
        $section->consume_observation('approval-success', $section->seen('approval-success'));
    };
    $defer->('first', 480);
    $journey->seen('first-saved-read');
    my $cancel = $journey->scope('cancel');
    $cancel->{kiosk_request} = ['child', 'parent', 900, 1];
    $cancel->seen('request-tab');
    prepare($cancel, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', 900, 1, 'kiosk');
    $cancel->consume_observation('prompt', $cancel->seen('prompt'));
    $cancel->seen($_) for qw(approved-tab saved-read);

    my $immediate = $journey->scope('immediate');
    $immediate->{kiosk_request} = $binding;
    $immediate->seen('request-tab');
    prepare($immediate, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', 600, 1, 'kiosk');
    approve($immediate, 'fixture-child', 'fixture-parent', 600, 1, 'automatic');
    onpc_gdm::enter_station($journey->scope('running'), '');
    $journey->seen($_) for qw(running-child running-tab running-read running-reread);
    pause_before_saved_approval($journey);
    $defer->('extra', 300);
    $journey->seen($_) for qw(combined-read before-reboot-cancel before-reboot-returned);

    onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'reboot-parent');
    $journey->seen($_) for qw(reboot-requested reboot-greeter);
    onpc_gdm::enter_station($journey->scope('rebooted'), '');
    $journey->seen($_) for qw(rebooted-child rebooted-tab rebooted-read before-denial-cancel before-denial-returned);
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'time-denied', 'denied');
    onpc_gdm::return_from_time_denial($journey, 'denied-return-ready', 'denied-return-state', 'denied-returned');
    onpc_gdm::enter_station($journey->scope('reuse'), '');
    $journey->seen($_) for qw(reuse-child reuse-tab reuse-read use-saved use-returned);

    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'success', 'fresh');
    $journey->seen('countdown');
    onpc_app_rows::native_activity_entry($journey, 'activity', 'command', 'child');
    my $soft = $journey->scope('soft');
    onpc_app_rows::native_usable_app($soft, 'command', $soft->seen('desktop'), 'child', 'S');
    $journey->invoke('natural-expiry');
    onpc_desktop_session::verify_locked_input($journey, 'lock-input-ready', 'lock-result');
    onpc_desktop_session::enter_desktop($journey, 'locked', 'child', 'lock', 'time-denied', 'expired');
    $journey->seen($_) for qw(expired-return-greeter expired-returned retained-after-expiry);
    onpc_gdm::enter_station($journey->scope('after'), '');
    $journey->seen($_) for qw(after-child after-tab after-read after-cancel after-returned);
    $journey->finish();
}

sub saved_time_kiosk_pause_reuse {
    onpc_progress::operation('Pausing and reusing approved time at the kiosk');
    my ($exchange, $declared, $challenges, $binding) = @_;
    die 'saved-time-pause-reuse:binding' unless @_ == 4 && ref($exchange) eq 'CODE'
        && ref($binding) eq 'ARRAY' && join(',', @$binding) eq 'child,parent,0,0';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'saved-time-kiosk-pause-reuse', review => 0);
    $journey->{kiosk_request} = $binding;
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $leave_child = sub {
        my ($prefix) = @_;
        $journey->consume_observation("$prefix-switch-ready", $journey->seen("$prefix-switch-ready"));
        $journey->seen("$prefix-$_") for qw(switch greeter retained-locked);
    };
    my $visit = sub {
        my ($prefix, @stages) = @_;
        onpc_gdm::enter_station($journey->scope($prefix), '');
        $journey->seen($_) for @stages;
    };

    onpc_parent::grant_only_time_profile($journey, 'gdm', 'fresh', 'new', 0, 0, 1200, 'observed', 0, 0, 0);
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'success', 'fresh');
    $leave_child->('first');
    $visit->('running', qw(running-child running-tab running-read running-reread pause-first
                          paused-reread paused-cancel paused-returned paused-retained-locked));
    $visit->('reuse', qw(other-before reuse-child reuse-tab reuse-read use-first use-first-returned));

    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'retained', 'success', 'retained');
    $journey->seen($_) for qw(first-countdown first-identity);
    $leave_child->('again');
    $visit->('second', qw(second-child second-tab second-read pause-second use-second use-second-returned));
    $visit->('third', qw(third-child third-tab third-read pause-third third-cancel third-returned));

    onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'revoke-parent');
    $journey->consume_observation('revoke-entry-parent-retained',
        onpc_parent::open_for_child($journey, 'desktop', 'same-user', 'retained', 'child', 'revoke-entry', 0));
    $journey->seen($_) for qw(revoke-before revoke-open revoke-confirm);
    my $leaving = $journey->scope('revoke-leave');
    onpc_desktop_session::switch_user($leaving, $leaving->seen('desktop'));
    $visit->('revoked', qw(other-after revoked-child revoked-tab revoked-read));

    my $save = $journey->scope('save');
    $save->{kiosk_request} = ['child', 'parent', 300, 0];
    $save->seen('request-tab');
    prepare($save, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', 300, 0, 'kiosk');
    $save->consume_observation('approval-open', $save->seen('approval-open'));
    onpc_password::enter_kiosk_mate_password($save, 'bound-request');
    $save->consume_observation('approval-success', $save->seen('approval-success'));
    $journey->seen('deadline-saved-read');

    my $cancel = $journey->scope('cancel');
    $cancel->{kiosk_request} = $binding;
    $cancel->seen('request-tab');
    prepare($cancel, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', 0, 0, 'kiosk');
    $cancel->seen('cannot-save');
    $cancel->consume_observation('prompt', $cancel->seen('prompt'));
    $cancel->seen('approved-tab');
    $journey->seen('deadline-cancelled-read');

    my $final = $journey->scope('final');
    $final->{kiosk_request} = $binding;
    $final->seen('request-tab');
    prepare($final, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', 0, 0, 'kiosk');
    approve($final, 'fixture-child', 'fixture-parent', 0, 0, 'automatic');
    $visit->('deadline', qw(deadline-child deadline-tab deadline-read deadline-explanation
                          deadline-request-tab deadline-new-choices deadline-new-read
                          deadline-explanation-later deadline-explanation-now
                          deadline-approved-tab deadline-final-read
                          deadline-cancel deadline-returned deadline-retained-locked));
    $journey->finish();
}

sub saved_time_overlay_pause {
    onpc_progress::operation('Pausing from the child overlay and using the saved time at the kiosk');
    my ($exchange, $declared, $challenges, $request) = @_;
    die 'saved-time-overlay-pause:binding' unless @_ == 4 && ref($exchange) eq 'CODE'
        && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,900,1';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'saved-time-overlay-pause', review => 0);
    $journey->{overlay_request} = $request;
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();

    onpc_app_rows::named_app_set($journey, 'gdm', 'fresh', 'new', 'child', [
        ['A', 'match-precise', 'allowed'], ['S', 'match-soft-wildcard', 'conditional']], 'rules', 'parent');
    onpc_parent::grant_only_time_profile($journey, 'desktop', 'same-user', 'retained', 0, 0, 1200, 'observed', 0, 0, 0);
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'success', 'fresh');
    onpc_app_rows::native_activity_entry($journey, 'activity', 'command', 'child');
    prepare($journey, 'new', 'new', 'observed', 'fixture-child', 'fixture-parent', 900, 1, 'overlay');
    overlay_approve($journey, 'automatic');
    $journey->seen('countdown');

    my $soft = $journey->scope('soft');
    onpc_app_rows::native_usable_app($soft, 'command', $soft->seen('desktop'), 'child', 'S');
    onpc_app_rows::native_read_activity($journey, 'soft-capture');
    overlay_entry($journey, 'saved', 'command');
    $journey->seen($_) for qw(approved-tab running-read pause-open pause-cancelled cancel-unlocked
                              pause-reopen pause-confirmed);
    onpc_desktop_session::enter_desktop($journey, 'locked', 'child', 'lock', 'time-denied', 'shield');
    $journey->seen($_) for qw(shield-return-greeter shield-returned shield-retained-locked);
    onpc_gdm::enter_station($journey->scope('station'), '');
    $journey->seen($_) for qw(station-child station-tab station-read station-reread use-saved use-returned);

    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'retained', 'success', 'retained');
    $journey->seen($_) for qw(redeemed-countdown redeemed-identity);
    onpc_app_rows::native_activity_resume($journey, 'resume-soft');
    onpc_app_rows::native_read_activity($journey, 'soft-retained');
    $journey->invoke('natural-expiry');
    onpc_desktop_session::verify_locked_input($journey, 'lock-input-ready', 'lock-result');
    $journey->seen($_) for qw(expired-return-greeter expired-returned expired-retained-locked);
    onpc_gdm::enter_station($journey->scope('expired'), '');
    $journey->seen($_) for qw(expired-child expired-tab expired-read pause-expired use-expired use-expired-returned);

    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'retained', 'success', 'normal');
    $journey->seen('normal-identity');
    onpc_app_rows::native_read_activity($journey, 'soft-closed');
    onpc_app_rows::native_blocked_app($journey->scope('blocked-soft'), 'S');
    overlay_entry($journey, 'normal', 'command');
    $journey->seen($_) for qw(normal-approved-tab normal-read normal-cancel normal-returned);
    $journey->finish();
}

# Riley's Approved time, one Request & Use Later approval and the saved amount,
# then the caller's later stages of the same visit.
sub save_at_station {
    my ($journey, $name, $seconds, $soft, @after) = @_;
    onpc_gdm::enter_station($journey->scope($name), '');
    my $section = $journey->scope($name);
    $section->{kiosk_request} = ['child', 'parent', $seconds, $soft];
    $section->seen($_) for qw(child tab read request-tab);
    prepare($section, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', $seconds, $soft, 'kiosk');
    $section->consume_observation('approval-open', $section->seen('approval-open'));
    onpc_password::enter_kiosk_mate_password($section, 'bound-request');
    $section->consume_observation('approval-success', $section->seen('approval-success'));
    $section->seen($_) for 'saved-read', @after;
}

sub saved_time_overlay_daily {
    onpc_progress::operation('Checking the overlay explanations and starting saved time by entering the desktop');
    my ($exchange, $declared, $challenges, $request) = @_;
    die 'saved-time-overlay-daily:binding' unless @_ == 4 && ref($exchange) eq 'CODE'
        && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,900,1';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'saved-time-overlay-daily', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $approve = sub {
        my ($name, $soft) = @_;
        my $section = $journey->scope($name);
        $section->{overlay_request} = ['child', 'parent', 0, $soft];
        prepare($section, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', 0, $soft, 'overlay');
        overlay_approve($section, 'automatic');
        $section->seen('countdown');
    };
    my $pause_first = sub {
        my ($prefix) = @_;
        overlay_entry($journey, $prefix, 'command');
        $journey->seen("$prefix-$_") for qw(tab read choices pause-first approved-tab reread pause confirm returned);
    };
    my $sign_in = sub {
        my ($prefix) = @_;
        onpc_gdm::sign_in_challenge($journey, $prefix, "$prefix-installed-greeter",
            "$prefix-child-focused", "$prefix-desktop");
        $journey->seen("$prefix-session");
    };
    my $soft = sub {
        my $section = $journey->scope($_[0]);
        onpc_app_rows::native_usable_app($section, 'command', $section->seen('desktop'), 'child', 'S');
        $section->seen($_) for qw(close closed);
    };

    onpc_parent::set_allowance($journey, 'gdm', 'parent', 'fresh', 'new', 'child', 0, 30, 1);
    my $apps = [['H', 'match-hard-precise', 'conditional'], ['S', 'match-soft-wildcard', 'conditional']];
    onpc_app_rows::named_app_set($journey, 'desktop', 'same-user', 'retained', 'child', $apps, 'rules');
    $sign_in->('fresh');
    onpc_app_rows::native_blocked_app($journey->scope('excluded'), 'S');
    $pause_first->('initial');
    save_at_station($journey, 'save', 900, 1, qw(cancel returned));

    onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'edit');
    $journey->consume_observation('edit-parent-retained',
        onpc_parent::open_for_child($journey, 'desktop', 'same-user', 'retained', 'child', 'edit', 0));
    $journey->seen($_) for qw(edit-apps edit-save edit-access edit-match edit-soft-access);
    my $leaving = $journey->scope('leave');
    onpc_desktop_session::switch_user($leaving, $leaving->seen('desktop'));
    $sign_in->('entered');
    $journey->seen('entered-countdown');
    $soft->('soft');
    onpc_app_rows::native_blocked_app($journey->scope('hard'), 'H');

    $pause_first->('waiting');
    save_at_station($journey, 'more', 600, 1, qw(cancel returned));
    $sign_in->('again');
    $journey->seen('again-countdown');

    overlay_entry($journey, 'reopen', 'command');
    $approve->('deadline', 0);
    $soft->('kept');
    overlay_entry($journey, 'rest', 'command');
    $journey->seen("rest-$_") for qw(tab read explanation choices later now approved-tab reread);
    $approve->('choice', 1);
    $journey->seen('choice-session');
    $soft->('included');
    overlay_entry($journey, 'final', 'command');
    $journey->seen("final-$_") for qw(tab read cancel closed);
    $journey->finish();
}

sub saved_time_away_daily {
    onpc_progress::operation('Saving and using approved time at the station while the child is away');
    my ($exchange, $declared, $challenges, $binding) = @_;
    die 'saved-time-away-daily:binding' unless @_ == 4 && ref($exchange) eq 'CODE'
        && ref($binding) eq 'ARRAY' && join(',', @$binding) eq 'child,parent,1200,0';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'saved-time-away-daily', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $leave_child = sub {
        my ($prefix) = @_;
        $journey->consume_observation("$prefix-switch-ready", $journey->seen("$prefix-switch-ready"));
        $journey->seen("$prefix-$_") for qw(switch greeter retained-locked);
    };
    my $visit = sub {
        my ($prefix, @stages) = @_;
        onpc_gdm::enter_station($journey->scope($prefix), '');
        $journey->seen("$prefix-$_") for qw(child tab read), @stages;
    };

    onpc_parent::set_allowance($journey, 'gdm', 'parent', 'fresh', 'new', 'child', 0, 30, 1);
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    $visit->('allowance', qw(use returned));
    $visit->('save');
    my $save = $journey->scope('save');
    $save->{kiosk_request} = $binding;
    $save->seen('request-tab');
    prepare($save, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', 1200, 0, 'kiosk');
    $save->consume_observation('approval-open', $save->seen('approval-open'));
    onpc_password::enter_kiosk_mate_password($save, 'bound-request');
    $save->consume_observation('approval-success', $save->seen('approval-success'));
    $journey->seen($_) for qw(saved-read saved-cancel saved-returned);
    onpc_gdm::reject_child_password($journey, 'wrong');
    $visit->('kept', qw(cancel returned));

    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'success', 'fresh');
    $journey->seen($_) for qw(fresh-countdown fresh-session);
    $leave_child->('away');
    $visit->('away', qw(reread pause use use-returned));
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'retained', 'success', 'retained');
    $journey->seen($_) for qw(retained-countdown idle-delay);
    $leave_child->('again');
    $visit->('again', qw(pause cancel returned));

    $journey->seen('touched-enter-locked');
    onpc_desktop_session::observe_lock($journey->scope('touched'));
    $journey->seen("touched-$_") for qw(return-greeter greeter);
    $visit->('counting', qw(idle-read cancel returned));
    $journey->seen('unlock-enter-locked');
    onpc_desktop_session::enter_desktop($journey, 'locked', 'child', 'lock', 'success', 'unlock');
    $journey->seen('unlock-countdown');
    $leave_child->('short');
    $visit->('short', qw(spent-read cancel returned));
    $journey->finish();
}

sub saved_time_runs_out {
    onpc_progress::operation('Letting daily time run out, saving time at the station and using it');
    my ($exchange, $declared, $challenges, $request) = @_;
    die 'saved-time-runs-out:binding' unless @_ == 4 && ref($exchange) eq 'CODE'
        && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,900,0';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'saved-time-runs-out', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $expire = sub {
        my ($prefix) = @_;
        $journey->invoke("$prefix-expiry");
        onpc_desktop_session::verify_locked_input($journey, "$prefix-lock-ready", "$prefix-lock-result");
        onpc_desktop_session::enter_desktop($journey, 'locked', 'child', 'lock', 'time-denied', $prefix);
        $journey->seen("$prefix-$_") for qw(return-greeter returned);
    };
    my $visit = sub {
        my ($prefix, @stages) = @_;
        onpc_gdm::enter_station($journey->scope($prefix), '');
        $journey->seen("$prefix-$_") for qw(child tab read), @stages;
    };
    my $overlay = sub {
        my ($prefix) = @_;
        overlay_entry($journey, $prefix, 'command');
        $journey->seen("$prefix-$_") for qw(tab read cancel closed);
    };

    onpc_parent::daily_time_profile($journey, 'gdm', 'parent', 'fresh', 'new', 'child', 0, 6);
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'success', 'fresh');
    $journey->seen('fresh-session');
    onpc_app_rows::native_activity_entry($journey, 'activity', 'command', 'child');
    $expire->('alone');
    $visit->('empty', qw(cancel returned));

    onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'raise');
    $journey->consume_observation('raise-parent-retained',
        onpc_parent::open_for_child($journey, 'desktop', 'same-user', 'retained', 'child', 'raise', 0));
    $journey->seen('raise-configured');
    onpc_desktop_session::enter_desktop($journey, 'desktop', 'child', 'retained', 'success', 'raised', 'parent');
    # The lock screen stays untouched, so nothing counts at the station.
    $journey->seen($_) for qw(raised-countdown raised-expiry raised-return-greeter raised-greeter raised-locked);
    save_at_station($journey, 'save', 900, 0, qw(cancel returned));

    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'retained', 'time-denied', 'refused');
    onpc_gdm::return_from_time_denial($journey, 'refused-denied-return-ready',
        'refused-denied-return-state', 'refused-denied-returned');
    $visit->('used-up', qw(use returned));
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'retained', 'success', 'redeemed');
    $journey->seen('redeemed-countdown');

    onpc_parent::open_for_child($journey, 'desktop', 'retained', 'retained', 'child', 'add');
    $journey->seen('add-configured');
    onpc_desktop_session::enter_desktop($journey, 'desktop', 'child', 'retained', 'success', 'added', 'parent');
    $overlay->('waiting');
    $journey->seen('continued-session');
    $overlay->('continued');
    $expire->('ended');
    $visit->('spent', qw(cancel returned));
    $journey->finish();
}

# Three histories across midnight; the controller owns the clock and the waits.
sub saved_time_midnight {
    onpc_progress::operation('Crossing midnight with approved time and a daily allowance');
    my ($exchange, $declared, $challenges, $request, $history) = @_;
    my %requests = (saved => ['child,parent,900,0', 10], running => ['child,parent,7200,0', 30],
                    rest => ['child,parent,0,0', 10]);
    die 'saved-time-midnight:binding' unless @_ == 5 && ref($exchange) eq 'CODE' && exists($requests{$history})
        && ref($request) eq 'ARRAY' && join(',', @$request) eq $requests{$history}[0];
    my $journey = onpc_journey->new(exchange => $exchange, prefix => "saved-time-midnight-$history", review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();

    onpc_parent::daily_time_profile($journey, 'gdm', 'parent', 'fresh', 'new', 'child', 0, $requests{$history}[1]);
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'success', 'fresh');
    $journey->seen('fresh-session');
    onpc_app_rows::native_activity_entry($journey, 'activity', 'command', 'child');
    if ($history ne 'saved') {
        overlay_entry($journey, 'reopen', 'command');
        my $section = $journey->scope('request');
        $section->{overlay_request} = $request;
        prepare($section, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', @$request[2, 3], 'overlay');
        overlay_approve($section, 'automatic');
        $journey->seen('approved-countdown');
        for my $prefix ('before', 'after') {
            if ($prefix eq 'after') {
                $journey->seen($_) for qw(crossed-session crossed-countdown);
                onpc_app_rows::native_activity_resume($journey, 'continued');
            }
            overlay_entry($journey, $prefix, 'command');
            $journey->seen("$prefix-$_") for qw(tab read cancel closed);
        }
        $journey->finish();
        return;
    }

    $journey->seen("fresh-$_") for qw(countdown expiry return-greeter greeter locked);
    save_at_station($journey, 'save', 900, 0, qw(renewed-read cancel returned));
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'retained', 'success', 'entered');
    $journey->seen('entered-countdown');
    $journey->consume_observation('leave-switch-ready', $journey->seen('leave-switch-ready'));
    $journey->seen("leave-$_") for qw(switch greeter retained-locked);
    onpc_gdm::enter_station($journey->scope('started'), '');
    $journey->seen("started-$_") for qw(child tab read cancel returned);
    $journey->finish();
}

sub kiosk_delayed_approval {
    onpc_progress::operation('Approving two station requests while preserving [Child user] work');
    my ($exchange, $declared, $challenges, $binding, $balance) = @_;
    $balance //= 'daily-only';
    die 'kiosk-delayed:binding' unless (@_ == 4 || @_ == 5) && ref($exchange) eq 'CODE'
        && ($balance eq 'daily-only' || $balance eq 'grant-dominant')
        && ref($binding) eq 'ARRAY' && join(',', @$binding) eq 'child,parent,30,0';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'kiosk-delayed-approval', review => 0);
    $journey->{kiosk_request} = $binding;
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::daily_time_profile($journey, 'desktop', 'parent', 'same-user', 'new', 'child', 0,
        $balance eq 'grant-dominant' ? 30 : 10);
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'success', 'initial');
    onpc_app_rows::native_activity_entry($journey, 'activity', 'command', 'child');
    $journey->seen($_) for qw(initial-switch-ready initial-switch initial-greeter);
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'balance');
    if ($balance eq 'grant-dominant') {
        $journey->seen($_) for qw(setup-before profile-desktop profile-switch profile-greeter);
        obtain_time($journey->scope('profile-request'), 'default',
            'fixture-child', 'fixture-parent', 1200, 1, 'automatic');
        onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'profile-return');
    }
    $journey->seen('first-before');
    for my $request ('first', 'second') {
        my $section = $journey->scope($request);
        $section->{kiosk_request} = $binding;
        $section->seen($_) for qw(station-desktop station-switch station-greeter);
        prepare($section, 'new', 'new', 'observed', 'fixture-child', 'fixture-parent', 30, 0, 'kiosk');
        approve($section, 'fixture-child', 'fixture-parent', 30, 0, 'automatic');
        onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'retained', 'success', "$request-retained");
        $section->seen('countdown');
        onpc_app_rows::native_activity_resume($section, 'resume');
        onpc_app_rows::native_read_activity($section, 'activity');
        $section->seen($_) for qw(switch-ready switch greeter);
        onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', "$request-parent");
        $section->seen('balances');
    }
    $journey->finish();
}

sub delayed_approval {
    onpc_progress::operation('Checking delayed approval and a second addition for [Child user]');
    my ($exchange, $declared, $challenges, $balance) = @_;
    $balance //= 'daily-only';
    die 'delayed-approval:arguments' unless (@_ == 3 || @_ == 4) && ref($exchange) eq 'CODE'
        && ($balance eq 'daily-only' || $balance eq 'grant-only');
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'delayed-approval', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    if ($balance eq 'grant-only') {
        onpc_parent::grant_only_time_profile($journey, 'gdm', 'fresh', 'new', 0, 0, 1200, 'default', 0);
    } else {
        onpc_gdm::sign_in_challenge($journey, 'initial',
            'installed-greeter', 'parent-focused', 'desktop');
        onpc_parent::daily_time_profile($journey, 'desktop', 'parent', 'same-user', 'new', 'child', 0, 10);
    }
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'child', 'fresh', 'success', 'child-entry');
    for my $request ('first', 'second') {
        $journey->seen("$request-before");
        my $section = $journey->scope($request);
        $section->{overlay_request} = ['child', 'parent', 30, 0];
        prepare($section, 'new', 'new', 'observed', 'fixture-child', 'fixture-parent', 30, 0, 'overlay');
        overlay_approve($section, 'automatic');
        $section->seen('countdown');
        my $visit = "$request-parent";
        onpc_parent::open_for_child($journey, 'desktop', 'retained', 'retained', 'child', $visit);
        $journey->seen("$request-balances");
        if ($request eq 'first') {
            onpc_desktop_session::enter_desktop($journey, 'desktop', 'child', 'retained',
                'success', 'return-child', 'parent');
            $journey->seen('repeat-ready');
        }
    }
    $journey->finish();
}

sub overlay_reject {
    onpc_progress::operation('Rejecting or cancelling the overlay and comparing the preserved form');
    my ($journey, $outcome) = @_;
    die 'overlay-flow:outcome' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && (($journey->{prefix} // '') eq 'overlay-approval-flow'
            || ($journey->{prefix} // '') eq 'baseline-journey-overlay-' . ($outcome // ''))
        && defined($outcome) && ($outcome eq 'rejection' || $outcome eq 'cancel');
    die 'overlay-flow:replay' if $journey->{shell_flow_started} || $journey->{invocation_failed};
    $journey->{shell_flow_started} = 1;
    my $preserved;
    my $ok = eval {
        $journey->seen('flow-before');
        if ($outcome eq 'rejection') {
            shell_reject($journey, 'rejection');
        } else {
            shell_cancel($journey, 'shell-cancel-ready', 'shell-dismissed');
        }
        $preserved = $journey->seen('flow-preserved');
        1;
    };
    unless ($ok) {
        $journey->{invocation_failed} = 1;
        die $@;
    }
    return $preserved;
}

sub shell_reject {
    onpc_progress::operation('Observing one wrong overlay password and safely cancelling its rejected challenge');
    my ($journey, $prefix) = @_;
    die 'shell-reject:binding' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && defined($prefix) && $prefix =~ /\A[a-z][a-z0-9-]*\z/;
    die 'shell-reject:replay' if $journey->{shell_rejection_started} || $journey->{invocation_failed};
    $journey->{shell_rejection_started} = 1;
    my $ok = eval {
        $journey->consume_observation("$prefix-open", $journey->seen("$prefix-open"));
        onpc_password::enter_overlay_shell_password($journey, 'wrong', $prefix);
        $journey->consume_observation("$prefix-submit-ready", $journey->seen("$prefix-submit-ready"));
        testapi::send_key('ret');
        shell_cancel($journey, "$prefix-cancel-ready", "$prefix-dismissed");
        1;
    };
    unless ($ok) {
        $journey->{invocation_failed} = 1;
        die $@;
    }
}

sub shell_approve {
    onpc_progress::operation('Approving the declared overlay request once');
    my ($journey, $exit) = @_;
    $exit //= 'automatic';
    die 'shell-approve:binding' unless (@_ == 1 || @_ == 2) && ref($journey) eq 'onpc_journey'
        && (($journey->{prefix} // '') eq 'overlay-approved-exit'
            || ($journey->{prefix} // '') eq 'overlay-approval-flow'
            || onpc_password::request_exit_approval($journey, 'overlay') && $exit eq 'immediate'
            || ($journey->{prefix} // '') eq 'overlay-approval-return'
                && ref($journey->{overlay_request}) eq 'ARRAY' && $exit eq 'automatic'
            || ($journey->{prefix} // '') eq 'offline-approvals-overlay'
                && ($journey->{stage_prefix} // '') eq 'overlay-'
                && ref($journey->{overlay_request}) eq 'ARRAY'
                && join(',', @{$journey->{overlay_request}}) eq 'child,parent,900,1'
                && $exit eq 'automatic'
            || ($journey->{prefix} // '') eq 'panel-request-case'
                && ref($journey->{overlay_request}) eq 'ARRAY'
                && join(',', @{$journey->{overlay_request}}) =~ /\Achild,(?:parent,300,0|other-parent,300,1)\z/
                && $exit eq 'automatic'
            || onpc_password::overlay_recovery_request($journey) && $exit eq 'automatic'
            || ($journey->{prefix} // '') eq 'game-time-extension'
                && ($journey->{stage_prefix} // '') eq ''
                && ref($journey->{overlay_request}) eq 'ARRAY'
                && join(',', @{$journey->{overlay_request}}) eq 'child,parent,75,0'
                && $exit eq 'automatic'
            || ($journey->{prefix} // '') eq 'saved-time-overlay-pause'
                && ($journey->{stage_prefix} // '') eq ''
                && ref($journey->{overlay_request}) eq 'ARRAY'
                && join(',', @{$journey->{overlay_request}}) eq 'child,parent,900,1'
                && $exit eq 'automatic'
            || onpc_password::game_permission_request($journey, 'overlay') && $exit eq 'automatic'
            || onpc_password::saved_time_daily_request($journey) && $exit eq 'automatic'
            || onpc_password::plasma_panel_request($journey) && $exit eq 'automatic'
            || onpc_password::minecraft_access_request($journey) && $exit eq 'automatic'
            || onpc_password::lunar_access_request($journey) && $exit eq 'automatic'
            || ($journey->{prefix} // '') =~ /\Adelayed-approval-(?:first|second)\z/
                && ref($journey->{overlay_request}) eq 'ARRAY' && $exit eq 'automatic'
            || onpc_password::homework_request($journey, 'overlay') && $exit eq 'automatic'
            || onpc_password::family_request($journey, 'overlay') && $exit eq 'automatic'
            || ($journey->{prefix} // '') =~ /\A(?:flatpak-grid|native-(?:grid|desktop))-temporary-access-(?:first|included|replacement)\z/
                && ref($journey->{overlay_request}) eq 'ARRAY' && $exit eq 'automatic'
            || ($journey->{prefix} // '') eq 'baseline-journey-overlay-approval'
                && $exit eq 'immediate')
        && ($exit eq 'automatic' || $exit eq 'immediate');
    die 'shell-approve:replay' if $journey->{shell_approval_started} || $journey->{invocation_failed};
    $journey->{shell_approval_started} = 1;
    my $ok = eval {
        $journey->consume_observation('approval-open', $journey->seen('approval-open'));
        onpc_password::enter_overlay_shell_password($journey);
        $journey->consume_observation('approval-submit-ready', $journey->seen('approval-submit-ready'));
        my $submitted = 0;
        my $result = $journey->seen('approval-success', sub {
            my ($proof) = @_;
            die 'shell-approve:input-proof' unless !$submitted && ref($proof) eq 'HASH'
                && keys(%$proof) == 6 && ($proof->{stage} // '') eq
                    ($journey->{stage_prefix} // '') . 'approval-success'
                && ($proof->{binding} // '') eq 'overlay-approve'
                && ($proof->{child} // '') eq ($journey->{overlay_request}
                    ? $journey->{overlay_request}[0] : 'child')
                && ($proof->{source} // '') =~ /\A[0-9a-f]{64}\z/
                && ($proof->{token} // '') eq substr($proof->{source}, 0, 32)
                && ref($proof->{values}) eq 'ARRAY' && @{$proof->{values}} == 1
                && $proof->{values}[0] eq 'ret';
            $submitted = 1;
            testapi::send_key('ret');
        });
        die 'shell-approve:input-missing' unless $submitted;
        $journey->consume_observation('approval-success', $result);
        1;
    };
    unless ($ok) {
        $journey->{invocation_failed} = 1;
        die $@;
    }
}

# Shell's documented Escape binding is its ordinary Cancel action. Consume a
# fresh controller proof once; refusal or uncertain input never releases a key.
sub shell_cancel {
    onpc_progress::operation('Cancelling the freshly qualified Shell authentication challenge');
    my ($journey, $ready, $dismissed) = @_;
    die 'shell-cancel:arguments' unless @_ == 3 && ref($journey) eq 'onpc_journey'
        && defined($ready) && $ready =~ /\A[a-z][a-z0-9-]*\z/
        && defined($dismissed) && $dismissed =~ /\A[a-z][a-z0-9-]*\z/;
    my $returned;
    my $ok = eval {
        my $proof = $journey->seen($ready);
        $journey->consume_observation($ready, $proof);
        testapi::send_key('esc');
        $returned = $journey->seen($dismissed);
        1;
    };
    unless ($ok) {
        $journey->{invocation_failed} = 1;
        die $@;
    }
    return $returned;
}

sub overlay_valid_choices {
    onpc_progress::operation('Qualifying valid overlay choices and unchanged app activity after Cancel');
    my ($exchange, $declared, $challenges) = @_;
    die 'overlay-valid:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'overlay-valid-choices', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen('allowance-configured');
    $journey->seen('wrong-account-refused');
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    my $activity = onpc_app_rows::native_activity_entry($journey, 'activity', 'command');
    overlay_entry($journey, 'direct', 'command');
    for my $stage ('wrong-surface-refused', 'overlay-valid-approver-select', 'overlay-valid-approver-read',
                   'overlay-valid-preset-select', 'overlay-valid-preset-read', 'overlay-valid-custom-open') {
        $journey->seen($stage);
    }
    onpc_text::replace_text($journey, 'overlay-fraction');
    for my $stage ('overlay-valid-fraction-read', 'overlay-valid-rest-select', 'overlay-valid-rest-read',
                   'overlay-valid-soft-select', 'overlay-valid-soft-read',
                   'overlay-valid-excluded-select', 'overlay-valid-excluded-read',
                   'cancel', 'returned-desktop') {
        $journey->seen($stage);
    }
    onpc_app_rows::native_read_activity($activity, 'returned');
    overlay_entry($journey, 'independent', 'command');
    for my $stage ('independent-preset', 'independent-read', 'independent-cancel', 'independent-desktop') {
        $journey->invoke($stage);
    }
    onpc_app_rows::native_read_activity($activity, 'independent');
    onpc_app_rows::native_finish_app($activity);
    $journey->finish();
}

# REQUEST02/13: one explicit input and independent REQUEST03 observation.
# The caller owns entry, repeated customer inputs and subsequent exits.
sub overlay_entry {
    onpc_progress::operation('Opening and independently reading the child overlay');
    my ($journey, $prefix, $route) = @_;
    die 'request-flow:overlay-binding' unless @_ == 3 && ref($journey) eq 'onpc_journey'
        && $prefix =~ /\A[a-z][a-z0-9-]*\z/
        && ($route eq 'command' || $route eq 'panel' || $route eq 'panel-reopen');
    if ($route eq 'panel-reopen') {
        # Revalidate the already open fixed-child form before singleton entry.
        $journey->invoke("$prefix-reveal");
    }
    $journey->invoke("$prefix-panel") if $route ne 'command';
    $journey->invoke("$prefix-launch");
    # The shared child-panel API activates child-request-button once; Shell
    # focus and panel presentation do not gate the product operation.
    if ($route eq 'panel-reopen') {
        $journey->invoke("$prefix-overview");
    }
    return $journey->invoke("$prefix-form");
}

# FLOW12 owns the exit/entry and untouched destination read; the caller owns
# source capture, values and comparison endpoints. No request is submitted.
sub overlay_to_kiosk {
    onpc_progress::operation('Carrying the selected child choices from overlay to kiosk');
    my ($journey, $proof, $source_stage, $prefix, $child) = @_;
    die 'request-transfer:binding' unless @_ == 5 && ref($journey) eq 'onpc_journey'
        && $source_stage =~ /\A[a-z][a-z0-9-]*\z/ && $prefix =~ /\A[a-z][a-z0-9-]*\z/
        && ($child eq 'riley' || $child eq 'jordan');
    $journey->consume_observation($source_stage, $proof);
    my $section = $journey->scope($prefix);
    $section->seen($_) for qw(cancel desktop switch greeter);
    onpc_gdm::enter_station($section, '');
    $section->seen('child');
    return $section->seen('read');
}

sub qualify_choices_overlay_to_kiosk {
    onpc_progress::operation('Comparing both child overlays with independently remembered station choices');
    my ($exchange, $declared, $challenges) = @_;
    die 'request-transfer:arguments' unless @_ == 3 && ref($exchange) eq 'CODE';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'choices-overlay-to-kiosk', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    prepare_transfer_allowances($journey);
    onpc_gdm::enter_station($journey->scope('seed'), '');
    $journey->seen($_) for qw(seed-child seed-approver seed-cancel seed-returned);
    for my $binding (['riley', 'riley', 'child', 'fresh'],
                     ['jordan', 'jordan', 'other-child', 'fresh']) {
        my ($prefix, $child, $role, $entry) = @$binding;
        onpc_desktop_session::enter_desktop($journey, 'gdm', $role, $entry, 'success', "$prefix-entry");
        $journey->seen("$prefix-launch");
        $journey->seen("$prefix-$_") for qw(default refused approver custom text apps);
        my $source = $journey->seen("$prefix-source");
        # A wrong source receipt cannot release even the first Cancel.
        my $wrong = onpc_journey->new(exchange => $exchange, prefix => 'transfer-wrong', review => 0);
        my $accepted = eval { overlay_to_kiosk($wrong, $source, "$prefix-source", 'wrong-transfer', $child); 1 };
        die 'request-transfer:wrong-entry-accepted' if $accepted;
        die 'request-transfer:wrong-entry-refusal' unless $@ =~ /journey:stale-observation/;
        overlay_to_kiosk($journey, $source, "$prefix-source", "$prefix-transfer", $child);
        $journey->seen("$prefix-$_") for $prefix eq 'riley' ? qw(exit greeter) : ();
    }
    for my $child (qw(riley jordan)) {
        $journey->seen("$child-revisit-select");
        $journey->seen("$child-revisit-read");
    }
    $journey->finish();
}

sub prepare_transfer_allowances {
    onpc_progress::operation('Enabling both children with ample public daily time');
    my ($journey) = @_;
    die 'request-transfer:setup' unless @_ == 1 && ref($journey) eq 'onpc_journey';
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'initial',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    $journey->consume_observation('parent-selected', onpc_parent::select_child($journey, 'child',
        $journey->seen('child-picker-opened'), 'child-picker-opened', 'child-choice-highlighted', 'parent-selected'));
    $journey->seen('riley-allowance');
    $journey->consume_observation('existing-returned', onpc_parent::select_child($journey, 'returned',
        $journey->seen('existing-child-picker-opened'), 'existing-child-picker-opened',
        'existing-child-choice-highlighted', 'existing-returned'));
    $journey->seen('jordan-allowance');
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
}

sub kiosk_to_overlay {
    onpc_progress::operation('Carrying the selected child choices from kiosk to overlay');
    my ($journey, $proof, $source_stage, $prefix, $child, $entry) = @_;
    die 'request-transfer:binding' unless @_ == 6 && ref($journey) eq 'onpc_journey'
        && $source_stage =~ /\A[a-z][a-z0-9-]*\z/ && $prefix =~ /\A[a-z][a-z0-9-]*\z/
        && ($child eq 'riley' || $child eq 'jordan') && ($entry eq 'fresh' || $entry eq 'retained');
    $journey->consume_observation($source_stage, $proof);
    my $section = $journey->scope($prefix);
    $section->seen($_) for qw(cancel greeter);
    onpc_desktop_session::enter_desktop($journey, 'gdm',
        $child eq 'riley' ? 'child' : 'other-child', $entry, 'success', "$prefix-entry");
    $section->seen('launch');
    return $section->seen('read');
}

sub qualify_cross_surface {
    onpc_progress::operation('Comparing both station choices with independently remembered overlay approvers');
    my ($exchange, $declared, $challenges) = @_;
    die 'request-transfer:arguments' unless @_ == 3 && ref($exchange) eq 'CODE';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'cross-surface', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    prepare_transfer_allowances($journey);
    for my $binding (['riley', 'child'], ['jordan', 'other-child']) {
        my ($child, $role) = @$binding;
        onpc_desktop_session::enter_desktop($journey, 'gdm', $role, 'fresh', 'success', "$child-seed-entry");
        $journey->seen("$child-seed-$_") for qw(launch default refused wrong-child approver cancel returned logout greeter);
    }
    onpc_gdm::enter_station($journey->scope('station'), '');
    for my $child (qw(riley jordan)) {
        $journey->seen("$child-$_") for qw(select approver custom text apps);
        my $source = $journey->seen("$child-source");
        my $wrong = onpc_journey->new(exchange => $exchange, prefix => 'transfer-wrong', review => 0);
        my $accepted = eval { kiosk_to_overlay($wrong, $source, "$child-source", 'wrong-transfer', $child, 'fresh'); 1 };
        die 'request-transfer:wrong-entry-accepted' if $accepted;
        die 'request-transfer:wrong-entry-refusal' unless $@ =~ /journey:stale-observation/;
        kiosk_to_overlay($journey, $source, "$child-source", "$child-transfer", $child, 'fresh');
        if ($child eq 'riley') {
            $journey->seen("$child-$_") for qw(exit desktop switch greeter);
            onpc_gdm::enter_station($journey->scope('next-station'), '');
        }
    }
    $journey->finish();
}

# FLOW04: finite, explicit choices. The caller prepares policy independently.
sub prepare {
    onpc_progress::operation('Preparing the declared kiosk request without submitting');
    my ($journey, $prefix, $entry, $initial, $child, $approver, $seconds, $soft, $invalid) = @_;
    if (@_ == 9 && $initial eq 'observed' && $invalid eq 'kiosk') {
        die 'request-flow:binding' unless ref($journey) eq 'onpc_journey'
            && ($prefix eq 'open' || $prefix eq 'new') && ($entry eq 'open' || $entry eq 'new')
            && ref($journey->{kiosk_request}) eq 'ARRAY'
            && ($child eq 'fixture-child' || $child eq 'existing-fixture-child')
            && ($approver eq 'fixture-parent' || $approver eq 'other-fixture-parent')
            && $seconds =~ /\A(?:0|6|30|60|75|120|150|180|240|300|480|600|900|1200|7200)\z/
            && ($soft == 0 || $soft == 1)
            && join(',', @{$journey->{kiosk_request}}) eq join(',',
                $child eq 'fixture-child' ? 'child' : 'other-child',
                $approver eq 'fixture-parent' ? 'parent' : 'other-parent', $seconds, $soft);
        onpc_gdm::enter_station($journey, 'cancel-') if $entry eq 'new';
        $journey->seen("$prefix-choices");
        return $journey->seen("$prefix-estimate");
    }
    if (@_ == 9 && $initial eq 'observed' && $invalid eq 'overlay') {
        die 'request-flow:binding' unless ref($journey) eq 'onpc_journey'
            && ($prefix eq 'open' || $prefix eq 'new') && ($entry eq 'open' || $entry eq 'new')
            && ($child eq 'fixture-child' || $child eq 'existing-fixture-child')
            && ($approver eq 'fixture-parent' || $approver eq 'other-fixture-parent')
            && ($seconds =~ /\A(?:30|60|75|120|150|180|300|900)\z/
                || $seconds =~ /\A(?:0|600|7200)\z/ && onpc_password::saved_time_daily_request($journey)
                || $seconds eq '600' && onpc_password::homework_request($journey, 'overlay')
                || onpc_password::family_request($journey, 'overlay'))
            && ($soft == 0 || $soft == 1)
            && ref($journey->{overlay_request}) eq 'ARRAY'
            && $journey->{overlay_request}[0] eq ($child eq 'fixture-child' ? 'child' : 'other-child')
            && $journey->{overlay_request}[1] eq ($approver eq 'fixture-parent' ? 'parent' : 'other-parent')
            && $journey->{overlay_request}[2] == $seconds && $journey->{overlay_request}[3] == $soft;
        $journey->seen("$prefix-launch") if $entry eq 'new';
        $journey->seen("$prefix-choices");
        return $journey->seen("$prefix-estimate");
    }
    die 'request-flow:binding' unless (@_ == 8 || @_ == 9
        && ($invalid eq 'invalid' || $invalid eq 'overlay' || $invalid eq 'compact'))
        && ref($journey) eq 'onpc_journey'
        && ($prefix eq 'open' || $prefix eq 'new')
        && ($entry eq 'open' || $entry eq 'new')
        && ($initial eq 'default' || $initial eq 'selected')
        && $child eq 'fixture-child' && $approver eq 'fixture-parent'
        && ($seconds eq '75' || $seconds =~ /\A(?:120|180|240|480|600|1200)\z/
            && !defined($invalid))
        && $soft eq '1';
    my $compact = defined($invalid) && $invalid eq 'compact';
    if ($invalid && $invalid eq 'overlay') {
        overlay_entry($journey, "$prefix-entry", 'command') if $entry eq 'new';
        for my $suffix ('form', 'approver', 'selections', 'duration') {
            my $stage = "$prefix-$suffix";
            $journey->consume_observation($stage, $journey->seen($stage));
        }
        onpc_text::replace_text($journey, 'overlay-fraction', "$prefix-text");
        for my $suffix ('duration-read', 'apps', 'estimate') {
            my $stage = "$prefix-$suffix";
            $journey->consume_observation($stage, $journey->seen($stage));
        }
        return;
    }
    onpc_gdm::enter_station($journey, 'cancel-') if $entry eq 'new';
    if ($compact && $initial eq 'selected') {
        # Fresh reentry's complete public request is the result. Do not rewrite
        # unchanged persisted choices before independently comparing them.
        return $journey->consume_observation("$prefix-estimate", $journey->seen("$prefix-estimate"));
    }
    for my $suffix ('form', 'child', 'approver', 'selections') {
        next if $compact && $suffix eq 'selections';
        my $stage = "$prefix-$suffix";
        $journey->consume_observation($stage, $journey->seen($stage));
    }
    if ($seconds ne '75') {
        for my $suffix ('duration', 'duration-read', 'apps', 'estimate') {
            my $stage = "$prefix-$suffix";
            $journey->consume_observation($stage, $journey->seen($stage));
        }
        return;
    }
    if ($invalid && !$compact) {
        $journey->consume_observation('invalid-custom-open', $journey->seen('invalid-custom-open'));
        onpc_text::replace_text($journey, 'kiosk-invalid-letters');
        for my $action ('ready', 'submit', 'read') {
            my $stage = "kiosk-invalid-letters-$action";
            $journey->consume_observation($stage, $journey->seen($stage));
        }
    }
    $journey->consume_observation("$prefix-duration", $journey->seen("$prefix-duration"));
    onpc_text::replace_text($journey, 'kiosk-fraction', "$prefix-text");
    for my $suffix ('duration-read', 'apps', 'estimate') {
        next if $compact && $suffix eq 'duration-read';
        my $stage = "$prefix-$suffix";
        $journey->consume_observation($stage, $journey->seen($stage));
    }
}

# The caller supplies the open form and immutable preceding choice state.
# These finite transitions preserve soft-app inclusion while changing only
# the declared duration, using the same public operations as other requests.
sub continued_request {
    onpc_progress::operation('Preparing the next request from its observed saved choices');
    my ($journey, $surface, $initial_seconds, $seconds) = @_;
    die 'request-flow:continued-binding' unless @_ == 4 && ref($journey) eq 'onpc_journey'
        && (($surface eq 'kiosk' && $initial_seconds eq '75' && ($seconds eq '600' || $seconds eq '1200'))
            || ($surface eq 'overlay' && $initial_seconds eq '600' && $seconds eq '75'));
    if ($surface eq 'kiosk') {
        $journey->consume_observation($_, $journey->seen($_))
            for qw(new-form new-child new-approver new-duration new-estimate);
    } else {
        $journey->consume_observation($_, $journey->seen($_))
            for qw(open-selections open-duration);
        onpc_text::replace_text($journey, 'overlay-fraction', 'open-text');
        $journey->consume_observation('open-estimate', $journey->seen('open-estimate'));
    }
}

sub overlay_choices {
    onpc_progress::operation('Qualifying overlay composition, invalid requests and unchanged activity after exits');
    my ($exchange, $declared, $challenges) = @_;
    die 'overlay-choices:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'overlay-choices', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen('allowance-configured');
    $journey->seen('wrong-account-refused');
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    my $activity = onpc_app_rows::native_activity_entry($journey, 'activity', 'command');
    overlay_entry($journey, 'direct', 'command');
    $journey->seen('wrong-surface-refused');
    prepare($journey, 'open', 'open', 'default', 'fixture-child', 'fixture-parent', 75, 1, 'overlay');
    $journey->seen('cancel');
    $journey->seen('cancel-returned');
    onpc_app_rows::native_read_activity($activity, 'cancel');
    prepare($journey, 'new', 'new', 'selected', 'fixture-child', 'fixture-parent', 75, 1, 'overlay');
    $journey->seen('exclude-soft');
    $journey->seen('excluded-read');
    # The local seven-value matrix belongs to UI tests; installed qualification
    # exercises the recipe's representative lower-bound rejection.
    for my $binding ('below') {
        onpc_text::replace_text($journey, "overlay-invalid-$binding");
        $journey->seen("overlay-invalid-$binding-$_") for ('ready', 'submit', 'read');
    }
    onpc_request_exit::escape($journey);
    onpc_app_rows::native_read_activity($activity, 'escape');
    onpc_app_rows::native_finish_app($activity);
    $journey->finish();
}

# FLOW05 uses the fixed single-use challenge and the caller's declared exit leaf.
sub approve {
    onpc_progress::operation('Approving the prepared kiosk request and observing return');
    my ($journey, $child, $approver, $seconds, $soft, $exit) = @_;
    if (@_ == 6 && ref($journey) eq 'onpc_journey' && ref($journey->{kiosk_request}) eq 'ARRAY') {
        die 'approved-flow:binding' unless ($exit eq 'automatic'
                || $exit eq 'immediate' && onpc_password::request_exit_approval($journey, 'kiosk'))
            && ($child eq 'fixture-child' || $child eq 'existing-fixture-child')
            && ($approver eq 'fixture-parent' || $approver eq 'other-fixture-parent')
            && join(',', @{$journey->{kiosk_request}}) eq join(',',
                $child eq 'fixture-child' ? 'child' : 'other-child',
                $approver eq 'fixture-parent' ? 'parent' : 'other-parent', $seconds, $soft);
        $journey->consume_observation('approval-open', $journey->seen('approval-open'));
        onpc_password::enter_kiosk_mate_password($journey, 'bound-request');
        $journey->consume_observation('approval-success', $journey->seen('approval-success'));
        return $journey->consume_observation('new-returned', $journey->seen('new-returned'));
    }
    die 'approved-flow:binding' unless @_ == 6 && ref($journey) eq 'onpc_journey'
        && $child eq 'fixture-child' && $approver eq 'fixture-parent'
        && ($seconds eq '75' || $seconds =~ /\A(?:120|180|240|480|600|1200)\z/ && $exit eq 'automatic')
        && $soft eq '1' && ($exit eq 'automatic' || $exit eq 'immediate');
    $journey->consume_observation('approval-open', $journey->seen('approval-open'));
    if ($seconds ne '75' && $seconds ne '600') {
        onpc_password::enter_kiosk_mate_password($journey, 'request-' . $seconds);
    } elsif ($seconds eq '600') {
        onpc_password::enter_kiosk_mate_password($journey, 'long-request');
    } else {
        onpc_password::enter_kiosk_mate_password($journey);
    }
    $journey->consume_observation('approval-success', $journey->seen('approval-success'));
    $journey->consume_observation('new-returned', $journey->seen('new-returned'));
}

sub prepare_chinese {
    onpc_progress::operation('Preparing the declared Chinese Jordan request');
    my ($journey, $prefix) = @_;
    die 'request-flow:chinese-binding' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && ($prefix eq 'first' || $prefix eq 'second');
    $journey->consume_observation("$prefix-duration", $journey->seen("$prefix-duration"));
    onpc_text::replace_text($journey, 'chinese-kiosk-fraction', "$prefix-text");
    for my $suffix ('apps', 'choices') {
        $journey->consume_observation("$prefix-$suffix", $journey->seen("$prefix-$suffix"));
    }
}

sub approve_chinese {
    onpc_progress::operation('Approving one freshly qualified Chinese native challenge');
    my ($journey, $prefix) = @_;
    die 'approved-flow:chinese-binding' unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && ($prefix eq 'first' || $prefix eq 'second');
    $journey->consume_observation("$prefix-approval-open", $journey->seen("$prefix-approval-open"));
    onpc_password::enter_kiosk_mate_password($journey, "chinese-$prefix");
    $journey->consume_observation("$prefix-approval-success", $journey->seen("$prefix-approval-success"));
}

sub chinese_native_auth {
    onpc_progress::operation('Qualifying Chinese native approvals across two fresh kiosk sessions');
    my ($exchange) = @_;
    die 'chinese-auth:arguments' unless @_ == 1 && ref($exchange) eq 'CODE';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'chinese-native-auth', review => 0);
    onpc_gdm::reattach_functional();
    my $selected = onpc_parent::open_for_child($journey, 'gdm', 'fresh', 'new', 'child');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen($_) for ('chinese-assets', 'wrong-entry');
    my $other = onpc_parent::select_child($journey, 'returned',
        $journey->seen('existing-child-picker-opened'), 'existing-child-picker-opened',
        'existing-child-choice-highlighted', 'existing-returned');
    $journey->consume_observation('existing-returned', $other);
    $journey->seen($_) for ('other-enabled', 'other-saved', 'switch-user', 'gdm-switched');
    onpc_gdm::enter_station($journey, '');
    $journey->seen('other-first-parent');
    $journey->seen('first-language');
    prepare_chinese($journey, 'first');
    approve_chinese($journey, 'first');
    $journey->seen('first-returned');
    onpc_gdm::enter_station($journey, 'cancel-');
    $journey->seen('second-language');
    prepare_chinese($journey, 'second');
    approve_chinese($journey, 'second');
    $journey->seen('second-returned');
    $journey->finish();
}

sub overlay_reminder_editing {
    onpc_progress::operation('Qualifying saved child overlay reminders and discarded drafts');
    my ($exchange, $invocations, $challenges) = @_;
    die 'overlay-reminders:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($invocations) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'overlay-reminders', review => 0);
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen($_) for ('wrong-entry', 'allowance-configured', 'policy-before', 'wrong-account-refused');
    $journey->consume_observation('logout-ready', $journey->seen('logout-ready'));
    $journey->seen($_) for ('logout', 'gdm-logged-out');
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    overlay_entry($journey, 'direct', 'command');
    $journey->seen($_) for ('initial-save', 'initial-form',
        'defaults-open', 'created', 'edited', 'saved', 'saved-read', 'deleted-draft',
        'cancelled', 'cancel-read', 'cleared-draft', 'empty-saved', 'empty-read', 'empty-close',
        'final-form', 'cancel', 'returned', 'child-switch-user', 'child-gdm-switched');
    my $returned_desktop = onpc_gdm::sign_in_challenge($journey, 'return-parent',
        'return-greeter', 'return-focused', 'return-desktop');
    onpc_parent::launch($journey, $returned_desktop, 'management', 'return-desktop');
    $selected = onpc_parent::select_child($journey, 'child', $journey->seen('return-child-picker-opened'),
        'return-child-picker-opened', 'return-child-choice-highlighted', 'return-parent-selected');
    $journey->consume_observation('return-parent-selected', $selected);
    $journey->seen('policy-after');
    $journey->finish();
}

sub reminder_fullscreen_preference {
    onpc_progress::operation('Qualifying saved fullscreen reminder preference and discarded changes');
    my ($exchange, $invocations, $challenges) = @_;
    die 'reminder-fullscreen:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($invocations) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'reminder-fullscreen', review => 0);
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen($_) for ('allowance-configured', 'policy-before', 'logout-ready', 'logout',
        'gdm-logged-out');
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    overlay_entry($journey, 'direct', 'command');
    $journey->seen($_) for ('initial-save', 'initial-form', 'defaults-open', 'fullscreen-disabled',
        'saved', 'saved-read', 'fullscreen-enabled-draft', 'cancelled', 'cancel-read',
        'preferences-close', 'final-form', 'cancel', 'returned', 'child-logout', 'child-logged-out');
    $desktop = onpc_gdm::sign_in_challenge($journey, 'return-parent',
        'return-installed-greeter', 'return-parent-focused', 'return-desktop');
    onpc_parent::launch($journey, $desktop, 'management', 'return-desktop');
    $selected = onpc_parent::select_child($journey, 'child', $journey->seen('return-child-picker-opened'),
        'return-child-picker-opened', 'return-child-choice-highlighted', 'return-parent-selected');
    $journey->consume_observation('return-parent-selected', $selected);
    $journey->seen('policy-after');
    $journey->finish();
}

sub overlay_language {
    onpc_progress::operation('Qualifying child overlay language and normal command relaunch');
    my ($exchange, $invocations, $challenges) = @_;
    die 'overlay-language:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($invocations) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'overlay-language', review => 0);
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen($_) for ('wrong-entry', 'allowance-configured', 'policy-before', 'wrong-account-refused');
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    overlay_entry($journey, 'direct', 'command');
    $journey->seen($_) for ('initial-save', 'initial-form');
    for my $prefix ('german', 'cancel-chinese', 'chinese', 'hebrew', 'english', 'final-german') {
        onpc_parent::language_selection($journey, $prefix);
        $journey->seen("$prefix-$_") for ('response', 'form', 'retained', 'close', 'closed-form');
    }
    $journey->seen($_) for ('cancel', 'returned');
    overlay_entry($journey, 'renewed', 'command');
    $journey->seen($_) for ('reentered-open', 'reentered-close', 'final-form',
                           'final-cancel', 'final-returned', 'child-switch-user', 'child-gdm-switched');
    onpc_gdm::sign_in_challenge($journey, 'return-parent', 'return-greeter', 'return-focused', 'return-desktop');
    $journey->seen('policy-after');
    $journey->finish();
}

sub panel_language_refresh {
    onpc_progress::operation('Checking that the child countdown follows the saved language without extra time');
    my ($exchange, $invocations, $challenges) = @_;
    die 'panel-language:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($invocations) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'panel-language', review => 0);
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen($_) for ('allowance-configured', 'policy-before');
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    overlay_entry($journey, 'direct', 'command');
    $journey->seen($_) for ('initial-save', 'initial-form', 'initial-cancel', 'initial-returned');
    $journey->invoke('panel-before');
    overlay_entry($journey, 'renewed', 'command');
    onpc_parent::language_selection($journey, 'hebrew');
    $journey->seen($_) for ('hebrew-save', 'hebrew-form', 'cancel', 'returned');
    $journey->invoke('panel-after');
    $journey->seen($_) for ('child-switch-user', 'child-gdm-switched');
    onpc_gdm::sign_in_challenge($journey, 'return-parent', 'return-greeter', 'return-focused', 'return-desktop');
    $journey->seen('policy-after');
    $journey->finish();
}

sub panel_language_expiry {
    onpc_progress::operation('Following the child language changes, original work and countdown until time runs out');
    my ($exchange, $invocations, $challenges) = @_;
    die 'panel-expiry:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($invocations) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'panel-expiry', review => 0);
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::daily_time_settings($journey, 'desktop', 'parent', 'same-user', 'new', 'child', 0, 10);
    $journey->consume_observation('policy-before', $journey->seen('policy-before'));
    onpc_desktop_session::switch_user($journey, $journey->seen('repeat-desktop'), 'repeat-desktop');
    onpc_gdm::sign_in_challenge($journey, 'child-login',
        'fresh-installed-greeter', 'fresh-child-focused', 'fresh-desktop');
    onpc_app_rows::native_activity_entry($journey, 'activity', 'command', 'child');
    overlay_entry($journey, 'direct', 'command');
    $journey->seen($_) for ('initial-save', 'initial-form', 'initial-cancel', 'initial-returned');
    $journey->invoke('initial-countdown');
    for my $language ('hebrew', 'english') {
        overlay_entry($journey, "$language-entry", 'command');
        onpc_parent::language_selection($journey, $language);
        $journey->seen("$language-$_") for ('save', 'form', 'cancel', 'returned');
        onpc_app_rows::native_read_activity($journey, "$language-activity");
        $journey->invoke($language eq 'hebrew' ? 'panel-hebrew' : 'panel-restored');
    }
    $journey->invoke($_) for ('minute-progression', 'final-second-transition',
        'second-progression', 'independent-second-progression', 'natural-expiry');
    onpc_desktop_session::verify_locked_input($journey, 'lock-input-ready', 'lock-result');
    $journey->seen($_) for ('return-greeter', 'returned-gdm');
    onpc_gdm::sign_in_challenge($journey, 'return-parent',
        'parent-greeter', 'parent-focused-return', 'parent-desktop-return');
    $journey->seen('policy-after');
    $journey->finish();
}

sub kiosk_language_history {
    onpc_progress::operation('Checking that the child request language stays independent of the approving parent');
    my ($exchange, $invocations, $challenges) = @_;
    die 'kiosk-language-history:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($invocations) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'kiosk-language-history', review => 0);
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    my $desktop = onpc_gdm::sign_in_challenge($journey, 'parent-login',
        'installed-greeter', 'parent-focused', 'desktop');
    onpc_parent::launch($journey, $desktop, 'management');
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen($_) for qw(limit-enabled save-enabled switch-user gdm-switched);
    onpc_gdm::enter_station($journey, '');
    prepare($journey, 'open', 'open', 'default', 'fixture-child', 'fixture-parent', 75, 1, 'compact');
    $journey->seen('english-form');
    onpc_parent::language_selection($journey, 'hebrew');
    $journey->seen($_) for qw(hebrew-save hebrew-form casey-select casey-form);
    onpc_parent::language_selection($journey, 'english');
    $journey->seen($_) for qw(english-save restored-form cancel returned);
    $journey->finish();
}

sub kiosk_language_restoration {
    onpc_progress::operation('Qualifying selected-child kiosk language restoration and approver independence');
    my ($exchange, $invocations, $challenges) = @_;
    die 'kiosk-language-restoration:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($invocations) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'kiosk-language-restoration', review => 0);
    onpc_gdm::reattach_functional();
    $journey->consume_observation('parent-selected',
        onpc_parent::open_for_child($journey, 'gdm', 'fresh', 'new', 'child'));
    $journey->seen($_) for ('wrong-entry', 'limit-enabled', 'save-enabled', 'riley-policy-before');
    onpc_allowance_boundaries::select_child($journey, 'jordan');
    $journey->seen($_) for ('other-enabled', 'other-saved', 'jordan-policy-before', 'switch-user', 'gdm-switched');
    onpc_gdm::enter_station($journey, 'initial-');
    $journey->seen($_) for ('initial-language', 'initial-save', 'jordan-jamie', 'jordan-original');
    onpc_parent::language_selection($journey, 'german');
    $journey->seen($_) for ('german-save', 'german-form', 'account-refusals', 'riley-initial', 'riley-original');
    onpc_parent::language_selection($journey, 'hebrew');
    $journey->seen($_) for ('hebrew-save', 'hebrew-form');
    for my $child ('jordan', 'riley') {
        $journey->seen("$child-restored");
        $journey->seen("$child-retained-$_") for ('form', 'open', 'close');
        for my $approver ('casey', 'jamie-restored') {
            $journey->seen("$child-$approver");
            $journey->seen("$child-$approver-$_") for ('form', 'open', 'close');
        }
    }
    $journey->seen($_) for ('jordan-before-exit', 'cancel', 'returned');
    onpc_gdm::enter_station($journey, 'renewed-');
    $journey->seen("jordan-reentered-$_") for ('form', 'open', 'close');
    $journey->seen('riley-reentered');
    $journey->seen("riley-reentered-$_") for ('form', 'open', 'close');
    $journey->seen('jordan-final');
    $journey->seen("jordan-final-$_") for ('form', 'open', 'close');
    $journey->seen($_) for ('final-cancel', 'final-returned');
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    my $returned_desktop = onpc_gdm::sign_in_challenge(
        $journey, 'return-parent', 'return-greeter', 'return-focused', 'return-desktop');
    # Desktop discovery does not bind the retained Parent endpoint. Use ordinary
    # app entry once, then independently bind its API surface before policy reads.
    onpc_parent::launch($journey, $returned_desktop, 'management', 'return-desktop');
    $journey->seen('jordan-policy-after');
    onpc_allowance_boundaries::select_child($journey, 'riley-final');
    $journey->seen($_) for ('riley-policy-after', 'parent-english-open', 'parent-english-close');
    $journey->finish();
}

sub kiosk_language {
    onpc_progress::operation('Qualifying kiosk personal language and normal station re-entry');
    my ($exchange, $invocations, $challenges) = @_;
    die 'kiosk-language:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($invocations) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'kiosk-language', review => 0);
    onpc_gdm::reattach_functional();
    my $selected = onpc_parent::open_for_child($journey, 'gdm', 'fresh', 'new', 'child');
    $journey->consume_observation('parent-selected', $selected);
    $journey->seen('wrong-entry');
    my $other = onpc_parent::select_child($journey, 'returned',
        $journey->seen('existing-child-picker-opened'), 'existing-child-picker-opened',
        'existing-child-choice-highlighted', 'existing-returned');
    $journey->consume_observation('existing-returned', $other);
    $journey->seen($_) for ('other-enabled', 'other-saved', 'policy-before', 'switch-user', 'gdm-switched');
    onpc_gdm::enter_station($journey, 'initial-');
    $journey->seen($_) for ('initial-language', 'initial-retained', 'initial-save', 'other-first-parent', 'initial-form');
    for my $prefix ('german', 'cancel-chinese', 'chinese', 'hebrew', 'english', 'final-german') {
        onpc_parent::language_selection($journey, $prefix);
        $journey->seen("$prefix-$_") for ('response', 'form', 'retained', 'close');
    }
    $journey->seen($_) for ('cancel', 'returned');
    onpc_gdm::enter_station($journey, 'renewed-');
    $journey->seen($_) for ('reentered-form', 'reentered-open', 'reentered-close', 'final-form');
    onpc_parent::language_selection($journey, 'restore-english');
    $journey->seen($_) for ('restore-english-save', 'restore-english-form', 'final-cancel', 'final-returned');
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    my $returned_desktop = onpc_gdm::sign_in_challenge(
        $journey, 'return-parent', 'return-greeter', 'return-focused', 'return-desktop');
    # Rebind the retained Parent endpoint after leaving the kiosk session.
    onpc_parent::launch($journey, $returned_desktop, 'management', 'return-desktop');
    $journey->seen($_) for ('policy-after', 'restore-policy');
    $journey->finish();
}

# FLOW06: the caller supplies GDM and enabled policy, never a previous attempt.
sub obtain_time {
    onpc_progress::operation('Obtaining time through a fresh request-station entry');
    my ($journey, $initial, $child, $approver, $seconds, $soft, $exit) = @_;
    if (@_ == 7 && ref($journey) eq 'onpc_journey' && $initial eq 'observed') {
        die 'approved-flow:binding' unless $exit eq 'automatic';
        prepare($journey, 'new', 'new', $initial, $child, $approver, $seconds, $soft, 'kiosk');
        return approve($journey, $child, $approver, $seconds, $soft, $exit);
    }
    die 'approved-flow:binding' unless @_ == 7 && ref($journey) eq 'onpc_journey'
        && ($initial eq 'default' || $initial eq 'selected')
        && $child eq 'fixture-child' && $approver eq 'fixture-parent'
        && ($seconds eq '75' || $seconds =~ /\A(?:120|180|240|480|600|1200)\z/)
        && $soft eq '1' && $exit eq 'automatic';
    prepare($journey, 'new', 'new', $initial, $child, $approver, $seconds, $soft);
    approve($journey, $child, $approver, $seconds, $soft, $exit);
}

# FLOW07 ends before any retry or form exit. The caller owns a later approval.
sub reject {
    onpc_progress::operation('Rejecting or cancelling one request and comparing the open form');
    my ($journey, $outcome, $child, $approver, $seconds, $soft) = @_;
    die 'approval-flow:binding' unless @_ == 6 && ref($journey) eq 'onpc_journey'
        && ($outcome eq 'rejection' || $outcome eq 'cancel')
        && $child eq 'fixture-child' && $approver eq 'fixture-parent'
        && $seconds eq '75' && $soft eq '1';
    $journey->consume_observation('flow-before', $journey->seen('flow-before'));
    if ($outcome eq 'rejection') {
        $journey->consume_observation('rejection-open', $journey->seen('rejection-open'));
        onpc_password::enter_kiosk_mate_password($journey, 'wrong');
        $journey->consume_observation('rejection-result', $journey->seen('rejection-result'));
    } else {
        $journey->consume_observation('flow-cancel', $journey->seen('flow-cancel'));
    }
    $journey->consume_observation('flow-preserved', $journey->seen('flow-preserved'));
}

# Requires the fixture child already selected in Parent. This preparation has
# no request or exit branch and can be composed with Cancel, Escape or approval.
sub daily_station_entry {
    onpc_progress::operation('Saving daily time and entering the request station');
    my ($journey) = @_;
    die 'request-flow:station-entry' unless @_ == 1 && ref($journey) eq 'onpc_journey';
    for my $stage (qw(limit-enabled save-enabled allowance-15-select allowance-15-read time-explanation-read)) {
        $journey->consume_observation($stage, $journey->seen($stage));
    }
    if (($journey->{provider} // 'gdm') eq 'plasmalogin') {
        onpc_plasma_lifecycle::leave($journey, 'setup-parent');
        return onpc_sddm::enter_station($journey->scope('setup'));
    }
    $journey->consume_observation($_, $journey->seen($_)) for qw(switch-user gdm-switched);
    return onpc_gdm::enter_station($journey, '');
}

sub auth_pause {
    onpc_progress::operation('Approving the same MATE challenge after the guarded human pause');
    my ($exchange, $declared, $challenges) = @_;
    die 'auth-pause:arguments' unless @_ == 3 && ref($exchange) eq 'CODE'
        && ref($declared) eq 'ARRAY' && ref($challenges) eq 'HASH';
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'baseline-auth-pause', review => 0);
    $journey->declare_invocations($declared);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    $journey->consume_observation('allowance-configured', onpc_parent::set_allowance(
        $journey, 'gdm', 'parent', 'fresh', 'new', 'child', 0, 0, 1));
    $journey->seen($_) for qw(switch-user gdm-switched);
    onpc_gdm::enter_station($journey, '');
    prepare($journey, 'new', 'open', 'default', 'fixture-child', 'fixture-parent', 75, 1);
    # The durable opening reply is withheld by TIME03. It carries no recipient
    # authority; the password helper obtains both proofs after that reply.
    approve($journey, 'fixture-child', 'fixture-parent', 75, 1, 'automatic');
    onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'return');
    $journey->consume_observation('supplied-parent-retained', onpc_parent::open_for_child(
        $journey, 'desktop', 'same-user', 'retained', 'child', 'supplied'));
    $journey->seen('approved-balance');
    $journey->finish();
}

sub run {
    onpc_progress::operation('Qualifying open and fresh kiosk request composition');
    my ($exchange, $mate, $declared, $challenges, $provider) = @_;
    my $plasma = @_ == 5 && $mate eq 'mate' && $provider eq 'plasmalogin';
    die 'request-flow:arguments' unless (@_ == 1 || @_ == 4 && $mate eq 'approval'
        || $plasma
        || @_ == 2 && ($mate eq 'mate' || $mate eq 'rejection' || $mate eq 'immediate' || $mate eq 'approved-flow' || $mate eq 'flow-rejection' || $mate eq 'flow-cancel'))
        && ref($exchange) eq 'CODE';
    my $journey = onpc_journey->new(exchange => $exchange,
        prefix => $mate && $mate =~ /^flow-/ ? 'kiosk-approval-flow' :
            $mate && ($mate eq 'immediate' || $mate eq 'approved-flow') ? 'kiosk-approval' :
            $mate && $mate eq 'rejection' ? 'kiosk-rejection' :
            $mate && $mate eq 'approval' ? 'kiosk-approval' : $mate ? 'mate-prompt' : 'request-flow', review => 0);
    if ($plasma || $mate && $mate eq 'approval') {
        $journey->declare_invocations($declared);
        $journey->declare_challenges($challenges);
    }
    onpc_gdm::reattach_functional();
    if ($plasma) {
        $journey->{provider} = $provider;
        $journey->seen('parent-entry-guard');
        onpc_plasma_lifecycle::parent_window($journey, 'child');
    } else {
        my $selected = onpc_parent::open_for_child($journey, 'gdm', 'fresh', 'new', 'child');
        $journey->consume_observation('parent-selected', $selected);
    }
    for my $stage ('wrong-entry', 'valid-wrong-entry', ($mate ? ('mate-wrong-entry') : ())) {
        $journey->consume_observation($stage, $journey->seen($stage));
    }
    # Independent caller-owned entry; prepare(open) must not open it again.
    daily_station_entry($journey);
    prepare($journey, 'open', 'open', 'default', 'fixture-child', 'fixture-parent', 75, 1,
            ($mate ? ('invalid') : ()));
    $journey->consume_observation('open-mate', $journey->seen('open-mate')) if $mate;
    for my $stage ('open-cancel', 'open-returned') {
        $journey->consume_observation($stage, $journey->seen($stage));
    }
    if ($mate && $mate eq 'approved-flow') {
        obtain_time($journey, 'selected', 'fixture-child', 'fixture-parent', 75, 1, 'automatic');
        $journey->finish();
        return;
    }
    my $entry = 'new';
    if (($mate // '') eq 'mate') {
        # The remaining daily allowance opens Approved time on reentry.
        if ($plasma) {
            onpc_sddm::enter_station($journey->scope('cancel'));
        } else {
            onpc_gdm::enter_station($journey, 'cancel-');
        }
        $journey->seen('new-request-tab');
        $entry = 'open';
    }
    prepare($journey, 'new', $entry, 'selected', 'fixture-child', 'fixture-parent', 75, 1);
    if ($mate && $mate =~ /^flow-(rejection|cancel)$/) {
        reject($journey, $1, 'fixture-child', 'fixture-parent', 75, 1);
        approve($journey, 'fixture-child', 'fixture-parent', 75, 1, 'automatic');
        $journey->finish();
        return;
    }
    if ($mate && ($mate eq 'approval' || $mate eq 'immediate')) {
        $journey->consume_observation('approval-open', $journey->seen('approval-open'));
        onpc_password::enter_kiosk_mate_password($journey);
        $journey->consume_observation('approval-success', $journey->seen('approval-success'));
    } elsif ($mate && $mate eq 'rejection') {
        $journey->consume_observation('rejection-open', $journey->seen('rejection-open'));
        onpc_password::enter_kiosk_mate_password($journey, 'wrong');
        for my $stage ('rejection-result', 'rejection-form') {
            $journey->consume_observation($stage, $journey->seen($stage));
        }
    } elsif ($mate) {
        $journey->consume_observation('new-mate', $journey->seen('new-mate'));
    }
    for my $stage (($mate && ($mate eq 'approval' || $mate eq 'immediate') ? () : ('new-cancel')), 'new-returned') {
        $journey->consume_observation($stage, $journey->seen($stage));
    }
    if ($mate && $mate eq 'approval') {
        onpc_desktop_session::enter_desktop($journey, 'gdm', 'parent', 'retained', 'success', 'return');
        $journey->consume_observation('supplied-parent-retained',
            onpc_parent::open_for_child($journey, 'desktop', 'same-user', 'retained', 'child', 'supplied'));
        $journey->consume_observation('approved-balance', $journey->seen('approved-balance'));
    }
    $journey->finish();
}
1;
