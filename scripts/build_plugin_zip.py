# #####################################################################
# Build the TBk Core plugin zip for distribution (e.g. Nextcloud release share), with the build info
# (git commit, branch, uncommitted changes, build date) stamped into tbk_qgis_core/metadata.txt. The processing
# log of every TBk run then reports the exact commit the user was working with (see tbk_version_info.py),
# and the Plugin Manager shows it (version 0.4.2+<commit>, 'Build:' line in the description).
#
# Usage (plain Python, no QGIS needed), from anywhere:
#   C:\OSGeo4W\apps\Python312\python.exe -I scripts\build_plugin_zip.py [--out DIR] [--name SUFFIX]
#   ... scripts\build_plugin_zip.py --stamp-metadata <deployed plugin dir>   (after pb_tool deploy)
#
# Zip content: all files under tbk_qgis_core/ that git tracks or would add (untracked but not ignored),
# taken from the working tree. So __pycache__ and *.lnk are left out. Untracked files that go into the zip
# are listed as a warning (the folder can hold untracked leftovers from other branches).
# Uncommitted changes are allowed but flagged ('+ uncommitted changes' in the log, '_dirty' in the name).
# 26.11.2026 (dev/modularized), copied to dev/legacy_core 04.12.2026 for the package folder tbk_qgis_core
# (C) Hannes Horneber, HAFL
# #####################################################################

import argparse
import importlib.util
import os
import subprocess
import sys
import zipfile
from datetime import datetime

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = 'tbk_qgis_core'
PLUGIN_DIR = os.path.join(REPO_ROOT, PACKAGE)

# load tbk_version_info by path (importing the plugin package would pull in QGIS)
_spec = importlib.util.spec_from_file_location(
    'tbk_version_info', os.path.join(PLUGIN_DIR, 'tbk', 'utility', 'tbk_version_info.py'))
tbk_version_info = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tbk_version_info)


def list_plugin_files():
    """Paths (relative to the repo root, '/'-separated) of tracked + untracked-not-ignored plugin files."""
    out = subprocess.run(['git', '-C', REPO_ROOT, 'ls-files', '-z', '--cached', '--others', '--exclude-standard',
                          '--', PACKAGE], capture_output=True, text=True, check=True).stdout
    files = sorted({f for f in out.split('\0') if f})
    # tracked files deleted in the working tree are listed by --cached but do not exist
    return [f for f in files if os.path.isfile(os.path.join(REPO_ROOT, f))]


def stamp_metadata(metadata_text, info):
    """
    metadata.txt with the build info: build_* keys (read by tbk_version_info.py, ignored by QGIS) and for the
    Plugin Manager version 0.4.2 -> 0.4.2+<commit> (+'.dirty' with uncommitted changes) and a first
    'Build: ...' line in 'about'. Idempotent. Only for the zip / the deployed copy, the repo's metadata.txt
    stays unchanged.
    """
    local = info['commit'] + ('.dirty' if info['dirty'] == 'yes' else '')
    build_line = (f"    Build: commit {info['commit']} ({info['branch']}, {info['commit_date']})"
                  f"{' + uncommitted changes' if info['dirty'] == 'yes' else ''}, built {info['build_date']}")
    build_keys = [f'{key}={info[name]}' for key, name in tbk_version_info.BUILD_KEYS.items()]
    lines = []
    for line in metadata_text.splitlines():
        if line.startswith('version='):
            line = f"version={line.split('=', 1)[1].strip().split('+')[0]}+{local}"
        elif line.strip().startswith('Build: commit') or line.partition('=')[0] in tbk_version_info.BUILD_KEYS:
            continue  # previous stamp
        lines.append(line)
        if line.startswith('version='):
            lines += build_keys  # same [general] section, single-line values
        elif line.startswith('about='):
            lines.append(build_line)
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', default=REPO_ROOT, help='output folder for the zip (default: repo root)')
    parser.add_argument('--name', default='', help='optional suffix for the zip name, e.g. grassFixes')
    parser.add_argument('--stamp-metadata', metavar='PLUGIN_DIR',
                        help='no zip: only stamp the build info into metadata.txt of an already deployed plugin '
                             'folder (e.g. after pb_tool deploy)')
    args = parser.parse_args()

    info = tbk_version_info.read_git_info(PLUGIN_DIR)
    if not info:
        sys.exit(f'Not a git working tree or git not on PATH: {PLUGIN_DIR}')
    info['build_date'] = datetime.now().strftime('%Y-%m-%d %H:%M')
    version = tbk_version_info.read_plugin_version(PLUGIN_DIR)

    if args.stamp_metadata:
        metadata_path = os.path.join(args.stamp_metadata, 'metadata.txt')
        with open(metadata_path, encoding='utf-8') as f:
            metadata = stamp_metadata(f.read(), info)
        with open(metadata_path, 'w', encoding='utf-8') as f:
            f.write(metadata)
        print(f'Stamped build info into {metadata_path}: '
              f"commit {info['commit']}, uncommitted changes: {info['dirty']}")
        return

    parts = [f"{PACKAGE}_v{datetime.now():%Y-%m-%d}", info['branch'].replace('/', '-'), info['commit']]
    if info['dirty'] == 'yes':
        parts.append('dirty')
    if args.name:
        parts.append(args.name)
    zip_path = os.path.join(args.out, '_'.join(parts) + '.zip')

    files = list_plugin_files()
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for rel in files:
            if rel == f'{PACKAGE}/metadata.txt':
                with open(os.path.join(REPO_ROOT, rel), encoding='utf-8') as f:
                    zf.writestr(rel, stamp_metadata(f.read(), info))  # commit visible in the Plugin Manager
            else:
                zf.write(os.path.join(REPO_ROOT, rel), rel)

    print(f'Wrote {zip_path} ({len(files)} files)')
    untracked = subprocess.run(['git', '-C', REPO_ROOT, 'ls-files', '--others', '--exclude-standard', '--', PACKAGE],
                               capture_output=True, text=True).stdout.split()
    if untracked:
        print('WARNING: untracked files included in the zip (commit them or delete leftovers):')
        for f in untracked:
            print(f'  {f}')
    print(tbk_version_info.format_tbk_version(dict(info, version=version, source='metadata.txt')))
    if info['dirty'] == 'yes':
        status = subprocess.run(['git', '-C', REPO_ROOT, 'status', '--porcelain', '--', PACKAGE],
                                capture_output=True, text=True).stdout
        print('WARNING: built with uncommitted changes in ' + PACKAGE + '/:\n' + status)


if __name__ == '__main__':
    main()
