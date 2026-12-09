"""Select and freeze the product/build inputs declared by the packaging map."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


SOURCE_COMMIT = Path('data/source-commit')
# git archive substitutes this through export-subst; copies are stamped alike.
COMMIT_PLACEHOLDER = b'$Format:%H$\n'
ENVIRONMENT = Path('config/environment.json')
PLATFORM_SUPPORT = Path('data/platform-support.json')


def platform_support(environment: dict) -> bytes:
    """Render the packaged family support map from the development registry."""
    support = {}
    for family in environment['families']:
        if not isinstance(family.get('official_support'), bool):
            raise ValueError(f"{ENVIRONMENT}: {family.get('family')} needs a boolean official_support")
        support[family['family']] = family['official_support']
    return (json.dumps({
        'generated': f'Generated from {ENVIRONMENT} families[].official_support by '
                     'tools/package_inputs.py when make build, tools/build_package.py or '
                     'test automation selects package inputs. Do not edit manually.',
        'official_support': support,
    }, indent=2) + '\n').encode()


def refresh_platform_support(root: Path) -> None:
    """Keep a checkout's committed copy equal to its registry; copies keep theirs."""
    source = root / ENVIRONMENT
    if not source.is_file():
        return
    content = platform_support(json.loads(source.read_text(encoding='utf-8')))
    target = root / PLATFORM_SUPPORT
    try:
        if target.read_bytes() == content:
            return
    except FileNotFoundError:
        pass
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=f'.{target.name}.')
    with os.fdopen(descriptor, 'wb') as stream:
        stream.write(content)
    os.chmod(temporary, 0o644)
    os.replace(temporary, target)


def stamp_commit(root: Path, commit: str) -> None:
    path = root / SOURCE_COMMIT
    if path.is_file() and path.read_bytes() == COMMIT_PLACEHOLDER:
        if not re.fullmatch(r'[0-9a-f]{40}', commit):
            raise ValueError('invalid package source commit')
        path.write_text(commit + '\n', encoding='ascii')


def checkout_commit(root: Path) -> str:
    return subprocess.check_output(
        ['git', 'rev-parse', '--verify', 'HEAD^{commit}'], cwd=root, text=True,
    ).strip()


def paths(root: Path, *, refresh_support: bool = True) -> list[Path]:
    if refresh_support:
        refresh_platform_support(root)
    result = subprocess.run(
        ['make', '--no-print-directory', 'package-source-files'], cwd=root,
        check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    selected = sorted({Path(name) for name in result.stdout.splitlines()})
    if not selected or any(p.is_absolute() or '..' in p.parts for p in selected):
        raise ValueError('invalid package source manifest')
    return selected


def digest(root: Path, selected: list[Path]) -> str:
    value = hashlib.sha256()
    for relative in selected:
        path = root / relative
        if path.is_symlink() or path.resolve() != root.resolve() / relative or not path.is_file():
            raise ValueError(f'package input must be a regular file: {relative}')
        value.update(relative.as_posix().encode() + b'\0')
        value.update(f'{path.stat().st_mode & 0o7777:o}'.encode() + b'\0')
        value.update(path.read_bytes())
    return value.hexdigest()


def copy(root: Path, destination: Path) -> list[Path]:
    selected = paths(root)
    commit = (checkout_commit(root)
              if SOURCE_COMMIT in selected and (root / '.git').exists() else None)
    before = digest(root, selected)
    for relative in selected:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / relative, target)
    if (paths(root) != selected or digest(root, selected) != before
            or digest(destination, selected) != before
            or (commit is not None and checkout_commit(root) != commit)):
        raise ValueError('package source inputs changed while copying')
    if commit is not None:
        stamp_commit(destination, commit)
    return selected
