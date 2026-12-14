"""Shared launcher behind tools/preview-parent, tools/preview-child and tools/preview-kiosk."""
import argparse
import os
from pathlib import Path
import signal
import subprocess
import sys

import plasma_preview

ROOT = Path(__file__).resolve().parents[1]


def interrupted(_signal, _frame):
    raise KeyboardInterrupt


def main(surface, description):
    parser = argparse.ArgumentParser(prog=f'tools/preview-{surface}', description=description)
    parser.add_argument('--plasma', action='store_true',
                        help="use Kubuntu's own desktop and packages in a container")
    if surface == 'kiosk':
        parser.add_argument('--child-overlay', action='store_true',
                            help='show the request form as the child overlay instead')
    arguments = parser.parse_args()
    overlay = getattr(arguments, 'child_overlay', False)
    if overlay and arguments.plasma:
        parser.error('tools/preview-child --plasma opens the child overlay in Plasma')
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, interrupted)
    try:
        subprocess.run([sys.executable, '-B', 'tools/bump_version.py', '--latest'], cwd=ROOT, check=True)
        subprocess.run(['make', '--silent', 'message-assets', 'translations'], cwd=ROOT, check=True)
        if arguments.plasma:
            return plasma_preview.run(surface)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'{parser.prog}: {error}\n')
    # The GNOME previews watch their sources and own their cleanup.
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    if surface == 'child':
        command = [str(ROOT / 'child/preview')]
    else:
        environment['PYTHONPATH'] = surface
        command = [sys.executable, '-m', f'oh_no_parent_control_{surface}.preview']
        command += ['--child-overlay'] if overlay else []
    os.chdir(ROOT)
    os.execvpe(command[0], command, environment)
