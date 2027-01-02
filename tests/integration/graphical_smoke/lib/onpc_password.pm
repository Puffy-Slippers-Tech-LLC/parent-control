package onpc_password;
use strict;
use warnings;
use onpc_progress ();
use testapi ();
use JSON::PP ();

# Only public testapi entry points. The controller pins this source and keeps
# ALL automatic backend screenshots/logs private. NOVIDEO is not a screenshot
# switch; this helper cannot prevent os-autoinst's automatic failure captures.
my %variables = (
    parent => '_SECRET_ONPC_PARENT_PASSWORD',
    child => '_SECRET_ONPC_CHILD_PASSWORD',
    'other-parent' => '_SECRET_ONPC_OTHER_PARENT_PASSWORD',
    'second-parent' => '_SECRET_ONPC_OTHER_PARENT_PASSWORD',
    'other-child' => '_SECRET_ONPC_OTHER_CHILD_PASSWORD',
);
my %prompts = (
    gdm => 'onpc-gdm',
    polkit => 'onpc-polkit',
    lock => 'onpc-lock',
);
my $failed = 0;
my $authentication_started = 0;
my $functional_started = 0;
my $functional_input_started = 0;
my %challenges_used;
my $active_challenge;

sub enter_gdm_challenge {
    my ($journey, $id, @wrong) = @_;
    return enter_sign_in_challenge($journey, $id, 'gdm', @wrong);
}

# Explicit UI19 binding for graphical sign-in. A used identity is never
# cleared, and any uncertainty poisons every later secret route.
sub enter_sign_in_challenge {
    onpc_progress::operation('Qualifying and consuming the declared password challenge');
    my ($journey, $id, $surface, $wrong) = @_;
    die "secret:input-refused\n" if $failed;
    my $ok = eval {
        die 'secret:challenge' unless defined($surface) && !ref($surface)
            && ($surface eq 'gdm' || $surface eq 'sddm' || $surface eq 'plasmalogin' || $surface eq 'plasma-locker')
            && (@_ == 3 || @_ == 4 && $surface ne 'plasma-locker' && defined($wrong) && $wrong eq 'wrong')
            && ref($journey) eq 'onpc_journey'
            && !$journey->{review} && defined($id) && !$challenges_used{$id}
            && ref($journey->{challenges}) eq 'HASH'
            && ref($journey->{challenges}{$id}) eq 'ARRAY';
        $challenges_used{$id} = 1;
        # The compatibility route has no explicit identity and may never be
        # used to obtain another authentication after an explicit challenge.
        $functional_started = 1;
        $functional_input_started = 1;
        my ($role, $first, $second) = @{$journey->{challenges}{$id}};
        die 'secret:challenge' if ($surface eq 'sddm' || $surface eq 'plasmalogin')
            && $role ne 'parent' && $role ne 'child' && $role ne 'other-child';
        die 'secret:challenge' if $surface eq 'plasma-locker' && $role ne 'child';
        $authentication_started = 1;
        die 'secret:console' unless testapi::current_console() eq 'sut';
        die 'secret:video-policy' unless testapi::get_var('NOVIDEO', 0) eq '1';
        my $proof;
        for my $entry ([$first, 'qualified'], [$second, 'rechecked']) {
            my ($stage, $check) = @$entry;
            $proof = $journey->invoke($stage);
            my $context = $proof->{challenge};
            die 'secret:recipient' unless keys(%$proof) == 2
                && ref($context) eq 'HASH' && keys(%$context) == 4
                && ($context->{id} // '') eq $id && ($context->{role} // '') eq $role
                && ($context->{surface} // '') eq $surface && ($context->{check} // '') eq $check;
        }
        $active_challenge = {journey => $journey, id => $id, role => $role,
                             stage => $second, proof => $proof, wrong => defined($wrong)};
        type_fixture_secret($role, $journey, $proof, $id);
        1;
    };
    unless ($ok) {
        $failed = 1;
        undef $active_challenge;
        die "secret:input-failed\n";
    }
    return 1;
}

sub enter_parent_gdm_password {
    onpc_progress::operation('Qualifying the Parent password recipient');
    return _enter_functional_gdm_password('parent', @_);
}

# Lock authority is independent of every GDM receipt. The opaque lock window
# and field must agree in two ordered durable acknowledgements before UI19.
# An explicit wrong attempt has its own challenge ID and `wrong-` proofs, so
# the right password can follow once after the caller reads the same lock.
sub enter_lock_password {
    onpc_progress::operation('Qualifying and consuming the intended lock credential');
    my ($journey, $role, $wrong) = @_;
    die "secret:input-refused\n" if $failed;
    my $ok = eval {
        die 'secret:lock-binding' unless (@_ == 2 || @_ == 3 && defined($wrong) && $wrong eq 'wrong')
            && ref($journey) eq 'onpc_journey'
            && !$journey->{review} && ($role eq 'child' || $role eq 'parent');
        my $prefix = defined($wrong) ? 'wrong-' : '';
        my $id = 'lock-' . $role . (defined($wrong) ? '-wrong' : '');
        die 'secret:challenge-replay' if $challenges_used{$id};
        $challenges_used{$id} = 1;
        $authentication_started = $functional_started = $functional_input_started = 1;
        die 'secret:console' unless testapi::current_console() eq 'sut';
        die 'secret:video-policy' unless testapi::get_var('NOVIDEO', 0) eq '1';
        require onpc_desktop_session;
        my $proof = onpc_desktop_session::lock_recipient($journey, $prefix, $role);
        $active_challenge = {journey => $journey, id => $id, role => $role,
                             stage => $prefix . 'lock-recipient-rechecked', proof => $proof,
                             wrong => defined($wrong)};
        type_fixture_secret($role, $journey, $proof, $id);
        1;
    };
    unless ($ok) {
        $failed = 1;
        undef $active_challenge;
        die "secret:input-failed\n";
    }
    return 1;
}

# Fixed MATE binding: controller checks opaque same-challenge identity and the
# exact administrator/child/request at both durable checkpoints. Any failure
# poisons all subsequent secret routes, including uncertain type_password.
sub homework_request {
    my ($journey, $surface) = @_;
    return 0 unless ($journey->{prefix} // '') =~
        /\Ahomework-game-cycle-([12])-(earn|more|home|break|visit|recovery)\z/;
    my ($cycle, $row) = ($1, $2);
    return 0 unless ($journey->{stage_prefix} // '') eq "cycle-$cycle-$row-";
    my $first = $cycle == 1 ? 'parent' : 'other-parent';
    my $second = $cycle == 1 ? 'other-parent' : 'parent';
    my %rows = (
        earn => ['overlay', $first, 600, 1], more => ['kiosk', $second, 300, 1],
        home => ['overlay', $first, 900, 0], break => ['kiosk', $second, 480, 1],
        visit => ['kiosk', $first, 480, $cycle == 1 ? 1 : 0],
        recovery => ['kiosk', $second, 1200, $cycle == 2 ? 1 : 0]);
    my ($expected_surface, @expected) = @{$rows{$row}};
    my $request = $journey->{$surface eq 'kiosk' ? 'kiosk_request' : 'overlay_request'};
    return $surface eq $expected_surface && ref($request) eq 'ARRAY'
        && join(',', @$request) eq join(',', 'other-child', @expected);
}

sub family_request {
    my ($journey, $surface) = @_;
    return 0 unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && $surface =~ /\A(?:kiosk|overlay)\z/;
    my ($visit) = ($journey->{prefix} // '') =~ /\Afamily-routines-visit-([1-4])-request\z/;
    return 0 unless defined($visit) && ($journey->{stage_prefix} // '') eq "visit-$visit-request-";
    my @rows = (['overlay', 'other-child', 'other-parent', 6000, 1],
                ['kiosk', 'child', 'parent', 7200, 1],
                ['overlay', 'child', 'other-parent', 900, 0],
                ['kiosk', 'other-child', 'parent', 7200, 0]);
    my ($expected_surface, @binding) = @{$rows[$visit - 1]};
    my $request = $journey->{$surface . '_request'};
    return $surface eq $expected_surface && ref($request) eq 'ARRAY'
        && join(',', @$request) eq join(',', @binding);
}

sub minecraft_access_request {
    my ($journey) = @_;
    return @_ == 1 && ref($journey) eq 'onpc_journey'
        && ($journey->{prefix} // '') eq 'minecraft-access-approved'
        && ($journey->{stage_prefix} // '') eq 'approved-'
        && ref($journey->{overlay_request}) eq 'ARRAY'
        && join(',', @{$journey->{overlay_request}}) eq 'other-child,parent,900,1';
}

sub lunar_access_request {
    my ($journey) = @_;
    return 0 unless @_ == 1 && ref($journey) eq 'onpc_journey';
    my ($row) = ($journey->{prefix} // '') =~ /\Alunar-access-(time-only|included|replacement)\z/;
    return defined($row) && ($journey->{stage_prefix} // '') eq "$row-"
        && ref($journey->{overlay_request}) eq 'ARRAY'
        && join(',', @{$journey->{overlay_request}}) eq
            'other-child,parent,900,' . ($row eq 'included' ? '1' : '0');
}

# The finite overlay requests of cases 271, 275 and 276.
# plasma_panel_toggle: ten minutes with soft apps from Riley's Plasma panel,
# approved in each of the two reminder intervals; plasma_widget_absence: the
# same request once, unscoped, from the window opened by command.
sub plasma_panel_request {
    my ($journey) = @_;
    return 0 unless @_ == 1 && ref($journey) eq 'onpc_journey' && ($journey->{prefix} // '') =~
        /\A(?:kubuntu|fedora)-(?:plasma-panel(?:-toggle)?-(first|second)|limits-without-widget)\z/;
    return ($journey->{stage_prefix} // '') eq (defined($1) ? "$1-" : '') && ref($journey->{overlay_request}) eq 'ARRAY'
        && join(',', @{$journey->{overlay_request}}) eq 'child,parent,600,1';
}

sub saved_time_daily_request {
    my ($journey) = @_;
    return 0 unless @_ == 1 && ref($journey) eq 'onpc_journey';
    my %bindings = ('overlay-daily-deadline' => 'child,parent,0,0', 'overlay-daily-choice' => 'child,parent,0,1',
                    'midnight-running-request' => 'child,parent,7200,0', 'midnight-rest-request' => 'child,parent,0,0');
    my ($binding, $row) = ($journey->{prefix} // '') =~ /\Asaved-time-([a-z-]+-([a-z]+))\z/;
    return defined($row) && exists($bindings{$binding}) && ($journey->{stage_prefix} // '') eq "$row-"
        && ref($journey->{overlay_request}) eq 'ARRAY'
        && join(',', @{$journey->{overlay_request}}) eq $bindings{$binding};
}

sub game_permission_request {
    my ($journey, $surface) = @_;
    return 0 unless @_ == 2 && ref($journey) eq 'onpc_journey'
        && $surface =~ /\A(?:kiosk|overlay)\z/;
    my ($retained_mode) = ($journey->{prefix} // '') =~ /\Aretained-game-denial-(windowed|fullscreen)-grant\z/;
    if (defined($retained_mode)) {
        my $request = $journey->{overlay_request};
        return $surface eq 'overlay' && ($journey->{stage_prefix} // '') eq "$retained_mode-grant-"
            && ref($request) eq 'ARRAY' && join(',', @$request) eq 'other-child,parent,900,1';
    }
    my ($family, $mode, $row) = ($journey->{prefix} // '') =~
        /\A(game-permission|riley-game-permission)-(windowed|fullscreen)-(first|included|excluded)\z/;
    return 0 unless defined($family)
        && ($family ne 'riley-game-permission' || $mode eq 'windowed')
        && ($surface eq 'kiosk' ? $row eq 'included' : $row ne 'included')
        && ($journey->{stage_prefix} // '') eq "$mode-$row-";
    my $request = $journey->{$surface . '_request'};
    return ref($request) eq 'ARRAY' && join(',', @$request) eq
        (($family eq 'riley-game-permission' ? 'child' : 'other-child')
         . ',parent,900,' . ($row eq 'excluded' ? '0' : '1'));
}

sub request_exit_approval {
    my ($journey, $surface) = @_;
    return 0 unless @_ == 2 && ref($journey) eq 'onpc_journey' && defined($surface)
        && ($surface eq 'kiosk' || $surface eq 'overlay')
        && ($journey->{prefix} // '') eq "${surface}-request-exit-case"
        && ($journey->{stage_prefix} // '') eq '';
    my $request = $journey->{"${surface}_request"};
    return ref($request) eq 'ARRAY' && @$request == 4 && join(',', @$request) eq 'child,parent,75,0';
}

sub overlay_recovery_request {
    my ($journey) = @_;
    return 0 unless @_ == 1 && ref($journey) eq 'onpc_journey'
        && ($journey->{stage_prefix} // '') eq ''
        && ($journey->{prefix} // '') =~ /\Aoverlay-(?:lock|switch|signout|close)-case\z/;
    my $request = $journey->{overlay_request};
    return ref($request) eq 'ARRAY' && @$request == 4
        && join(',', @$request) eq 'child,parent,900,1';
}

sub enter_kiosk_mate_password {
    onpc_progress::operation('Qualifying the kiosk approval password recipient');
    my ($journey, $wrong) = @_;
    die "secret:input-refused\n" if $failed;
    my $ok = eval {
        my $reject = @_ == 2 && defined($wrong) && $wrong eq 'wrong';
        my $chinese = @_ == 2 && defined($wrong) && $wrong =~ /\Achinese-(?:first|second)\z/;
        my $long_request = @_ == 2 && defined($wrong) && $wrong eq 'long-request';
        my $profile_480 = ($journey->{prefix} // '') =~
                /\A(?:daily-soft-profile|reminder-notifications)-profile-request\z/
            && ($journey->{stage_prefix} // '') eq 'profile-request-';
        my $profile_request = @_ == 2 && defined($wrong)
            && ($wrong =~ /\Arequest-(?:120|180|240|1200)\z/
                || $profile_480 && $wrong eq 'request-480');
        my $composed = @_ == 2 && defined($wrong) && $wrong eq 'bound-request';
        my $role = 'parent';
        if ($composed) {
            my $request = $journey->{kiosk_request};
            my $delayed = ($journey->{prefix} // '') =~ /\Akiosk-delayed-approval-(first|second)\z/
                && ($journey->{stage_prefix} // '') eq $1 . '-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,30,0';
            my $temporary_access = ($journey->{prefix} // '') =~ /\Aflatpak-temporary-access-(first|included|replacement)\z/
                && ($journey->{stage_prefix} // '') eq $1 . '-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq
                    ($1 eq 'included' ? 'other-child,other-parent,900,1' : 'other-child,parent,300,0');
            $temporary_access ||= ($journey->{prefix} // '') =~ /\Anative-(?:command|files)-kiosk-temporary-access-(first|included|replacement)\z/
                && ($journey->{stage_prefix} // '') eq $1 . '-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq
                    ($1 eq 'included' ? 'other-child,other-parent,900,1' : 'other-child,parent,30,0');
            # Grant access edits the allowance during its grant, so soft apps stay blocked.
            my ($grant_case) = ($journey->{prefix} // '') =~ /\A(grant-access|revocation)-case-request\z/;
            my $grant_access = defined($grant_case)
                && ($journey->{stage_prefix} // '') eq 'request-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq
                    'other-child,parent,1200,' . ($grant_case eq 'grant-access' ? '0' : '1');
            my $daily_dominant = ($journey->{prefix} // '') =~
                    /\A(?:time-profiles-dominant|game-time-extension)-profile-request\z/
                && ($journey->{stage_prefix} // '') eq 'profile-request-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,600,0';
            my $app_restart = ($journey->{prefix} // '') =~ /\A(?:app-restart-active|sign-out-in-active|reboot-active|suspend-wake-active)-request\z/
                && ($journey->{stage_prefix} // '') eq 'request-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'other-child,parent,1200,1';
            my $idle = ($journey->{prefix} // '') =~ /\Aidle-active-expired-(request|recovery)\z/
                && ($journey->{stage_prefix} // '') eq $1 . '-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq
                    ($1 eq 'request' ? 'other-child,parent,600,1' : 'other-child,parent,1200,1');
            my $app_transition = ($journey->{prefix} // '') eq 'app-rule-changes-soft-opening'
                && ($journey->{stage_prefix} // '') eq 'soft-opening-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'other-child,parent,900,1';
            my $process_update = ($journey->{prefix} // '') =~ /\Aupdate-(?:process|session|reboot)-case-request\z/
                && ($journey->{stage_prefix} // '') eq 'request-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'other-child,parent,1200,0';
            my $work_recovery = ($journey->{prefix} // '') eq 'grant-work-recovery'
                && ($journey->{stage_prefix} // '') eq ''
                && ref($request) eq 'ARRAY' && join(',', @$request) =~ /\Achild,parent,1200,[01]\z/;
            $work_recovery ||= ($journey->{prefix} // '') eq 'kiosk-service-recovery'
                && ($journey->{provider} // '') =~ /\A(?:sddm|plasmalogin)\z/
                && ($journey->{stage_prefix} // '') eq ''
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,1200,1';
            my $expired_restart = ($journey->{prefix} // '') =~ /\A(?:app-restart|sign-out-in|reboot|suspend-wake)-expired\z/
                && ($journey->{stage_prefix} // '') eq ''
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,1200,0';
            # E2E-022 on Plasma (onpc_plasma_lifecycle): station grants, scoped or not.
            $expired_restart ||= ($journey->{prefix} // '') =~
                    /\A(?:kubuntu|fedora)-(?:reboot-active|idle-active-expired|suspend-wake-(?:active|expired))(?:-(profile-request|request|recovery))?\z/
                && ($journey->{stage_prefix} // '') eq (defined($1) ? "$1-" : '');
            # E2E-076 (onpc_plasma_expiry_station): the first grant under `grant-`, the recovery unscoped.
            $expired_restart ||= ($journey->{prefix} // '') =~ /\A(?:kubuntu|fedora)-plasma-expiry-station(?:-(grant))?\z/
                && ($journey->{stage_prefix} // '') eq (defined($1) ? "$1-" : '');
            # E2E-079 (onpc_plasma_widget_absence): the first grant under `limit-`, the recovery unscoped.
            $expired_restart ||= ($journey->{prefix} // '') =~ /\A(?:kubuntu|fedora)-limits-after-widget-crash(?:-(limit))?\z/
                && ($journey->{stage_prefix} // '') eq (defined($1) ? "$1-" : '');
            my $expired_daily = ($journey->{prefix} // '') eq 'expired-daily-replacement'
                && ($journey->{stage_prefix} // '') eq ''
                && ref($request) eq 'ARRAY' && join(',', @$request) =~ /\Achild,parent,1200,[01]\z/;
            my $daily_soft = ($journey->{prefix} // '') eq 'daily-soft-profile-station'
                && ($journey->{stage_prefix} // '') eq 'station-'
                && ref($request) eq 'ARRAY' && join(',', @$request) =~ /\Achild,parent,1200,[01]\z/;
            my $offline = ($journey->{prefix} // '') eq 'offline-approvals-station'
                && ($journey->{stage_prefix} // '') eq 'station-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,1200,1';
            my $station_close = ($journey->{prefix} // '') eq 'station-close-case'
                && ($journey->{stage_prefix} // '') eq ''
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,900,1';
            my $active_grant_disable = ($journey->{prefix} // '') eq 'active-grant-disable-engineering'
                && ($journey->{provider} // '') eq 'plasmalogin'
                && ($journey->{stage_prefix} // '') eq ''
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,1200,1';
            my $combined_countdown = ($journey->{prefix} // '') eq 'countdown-combined-profile-request'
                && ($journey->{stage_prefix} // '') eq 'profile-request-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,240,0';
            my $calendar = ($journey->{prefix} // '') eq 'ordinary-rest-of-day-request'
                && ($journey->{stage_prefix} // '') eq 'request-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,0,0';
            $calendar ||= ($journey->{prefix} // '') eq 'ordinary-fixed-grant-request'
                && ($journey->{stage_prefix} // '') eq 'request-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,1200,0';
            $calendar ||= ($journey->{prefix} // '') =~ /\A(?:spring-forward|fall-back)-paired-grants-(jordan|riley)-request\z/
                && ($journey->{stage_prefix} // '') eq $1 . '-request-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq
                    ($1 eq 'jordan' ? 'other-child,parent,0,0' : 'child,parent,600,0');
            $calendar ||= ($journey->{prefix} // '') eq 'saved-time-kiosk-pause-reuse-final'
                && ($journey->{stage_prefix} // '') eq 'final-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,0,0';
            my $game = ($journey->{prefix} // '') =~ /\Agame-(?:expiry|fullscreen)-request\z/
                && ($journey->{stage_prefix} // '') eq 'request-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'other-child,parent,600,1';
            my $reminders = ($journey->{prefix} // '') =~ /\Areminder-notifications-(first|enabled|disabled|persistence|after)\z/
                && ($journey->{stage_prefix} // '') eq $1 . '-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,'
                    . ($1 eq 'first' ? 240 : $1 eq 'persistence' ? 600 : 480) . ',0';
            $game ||= ($journey->{prefix} // '') =~ /\Agame-access-(request|recovery)\z/
                && ($journey->{stage_prefix} // '') eq $1 . '-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq
                    ($1 eq 'request' ? 'other-child,parent,600,1' : 'other-child,parent,1200,1');
            $game ||= ($journey->{prefix} // '') eq 'game-time-extension-profile-request'
                && ($journey->{stage_prefix} // '') eq 'profile-request-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,480,0';
            my $saved_work = ($journey->{prefix} // '') =~ /\Arepeated-saved-work-(request|recovery)\z/
                && ($journey->{stage_prefix} // '') eq $1 . '-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq
                    ($1 eq 'request' ? 'other-child,parent,600,1' : 'other-child,parent,1200,1');
            my $saved_time = ($journey->{prefix} // '') =~ /\Asaved-time-(?:kiosk|overlay)\z/
                && ($journey->{stage_prefix} // '') eq ''
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,600,0';
            $saved_time ||= ($journey->{prefix} // '') eq 'saved-time-retained-unlock'
                && ($journey->{stage_prefix} // '') eq ''
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,300,1';
            $saved_time ||= ($journey->{prefix} // '') =~
                /\Asaved-time-(?:kiosk-pause-reuse|overlay-pause)-profile-request\z/
                && ($journey->{stage_prefix} // '') eq 'profile-request-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,1200,0';
            $saved_time ||= ($journey->{prefix} // '') =~ /\Asaved-time-reboot-fresh-login-(first|immediate|extra)\z/
                && ($journey->{stage_prefix} // '') eq $1 . '-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,'
                    . ($1 eq 'first' ? 480 : $1 eq 'immediate' ? 600 : 300) . ',1';
            $saved_time ||= ($journey->{prefix} // '') eq 'saved-time-kiosk-pause-reuse-save'
                && ($journey->{stage_prefix} // '') eq 'save-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,300,0';
            $saved_time ||= ($journey->{prefix} // '') eq 'saved-time-away-daily-save'
                && ($journey->{stage_prefix} // '') eq 'save-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,1200,0';
            $saved_time ||= ($journey->{prefix} // '') =~ /\Asaved-time-overlay-daily-(save|more)\z/
                && ($journey->{stage_prefix} // '') eq $1 . '-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq
                    ($1 eq 'save' ? 'child,parent,900,1' : 'child,parent,600,1');
            $saved_time ||= ($journey->{prefix} // '') =~ /\Asaved-time-(?:runs-out|midnight-saved)-save\z/
                && ($journey->{stage_prefix} // '') eq 'save-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,900,0';
            # onpc_sddm::save_time: 15 saved minutes with soft apps.
            $saved_time ||= ($journey->{prefix} // '') =~
                /\A(?:kubuntu|fedora)-(?:plasma-station-saved-time|greeter-sign-in|retained-return)-save\z/
                && ($journey->{stage_prefix} // '') eq 'save-'
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,900,1';
            # E2E-076 (onpc_plasma_station_saved_time): five minutes to use now.
            $saved_time ||= ($journey->{prefix} // '') =~ /\A(?:kubuntu|fedora)-plasma-station-saved-time\z/
                && ($journey->{stage_prefix} // '') eq ''
                && ref($request) eq 'ARRAY' && join(',', @$request) eq 'child,parent,300,0';
            $game ||= game_permission_request($journey, 'kiosk');
            my $homework = homework_request($journey, 'kiosk');
            die 'secret:challenge' unless (family_request($journey, 'kiosk') || request_exit_approval($journey, 'kiosk') || $homework || $temporary_access || $delayed || $grant_access || $daily_dominant || $app_restart || $idle || $app_transition || $process_update || $work_recovery || $expired_restart || $expired_daily || $daily_soft || $offline || $station_close || $combined_countdown || $calendar || $game || $reminders || $saved_work || $saved_time ||
                    $active_grant_disable || ($journey->{prefix} // '') =~ /\A(?:kiosk-(?:fresh|retained)-return|kubuntu-(?:station-approval|plasma-locker)|fedora-station-entry|(?:kubuntu|fedora)-(?:fresh-sign-in|direct-unlock|plasma-panel(?:-toggle)?))\z/
                    &&($journey->{stage_prefix} // '') eq '')
                && ref($request) eq 'ARRAY' && @$request == 4
                && $request->[0] =~ /\A(?:child|other-child)\z/
                && $request->[1] =~ /\A(?:parent|other-parent)\z/
                && ($request->[2] =~ /\A(?:30|60|75|120|150|180|240|300|600|900|1200|7200)\z/
                    || ($homework || $reminders || $saved_time || $game) && $request->[2] == 480
                    || $calendar && $request->[2] == 0)
                && ($request->[3] == 0 || $request->[3] == 1);
            $role = $request->[1];
        }
        my $usability = !$chinese && !$long_request && (
            $reject && ($journey->{prefix} // '') eq 'confinement-usability-rejection'
                && ($journey->{stage_prefix} // '') eq 'rejection-'
            || !$reject && ($journey->{prefix} // '') eq 'confinement-usability'
                && ($journey->{stage_prefix} // '') eq '');
        my $baseline = ($journey->{prefix} // '') eq 'baseline-journey-kiosk-rejection' && $reject
            || (($journey->{prefix} // '') eq 'baseline-journey-kiosk-first'
                || ($journey->{prefix} // '') eq 'baseline-journey-kiosk-final') && $long_request
            || ($journey->{prefix} // '') eq 'baseline-journey-kiosk-final'
                && $profile_request && $wrong eq 'request-1200';
        my $isolation = !$reject && !$chinese && !$long_request
            && ($journey->{prefix} // '') =~ /\Achild-isolation-(?:healthy|unavailable|restored)\z/
            && ($journey->{stage_prefix} // '') eq substr($journey->{prefix}, length('child-isolation-')) . '-';
        die 'secret:challenge' if $baseline && (($journey->{stage_prefix} // '') ne
            substr($journey->{prefix}, length('baseline-journey-')) . '-');
        my $binding = $chinese ? substr($wrong, 8) . '-approval' : $reject ? 'rejection' : 'approval';
        my $profile = !$reject && !$chinese && ($profile_request || $long_request || !defined($wrong))
            && (($journey->{prefix} // '') eq 'grant-only-profile'
                && ($journey->{stage_prefix} // '') eq '' && !defined($wrong)
                || ($usability && ($journey->{provider} // '') =~ /\A(?:sddm|plasmalogin)\z/
                    || ($journey->{prefix} // '') eq 'kiosk-optional-artwork'
                    && ($journey->{provider} // '') eq 'plasmalogin'
                    && ($journey->{stage_prefix} // '') eq '')
                && $profile_request && $wrong eq 'request-1200'
                || (($journey->{prefix} // '') eq 'grant-only-profile-profile-request'
                    || ($journey->{prefix} // '') eq 'switch-user-expiry-parent-profile-request'
                    || ($journey->{prefix} // '') eq 'switch-user-expiry-other-child-profile-request')
                && ($journey->{stage_prefix} // '') eq 'profile-request-' && ($profile_request || $long_request)
                || (($journey->{prefix} // '') eq 'delayed-approval-profile-request'
                    || ($journey->{prefix} // '') eq 'kiosk-delayed-approval-profile-request')
                && ($journey->{stage_prefix} // '') eq 'profile-request-'
                && defined($wrong) && $wrong eq 'request-1200'
                || (($journey->{prefix} // '') eq 'countdown-grant-profile-request'
                    || ($journey->{prefix} // '') eq 'natural-reminder-profile-request')
                && ($journey->{stage_prefix} // '') eq 'profile-request-' && $long_request
                || (($journey->{prefix} // '') eq 'grant-work-recovery-profile-request'
                    || ($journey->{prefix} // '') eq 'expired-daily-replacement-profile-request'
                    || ($journey->{prefix} // '') =~ /\A(?:app-restart|sign-out-in|reboot|suspend-wake)-expired-profile-request\z/)
                && ($journey->{stage_prefix} // '') eq 'profile-request-' && $long_request
                || ($journey->{prefix} // '') eq 'saved-time-retained-unlock-profile-request'
                && ($journey->{stage_prefix} // '') eq 'profile-request-'
                && defined($wrong) && $wrong eq 'request-1200'
                || ($journey->{prefix} // '') eq 'time-profiles-grant-profile-request'
                && ($journey->{stage_prefix} // '') eq 'profile-request-'
                && defined($wrong) && $wrong eq 'request-1200'
                || ($journey->{prefix} // '') eq 'active-grant-disable-engineering'
                && ($journey->{stage_prefix} // '') eq ''
                && defined($wrong) && $wrong eq 'request-1200'
                || $profile_480
                && ($profile_request && $wrong eq 'request-480' || $long_request)
                || ($journey->{prefix} // '') eq 'panel-request-case-profile-request'
                && ($journey->{stage_prefix} // '') eq 'profile-request-'
                && defined($wrong) && $wrong eq 'request-1200'
                || ($journey->{prefix} // '') eq 'suspend-active-grant-profile-request'
                && ($journey->{stage_prefix} // '') eq 'profile-request-'
                && defined($wrong) && $wrong eq 'request-1200'
                || ($journey->{prefix} // '') eq 'suspend-expired-grant-profile-request'
                && ($journey->{stage_prefix} // '') eq 'profile-request-' && $long_request);
        my $id = ($baseline || $isolation || $profile || $composed ? ($journey->{stage_prefix} // '') : '')
            . 'kiosk-mate-' . ($chinese || $long_request || $profile_request ? $wrong : $binding);
        die 'secret:challenge' unless (@_ == 1 || $reject || $chinese || $long_request || $profile_request || $composed)
            && ref($journey) eq 'onpc_journey'
            && (!$profile_request || $profile || $baseline)
            && ($composed || $profile || $baseline || $isolation || $usability || ($long_request ? (($journey->{prefix} // '') eq 'baseline-app-effects'
                || ($journey->{prefix} // '') eq 'active-grant-disable-engineering'
                || ($journey->{prefix} // '') eq 'active-grant-disable-public'
                || (($journey->{prefix} // '') eq 'natural-access'
                    && ($journey->{stage_prefix} // '') eq '')) :
                ($chinese || ($journey->{prefix} // '') eq 'kiosk-' . $binding
                || ($journey->{prefix} // '') eq 'kiosk-approval-flow'
                || (!$reject && (($journey->{prefix} // '') eq 'kiosk-service-recovery'
                    || ($journey->{prefix} // '') eq 'kiosk-optional-artwork')
                    && ($journey->{stage_prefix} // '') eq '')
                || (!$reject && ($journey->{prefix} // '') eq 'baseline-auth-pause')
                || (!$reject && (($journey->{prefix} // '') eq 'package-removal'
                    || ($journey->{prefix} // '') eq 'revoke-cancel'
                    || ($journey->{prefix} // '') eq 'revocation')))))
            && !$journey->{review} && !$challenges_used{$id};
        $challenges_used{$id} = 1;
        $authentication_started = 1;
        $functional_started = 1;
        $functional_input_started = 1;
        die 'secret:console' unless testapi::current_console() eq 'sut';
        die 'secret:video-policy' unless testapi::get_var('NOVIDEO', 0) eq '1';
        my $proof;
        for my $stage ($binding . '-qualified', $binding . '-rechecked') {
            $proof = $journey->seen($stage);
            die 'secret:recipient' unless ref($proof) eq 'HASH' && keys(%$proof) == 1
                && ($proof->{observed} // '') eq ($journey->{stage_prefix} // '') . $stage;
        }
        $active_challenge = {journey => $journey, id => $id, role => $role,
                             stage => $binding . '-rechecked', proof => $proof, wrong => $reject};
        type_fixture_secret($role, $journey, $proof, $id);
        1;
    };
    unless ($ok) {
        $failed = 1;
        undef $active_challenge;
        die "secret:input-failed\n";
    }
    return 1;
}

# Separate fixed Shell authority: Cancel qualification grants no secret input.
# Same sealed leaf and terminal latch; two durable fresh controller proofs are
# consumed in order and the final reply is consumed before reading the secret.
sub enter_overlay_shell_password {
    onpc_progress::operation('Qualifying the overlay approval password recipient');
    my ($journey, $wrong, $prefix) = @_;
    die "secret:input-refused\n" if $failed;
    my $ok = eval {
        my $reject = (@_ == 2 || @_ == 3) && defined($wrong) && $wrong eq 'wrong';
        $prefix //= $reject ? 'rejection' : 'approval';
        my $baseline = ($journey->{prefix} // '') eq
            'baseline-journey-overlay-' . ($reject ? 'rejection' : 'approval');
        my $delayed = ($journey->{prefix} // '') =~ /\Adelayed-approval-(first|second)\z/;
        if ($delayed) {
            die 'secret:challenge' unless ($journey->{stage_prefix} // '') eq "$1-"
                && ref($journey->{overlay_request}) eq 'ARRAY'
                && join(',', @{$journey->{overlay_request}}) eq 'child,parent,30,0';
        }
        my $panel = ($journey->{prefix} // '') eq 'panel-request-case'
            && ($journey->{stage_prefix} // '') eq ''
            && ref($journey->{overlay_request}) eq 'ARRAY'
            && join(',', @{$journey->{overlay_request}}) =~ /\Achild,(?:parent,300,0|other-parent,300,1)\z/;
        my $temporary_access = ($journey->{prefix} // '') =~ /\A(flatpak-grid|native-(?:grid|desktop))-temporary-access-(first|included|replacement)\z/;
        if ($temporary_access) {
            my ($kind, $row) = ($1, $2);
            my $seconds = $kind =~ /\Anative-/ ? 30 : 300;
            die 'secret:challenge' unless ($journey->{stage_prefix} // '') eq "$row-"
                && ref($journey->{overlay_request}) eq 'ARRAY'
                && join(',', @{$journey->{overlay_request}}) eq
                    ($row eq 'included' ? 'other-child,other-parent,900,1' : "other-child,parent,$seconds,0");
        }
        my $offline = ($journey->{prefix} // '') eq 'offline-approvals-overlay'
            && ($journey->{stage_prefix} // '') eq 'overlay-'
            && ref($journey->{overlay_request}) eq 'ARRAY'
            && join(',', @{$journey->{overlay_request}}) eq 'child,parent,900,1';
        my $game = ($journey->{prefix} // '') eq 'game-time-extension'
            && ($journey->{stage_prefix} // '') eq ''
            && ref($journey->{overlay_request}) eq 'ARRAY'
            && join(',', @{$journey->{overlay_request}}) eq 'child,parent,75,0';
        my $saved_time = ($journey->{prefix} // '') eq 'saved-time-overlay-pause'
            && ($journey->{stage_prefix} // '') eq ''
            && ref($journey->{overlay_request}) eq 'ARRAY'
            && join(',', @{$journey->{overlay_request}}) eq 'child,parent,900,1';
        my $game_permission = game_permission_request($journey, 'overlay');
        my $minecraft_access = minecraft_access_request($journey);
        my $lunar_access = lunar_access_request($journey);
        my $homework = homework_request($journey, 'overlay');
        my $family = family_request($journey, 'overlay');
        my $saved_daily = saved_time_daily_request($journey);
        my $plasma_panel = plasma_panel_request($journey);
        my $composed = (($journey->{prefix} // '') eq 'overlay-approval-return'
            || request_exit_approval($journey, 'overlay') || overlay_recovery_request($journey)
            || $delayed || $panel || $temporary_access || $offline || $game || $saved_time || $game_permission || $minecraft_access || $lunar_access || $homework || $family || $saved_daily || $plasma_panel) && !$reject;
        my $role = 'parent';
        if ($composed) {
            my $binding = $journey->{overlay_request};
            die 'secret:challenge' unless ref($binding) eq 'ARRAY' && @$binding == 4
                && $binding->[0] =~ /\A(?:child|other-child)\z/
                && $binding->[1] =~ /\A(?:parent|other-parent)\z/
                && ($binding->[2] =~ /\A(?:30|60|75|120|150|180|300|900)\z/
                    || $saved_daily && $binding->[2] =~ /\A(?:0|600|7200)\z/
                    || ($homework || $plasma_panel) && $binding->[2] == 600
                    || $family)
                && ($binding->[3] == 0 || $binding->[3] == 1);
            $role = $binding->[1];
        }
        die 'secret:challenge' if $baseline && (($journey->{stage_prefix} // '') ne
            'overlay-' . ($reject ? 'rejection' : 'approval') . '-');
        my $id = ($baseline || $delayed || $temporary_access || $offline || $game_permission || $minecraft_access || $lunar_access || $homework || $family || $saved_daily || $plasma_panel ? $journey->{stage_prefix} : '')
            . 'overlay-shell-' . ($reject ? 'rejection' : 'approval');
        die 'secret:challenge' unless (@_ == 1 || $reject) && ref($journey) eq 'onpc_journey'
            && $prefix =~ /\A[a-z][a-z0-9-]*\z/
            && (($journey->{prefix} // '') eq ($reject ? 'overlay-rejection' : 'overlay-approved-exit')
                || ($journey->{prefix} // '') eq 'overlay-approval-flow' || $baseline || $composed)
            && !$journey->{review} && !$challenges_used{$id};
        $challenges_used{$id} = 1;
        $authentication_started = $functional_started = $functional_input_started = 1;
        die 'secret:console' unless testapi::current_console() eq 'sut';
        die 'secret:video-policy' unless testapi::get_var('NOVIDEO', 0) eq '1';
        my $proof;
        for my $stage ($prefix . '-qualified', $prefix . '-rechecked') {
            $proof = $journey->seen($stage);
            die 'secret:recipient' unless ref($proof) eq 'HASH' && keys(%$proof) == 1
                && ($proof->{observed} // '') eq ($journey->{stage_prefix} // '') . $stage;
        }
        $active_challenge = {journey => $journey, id => $id, role => $role,
                             stage => $prefix . '-rechecked', proof => $proof, wrong => $reject};
        type_fixture_secret($role, $journey, $proof, $id);
        1;
    };
    unless ($ok) {
        $failed = 1;
        undef $active_challenge;
        die "secret:input-failed\n";
    }
    return 1;
}

sub enter_standard_gdm_password {
    onpc_progress::operation('Qualifying the standard-account password recipient');
    return _enter_functional_gdm_password('other-child', @_);
}

sub _enter_functional_gdm_password {
    my ($role, $journey) = @_;
    if ($failed || $functional_started) {
        $failed = 1;
        die "secret:input-refused\n";
    }
    $authentication_started = 1;
    $functional_started = 1;
    my $ok = eval {
        die "secret:arguments\n" unless @_ == 2 && ($role eq 'parent' || $role eq 'other-child')
            && ref($journey) eq 'onpc_journey'
            && !$journey->{review};
        die "secret:console\n" unless testapi::current_console() eq 'sut';
        die "secret:video-policy\n" unless testapi::get_var('NOVIDEO', 0) eq '1';
        # Each fixed controller checkpoint freshly requires the intended
        # identity and sole empty, masked, showing, enabled, focused field.
        # Wrong-recipient rejection is tested separately by harness qualification.
        # No input, action replay or capture occurs between these checks.
        my $prefix = $role eq 'parent' ? '' : 'standard-';
        my $proof;
        for my $stage ($prefix . 'recipient-qualified', $prefix . 'recipient-rechecked') {
            my $reply = $journey->seen($stage);
            die "secret:recipient\n" unless ref($reply) eq 'HASH' && keys(%$reply) == 1
                && defined($reply->{observed}) && $reply->{observed} eq $stage;
            $proof = $reply;
        }
        type_fixture_secret($role, $journey, $proof);
        1;
    };
    unless ($ok) {
        $failed = 1;
        die "secret:input-failed\n";
    }
    return 1;
}

# UI19: consume one explicit fresh recipient proof and type once. The
# caller owns its two checks; the controller owns their recipient/order
# qualification. This leaf neither submits nor infers authentication success.
sub type_fixture_secret {
    onpc_progress::operation('Entering the protected fixture credential');
    my ($role, $journey, $proof, $challenge) = @_;
    if ($failed || (!defined($challenge) && $functional_input_started)) {
        $failed = 1;
        die "secret:input-refused\n";
    }
    $authentication_started = 1;
    $functional_input_started = 1 unless defined($challenge);
    my $ok = eval {
        die "secret:arguments\n" unless (@_ == 3 || @_ == 4)
            && ($role eq 'parent' || $role eq 'other-child'
                || (($role eq 'child' || $role eq 'other-parent' || $role eq 'second-parent') && defined($challenge)))
            && ref($journey) eq 'onpc_journey' && !$journey->{review};
        my $stage;
        my $wrong = 0;
        if (defined($challenge)) {
            my $active = $active_challenge;
            undef $active_challenge; # Consume before accessing the secret API.
            die 'secret:challenge' unless ref($active) eq 'HASH'
                && $active->{journey} == $journey && $active->{id} eq $challenge
                && $active->{role} eq $role && ref($proof) eq 'HASH'
                && $active->{proof} == $proof;
            $stage = $active->{stage};
            $wrong = $active->{wrong} // 0;
        } else {
            $stage = ($role eq 'parent' ? '' : 'standard-') . 'recipient-rechecked';
            die "secret:recipient\n" unless ref($proof) eq 'HASH' && keys(%$proof) == 1
                && ($proof->{observed} // '') eq $stage;
        }
        $journey->consume_observation($stage, $proof);
        die "secret:console\n" unless testapi::current_console() eq 'sut';
        die "secret:video-policy\n" unless testapi::get_var('NOVIDEO', 0) eq '1';
        my $password = testapi::get_required_var($variables{$role});
        die "secret:value\n" unless defined($password) && !ref($password)
            && $password =~ /\A[\x20-\x7e]{1,256}\z/;
        # Fixed public negative fixture, guaranteed different from the frozen
        # credential; no derived secret bytes enter diagnostics or evidence.
        if ($wrong) {
            $password = $password eq 'onpc-wrong-fixture-password'
                ? 'onpc-other-wrong-fixture-password' : 'onpc-wrong-fixture-password';
        }
        testapi::type_password($password);
        1;
    };
    unless ($ok) {
        $failed = 1;
        die "secret:input-failed\n";
    }
    return 1;
}

sub enter_password {
    onpc_progress::operation('Checking the password recipient before secret input');
    $authentication_started = 1;
    $failed = 1;
    die "secret:public-recipient-id-required\n";
}

# Fixed external Linux-console binding. The controller has freshly checked the
# exact fixture echo, password prompt, no-echo login process and pinned recipient
# twice. Consume the durable final receipt before reading the private secret.
# This leaf types once; the caller submits and independently observes the result.
sub enter_vt6_password {
    onpc_progress::operation('Entering the protected terminal credential');
    if ($failed || $functional_input_started) {
        $failed = 1;
        die "secret:input-refused\n";
    }
    $authentication_started = $functional_started = $functional_input_started = 1;
    my ($proof, $boot) = @_;
    my $ok = eval {
        my @checks = qw(vt6_login_process_verified terminal_echo_disabled
            active_vt6_verified vt6_recipient_continuity_verified
            vt6_prompt_text_verified vt6_password_input_authorized);
        die 'secret:recipient' unless @_ == 2 && ref($proof) eq 'HASH'
            && keys(%$proof) == 8 && ($proof->{stage} // '') eq 'vt6-password-text'
            && defined($boot) && !ref($boot) && $boot =~ /\A[0-9a-f]{64}\z/
            && ($proof->{boot_sha256} // '') eq $boot;
        for my $key (@checks) {
            die 'secret:recipient' unless JSON::PP::is_bool($proof->{$key}) && $proof->{$key};
        }
        die 'secret:console' unless testapi::current_console() eq 'sut';
        die 'secret:video-policy' unless testapi::get_var('NOVIDEO', 0) eq '1';
        my $password = testapi::get_required_var($variables{parent});
        die 'secret:value' unless defined($password) && !ref($password)
            && $password =~ /\A[\x20-\x7e]{1,256}\z/;
        die 'secret:console' unless testapi::current_console() eq 'sut';
        die 'secret:video-policy' unless testapi::get_var('NOVIDEO', 0) eq '1';
        testapi::type_password($password);
        1;
    };
    unless ($ok) {
        $failed = 1;
        die "secret:input-failed\n";
    }
    return 1;
}

# Text-console sign-in by command (sign_in_routes.py). The controller proves
# the declared account's VT6 password prompt with echo off; each stage's proof
# authorizes one input, and any uncertainty poisons every later secret route.
my %vt_prompts_used;
sub enter_vt_password {
    onpc_progress::operation('Entering the protected text-console credential');
    die "secret:input-refused\n" if $failed;
    my ($journey, $stage, $proof, $role) = @_;
    my $ok = eval {
        die 'secret:vt-recipient' unless @_ == 4 && ref($journey) eq 'onpc_journey'
            && !$journey->{review} && defined($stage) && !$vt_prompts_used{$stage}++
            && defined($role) && ($role eq 'parent' || $role eq 'other-child')
            && ref($proof) eq 'HASH' && keys(%$proof) == 2
            && ($proof->{observed} // '') eq $stage && ref($proof->{vt_recipient}) eq 'HASH';
        my $recipient = $proof->{vt_recipient};
        die 'secret:vt-recipient' unless keys(%$recipient) == 4
            && ($recipient->{role} // '') eq $role && ($recipient->{console} // '') eq 'tty6'
            && ($recipient->{prompt} // '') eq 'password'
            && JSON::PP::is_bool($recipient->{echo_disabled}) && $recipient->{echo_disabled};
        $journey->consume_observation($stage, $proof);
        $authentication_started = 1;
        die 'secret:console' unless testapi::current_console() eq 'sut';
        die 'secret:video-policy' unless testapi::get_var('NOVIDEO', 0) eq '1';
        my $password = testapi::get_required_var($variables{$role});
        die 'secret:value' unless defined($password) && !ref($password)
            && $password =~ /\A[\x20-\x7e]{1,256}\z/;
        testapi::type_password($password);
        1;
    };
    unless ($ok) {
        $failed = 1;
        die "secret:input-failed\n";
    }
    return 1;
}

sub capture_before_authentication {
    onpc_progress::operation('Capturing the unauthenticated screen');
    $failed = 1;
    die "secret:image-capture-refused\n";
}

sub seal_capture {
    $authentication_started = 1;
}

1;
