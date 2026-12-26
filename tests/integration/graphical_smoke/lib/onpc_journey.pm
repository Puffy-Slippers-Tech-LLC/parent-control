package onpc_journey;
use strict;
use warnings;
use onpc_progress ();
use testapi ();

sub new {
    my ($class, %args) = @_;
    die 'journey:arguments' unless keys(%args) == 3 && ref($args{exchange}) eq 'CODE'
        && defined($args{prefix}) && $args{prefix} =~ /\A[a-z][a-z0-9-]*\z/
        && defined($args{review}) && ($args{review} eq '0' || $args{review} eq '1');
    return bless \%args, $class;
}

# Reuse a leaf's local stage names under an independent caller-owned prefix.
# This adds no lifecycle owner; the parent's exchange retains all guards.
sub scope {
    onpc_progress::operation('Binding an independently named operation scope');
    my ($self, $prefix) = @_;
    die 'journey:scope' unless @_ == 2 && ref($self) eq 'onpc_journey'
        && defined($prefix) && $prefix =~ /\A[a-z][a-z0-9-]*\z/;
    my $section = onpc_journey->new(exchange => sub {
        $self->{exchange}->($prefix . '-' . $_[0], @_[1 .. $#_]);
    }, prefix => $self->{prefix} . '-' . $prefix, review => $self->{review});
    $section->{stage_prefix} = ($self->{stage_prefix} // '') . $prefix . '-';
    $section->{parent_journey} = $self;
    $section->{local_scope} = $prefix;
    $section->{provider} = $self->{provider}; # The attempt's greeter.
    return $section;
}

# Only nonsecret app observations may use review acquisition. Input, password
# recipient, desktop and app-grid helpers always call their own strict matches.
# Review never awards acceptance: the controller still reconciles every match.
sub observe {
    onpc_progress::operation('Waiting for the expected screen');
    die 'journey:image-observation-refused';
}

sub seen {
    my ($self, $stage, $input) = @_;
    die 'journey:previous-failure' if $self->{invocation_failed};
    delete $self->{last_observation};
    testapi::record_info($self->{prefix} . '-' . $stage, $self->{review}
        ? 'Qualification observation; terminal matching remains required.'
        : 'Installed customer surface observed.');
    die 'journey:input-callback' if defined($input) && ref($input) ne 'CODE';
    my $reply = defined($input) ? $self->{exchange}->($stage, undef, $input)
                              : $self->{exchange}->($stage, undef);
    $self->{last_observation} = {stage => $stage, reply => $reply};
    return $reply;
}

# Opt-in finite public-operation invocations. Repeated operations cannot recycle
# either a stage's reply file or another invocation's result.
sub declare_invocations {
    onpc_progress::operation('Binding the declared public operation sequence');
    my ($self, $stages) = @_;
    die 'journey:invocation-plan' if exists($self->{invocations});
    die 'journey:invocation-plan' unless ref($stages) eq 'ARRAY' && @$stages;
    my %unique;
    for my $stage (@$stages) {
        die 'journey:invocation-plan' unless defined($stage)
            && $stage =~ /\A[a-z][a-z0-9-]*\z/ && !$unique{$stage}++;
    }
    $self->{invocations} = [@$stages];
    $self->{invocation_index} = 0;
}

sub declare_challenges {
    onpc_progress::operation('Binding the declared authentication challenges');
    my ($self, $bindings) = @_;
    die 'journey:challenge-plan' if exists($self->{challenges}) || $self->{review};
    die 'journey:challenge-plan' unless ref($bindings) eq 'HASH' && keys(%$bindings)
        && ref($self->{invocations}) eq 'ARRAY';
    my %stages;
    my %copy;
    for my $id (keys %$bindings) {
        my $binding = $bindings->{$id};
        die 'journey:challenge-plan' unless $id =~ /\A[a-z][a-z0-9-]*\z/
            && ref($binding) eq 'ARRAY' && @$binding == 3
            && ($binding->[0] eq 'parent' || $binding->[0] eq 'second-parent'
                || $binding->[0] eq 'other-child' || $binding->[0] eq 'child');
        my ($role, $first, $second) = @$binding;
        my @positions = grep { $self->{invocations}[$_] eq $first }
            0 .. $#{$self->{invocations}};
        die 'journey:challenge-plan' unless @positions == 1
            && $positions[0] + 1 < @{$self->{invocations}}
            && $self->{invocations}[$positions[0] + 1] eq $second
            && !$stages{$first}++ && !$stages{$second}++;
        $copy{$id} = [@$binding];
    }
    $self->{challenges} = \%copy;
}

sub invoke {
    onpc_progress::operation('Observing the next declared public operation');
    my ($self, $stage) = @_;
    die 'journey:previous-failure' if $self->{invocation_failed};
    my $reply;
    my $ok = eval {
        if (exists($self->{parent_journey})) {
            die 'journey:invocation-stage' unless defined($stage)
                && $stage =~ /\A[a-z][a-z0-9-]*\z/;
            delete $self->{last_observation};
            $reply = $self->{parent_journey}->invoke($self->{local_scope} . '-' . $stage);
            $self->{last_observation} = {stage => $stage, reply => $reply};
            return $reply;
        }
        my $index = $self->{invocation_index};
        die 'journey:invocation-order' unless ref($self->{invocations}) eq 'ARRAY'
            && defined($index) && $index < @{$self->{invocations}}
            && defined($stage) && $stage eq $self->{invocations}[$index];
        $reply = $self->seen($stage);
        die 'journey:invocation-reply' unless ref($reply) eq 'HASH'
            && defined($reply->{observed}) && $reply->{observed} eq $stage;
        $self->{invocation_index}++;
        1;
    };
    unless ($ok) {
        $self->{invocation_failed} = 1;
        delete $self->{last_observation};
        die $@;
    }
    return $reply;
}

sub consume_observation {
    my ($self, $stage, $reply) = @_;
    die 'journey:previous-failure' if $self->{invocation_failed};
    my $last = delete $self->{last_observation};
    die 'journey:stale-observation' unless !$self->{review} && ref($last) eq 'HASH'
        && $last->{stage} eq $stage && ref($reply) eq 'HASH'
        && ref($last->{reply}) eq 'HASH' && $last->{reply} == $reply;
    return $reply;
}

sub navigate_choice {
    onpc_progress::operation('Navigating the public list order');
    die 'journey:positional-navigation-refused';
}

# UI14: consume one fresh choice proof, then request its registered result check.
# Legacy stage names do not imply product keyboard input or focus acceptance.
sub highlight_choice {
    onpc_progress::operation('Highlighting the intended list choice');
    my ($self, $choice, $list_stage, $focused_stage) = @_;
    die 'journey:focus-stage' unless @_ == 4 && defined($focused_stage)
        && $focused_stage =~ /\A[a-z][a-z0-9-]*\z/;
    $self->consume_observation($list_stage, $choice);
    if ($choice->{ui_focused}) {
        die 'journey:choice-focus' if exists($choice->{ui_keys});
    } else {
        $self->navigate_choice($choice);
    }
    return (grep { $_ eq $focused_stage } @{$self->{invocations} // []})
        ? $self->invoke($focused_stage) : $self->seen($focused_stage);
}

sub finish {
    onpc_progress::operation('Restoring the test guest to its off baseline');
    my ($self) = @_;
    die 'journey:previous-failure' if $self->{invocation_failed};
    if (exists($self->{invocations})
            && $self->{invocation_index} != @{$self->{invocations}}) {
        $self->{invocation_failed} = 1;
        die 'journey:missing-invocations';
    }
    # No explicit captures after authentication. Automatic matcher results stay
    # private and are reconciled by the controller after the off-state restore.
    testapi::console('sut')->disable();
    testapi::power('off');
    die 'journey:shutdown-unverified' unless testapi::check_shutdown(0);
    testapi::record_info('shutdown',
        'Owned guest off-state restoration and verification completed.');
}

sub service_system_prompt {
    die 'journey:prompt-coordinate-route-refused';
}

sub click_target {
    onpc_progress::operation('Clicking the qualified public control');
    die 'journey:id-addressed-action-required';
}

1;
