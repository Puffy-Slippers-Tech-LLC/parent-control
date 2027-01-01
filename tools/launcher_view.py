"""Plan projection metadata and counters consumed by ONPC: Watch."""

def plan_counts(tasks, active=None):
    """The active task stays unfinished until the controller accepts it,
    even after its session checks the queue box."""
    completed = sum(done for key, done in tasks.items() if key != active)
    return completed, len(tasks) - completed, len(tasks)


def observed_plan(root, projection):
    from execution_plan import Plan
    path, queue = projection['plan'], projection.get('queue')
    return Plan(root, path, queue) if queue is not None else Plan.load(root, path)


def observed_plan_totals(root, run, reader):
    """Count the whole active queue, independent of run limits and pointer edits."""
    try:
        state = reader.read(run / 'checkpoint.json')
    except FileNotFoundError:
        state = {}
    active = state.get('task_id') if isinstance(state, dict) and state.get('phase') != 'complete' else None
    try:
        projection = reader.read(run / 'plan-view.json')
    except FileNotFoundError:
        if run.parent.parent.name == 'plans':
            # Older ordinary-plan runs did not publish their master path.
            # Their retained queue still supplies totals until reattachment.
            return plan_counts(state['queue_before'], active)
        return None
    from execution_plan import queue_state
    plan = observed_plan(root, projection)
    _, tasks = queue_state(plan.root, plan.path, plan.queue, validate_pointer=False)
    return plan_counts(tasks, active)


def publish_plan_view(run, path, *, queue=None):
    from detached_launcher import atomic
    atomic(run / 'plan-view.json', {'plan': path, 'queue': queue})
