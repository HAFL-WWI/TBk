# #####################################################################
# TBk version / build info (plugin version + git commit) for the processing log (UI and log file).
#
# A commit cannot contain its own hash, so the hash is resolved at runtime in this order:
#   1. live git: the plugin runs from a git working tree (developer setup)
#   2. build_* keys in metadata.txt: stamped by scripts/build_plugin_zip.py into the release zip and the
#      deployed copy (never into the repo's metadata.txt)
#   3. otherwise the commit is reported as unknown (e.g. pb_tool deploy without stamping)
#
# Module level uses the standard library only, so the build script can import it with plain Python.
# 26.11.2026
# (C) Hannes Horneber, HAFL
# Copied unchanged from dev/modularized (tbk_qgis/tbk/general/tbk_version_info.py, 4403b47/beea526/b09b868),
# only the PLUGIN_DIR comment differs.
# #####################################################################

import os
import platform
import shutil
import subprocess

# tbk_qgis_core/ (this file is tbk_qgis_core/tbk/utility/tbk_version_info.py)
PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# build info keys in metadata.txt ([general] section, ignored by QGIS) -> keys of the info dict
BUILD_KEYS = {'build_commit': 'commit', 'build_branch': 'branch', 'build_commit_date': 'commit_date',
              'build_dirty': 'dirty', 'build_date': 'build_date'}


def _find_git():
    """git executable: PATH first, then the usual Git for Windows locations (the OSGeo4W/QGIS
    environment resets PATH, so git is often not found there)."""
    git = shutil.which('git')
    if git:
        return git
    for candidate in (os.path.join(os.environ.get('ProgramFiles', r'C:\Program Files'), 'Git', 'cmd', 'git.exe'),
                      os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Programs', 'Git', 'cmd', 'git.exe')):
        if os.path.isfile(candidate):
            return candidate
    return None


def _run_git(repo_dir, *args):
    """Run a git command in repo_dir. Returns stripped stdout or None (no git, no repo, error)."""
    git = _find_git()
    if not git:
        return None
    kwargs = {}
    if os.name == 'nt':
        kwargs['creationflags'] = 0x08000000  # CREATE_NO_WINDOW: no console flashing up in QGIS
    try:
        result = subprocess.run([git, '-C', repo_dir, *args], capture_output=True, text=True, timeout=10,
                                **kwargs)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def read_plugin_version(plugin_dir=PLUGIN_DIR):
    """Version string from metadata.txt (e.g. '0.5.0'), or 'unknown'. A '+<commit>' suffix stamped by
    scripts/build_plugin_zip.py is dropped (the commit is reported separately)."""
    try:
        with open(os.path.join(plugin_dir, 'metadata.txt'), encoding='utf-8') as f:
            for line in f:
                if line.strip().startswith('version='):
                    return line.split('=', 1)[1].strip().split('+')[0]
    except OSError:
        pass
    return 'unknown'


def read_git_info(plugin_dir=PLUGIN_DIR):
    """Commit info from a live git working tree, or None if the plugin folder is not in a git repo."""
    # Only call git in a developer setup (.git in the plugin folder or its parent). Installed plugins
    # (zip) have none, and on macOS without the Command Line Tools /usr/bin/git is only a stub that
    # pops up an "install developer tools" dialog when called.
    if not any(os.path.exists(os.path.join(d, '.git')) for d in (plugin_dir, os.path.dirname(plugin_dir))):
        return None
    commit = _run_git(plugin_dir, 'rev-parse', '--short=10', 'HEAD')
    if not commit:
        return _read_git_head_without_git(plugin_dir)
    # dirty: changes to tracked files within the plugin folder only; untracked files (e.g. local resource
    # tables) do not change the code, and IDE change lists do not show them either
    status = _run_git(plugin_dir, 'status', '--porcelain', '--untracked-files=no', '--', '.')
    return {
        'commit': commit,
        'branch': _run_git(plugin_dir, 'rev-parse', '--abbrev-ref', 'HEAD') or 'unknown',
        'commit_date': _run_git(plugin_dir, 'log', '-1', '--format=%cs') or 'unknown',
        'dirty': 'yes' if status else 'no',
    }


def _read_git_head_without_git(plugin_dir):
    """Fallback without a git executable: commit and branch from .git/HEAD of the repo containing
    plugin_dir (a .git folder in plugin_dir or its parent). Uncommitted changes cannot be detected."""
    for repo_dir in (plugin_dir, os.path.dirname(plugin_dir)):
        git_dir = os.path.join(repo_dir, '.git')
        if not os.path.isdir(git_dir):
            continue
        try:
            with open(os.path.join(git_dir, 'HEAD'), encoding='utf-8') as f:
                head = f.read().strip()
            branch, commit = 'detached HEAD', head
            if head.startswith('ref:'):
                ref = head[4:].strip()
                branch = ref.replace('refs/heads/', '', 1)
                commit = None
                ref_file = os.path.join(git_dir, *ref.split('/'))
                if os.path.isfile(ref_file):
                    with open(ref_file, encoding='utf-8') as f:
                        commit = f.read().strip()
                elif os.path.isfile(os.path.join(git_dir, 'packed-refs')):
                    with open(os.path.join(git_dir, 'packed-refs'), encoding='utf-8') as f:
                        for line in f:
                            if line.strip().endswith(' ' + ref):
                                commit = line.split()[0]
            if commit:
                return {'commit': commit[:10], 'branch': branch, 'commit_date': 'unknown', 'dirty': 'unknown'}
        except OSError:
            pass
    return None


def read_build_info_from_metadata(plugin_dir=PLUGIN_DIR):
    """Build info (build_* keys) stamped into metadata.txt by scripts/build_plugin_zip.py, or None."""
    info = {}
    try:
        with open(os.path.join(plugin_dir, 'metadata.txt'), encoding='utf-8') as f:
            for line in f:
                key, _, value = line.partition('=')
                if key.strip() in BUILD_KEYS:
                    info[BUILD_KEYS[key.strip()]] = value.strip()
    except OSError:
        return None
    return info if 'commit' in info else None


def get_tbk_build_info(plugin_dir=PLUGIN_DIR):
    """Plugin version plus commit info (see module header for the lookup order)."""
    info = {'version': read_plugin_version(plugin_dir)}
    git_info = read_git_info(plugin_dir)
    if git_info:
        info.update(git_info, source='git working tree')
        return info
    metadata_info = read_build_info_from_metadata(plugin_dir)
    if metadata_info:
        info.update(metadata_info, source='metadata.txt')
        return info
    info['source'] = 'unknown'
    return info


def format_short_version(info=None):
    """Short version for the Processing Toolbox, e.g. 'v0.5.0 +1455c29062.dirty' (like the stamped version
    in metadata.txt, with a space for readability), or 'v0.5.0' without commit info."""
    info = info or get_tbk_build_info()
    text = f"v{info['version']}"
    if 'commit' in info:
        text += f" +{info['commit']}" + ('.dirty' if info.get('dirty') == 'yes' else '')
    return text


def format_tbk_version(info=None):
    """One line, e.g. 'TBk version: 0.5.0, commit 1455c29a3b (dev/modularized, 2026-11-20), source: ...'"""
    info = info or get_tbk_build_info()
    if 'commit' not in info:
        return f"TBk version: {info['version']}, commit unknown (no git repo and no build info in metadata.txt)"
    text = f"TBk version: {info['version']}, commit {info['commit']}"
    text += f" ({info.get('branch', 'unknown')}, {info.get('commit_date', 'unknown')})"
    if info.get('dirty') == 'yes':
        text += ' + uncommitted changes'
    elif info.get('dirty') == 'unknown':
        text += ' (uncommitted changes not checked, git not found)'
    if info.get('build_date'):
        text += f", built {info['build_date']}"
    return text + f", source: {info['source']}"


def format_environment_lines():
    """QGIS / Qt / Python / GDAL / GEOS / PROJ versions (like the QGIS Processing dialog header)."""
    lines = []
    try:
        from qgis.core import Qgis
        lines.append(f'QGIS version: {Qgis.version()}')
        lines.append(f'QGIS code revision: {Qgis.devVersion()}')
    except Exception:
        pass
    try:
        from qgis.PyQt.QtCore import QT_VERSION_STR
        lines.append(f'Qt version: {QT_VERSION_STR}')
    except Exception:
        pass
    lines.append(f'Python version: {platform.python_version()}')
    try:
        from osgeo import gdal, osr
        lines.append(f'GDAL version: {gdal.__version__}')
        lines.append(f'PROJ version: {osr.GetPROJVersionMajor()}.{osr.GetPROJVersionMinor()}.'
                     f'{osr.GetPROJVersionMicro()}')
    except Exception:
        pass
    try:
        from qgis.core import Qgis
        lines.append(f'GEOS version: {Qgis.geosVersion()}')
    except Exception:
        pass
    lines.append(f'OS: {platform.platform()}')
    return lines


if __name__ == '__main__':
    print(format_tbk_version())
