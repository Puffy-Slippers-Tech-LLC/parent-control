package onpc_sddm;
use strict;
use warnings;
use onpc_feedback_read ();
use onpc_gdm ();
use onpc_journey ();
use onpc_parent ();
use onpc_password ();
use onpc_progress ();
use onpc_request_flow ();
use onpc_sign_in_routes ();
use onpc_text ();
use onpc_window ();
use testapi ();

my %usernames = (parent => 'onpc-parent-jamie', child => 'onpc-child-riley',
    'other-child' => 'onpc-child-jordan');

# The observations that direct the next key: the form's focused field and a
# desktop's place in the open list.
my %readings = (entry_focus => qr/\A(?:username|password)\z/, menu_position => qr/\A[0-9]\z/);

sub _consume_input_receipt {
    my ($journey, $stage, $reading) = @_;
    my $receipt = $journey->invoke($stage);
    die 'sddm:input-receipt' unless defined($reading)
        ? keys(%$receipt) == 2 && ($receipt->{$reading} // '') =~ $readings{$reading}
        : keys(%$receipt) == 1;
    $journey->consume_observation($stage, $receipt);
    die 'sddm:console' unless (testapi::current_console() // '') eq 'sut';
    return defined($reading) ? $receipt->{$reading} : undef;
}

sub _provider { return $_[0]->{provider} // 'sddm'; }

# Matches journey_blocks.greeter_desktop_choice. SDDM's menu takes the
# controller's choice; Plasma Login Manager's list takes only keys. Shift wakes
# a greeter that hid its controls and types nothing.
sub _choose_desktop {
    my ($journey, $name) = @_;
    _consume_input_receipt($journey, "$name-session-focus");
    if (_provider($journey) eq 'sddm') {
        testapi::send_key('spc'); # Opens the focused session menu.
    } else {
        testapi::send_key($_) for qw(shift spc);
        my $position = _consume_input_receipt($journey, "$name-session-menu", 'menu_position');
        testapi::send_key($_) for 'home', ('down') x $position, 'ret';
    }
    _key($journey, "$name-session", 'shift');
}

# Stock SDDM exposes a manual username field with focus and text readback.
# The controller opens it and independently checks both input recipients.
# Matches journey_blocks.sddm_sign_in: an optional named entry chooses a
# desktop and ends at its desktop, the account list after a wrong
# password, a refused desktop, the right password refused with time left
# (`refused` without a desktop) or at zero time (`time-denied`), or that list
# after cancelling the entry.
# Consumes the final observation directly or gives it to the caller's next action.
sub sign_in {
    onpc_progress::operation('Signing in through the declared Plasma greeter');
    my ($journey, $role, $name, $session, $result, $on_desktop) = @_;
    my $provider = _provider($journey);
    $name //= $role;
    $result //= 'desktop';
    die 'sddm:sign-in-binding' unless (@_ == 2 || @_ == 5
        || (@_ == 6 && $result eq 'desktop' && ref($on_desktop) eq 'CODE')) && ref($journey) eq 'onpc_journey'
        && !$journey->{review} && defined($role) && !ref($role) && exists($usernames{$role})
        && $name =~ /\A[a-z][a-z0-9-]*\z/ && (!defined($session) || $session =~ /\A[a-z]+\z/)
        && $result =~ /\A(?:desktop|cancel|wrong|refused|time-denied)\z/;
    my $refused_desktop = $result eq 'refused' && defined($session);
    my $id = "$name-login";
    die 'plasma:sign-in-binding' unless $provider =~ /\A(?:sddm|plasmalogin)\z/;
    if ($result ne 'cancel') {
        my $binding = $journey->{challenges}{$id};
        die 'sddm:sign-in-binding' unless ref($binding) eq 'ARRAY'
            && join('/', @$binding) eq "$role/$name-recipient/$name-recipient-rechecked";
    }
    die 'sddm:console' unless (testapi::current_console() // '') eq 'sut';

    $journey->seen("$name-prepare") if $refused_desktop;
    _consume_input_receipt($journey, "$name-greeter");
    # Wake the greeter's auto-hidden controls with one nonprinting key.
    testapi::send_key('shift') if $provider eq 'sddm';
    _choose_desktop($journey, $name) if defined($session) && $provider eq 'sddm';
    my $focus = _type_username($journey, $name, $usernames{$role}, defined($session));
    if ($result eq 'cancel') {
        return $journey->consume_observation("$name-cancel", $journey->invoke("$name-cancel"));
    }
    testapi::send_key('ret') if $focus eq 'username'; # Move to the password field.
    onpc_password::enter_sign_in_challenge($journey, $id, $provider, $result eq 'wrong' ? ('wrong') : ());
    testapi::send_key('ret');
    if ($result eq 'desktop') {
        my $desktop = $journey->seen("$name-desktop");
        return $on_desktop ? $on_desktop->($desktop) : $journey->consume_observation("$name-desktop", $desktop);
    }
    $journey->seen("$name-desktop-refused") if $refused_desktop && $provider eq 'sddm';
    my $refused = $journey->consume_observation("$name-refused", $journey->invoke("$name-refused"));
    # Plasma Login Manager's brief failure text is read first.
    $journey->seen("$name-desktop-refused") if $refused_desktop && $provider ne 'sddm';
    return $refused;
}

# Types an account's name in the manual form and returns the focused field.
# Plasma Login Manager's form can already hold that name with the password
# focused, or another account's name, which the typed one replaces. Its desktop,
# when `$choose`, is chosen after the name.
sub _type_username {
    my ($journey, $name, $username, $choose) = @_;
    if (_provider($journey) eq 'sddm') {
        _consume_input_receipt($journey, "$name-username");
        # The Qt field exposes no editable text interface.
        testapi::type_string($username);
        _consume_input_receipt($journey, "$name-username-set");
        return 'username';
    }
    my $focus = _consume_input_receipt($journey, "$name-username", 'entry_focus');
    if ($focus eq 'username') {
        testapi::send_key('ctrl-a');
        testapi::type_string($username);
    }
    if ($choose) {
        _choose_desktop($journey, $name);
        $focus = 'username'; # The controller returns focus to the name.
    }
    die 'plasma:entry-focus-changed'
        unless _consume_input_receipt($journey, "$name-username-set", 'entry_focus') eq $focus;
    # Enter acts only while the greeter shows its controls.
    testapi::send_key('shift');
    return $focus;
}

# Matches journey_blocks.sddm_station_entry. The controller presses the
# station's tile once, then reads the station's request form.
sub enter_station {
    onpc_progress::operation('Opening the request station from the Plasma greeter');
    my ($journey, $entry) = @_;
    die 'sddm:station-binding' unless (@_ == 1 || @_ == 2 && ($entry // '') eq 'initial-request-window')
        && ref($journey) eq 'onpc_journey' && !$journey->{review};
    die 'sddm:console' unless (testapi::current_console() // '') eq 'sut';
    _consume_input_receipt($journey, 'station-greeter');
    testapi::send_key('shift') if _provider($journey) eq 'sddm';
    _consume_input_receipt($journey, 'station-open');
    return _station_branch($journey, 'station-branch', $entry);
}

# Matches journey_blocks.station_tile_choice up to its last stage, whose
# receipt takes the caller's key. Jordan's tile is right of the station's at
# SDDM and left of it at Plasma Login Manager.
sub _station_tile {
    my ($journey, $name, $session, $key) = @_;
    my $sddm = _provider($journey) eq 'sddm';
    _key($journey, "$name-greeter", 'shift');
    _choose_desktop($journey, $name) if defined($session) && $sddm;
    _key($journey, "$name-neighbor", $sddm ? 'left' : 'right');
    _consume_input_receipt($journey, "$name-current");
    _choose_desktop($journey, $name) if defined($session) && !$sddm;
    testapi::send_key($key) if defined($key);
}

# Matches journey_blocks.station_desktop_choice.
sub _choose_station_desktop {
    my ($journey, $name, $session) = @_;
    return _station_tile($journey, $name, $session) if _provider($journey) ne 'sddm';
    _key($journey, "$name-greeter", 'shift');
    _choose_desktop($journey, $name);
}

# Matches journey_blocks.sddm_station_x11_refusal.
sub _refuse_station_x11 {
    my ($journey) = @_;
    _choose_station_desktop($journey, 'x11', 'xfce');
    _consume_input_receipt($journey, 'x11-refused');
    $journey->seen('x11-returned');
}

# One key only after the controller's fresh read of its declared recipient.
sub _key {
    my ($journey, $stage, $key) = @_;
    _consume_input_receipt($journey, $stage);
    testapi::send_key($key);
}

sub _station_branch {
    my ($journey, $stage, $entry) = @_;
    my $branch = $journey->seen($stage);
    die 'sddm:station-destination' unless ref($branch) eq 'HASH'
        && ($branch->{station_destination} // '') eq ($entry // 'default-request-form');
    return $journey->consume_observation($stage, $branch);
}

# Matches greeter_entry_cases.cancelled_station: the controller reads Riley's
# layout and cancels back to the account list. `without_layout` selects Riley instead.
sub _cancelled_station {
    my ($journey, $name, @reads) = @_;
    _station_branch($journey, "$name-branch");
    $journey->seen("$name-$_") for (@reads ? @reads : 'display'), qw(cancel returned);
}

# Matches journey_blocks.plasma_locker_unlock, starting at the child's retained
# lock screen. Once the lock screen holds its hidden box, Up Arrow wakes it.
# Plasma can lose the first key after a desktop returns, so it is pressed twice.
# Before an `unlocked` result the controller keeps the same box open for over
# five minutes, and another Up Arrow shows it again. After two fresh recipient
# proofs the password is typed once; the controller presses Unlock once.
sub locker_unlock {
    onpc_progress::operation('Answering the child’s Plasma lock screen');
    my ($journey, $name, $result) = @_;
    die 'sddm:locker-binding' unless @_ == 3 && ref($journey) eq 'onpc_journey' && !$journey->{review}
        && $name =~ /\A[a-z][a-z0-9-]*\z/ && $result =~ /\A(?:time-denied|unlocked|unlocked-at-once)\z/;
    my $binding = $journey->{challenges}{"$name-login"};
    die 'sddm:locker-binding' unless ref($binding) eq 'ARRAY'
        && join('/', @$binding) eq "child/$name-recipient/$name-recipient-rechecked";
    _consume_input_receipt($journey, "$name-ready");
    testapi::send_key('up') for 1 .. 2;
    _consume_input_receipt($journey, "$name-woken");
    if ($result eq 'unlocked') {
        _consume_input_receipt($journey, "$name-held");
        testapi::send_key('up');
    }
    onpc_password::enter_sign_in_challenge($journey, "$name-login", 'plasma-locker');
    if ($result eq 'time-denied') {
        return $journey->consume_observation("$name-denied", $journey->invoke("$name-denied"));
    }
    _consume_input_receipt($journey, "$name-unlock");
    return $journey->consume_observation("$name-desktop", $journey->seen("$name-desktop"));
}

# Matches kubuntu_sddm_sign_in.APP_RULES.
sub _app_rules {
    my ($journey) = @_;
    $journey->seen($_) for qw(apps-page hard hard-row soft soft-row);
}

# Matches kubuntu_sddm_sign_in.CHILD_WORK: the controller opens and submits the
# work fixture and observes the H and S refusals.
sub _child_work {
    my ($journey) = @_;
    $journey->seen($_) for qw(work-command work-opened work-submit work-submitted work-capture
        hard-refused soft-refused);
}

# Matches kubuntu_sddm_sign_in.visit.
sub _visit {
    my ($journey, $name, $session) = @_;
    sign_in($journey, 'parent', $name, $session, 'desktop');
    _limits($journey->scope($name));
}

# Matches kubuntu_sddm_sign_in.zero_limit.
sub _zero_limit {
    my ($journey, $name) = @_;
    _visit($journey, $name);
    $journey->seen("$name-logout");
}

# Matches kubuntu_sddm_sign_in.station_grant: a real grant for `$child` from
# the station opened at SDDM, bound by the journey's `kiosk_request`.
sub station_grant {
    onpc_progress::operation('Approving extra time from the request station at SDDM');
    my ($journey, $child, $seconds, $soft) = @_;
    die 'sddm:station-grant-binding' unless @_ == 4 && ref($journey) eq 'onpc_journey';
    my @choices = ($child, 'fixture-parent', $seconds, $soft);
    enter_station($journey);
    onpc_request_flow::prepare($journey, 'new', 'open', 'observed', @choices, 'kiosk');
    onpc_request_flow::approve($journey, @choices, 'automatic');
}

# Matches kubuntu_sddm_sign_in.cancelled_then_approved for `$child` at the
# station's open form: a cancelled approval, then a real one.
sub cancelled_then_approved {
    onpc_progress::operation('Cancelling one approval at the station and completing the next');
    my ($journey, $child, $seconds, $soft) = @_;
    die 'sddm:station-cancel-binding' unless @_ == 4 && ref($journey) eq 'onpc_journey';
    my @choices = ($child, 'fixture-parent', $seconds, $soft);
    my $cancel = $journey->scope('cancelled');
    $cancel->{kiosk_request} = $journey->{kiosk_request};
    $cancel->seen('request-tab');
    onpc_request_flow::prepare($cancel, 'new', 'open', 'observed', @choices, 'kiosk');
    $cancel->consume_observation('prompt', $cancel->seen('prompt'));
    $cancel->seen($_) for qw(tab read);
    $journey->seen('request-tab');
    onpc_request_flow::prepare($journey, 'new', 'open', 'observed', @choices, 'kiosk');
    onpc_request_flow::approve($journey, @choices, 'automatic');
}

# The 20-minute grant without soft apps of the lock-screen histories.
sub _station_grant {
    my ($journey) = @_;
    station_grant($journey, 'fixture-child', 1200, 0);
}

# Matches kubuntu_sddm_sign_in.saved_time: from the greeter, Request & Use Later
# saves 15 minutes with soft apps for Riley and leaves the station's form open.
sub save_time {
    onpc_progress::operation('Saving approved time for later at the request station');
    my ($journey) = @_;
    my $save = $journey->scope('save');
    $save->{kiosk_request} = ['child', 'parent', 900, 1];
    enter_station($save);
    $save->seen($_) for qw(child tab read request-tab);
    onpc_request_flow::prepare($save, 'new', 'open', 'observed', 'fixture-child', 'fixture-parent', 900, 1,
        'kiosk');
    $save->consume_observation('approval-open', $save->seen('approval-open'));
    onpc_password::enter_kiosk_mate_password($save, 'bound-request');
    $save->consume_observation('approval-success', $save->seen('approval-success'));
    $journey->seen('saved-read');
}

# Matches kubuntu_sddm_sign_in.station_balance.
sub _station_balance {
    my ($journey, $name) = @_;
    my $station = $journey->scope($name);
    enter_station($station);
    $station->seen($_) for qw(child tab read cancel returned);
}

# Matches kubuntu_sddm_sign_in.locked_resume.
sub _locked_resume {
    my ($journey) = @_;
    sign_in($journey, 'parent', 'resume', undef, 'desktop');
    $journey->seen('resume-logout');
}

# Matches kubuntu_sddm_sign_in.retained_work.
sub _retained_work {
    my ($journey, $name) = @_;
    $journey->seen($_) for map { "$name-$_" } qw(panels work-opened work-submit work-submitted hard-refused);
}

# Matches kubuntu_sddm_sign_in.report: Parent prepares the feedback draft and
# exports diagnostics once (FEED08).
sub _report {
    my ($journey, $session) = @_;
    sign_in($journey, 'parent', 'report', $session, 'desktop');
    _select_child($journey->scope('report'));
    $journey->consume_observation($_, $journey->seen($_)) for qw(export-feedback export-collection);
    onpc_text::replace_text($journey, $_, "export-text-$_") for ('body-first', 'reply-first');
    $journey->consume_observation('export-capture', $journey->seen('export-capture'));
    onpc_feedback_read::diagnostic_export($journey, 'export');
    my $proof = $journey->seen('export-feedback-draft-reread');
    $journey->consume_observation('export-feedback-draft-closed',
        onpc_window::close($journey, 'feedback', $proof, 'export-'));
}

# Station requests: 20 minutes to use now, or 15 with soft apps saved for later (`save_time`).
my %requests = (grant => 'child,parent,1200,0', save => 'child,parent,900,1');

# The 20-minute station grant every lock-screen history shares.
sub _locker_journey {
    my ($prefix, $exchange, $invocations, $challenges, $request, $count, $kind) = @_;
    die 'sddm:plan' unless ref($request) eq 'ARRAY' && join(',', @$request) eq $requests{$kind // 'grant'};
    my $journey = _journey($prefix, $exchange, $invocations, $challenges, $count);
    $journey->{kiosk_request} = $request;
    return $journey;
}

# One greeter_entry_cases history at Kubuntu's SDDM or Fedora KDE's Plasma Login Manager.
sub _greeter_journey {
    my ($history, $kind, $count, $exchange, $invocations, $challenges, $request, $provider) = @_;
    die 'sddm:plan' unless @_ == 8 && $provider =~ /\A(?:sddm|plasmalogin)\z/;
    my $journey = _locker_journey(($provider eq 'sddm' ? 'kubuntu-' : 'fedora-') . $history,
        $exchange, $invocations, $challenges, $request, $count, $kind);
    $journey->{provider} = $provider;
    return $journey;
}

# Riley's Plasma lock screen at zero time, then after a real station grant.
sub run_plasma_locker {
    onpc_progress::operation('Qualifying the Plasma lock screen and panels');
    die 'sddm:plan' unless @_ == 4;
    my $journey = _locker_journey('kubuntu-plasma-locker', @_, 6);
    sign_in($journey, 'parent');
    _limits($journey);
    $journey->seen('parent-logout');
    sign_in($journey, 'child', 'child', undef, 'desktop');
    $journey->seen($_) for qw(panels-removed child-lock child-return);
    _zero_limit($journey, 'limit');
    locker_unlock($journey, 'zero', 'time-denied');
    $journey->seen('zero-return');
    _station_grant($journey);
    _locked_resume($journey);
    locker_unlock($journey, 'grant', 'unlocked');
    $journey->seen('grant-panels');
    $journey->finish();
}

# E2E kubuntu-fresh-child-sign-in. Riley at zero is refused with the right
# password; after a real grant Riley enters Plasma, where the work fixture
# opens and H and S are refused. With time left GNOME, Xfce and, on Kubuntu,
# the later Sway are refused. On Fedora KDE Plasma then opens from the same greeter.
sub run_fresh_sign_in {
    onpc_progress::operation('Checking a limited child’s fresh sign-in at the Plasma greeter');
    my $journey = _greeter_journey('fresh-sign-in', 'grant', 6, @_);
    sign_in($journey, 'parent');
    _limits($journey);
    _app_rules($journey);
    $journey->seen('parent-logout');
    sign_in($journey, 'child', 'child-zero', undef, 'time-denied');
    _station_grant($journey);
    sign_in($journey, 'child', 'child', 'plasma', 'desktop');
    _child_work($journey);
    $journey->seen('child-logout');
    sign_in($journey, 'child', "child-$_", $_, 'refused') for qw(gnome xfce);
    if (_provider($journey) eq 'sddm') {
        sign_in($journey, 'child', 'child-sway', 'sway', 'refused');
    } else {
        sign_in($journey, 'child', 'child-plasma', 'plasma', 'desktop');
    }
    $journey->finish();
}

# E2E kubuntu-direct-child-unlock (greeter_entry_cases.direct_plan): the
# greeter's zero-time refusal and wrong password, the lock screen at zero and
# after a real grant, then Parent's export.
sub run_direct_unlock {
    onpc_progress::operation('Checking a limited child’s greeter entry and Plasma unlock');
    my $journey = _greeter_journey('direct-unlock', 'grant', 10, @_);
    sign_in($journey, 'parent');
    _limits($journey);
    _app_rules($journey);
    $journey->seen('parent-logout');
    sign_in($journey, 'child', 'child-zero', undef, 'time-denied');
    _visit($journey, 'daily');
    $journey->seen('daily-logout');
    sign_in($journey, 'child', 'child-wrong', undef, 'wrong');
    sign_in($journey, 'child', 'child', undef, 'desktop');
    $journey->seen('panels-removed');
    _child_work($journey);
    $journey->seen($_) for qw(child-lock child-return);
    _zero_limit($journey, 'limit');
    locker_unlock($journey, 'zero', 'time-denied');
    $journey->seen('zero-return');
    _station_grant($journey);
    _locked_resume($journey);
    locker_unlock($journey, 'late', 'unlocked');
    _retained_work($journey, 'late');
    $journey->seen($_) for qw(final-lock final-return);
    _report($journey);
    $journey->finish();
}

# E2E kubuntu-retained-greeter-return (greeter_entry_cases.retained_plan).
# Riley's locked desktop is refused at zero from the greeter. With daily and
# saved minutes a failed Parent entry leaves the greeter's stale launch
# command, which refuses Riley and spends nothing. Jamie's sign-in and Switch
# User give a fresh greeter, from which Riley returns to the same work.
sub run_retained_return {
    onpc_progress::operation('Checking a limited child’s return through the Plasma greeter');
    my $journey = _greeter_journey('retained-return', 'save', 9, @_);
    sign_in($journey, 'parent');
    _limits($journey);
    _app_rules($journey);
    $journey->seen('parent-logout');
    sign_in($journey, 'child', 'child', undef, 'desktop');
    $journey->seen('panels-removed');
    _child_work($journey);
    $journey->seen($_) for qw(child-lock child-return);
    _zero_limit($journey, 'limit');
    $journey->seen('limit-return');
    sign_in($journey, 'child', 'retained-zero', undef, 'time-denied');
    $journey->seen('retained-zero-locked');
    _visit($journey, 'daily');
    $journey->seen('daily-logout');
    save_time($journey);
    $journey->seen($_) for qw(saved-cancel saved-returned);
    sign_in($journey, 'parent', 'other-wrong', undef, 'wrong');
    sign_in($journey, 'child', 'stale', undef, 'refused');
    $journey->seen('stale-locked');
    _station_balance($journey, 'kept');
    sign_in($journey, 'parent', 'ordinary', undef, 'desktop');
    $journey->seen($_) for qw(ordinary-lock ordinary-switch);
    sign_in($journey, 'child', 'return', undef, 'desktop');
    _retained_work($journey, 'return');
    $journey->seen($_) for qw(return-lock return-switch);
    _station_balance($journey, 'started');
    $journey->finish();
}

# Matches greeter_entry_cases.station_steps. Riley saves another screen layout
# and Jamie turns Riley's limit on. The clicked station shows Riley's layout
# once; the controller selects Jordan and Riley again and cancels. Escape and
# the arrows move around the station's tile. After Jamie's visit and `$typed`,
# Enter and, with GNOME chosen, Space open the station; with Xfce chosen it is
# refused. The desktop menu excludes the station. Jamie chooses Plasma and
# signs in.
sub _station_steps {
    my ($journey, $typed) = @_;
    my @arrows = _provider($journey) eq 'sddm' ? qw(right left) : qw(left right);
    sign_in($journey, 'child');
    $journey->seen($_) for qw(layout-saved child-logout);
    sign_in($journey, 'parent');
    _limits($journey);
    $journey->seen('parent-logout');
    enter_station($journey);
    $journey->seen($_) for qw(riley-display jordan-display reselect-display station-cancel station-returned);
    _key($journey, 'tile-greeter', 'shift');
    _key($journey, 'tile-remembered', 'esc');
    # Escape blanks Plasma Login Manager's screen, where the next key only wakes it.
    _key($journey, 'tile-escaped', 'shift');
    testapi::send_key($arrows[0]);
    _key($journey, 'tile-away', $arrows[1]);
    _consume_input_receipt($journey, 'tile-highlighted');
    sign_in($journey, 'parent', 'ordinary', undef, 'desktop');
    $journey->seen('ordinary-logout');
    $typed->() if $typed;
    _station_tile($journey, 'enter', undef, 'ret');
    _cancelled_station($journey, 'enter');
    _station_tile($journey, 'space', 'gnome', 'spc');
    _cancelled_station($journey, 'space');
    _refuse_station_x11($journey);
    sign_in($journey, 'parent', 'plasma-choice', 'plasma', 'desktop');
}

# E2E kubuntu-station-entry-and-layout at Kubuntu's SDDM.
sub run_station_entry_layout {
    onpc_progress::operation('Checking the station tile, its keys and Riley’s screen layout');
    die 'sddm:plan' unless @_ == 3;
    my $journey = _journey('kubuntu-station-entry-and-layout', @_, 4);
    _station_steps($journey);
    $journey->seen('plasma-choice-logout');
    $journey->finish();
}

# The same case at Fedora KDE's Plasma Login Manager
# (greeter_entry_cases.FEDORA_STATION_PLAN): the station's name typed through
# Other… with an empty password opens it too. With Jamie's desktop locked, one
# approval is cancelled and one completes; Jamie resumes that desktop.
sub run_fedora_station_entry {
    onpc_progress::operation('Checking the station and a real approval at Plasma Login Manager');
    my $journey = _locker_journey('fedora-station-entry', @_, 5);
    $journey->{provider} = 'plasmalogin';
    _station_steps($journey, sub {
        _consume_input_receipt($journey, 'typed-greeter');
        die 'plasma:station-name-focus'
            unless _consume_input_receipt($journey, 'typed-username', 'entry_focus') eq 'username';
        testapi::send_key('ctrl-a');
        testapi::type_string('oh-no-parent-control');
        _consume_input_receipt($journey, 'typed-session');
        die 'plasma:entry-focus-changed'
            unless _consume_input_receipt($journey, 'typed-username-set', 'entry_focus') eq 'username';
        # Wake the greeter, move to the empty password and submit it.
        testapi::send_key($_) for qw(shift ret ret);
        _cancelled_station($journey, 'typed');
    });
    _select_child($journey->scope('plasma-choice'));
    $journey->seen("plasma-choice-$_") for qw(balance lock switch);
    enter_station($journey->scope('approve'));
    $journey->seen('approve-child');
    cancelled_then_approved($journey, 'fixture-child', 1200, 0);
    sign_in($journey, 'parent', 'return', undef, 'desktop');
    $journey->seen($_) for qw(approved-balance return-parent-selected);
    $journey->finish();
}

# E2E limited-child-signs-in-at-greeter at a Plasma greeter
# (greeter_entry_cases.greeter_plan): with minutes saved for later, automatic
# sign-in is refused and unlimited Jordan signs in. Riley's wrong password,
# GNOME and cancelled entry spend nothing; Riley's Plasma sign-in does.
sub run_greeter_sign_in {
    onpc_progress::operation('Checking which sign-ins a Plasma greeter admits for a limited child');
    my $journey = _greeter_journey('greeter-sign-in', 'save', 5, @_);
    sign_in($journey, 'parent');
    _limits($journey);
    $journey->seen($_) for qw(notice parent-logout);
    save_time($journey);
    $journey->seen($_) for qw(saved-cancel saved-returned);
    # The controller reboots after enabling automatic sign-in.
    $journey->seen('autologin-enable');
    $journey->consume_observation('autologin-list', $journey->invoke('autologin-list'));
    $journey->seen($_) for qw(autologin-refused autologin-restore);
    sign_in($journey, 'other-child', 'jordan', undef, 'desktop');
    $journey->seen('jordan-logout');
    sign_in($journey, 'child', 'child-wrong', undef, 'wrong');
    sign_in($journey, 'child', 'child-gnome', 'gnome', 'refused');
    sign_in($journey, 'child', 'child-cancel', 'plasma', 'cancel');
    _station_balance($journey, 'kept');
    sign_in($journey, 'child', 'child', 'plasma', 'desktop');
    $journey->seen($_) for qw(child-lock child-return);
    _station_balance($journey, 'started');
    $journey->finish();
}

# E2E limited-child-signs-in-at-greeter on Ubuntu or Fedora Workstation
# (greeter_entry_cases.added_manager_plan): the controller installs a Plasma
# login manager beside GDM. GDM desktop choices before and after Jamie's limit,
# refused automatic sign-in, then the added manager selected for Plasma
# entries and refusals and Parent's export. Restore GDM and sign the limited
# child in without touching the saved desktop choice.
sub run_added_manager_sign_in {
    onpc_progress::operation('Checking a limited child at GDM and at an added Plasma login manager');
    my ($family, $provider, @plan) = @_;
    die 'sddm:plan' unless @plan == 3;
    my $journey = _journey("$family-greeter-sign-in", @plan, 14);
    $journey->{provider} = $provider;
    $journey->seen('install-manager');
    onpc_sign_in_routes::desktop_login($journey, 'riley-plasma');
    $journey->seen('riley-saved-plasma');
    onpc_sign_in_routes::parent_visit($journey, 'enable', 'child', qw(enable-limit enable-notice enable-platform));
    $journey->seen('riley-saved-default');
    onpc_sign_in_routes::desktop_login($journey, $_) for qw(riley-gnome riley-plasma-refused jordan-plasma);
    # Each owned automatic sign-in or display-manager change takes effect at
    # the controller's next reboot.
    $journey->seen($_) for qw(autologin-enable autologin-refused autologin-restore select-manager);
    _visit($journey, 'zero', 'plasma');
    $journey->seen("zero-$_") for qw(notice platform logout);
    sign_in($journey, 'child', 'child-zero', undef, 'time-denied');
    _visit($journey, 'daily');
    $journey->seen('daily-logout');
    sign_in($journey, 'child', 'child-wrong', undef, 'wrong');
    # Either greeter still shows the desktop Jamie chose.
    sign_in($journey, 'child', 'child', undef, 'desktop');
    $journey->seen('child-logout');
    sign_in($journey, 'child', "child-$_", $_, 'refused') for qw(gnome xfce);
    _report($journey, 'plasma');
    $journey->seen($_) for qw(report-logout restore-gdm gdm-greeter);
    onpc_sign_in_routes::desktop_login($journey, 'riley-gnome-restored');
    $journey->finish();
}

# E2E fedora-mixed-desktop-sign-in (greeter_entry_cases.FEDORA_MIXED_PLAN) on
# Fedora KDE: desktop choices and the station at Plasma Login Manager, then at
# the selected GDM, then at the restored Plasma Login Manager.
sub run_fedora_mixed_desktop_sign_in {
    onpc_progress::operation('Checking a limited child on Fedora with both desktops');
    die 'sddm:plan' unless @_ == 3;
    my $journey = _journey('fedora-mixed-desktop-sign-in', @_, 13);
    $journey->{provider} = 'plasmalogin';
    # The controller shows the greeter again and leaves Riley's GNOME open.
    sign_in($journey, 'child', 'open', 'gnome', 'desktop');
    sign_in($journey, 'parent', 'parent', 'plasma', 'desktop');
    _limits($journey);
    $journey->seen($_) for qw(notice platform open-left parent-logout);
    sign_in($journey, 'child', "child-$_", $_, 'refused') for qw(gnome sway xfce);
    $journey->seen('child-remembered');
    sign_in($journey, 'child', 'child', 'plasma', 'desktop');
    $journey->seen('child-logout');
    _station_tile($journey, 'chosen', 'gnome', 'ret');
    _cancelled_station($journey, 'chosen', qw(child request-tab));
    _station_tile($journey, 'remembered');
    _key($journey, 'remembered-session', 'ret');
    _cancelled_station($journey, 'remembered', qw(child request-tab));
    # Each display-manager change takes effect at the controller's next reboot.
    $journey->seen($_) for qw(select-gdm gdm-greeter gdm-exemptions);
    onpc_sign_in_routes::desktop_login($journey, 'riley-plasma-refused');
    $journey->seen('riley-saved-default');
    onpc_sign_in_routes::desktop_login($journey, 'riley-gnome');
    onpc_sign_in_routes::parent_visit($journey, 'gdm', 'child', qw(gdm-platform gdm-notice));
    _gdm_session_menu($journey);
    onpc_sign_in_routes::desktop_login($journey, 'jordan-plasma');
    onpc_gdm::reattach_functional();
    onpc_gdm::enter_station($journey, '');
    $journey->seen($_) for qw(station-cancel station-returned restore-plasmalogin);
    sign_in($journey, 'parent', 'final', undef, 'desktop');
    _select_child($journey->scope('final'));
    $journey->seen("final-$_") for qw(notice platform logout);
    _station_tile($journey, 'tile', undef, 'ret');
    _cancelled_station($journey, 'tile', qw(child request-tab));
    sign_in($journey, 'child', 'final-gnome', 'gnome', 'refused');
    sign_in($journey, 'child', 'final-plasma', 'plasma', 'desktop');
    $journey->finish();
}

# Jordan's password prompt at GDM: open the desktop menu, whose choices the
# controller reads, close it and cancel back to the account list.
sub _gdm_session_menu {
    my ($journey) = @_;
    onpc_gdm::reattach_functional();
    my $focused = $journey->highlight_choice($journey->seen('jordan-list'), 'jordan-list', 'jordan-focused');
    $journey->consume_observation('jordan-focused', $focused);
    testapi::send_key('ret');
    for (['jordan-chooser', 'ret'], ['jordan-offered', 'esc'], ['jordan-cancel', 'ret']) {
        my ($stage, $key) = @$_;
        $journey->consume_observation($stage, $journey->seen($stage));
        testapi::send_key($key);
    }
    $journey->seen('jordan-returned');
}

sub fixture_desktop {
    onpc_progress::operation('Signing in to the declared fixture desktop');
    my ($exchange, $invocations, $challenges, $provider) = @_;
    die 'sddm:fixture-entry-plan' unless @_ == 4 && ref($exchange) eq 'CODE'
        && ref($challenges) eq 'HASH' && keys(%$challenges) == 1
        && defined($provider) && $provider =~ /\A(?:sddm|plasmalogin)\z/;
    my ($id) = keys(%$challenges);
    die 'sddm:fixture-entry-role' unless $id =~ /\A(child|other-child|parent)-login\z/;
    my $role = $1;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'fixture-desktop', review => 0);
    $journey->{provider} = $provider;
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges);
    onpc_gdm::reattach_functional();
    # desktop_session.fixture_desktop_plan declares the reading that follows
    # a refused right password.
    my $refused = grep { $_ eq "$role-refused" } @$invocations;
    sign_in($journey, $role, $role, undef, $refused ? 'time-denied' : 'desktop');
    $journey->finish();
}

# Matches desktop_session.fixture_station_plan: one station step for an
# installed check. `refused` presses the tile with Xfce selected and restores
# Plasma. `entry` opens the form. `exit` uses Cancel and reads the account list.
sub fixture_station {
    onpc_progress::operation('Using the request station for an installed check');
    my ($exchange, $invocations, $challenges, $step, $provider) = @_;
    # A plan without password entry sends no challenge bindings, and the
    # observed-only exit no invocations.
    $invocations //= [];
    $challenges //= {};
    die 'sddm:fixture-station-plan' unless @_ == 5 && ref($exchange) eq 'CODE'
        && ref($invocations) eq 'ARRAY' && ref($challenges) eq 'HASH' && !%$challenges
        && defined($step) && $step =~ /\A(?:refused|entry|exit)\z/ && $provider =~ /\A(?:sddm|plasmalogin)\z/;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'fixture-station', review => 0);
    $journey->{provider} = $provider;
    # Station steps have no password entry; the exit sends no input at all.
    $journey->declare_invocations($invocations) if @$invocations;
    onpc_gdm::reattach_functional();
    if ($step eq 'entry') {
        enter_station($journey, 'initial-request-window');
        $journey->seen('station-form');
    } elsif ($step eq 'refused') {
        _refuse_station_x11($journey);
        _choose_station_desktop($journey, 'restore', 'plasma');
    } else {
        $journey->seen($_) for qw(station-child station-request-tab station-cancel station-returned);
    }
    $journey->finish();
}

# Matches desktop_session.fixture_plasma_plan: one Plasma step for an installed
# check. `locker` answers the child's lock screen after the held password box
# and `unlock` at once; `launcher` opens Parent from Plasma's launcher, whose
# modal the controller closes; `parent-notice` signs Parent in before the
# controller opens Parent; `activation-modal` signs the child in before the
# controller's Close and Reboot now; after removal `station-removed` and
# `station-gone` only wake the greeter for the controller.
sub fixture_plasma {
    onpc_progress::operation('Using Plasma for an installed check');
    my ($exchange, $invocations, $challenges, $step, $provider) = @_;
    # Steps without password entry send no challenge bindings.
    $challenges //= {};
    die 'sddm:fixture-plasma-plan' unless @_ == 5 && ref($exchange) eq 'CODE'
        && ref($invocations) eq 'ARRAY' && ref($challenges) eq 'HASH' && $provider =~ /\A(?:sddm|plasmalogin)\z/
        && defined($step)
        && $step =~ /\A(?:locker|unlock|launcher|parent-notice|activation-modal|station-removed|station-gone)\z/;
    my $journey = onpc_journey->new(exchange => $exchange, prefix => 'fixture-plasma', review => 0);
    $journey->{provider} = $provider;
    $journey->declare_invocations($invocations);
    $journey->declare_challenges($challenges) if %$challenges;
    onpc_gdm::reattach_functional();
    if ($step eq 'locker' || $step eq 'unlock') {
        locker_unlock($journey, 'child', $step eq 'locker' ? 'unlocked' : 'unlocked-at-once');
    } elsif ($step =~ /\Astation-/) {
        _consume_input_receipt($journey, 'station-greeter');
        testapi::send_key('shift') if $provider eq 'sddm';
        _consume_input_receipt($journey, 'station-tile');
    } elsif ($step eq 'launcher') {
        _key($journey, 'launcher-ready', 'alt-f1');
        _consume_input_receipt($journey, 'launcher-search');
        testapi::type_string('Oh No! Parent Control');
        _key($journey, 'launcher-result', 'ret');
        $journey->seen($_) for qw(parent-notice parent-close parent-closed);
    } elsif ($step eq 'parent-notice') {
        sign_in($journey, 'parent');
        $journey->seen($_) for qw(parent-command parent-window parent-platform);
    } else {
        sign_in($journey, 'child');
        $journey->seen($_) for qw(overlay-launch overlay-notice overlay-close overlay-closed overlay-exit
            overlay-desktop overlay-relaunch overlay-reentry reboot-requested);
        $journey->consume_observation('reboot-greeter', $journey->invoke('reboot-greeter'));
    }
    $journey->finish();
}

# Parent opens on Plasma and selects the child.
sub _select_child {
    my ($journey) = @_;
    $journey->seen($_) for qw(parent-command parent-window);
    my $selected = onpc_parent::select_child($journey, 'child', $journey->seen('child-picker-opened'),
        'child-picker-opened', 'child-choice-highlighted', 'parent-selected');
    $journey->consume_observation('parent-selected', $selected);
}

# Parent gives the child the declared daily minutes on Plasma.
sub _limits {
    my ($journey) = @_;
    _select_child($journey);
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

sub run_fedora_return {
    die 'plasma:return-plan' unless @_ == 3;
    my $journey = _journey('fedora-plasma-return', @_, 2);
    $journey->{provider} = 'plasmalogin';
    $journey->seen('fresh-entry-guard');
    sign_in($journey, 'child', 'fresh', undef, 'desktop');
    $journey->seen($_) for qw(open-work work-opened);
    _key($journey, 'focus-draft', 'end');
    _key($journey, 'start-draft', 'a');
    _consume_input_receipt($journey, 'unsaved');
    $journey->seen($_) for qw(switch-lock switch-return return-entry-guard);
    sign_in($journey, 'child', 'return', undef, 'desktop');
    _key($journey, 'resume', 'b');
    _consume_input_receipt($journey, 'continued');
    $journey->finish();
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

# Riley starts at zero daily time. After approval, refresh the grant and
# read back the saved settings in Jamie's original Parent window.
sub run_station_approval {
    onpc_progress::operation('Qualifying a real approval from the station opened at SDDM');
    my ($exchange, $invocations, $challenges, $request) = @_;
    die 'sddm:plan' unless @_ == 4 && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,75,1';
    my $journey = _journey('kubuntu-station-approval', $exchange, $invocations, $challenges, 3);
    $journey->{kiosk_request} = $request;
    my @choices = ('fixture-child', 'fixture-parent', 75, 1);
    sign_in($journey, 'parent');
    _limits($journey);
    $journey->seen($_) for qw(parent-lock parent-switch);
    enter_station($journey);
    onpc_request_flow::prepare($journey, 'new', 'open', 'observed', @choices, 'kiosk');
    onpc_request_flow::approve($journey, @choices, 'automatic');
    sign_in($journey, 'parent', 'return', undef, 'desktop');
    $journey->seen($_) for qw(approved-balance return-parent-selected cancel-lock cancel-switch);
    enter_station($journey->scope('cancel'));
    $journey->seen($_) for qw(cancel-child cancel-request-tab cancel-action cancel-returned);
    sign_in($journey, 'parent', 'resume', undef, 'desktop');
    $journey->finish();
}

# Riley starts at zero daily time: a wrong password, then the right one refused.
# With 30 minutes from Jamie Riley signs in, locks and returns to SDDM. Jamie
# then prepares the feedback draft and exports diagnostics once (FEED08).
sub run_diagnostic_export {
    onpc_progress::operation('Qualifying the diagnostics export after SDDM sign-in results');
    die 'sddm:plan' unless @_ == 3;
    my $journey = _journey('kubuntu-diagnostic-export', @_, 6);
    sign_in($journey, 'parent');
    _limits($journey);
    $journey->seen('parent-logout');
    sign_in($journey, 'child', 'child-wrong', undef, 'wrong');
    sign_in($journey, 'child', 'child-zero', undef, 'time-denied');
    _visit($journey, 'grant');
    $journey->seen('grant-logout');
    sign_in($journey, 'child', 'child', undef, 'desktop');
    $journey->seen($_) for qw(child-lock child-return);
    _report($journey);
    $journey->finish();
}

sub run_ubuntu {
    onpc_progress::operation('Qualifying SDDM selected on Ubuntu and GDM automatic sign-in');
    die 'sddm:plan' unless @_ == 3;
    my $journey = _journey('ubuntu-sddm-sign-in', @_, 1);
    # Each owned display-manager or automatic sign-in change takes effect at
    # the controller's next reboot, which also ends Parent's Plasma session.
    $journey->seen($_) for qw(install-sddm select-sddm);
    sign_in($journey, 'parent', 'parent', 'plasma', 'desktop');
    _limits($journey);
    $journey->seen($_) for qw(restore-gdm gdm-greeter gdm-exemptions autologin-enable autologin-refused
        autologin-restore);
    $journey->finish();
}

1;
