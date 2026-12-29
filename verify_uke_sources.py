"""Read-only, offline WSL audit of the pinned uke sources, not a boot or flash check.
Run from the project directory with python3 -I -S -B verify_uke_sources.py.
Only system Git, dtc and fdtget run; no downloaded Python modules or build scripts.
"""
import json
import posixpath
import re
import subprocess
import sys
import tomllib
from pathlib import Path

LOCK = Path(__file__).with_name('uke-sources.lock.json')
ENV = dict(PATH='/usr/bin:/bin', LC_ALL='C', GIT_CONFIG_NOSYSTEM='1',
           GIT_CONFIG_GLOBAL='/dev/null', GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL='',
           GIT_OPTIONAL_LOCKS='0', GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def git(repo, *args, data=None):
    return subprocess.check_output(['/usr/bin/git', '-C', repo, '-c', 'core.hooksPath=/dev/null',
                                    '-c', 'core.fsmonitor=false', *args], input=data, env=ENV)


def blob(repo, path):
    return git(repo, 'cat-file', 'blob', 'HEAD:' + path).decode()


def checkout(repo, pin):
    require(repo.is_dir() and repo.resolve() == repo and (repo / '.git').is_dir(), 'missing or redirected checkout')
    require(git(repo, 'config', '--local', '--get-all', 'remote.origin.url').decode().splitlines() == [pin['url']],
            'origin mismatch')
    ids = git(repo, 'rev-parse', 'HEAD', 'HEAD^{tree}').decode().splitlines()
    require(ids == [pin['commit'], pin['tree']], 'HEAD or tree mismatch')
    git(repo, 'merge-base', '--is-ancestor', 'HEAD', 'refs/remotes/origin/' + pin['branch'])
    git(repo, 'fsck', '--full', '--no-dangling')
    require(not git(repo, 'status', '--porcelain', '--untracked-files=all', '--ignore-submodules=none'),
            'working tree/index not clean; no changes made')
    files, links = set(), {}
    for record in git(repo, 'ls-tree', '-r', '-z', 'HEAD').decode().split('\0'):
        if not record:
            continue
        info, name = record.split('\t', 1)
        mode, _, oid = info.split()
        if mode == '160000':
            links[name] = oid
        elif mode in ('100644', '100755'):
            files.add(name)
    require(len(links) == pin['gitlinks'], 'gitlink count mismatch')
    return files, links


def check_dts(device, soc, payload, target):
    # Inline only the declared SoC include. dtc never needs to open other source files.
    dts = blob(device, 'dts/uke.dts')
    include = '/include/ "sm7675.dtsi"'
    require(dts.count(include) == 1, 'unexpected DTS include')
    dts = dts.replace(include, blob(soc, 'dts/sm7675.dtsi'))
    require('/include/' not in dts and '/incbin/' not in dts, 'unexpected DTS external input')
    dtb = subprocess.check_output(['/usr/bin/dtc', '-I', 'dts', '-O', 'dtb', '-'], input=dts.encode(), env=ENV)

    def prop(fmt, node, key):
        return subprocess.check_output(['/usr/bin/fdtget', '-t', fmt, '-', node, key], input=dtb, env=ENV).decode().strip()

    require(prop('s', '/', 'compatible').split() == ['xiaomi,uke', 'qcom,sm7675'], 'DTS board mismatch')
    require(prop('x', '/', '#address-cells') == prop('x', '/', '#size-cells') == '2', 'unexpected cells')
    base, size = (int(target[k], 0) for k in ('dram_base', 'dram_size'))
    reg = [int(x, 16) for x in prop('x', f'/memory@{base:x}', 'reg').split()]
    require(reg == [base >> 32, base & 0xffffffff, size >> 32, size & 0xffffffff], 'DTS memory mismatch')
    require((int(payload['dram_base'], 0), int(payload['dram_size'], 0)) == (base, size), 'board/DTS RAM mismatch')
    owned = int(payload['adt']['owned_memory_size'], 0)
    require(owned == int(target['owned_memory_size'], 0) and owned % (32 << 20) == 0, '8 GB SKU window mismatch')
    print(f'PASS DTS: uke / SM7675, low bank {size >> 20} MiB, requested high window {owned >> 20} MiB')


def check_series(repos, files, kernel, target):
    roots = {'arch': ('core', 'profiles/arch/' + target['arch']),
             'os': ('core', 'profiles/os/' + target['os_profile']), 'device': ('device', '')}
    seen, counts = set(), []
    require(kernel['patch_series'] == [k + ':patches/xnu/series' for k in roots], 'unexpected series order')
    for repo, base in roots.values():
        series = posixpath.join(base, 'patches/xnu/series')
        before = len(seen)
        for value in blob(repos[repo], series).splitlines():
            value = value.strip()
            if not value or value.startswith('#'):
                continue
            label, sep, relative = value.partition(':')
            owner, directory = roots[label] if sep else (repo, posixpath.dirname(series))
            path = posixpath.normpath(posixpath.join(directory, relative if sep else value))
            require(path in files[owner] and (owner, path) not in seen, 'missing or duplicate patch: ' + path)
            seen.add((owner, path))
        counts.append(len(seen) - before)
    require(counts == target['patch_counts'], 'series counts changed')
    pg = 'patches/exp-16k/uke-enable-16k-pg.patch'
    require(('device', pg) in seen and re.search(r'^\+#define __ARM_16K_PG__\s+1\s*$', blob(repos['device'], pg), re.M),
            'no active 16K definition')
    cfg = blob(repos['device'], 'configs/' + target['defconfig']).splitlines()
    require('# CONFIG_XNU_NATIVE_CS_HASH_CACHE is not set' in cfg and 'CONFIG_XNU_NATIVE_CS_HASH_CACHE=y' not in cfg,
            'unexpected 4K-only cache setting')
    print(f'PASS 16K source settings, patch references {counts} = {len(seen)} (not applied)')


def audit(lock):
    require(lock['format'] == 1, 'unknown lock format')
    pins, target, deps = lock['checkouts'], lock['target'], lock['declared_not_fetched']
    root = Path(lock['workspace']).expanduser()
    repos, files, links = {}, {}, {}
    for name, pin in pins.items():
        repos[name] = root / pin['path']
        print('Checking', name, pin['commit'][:12], flush=True)
        files[name], links[name] = checkout(repos[name], pin)
    dev, core = repos['device'], repos['core']
    board = tomllib.loads(blob(dev, 'board.toml'))
    profile = tomllib.loads(blob(core, 'profiles/os/' + target['os_profile'] + '/profile.toml'))
    require(board['schema_version'] == 2 and board['board']['name'] == target['device'] and
            all(board['board'][k] == target[k] for k in ['soc', 'os_profile']), 'board identity mismatch')
    require(board['package']['defconfig'][target['os_profile']] == target['defconfig'], 'defconfig mismatch')
    require(board['ipsw']['build'] == profile['ipsw']['build'] == target['build'], 'OS build mismatch')
    require(profile['os']['arch'] == target['arch'] and profile['os']['xnu_revision'] == deps['xnu_profile_commit']
            and profile['os']['xnu_version'] == deps['xnu_version'], 'XNU profile mismatch')
    feeds = {s['name']: s for s in tomllib.loads(blob(dev, 'feeds.toml'))['source']}
    for feed, name in [('sm7675', 'soc'), ('NativeMetal', 'gpu')]:
        require(feeds[feed]['git'].removesuffix('.git') == pins[name]['url'].removesuffix('.git') and
                feeds[feed]['commit'] == pins[name]['commit'], feed + ' source mismatch')
    require(feeds['NativeMetal']['ref'] == pins['gpu']['branch'], 'GPU branch mismatch')
    require(feeds['IOStorageFamily']['commit'] == deps['IOStorageFamily_device_feed'], 'storage pin mismatch')
    mesa = json.loads(blob(repos['gpu'], 'manifests/mesa_pin.json'))
    require(all(mesa[k] == deps[k] for k in ('mesa_repository', 'mesa_commit', 'mesa_tree')), 'Mesa pin mismatch')
    check_dts(dev, repos['soc'], board['payload'], target)
    check_series(repos, files, board['kernel'], target)
    fw = board['firmware']
    require(fw['dsc'] in files['uefi'] and set(fw['submodules']) <= links['uefi'].keys(), 'UEFI inputs mismatch')
    require(links['core']['drivers/DarwinBoot'] == pins['loader_reference']['core_gitlink'], 'loader pin mismatch')
    patch = blob(dev, 'patches/exp-16k/darwinboot-32mb-block.patch')
    git(repos['loader_reference'], 'apply', '--check', '--cached', '-', data=patch.encode())
    print('PASS reference loader patch dry-run only; NOT applied to core or reference')
    ud = board['userdata']
    capacity = (ud['last_lba'] - ud['first_lba'] + 1) * ud['lba_bytes']
    print(f'WARN board userdata span {capacity / 2**30:.3f} GiB; real GPT not verified')
    if 'log=1' in board['payload']['kernel_args']:
        print('WARN log=1: potential userdata writes; do not assume a read-only boot')
    print(f'PASS {len(repos)} source checkouts only. Submodule contents, build, images and device NOT certified.')


if __name__ == '__main__':
    try:
        audit(json.loads(LOCK.read_text(encoding='utf-8')))
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        print('FAIL:', f'command exit {exc.returncode}' if isinstance(exc, subprocess.CalledProcessError) else exc,
              file=sys.stderr)
        sys.exit(1)
