"""Build/test a private DriverKit IIG + compiler subset; no system installation.
Run with python3 -I -S -B as regular user. Only the fetch subcommand contacts GitHub.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import struct
import subprocess as sp
import sys
from tempfile import TemporaryDirectory

WS = Path.home() / 'unixnu-work'
B = WS / 'build/uke-8g-26C5035r'
TMP = B / 'tmp'
LLVM = B / 'host/llvm-23'
PREFIX = B / 'prefix'
REPO = B / 'distfiles/iig-port.git'
URL = 'https://github.com/Nyktis/iig-port.git'
REV = 'ea6d147d668ca15d490da638012243fcd705f30d'
TREE = 'ffd5229d139adfe03145c9df52161c292016deac'
SOURCE = 'd0184312dfa77dc83c41f5cead494ddde9bf822597a38e79e22d476ae68ad194'
PATCH = 'scripts/linux/iig-port-darwin-target.patch'
LOCK = json.loads(Path(__file__).with_name('uke-linux-toolchain.lock.json').read_text())
GIT_ENV = dict(PATH='/usr/bin:/bin', HOME=str(TMP), TMPDIR=str(TMP), LC_ALL='C',
               GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1', GIT_NO_REPLACE_OBJECTS='1',
               GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL='https', GIT_NO_LAZY_FETCH='1')


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def git(repo, *args):
    return sp.check_output(['git', '-c', 'credential.helper=', '-c', 'core.hooksPath=/dev/null',
                            '-C', repo, *args], cwd=B, env=GIT_ENV, timeout=90)


def source(fetch=False):
    need(LOCK['core_setup_only_except_iig']['IIG_PORT_COMMIT'] == REV, 'IIG revision changed')
    if fetch and not REPO.exists():
        with TemporaryDirectory(dir=TMP) as t:
            repo = Path(t) / 'source.git'
            repo.mkdir()
            git(repo, 'init', '--quiet', '--bare', '--template=')
            git(repo, 'remote', 'add', 'origin', URL)
            git(repo, 'fetch', '--quiet', '--no-tags', '--depth=1', 'origin', REV)
            need(git(repo, 'rev-parse', 'FETCH_HEAD^{commit}').decode().strip() == REV, 'fetch mismatch')
            git(repo, 'update-ref', 'refs/heads/pinned', REV)
            git(repo, 'symbolic-ref', 'HEAD', 'refs/heads/pinned')
            repo.rename(REPO)
    need(REPO.resolve() == REPO and REPO.is_dir(), 'expected private bare repository')
    need(git(REPO, 'config', '--get-all', 'remote.origin.url').decode().splitlines() == [URL], 'wrong origin')
    need(git(REPO, 'rev-parse', 'HEAD', 'HEAD^{tree}').decode().splitlines() == [REV, TREE], 'IIG commit/tree mismatch')
    git(REPO, 'fsck', '--full', '--no-dangling')
    cpp = git(REPO, 'cat-file', 'blob', 'HEAD:iig.cpp')
    need(hashlib.sha256(cpp).hexdigest() == SOURCE, 'iig.cpp changed')
    return cpp


def blob(repo, name, oid):
    need(git(repo, 'rev-parse', 'HEAD:' + name).decode().strip() == oid, 'wrong blob: ' + name)
    return git(repo, 'cat-file', 'blob', oid)


def build(root, tmp, env):
    core = WS / 'sources/UniXNU'
    patch = blob(core, PATCH, LOCK['git_blobs']['core'][PATCH])
    work = tmp / 'source'
    work.mkdir()
    cpp = work / 'iig.cpp'
    cpp.write_bytes(source())
    command = ['patch', '--batch', '--forward', '--fuzz=0', '-p1', '-d', work]
    for flags in (['--dry-run'], []):
        result = sp.check_output(command + flags, cwd=tmp, env=env, input=patch)
        need(b'offset' not in result and b'fuzz' not in result, 'patch context changed')
    print('PASS IIG commit/tree, iig.cpp SHA256, pinned patch exact dry-run and apply')
    out = root / 'bin'
    out.mkdir()
    for name in ('LICENSE', 'NOTICE'):
        (root / ('iig-' + name)).write_bytes(git(REPO, 'cat-file', 'blob', 'HEAD:' + name))
    resource = LLVM / 'lib/clang/23'
    flags = shlex.split(sp.check_output([LLVM / 'bin/llvm-config', '--cxxflags', '--ldflags'],
                                       cwd=tmp, env=env, text=True))
    need(f'-I{LLVM}/include' in flags and f'-L{LLVM}/lib' in flags, 'wrong LLVM development flags')
    sp.run([LLVM / 'bin/clang++', '--no-default-config', *flags, '-std=c++17',
            f'-DUNIXNU_CLANG_RESOURCE_DIR="{resource}"', cpp,
            f'-Wl,-rpath,{LLVM}/lib', '-lclang', '-ldl', '-o', out / 'iig-real'],
           cwd=tmp, env=env, check=True, timeout=120)
    (out / 'iig').symlink_to('iig-real')
    xtc = root / 'XcodeDefault.xctoolchain/usr/bin'
    xtc.mkdir(parents=True)
    (xtc / 'iig').symlink_to('../../../bin/iig')
    return hashlib.sha256(cpp.read_bytes()).hexdigest()


FIXTURE = '''#include <stdint.h>
#if !defined(__APPLE__) || !defined(__aarch64__)
#error Expected Darwin arm64
#endif
#if defined(EXPLICIT_ARM64E) && !defined(__arm64e__)
#error Expected explicit arm64e
#endif
typedef int IOReturn;
class ProbeBase {};
class __attribute__((annotate("kernel"))) ProbeDevice : public ProbeBase
{
public:
    virtual IOReturn ReadSample(uint32_t sample);
};
'''


def test_iig(root, tmp, env):
    binary = root / 'bin/iig-real'
    xtc = root / 'XcodeDefault.xctoolchain/usr/bin/iig'
    need(xtc.resolve() == binary and (root / 'bin/iig').resolve() == binary, 'IIG links incorrect')
    libs = sp.check_output(['/lib64/ld-linux-x86-64.so.2', '--list', binary], cwd=tmp, env=env, text=True)
    for name in ('libclang-23.so.23', 'libLLVM.so.23.1', 'libz3.so.4'):
        need(str(LLVM / 'lib' / name) in libs, 'non-private dependency ' + name)
    need(sp.check_output([xtc, '--version'], cwd=tmp, env=env).strip() == b'DriverKit-440', 'unexpected version')
    print('PASS IIG DriverKit-440; private libclang, LLVM, z3')
    (tmp / 'ProbeDevice.iig').write_text(FIXTURE)
    for name, args in [('default', []), ('arm64e', ['--target=arm64e-apple-ios27.0', '-DEXPLICIT_ARM64E']),
                       ('wrong', ['--target=x86_64-unknown-linux-gnu'])]:
        header, impl = tmp / (name + '.h'), tmp / (name + '.cpp')
        run = sp.run([xtc, '--def', 'ProbeDevice.iig', '--header', header, '--impl', impl,
                      '--', '-x', 'c++', '-std=c++17', '-ffreestanding', '-D__IIG=1', *args],
                     env=env, cwd=tmp, text=True, capture_output=True, timeout=20)
        if name == 'wrong':
            need(run.returncode != 0 and 'Expected Darwin arm64' in run.stderr and not header.exists()
                 and not impl.exists(), 'wrong target not rejected')
            print('PASS reject explicit non-Darwin target, no output')
            continue
        need(run.returncode == 0, 'IIG ' + name + ': ' + run.stderr[:450])
        h, cpp = header.read_text(), impl.read_text()
        for text, tokens in [(h, ['ProbeDevice_Methods', 'ReadSample_Invoke']),
                             (cpp, ['ProbeDevice::_Dispatch(', 'ProbeDevice::ReadSample_Invoke(', 'ReadSample_Impl'])]:
            for token in tokens:
                need(token in text, f'{name}: missing {token} in generated output ({len(h)}/{len(cpp)} bytes)')
        print(f'PASS {name}: header {len(h)} bytes, implementation {len(cpp)} bytes, RPC methods present')


def inventory(root):
    return {str(p.relative_to(root)): ('link:' + str(p.readlink()) if p.is_symlink()
                                      else hashlib.sha256(p.read_bytes()).hexdigest())
            for p in root.rglob('*') if p.is_symlink() or p.is_file()}


def write_shims(root):
    repo = WS / 'tooling/xnu-linux-toolchain'
    pins = LOCK['git_blobs']['linux_toolchain_source']
    out = root / 'bin'
    for driver in ('clang', 'clang++'):
        key = 'toolchain/target-' + driver
        script = blob(repo, key, pins[key]).decode()
        old = '"${XNU_LINUX_CLANG:-/usr/bin/' + driver + '}"'
        need(script.count(old) == 1, 'unexpected target compiler shim')
        path = out / ('target-' + driver)
        path.write_text(script.replace(old, shlex.quote(str(LLVM / 'bin' / driver))))
        path.chmod(0o700)
    host = blob(repo, 'toolchain/host-clang', '9c86de73ef08a26d204f3c1afb6b08badbad204e').decode()
    old = '"${XNU_LINUX_CLANG:-$cxx}"'
    need(host.count(old) == 1, 'unexpected host compiler shim')
    (out / 'host-clang').write_text(host.replace(old, shlex.quote(str(LLVM / 'bin')) + '/"$cxx"'))
    (out / 'host-clang').chmod(0o700)
    (out / 'host-clang++').symlink_to('host-clang')
    # Keep the Python fallback as data, not the default generator. Review before enabling it.
    backup = blob(repo, 'toolchain/iig', '67f5d268d88c759172c539a9829b1e7bb441060c')
    (out / 'iig.py.bak').write_bytes(backup)


def test_shims(root, tmp, env):
    # An ambient compiler override must not silently redirect either private driver.
    env = dict(env, XNU_LINUX_CLANG='/nonexistent/clang', UNIXNU_IOS_VERSION='27.0')
    for cpp in (False, True):
        name = 'clang++' if cpp else 'clang'
        tool = root / 'bin' / ('target-' + name)
        code = ('#ifndef __cplusplus\n#error C++ required\n#endif\n' if cpp else
                '#ifdef __cplusplus\n#error C required\n#endif\n')
        code += '#include <stdint.h>\nuint32_t sample(uint32_t n) { return n + 3; }\n'
        src = 'test.cpp' if cpp else 'test.c'
        (tmp / src).write_text(code)
        for host in (False, True):
            target = ['-mmacosx-version-min=14.0'] if host else ['-arch', 'arm64e', '-ffreestanding']
            rec = tmp / (name + ('-host' if host else '-target') + '.json')
            obj = rec.with_suffix('.o')
            sp.run([tool, *target, '-MJ', rec, '-c', src, '-o', obj], cwd=tmp, env=env, check=True)
            args = json.loads(rec.read_text().rstrip().removesuffix(','))['arguments']
            need(Path(args[0]).resolve() == LLVM / 'bin/clang', 'wrong compiler in -MJ')
            need(not any('/usr/lib/llvm-18' in arg for arg in args), 'system LLVM in -MJ')
            if cpp:
                need('++' in args[0] or '--driver-mode=g++' in args, 'not a C++ driver')
            data = obj.read_bytes()
            if host:
                need(data[:6] == b'\x7fELF\x02\x01' and data[18:20] == b'\x3e\x00', 'not amd64 host ELF')
            else:
                need(struct.unpack_from('<4I', data) == (0xfeedfacf, 0x100000c, 0x80000002, 1), 'bad arm64e object')
                need(any('arm64e-apple-ios27' in a for a in args), 'wrong target triple')
        print('PASS', name, 'private -MJ, arm64e iOS 27 Mach-O, host x86_64 ELF')
    (tmp / 'native.cpp').write_text('#include <iostream>\nint main(){ std::cout << 23; }\n')
    sp.run([root / 'bin/host-clang++', 'native.cpp', '-o', 'native'], cwd=tmp, env=env, check=True)
    need(sp.check_output(['./native'], cwd=tmp, env=env) == b'23', 'host C++ runtime failed')
    print('PASS host-clang++ C++ standard library link/run')


def drivers(stage, tmp, env, install):
    manifest = PREFIX / 'iig-manifest.json'
    if install:
        need(not any(PREFIX.iterdir()), 'nonempty prefix, refusing to overwrite')
        candidate = tmp / 'install'
        shutil.copytree(stage, candidate, symlinks=True, ignore=shutil.ignore_patterns('build.json'))
        write_shims(candidate)
        test_shims(candidate, tmp, env)
        data = {'revision': REV, 'llvm': '23.1.8', 'files': inventory(candidate)}
        (candidate / 'iig-manifest.json').write_text(json.dumps(data, indent=2, sort_keys=True))
        for item in candidate.iterdir():
            need(not (PREFIX / item.name).exists(), 'prefix changed during test')
            item.rename(PREFIX / item.name)
    data = json.loads(manifest.read_text())
    need(data['revision'] == REV and data['llvm'] == '23.1.8', 'unexpected installed version')
    for rel, expected in data['files'].items():
        path = PREFIX / rel
        need(path.resolve().is_relative_to(PREFIX), 'file escaped prefix')
        actual = 'link:' + str(path.readlink()) if path.is_symlink() else hashlib.sha256(path.read_bytes()).hexdigest()
        need(actual == expected, 'prefix changed: ' + rel)
    need((PREFIX / 'bin/iig-real').read_bytes() == (stage / 'bin/iig-real').read_bytes(), 'wrong IIG binary')
    with TemporaryDirectory(dir=tmp) as test_dir:
        test_iig(PREFIX, Path(test_dir), env)
        if not install:
            test_shims(PREFIX, Path(test_dir), env)
    print('PASS prefix inventory and IIG links, fallback retained as data')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['fetch', 'build', 'install', 'check'])
    mode = parser.parse_args().mode
    need(os.geteuid() != 0, 'root not permitted')
    os.umask(0o077)
    for path in (B, TMP, B / 'distfiles', B / 'stage', LLVM, PREFIX):
        need(path.is_dir() and path.resolve() == path and path.stat().st_uid == os.getuid(), 'unexpected path or owner')
    if mode == 'fetch':
        source(fetch=True)
        print('PASS IIG source')
        return
    stage = B / 'stage/iig-port'
    with TemporaryDirectory(dir=TMP) as t:
        tmp = Path(t)
        env = dict(PATH=f'{LLVM}/bin:/usr/bin:/bin', LC_ALL='C', LD_LIBRARY_PATH=str(LLVM / 'lib'),
                   HOME=t, TMPDIR=t, XDG_CACHE_HOME=t)
        if mode == 'build':
            need(not stage.exists() and not stage.is_symlink(), 'stage already exists; use check or install')
            root = tmp / 'candidate'
            root.mkdir()
            patched = build(root, tmp, env)
            record = {'source': REV, 'patched_sha256': patched, 'files': inventory(root)}
            (root / 'build.json').write_text(json.dumps(record, indent=2, sort_keys=True))
            root.rename(stage)
        need(stage.resolve() == stage and stage.is_dir(), 'missing or redirected IIG stage')
        record = json.loads((stage / 'build.json').read_text())
        actual = inventory(stage)
        del actual['build.json']
        need(record['source'] == REV and record['files'] == actual, 'staging files changed')
        need(record['patched_sha256'] == 'a72e6a52959afc8533d5aeea25eb73ca2a6096600e795fb336dd60f04fa4c75a',
             'patched IIG source digest mismatch')
        if mode != 'check':
            test_iig(stage, tmp, env)
        if mode in ('install', 'check'):
            drivers(stage, tmp, env, mode == 'install')


if __name__ == '__main__':
    try:
        main()
    except (OSError, KeyError, ValueError, sp.SubprocessError) as exc:
        print('STOP:', str(exc).replace(str(Path.home()), '~'), file=sys.stderr)
        sys.exit(1)
