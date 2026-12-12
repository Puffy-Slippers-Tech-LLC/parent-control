"""Select genuine VM upgrade sources from the current branch's release history."""

from calendar import monthrange
from datetime import date
import json
import re
import subprocess


VERSION_PATTERN = r'(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)'
FROM_OPTION = '--upgrade-from='


def version_key(version):
    if not isinstance(version, str) or not re.fullmatch(VERSION_PATTERN, version):
        raise ValueError('invalid product release version')
    return tuple(map(int, version.split('.')))


def main_revision(root, *, optional=False):
    """Use the main checkout directly, or its Git ref from another checkout."""
    git = ['git', '-c', f'safe.directory={root}']
    branch = subprocess.run([*git, 'symbolic-ref', '--quiet', '--short', 'HEAD'], cwd=root,
                            capture_output=True, text=True, check=False)
    if branch.stdout.strip() == 'main':
        return None
    for ref in ('refs/remotes/origin/main', 'refs/heads/main'):
        result = subprocess.run([*git, 'rev-parse', '--verify', ref + '^{commit}'], cwd=root,
                                capture_output=True, text=True, check=False)
        if result.returncode == 0:
            return result.stdout.strip()
    if not optional:
        raise ValueError('upgrade matrix needs the main checkout or a local Git ref for main')
    return None


def main_input(root, path, revision):
    if revision is None:
        return (root / path).read_text()
    return subprocess.run(['git', '-c', f'safe.directory={root}', 'show', revision + ':' + path],
                          cwd=root, capture_output=True, text=True, check=True).stdout


def release_history(root, *, revision=None):
    """Return the configured build version and its dated predecessors."""
    current = json.loads(main_input(root, 'data/app.json', revision))['version']
    current_key = version_key(current)
    text = main_input(root, 'docs/VersionHistory.md', revision)
    rows = re.findall(r'^## (.+)$', text, re.MULTILINE)
    previous = []
    draft_key = None
    dated_current = False
    last = None
    for index, row in enumerate(rows):
        heading = re.fullmatch(rf'v({VERSION_PATTERN}) (?:—|-) (\d{{4}}-\d{{2}}-\d{{2}})', row.strip())
        draft = re.fullmatch(rf'v({VERSION_PATTERN})(?: (?:—|-))?', row.strip()) if index == 0 else None
        if heading is None and draft is None:
            raise ValueError('invalid release heading in docs/VersionHistory.md: ' + row)
        version = (heading or draft)[1]
        released = date.fromisoformat(heading[2]) if heading else None
        key = version_key(version)
        if last is not None and key >= last:
            raise ValueError('docs/VersionHistory.md versions must be unique and newest first')
        if released is None:
            draft_key = key
        elif key > current_key:
            raise ValueError(f'dated VersionHistory.md entry v{version} exceeds build version v{current}')
        elif key == current_key:
            dated_current = True
        else:
            previous.append((version, released))
        last = key
    if not rows:
        raise ValueError('docs/VersionHistory.md contains no release headings')
    if draft_key is not None and (
            draft_key < current_key or (draft_key > current_key and not dated_current)):
        raise ValueError(f'VersionHistory.md needs a draft or dated entry for build version v{current}')
    return current, previous


def supported_releases(root, package_format, *, revision=None, min_product_version=None):
    current, previous = release_history(root, revision=revision)
    minimum = (1, 5) if package_format == 'rpm' else (0, 0)
    if min_product_version is not None:
        minimum = max(minimum, version_key(min_product_version))
    return current, [(version, released) for version, released in previous
                     if version_key(version) >= minimum]


def upgrade_matrix(root, package_format, *, today=None, revision=None, min_product_version=None):
    current, previous = supported_releases(root, package_format, revision=revision,
                                           min_product_version=min_product_version)
    if min_product_version is not None and version_key(current) <= version_key(min_product_version):
        return current, []
    today = date.today() if today is None else today
    year, month = divmod(today.year * 12 + today.month - 3, 12)
    month += 1
    cutoff = date(year, month, min(today.day, monthrange(year, month)[1]))
    eligible = [(version, released) for version, released in previous if released <= today]
    if not eligible:
        raise ValueError(f'no eligible earlier {package_format.upper()} release in docs/VersionHistory.md for v{current}')
    recent = [version for version, released in reversed(eligible) if released >= cutoff]
    return current, recent or [eligible[0][0]]


def vm_upgrade_sources(root, vm, *, revision, source=None):
    package_format = vm.require_package_format()
    options = dict(revision=revision, min_product_version=vm.min_product_version)
    if source is None:
        return upgrade_matrix(root, package_format, **options)
    # Explicit replays keep their source after it ages out of the date window.
    current, history = release_history(root, revision=revision)
    if source not in {'v' + version for version, _ in history}:
        raise ValueError(f'{source} is not a dated release before v{current}')
    _, supported = supported_releases(root, package_format, **options)
    return current, [version for version, _ in supported if 'v' + version == source]


def no_upgrade_source(vm, current):
    if version_key(current) > version_key(vm.min_product_version):
        return (f'{vm.family}: the requested release is older than the minimum supported '
                f'product version, v{vm.min_product_version}.')
    if current != vm.min_product_version:
        return f'{vm.family}: the product will be supported in a future release, v{vm.min_product_version}.'
    return (f'{vm.family}: v{current} is already the minimum supported product version. '
            'There is no earlier supported release to upgrade from.')


def upgrade_from(options):
    releases = [value.removeprefix(FROM_OPTION) for value in options if value.startswith(FROM_OPTION)]
    if not releases:
        return None
    if len(releases) != 1 or not releases[0].startswith('v'):
        raise ValueError('use one --upgrade-from=vX.Y')
    version_key(releases[0][1:])
    return releases[0]


def transfer_release_tags(option_groups):
    """Select Git tags for prepared work, or for an explicit older bundle."""
    tags = set()
    for options in option_groups:
        if any(value.partition('=')[0] == '--previous-artifacts' for value in options):
            # A retained bundle can live on the VM host and predate the window.
            return None
        source = upgrade_from(options)
        if source:
            tags.add(source)
    return tags
