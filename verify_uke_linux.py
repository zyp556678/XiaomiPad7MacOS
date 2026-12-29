"""Offline WSL preflight: compare pinned inputs and simulate missing CI packages.
No installers or checkout scripts run. Exit 0 means the audit completed, NOT that
XNU is ready to build. Check probe_uke_clang.py separately for arm64e support.
"""
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys

BASE = Path(__file__).resolve().parent
ENV = dict(PATH='/usr/bin:/bin', LC_ALL='C', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null',
           GIT_OPTIONAL_LOCKS='0', GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1', GIT_ALLOW_PROTOCOL='')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def output(*args):
    return sp.check_output(args, text=True, env=ENV, cwd='/')


def sources(lock):
    src = json.loads((BASE / 'uke-sources.lock.json').read_text())
    workspace = Path(src['workspace']).expanduser()
    blobs = {}
    for name, paths in lock['git_blobs'].items():
        pin = src['checkouts'][name]
        repo = workspace / pin['path']
        require(repo.resolve() == repo and repo.is_relative_to(workspace), 'redirected checkout')
        git = ['git', '-C', repo, '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null']
        require(output(*git, 'rev-parse', 'HEAD').strip() == pin['commit'], f'{name} HEAD changed')
        for path, oid in paths.items():
            require(output(*git, 'rev-parse', 'HEAD:' + path).strip() == oid, f'{path} pin mismatch')
            require(output(*git, 'hash-object', '--no-filters', '--', path).strip() == oid, f'{path} modified')
            blobs[path] = output(*git, 'cat-file', 'blob', oid)

    # Parse data, never evaluate YAML interpolation, source a shell script or import a checkout.
    workflow = blobs['.github/workflows/build-kernel-linux.yml'].replace('\\\n', ' ')
    packages, = re.findall(r'^\s*sudo apt-get install -y -qq --no-install-recommends (.+)$', workflow, re.M)
    require(packages.split() == list(lock['workflow_packages']), 'workflow package list changed')
    dispatch = lock['workflow_host_dispatch_only']
    require(f"--branch {dispatch['branch']} {dispatch['url']} " in workflow, 'CI dispatch source changed')
    clone_lines = [line.split()[1:] for line in blobs['bootstrap.sh'].splitlines() if line.lstrip().startswith('clone ')]
    refs = lock['bootstrap_observed_refs']
    require(len(clone_lines) == len(refs) * 2, 'unexpected bootstrap downloads')
    for name, ref in refs.items():
        request = [name, ref['url']] + ([] if ref['requested'] == 'HEAD' else [ref['requested']])
        require(clone_lines.count(request) == 2, f'bootstrap ref mismatch: {name}')
        require(re.fullmatch('[0-9a-f]{40}', ref['commit']), f'invalid snapshot: {name}')
    setup = blobs['scripts/linux/setup-toolchain.py']
    for key, value in lock['core_setup_only_except_iig'].items():
        require(f"{key} = '{value}'" in setup.splitlines(), f'core ref mismatch: {key}')
    print(f'PASS {len(blobs)} locked input files, {len(refs)} bootstrap declarations (not fetched)')


def safe_plan(text):
    require(not re.search(r'^(Remv |Purg )|DOWNGRADED', text, re.M), 'removal or downgrade proposed')
    summary, = re.findall(r'^\d+ upgraded, \d+ newly installed, 0 to remove and \d+ not upgraded\.$', text, re.M)
    upgrades = []
    for name, old, new in re.findall(r'^Inst (\S+) \[([^]]+)\] \((\S+)', text, re.M):
        require(sp.run(['dpkg', '--compare-versions', new, 'ge', old], cwd='/', env=ENV).returncode == 0,
                f'downgrade: {name}')
        upgrades.append(name)
    require(len(upgrades) == int(summary.split()[0]), 'unparsed upgrade')
    return summary, upgrades


def packages(expected):
    require(all(re.fullmatch('[a-z0-9][a-z0-9.+-]+', name) for name in expected), 'invalid package name')
    # Query installed records as a group: dpkg-query can also report not-installed rows with no version.
    installed = {}
    for line in output('dpkg-query', '-W', '-f=${Package}\t${db:Status-Status}\t${Version}\n').splitlines():
        name, status, version = line.split('\t')
        if status == 'installed':
            installed[name] = version
    policy = output('apt-cache', 'policy', *expected)
    candidates = dict(re.findall(r'^(\S+):\n  Installed: [^\n]+\n  Candidate: (\S+)', policy, re.M))
    missing = [name for name in expected if name not in installed]
    print(f'CI packages: {len(expected) - len(missing)}/{len(expected)} installed')
    for name, version in expected.items():
        candidate = candidates.get(name)
        if name in missing:
            require(candidate and candidate != '(none)', f'no candidate: {name}')
            print(f'MISSING {name} -> {candidate}')
        if candidate != version:
            print(f'DRIFT {name}: captured {version}, now {candidate}')
    if missing:
        text = output('apt-get', '-s', 'install', '--no-remove', '--no-install-recommends', *missing)
        summary, upgrades = safe_plan(text)
        print('SIMULATION ONLY:', summary)
        if upgrades:
            print('REVIEW upgrades:', ' '.join(upgrades))
    if not re.search(r'^\s*libdispatch\.so(?:\.\d+)*\s', output('/sbin/ldconfig', '-p'), re.M):
        print('NOT IN SYSTEM CACHE: libdispatch.so (a private prefix is separate)')


def main():
    require(os.geteuid() != 0 and output('dpkg', '--print-architecture').strip() == 'amd64',
            'run unprivileged in Ubuntu amd64')
    lock = json.loads((BASE / 'uke-linux-toolchain.lock.json').read_text())
    sources(lock)
    packages(lock['workflow_packages'])
    print('Audit complete; no installation or XNU build attempted.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, sp.CalledProcessError) as exc:
        print('STOP:', str(exc).replace(str(Path.home()), '~'), file=sys.stderr)
        sys.exit(1)
