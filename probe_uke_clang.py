"""Minimal uke compiler probe for WSL. Run with Python 3.12 -I -S -B as a normal user.

Default: test the distribution compiler. --fetch: stage only the four locked
.debs (no install, extraction or execution). --llvm23: offline, recheck the
cache and use selected ELF members in private temporary directories. No SDK,
project scripts, package maintainer scripts, device or system changes.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess as sp
import sys
import tarfile
import tempfile
from urllib.request import urlopen

ROOT = Path.home() / 'unixnu-work'
CACHE = ROOT / 'probe-llvm23'
LOCK = Path(__file__).with_name('uke-linux-toolchain.lock.json')
ENV = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}
PACKAGES = ('clang-23', 'libclang-cpp23', 'libllvm23', 'libz3-4')
FLAGS = ['-fptrauth-function-pointer-type-discrimination', '-Xclang',
         '-fptrauth-block-descriptor-pointers', '-D__PTRAUTH_INTRINSICS__=1',
         '-mllvm', '-disable-atexit-based-global-dtor-lowering']


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_deb(path, spec):
    require(path.resolve() == path and path.is_file(), f'missing or redirected: {path.parent.name}')
    require(path.stat().st_size == spec['size'], f'size mismatch: {path.parent.name}')
    require(sha256(path.read_bytes()).hexdigest() == spec['sha256'], f'SHA256 mismatch: {path.parent.name}')


def stage(pin):
    # HTTPS endpoints and package names are fixed here; never run apt or dpkg -i.
    CACHE.mkdir(mode=0o700, exist_ok=True)
    require(CACHE.resolve() == CACHE and CACHE.owner() == ROOT.owner(), 'unexpected cache path/owner')
    for name in PACKAGES:
        spec = pin['packages'][name]
        if name == 'libz3-4':
            base = 'https://archive.ubuntu.com/ubuntu/pool/universe/z/z3/'
            ver = pin['ubuntu_libz3_version']
        else:
            base = 'https://apt.llvm.org/noble/pool/main/l/llvm-toolchain-23/'
            ver = pin['llvm_version'].removeprefix('1:')
        require(re.fullmatch(r'[0-9a-z.+~-]+', ver), 'invalid version')
        dest = CACHE / name
        require(not dest.is_symlink(), 'redirected package cache')
        if not dest.exists():
            with tempfile.TemporaryDirectory(dir=CACHE) as work:
                temp = Path(work) / 'package.deb'
                with urlopen(f'{base}{name}_{ver}_amd64.deb', timeout=60) as response:
                    require(response.url.startswith(base), 'unexpected redirect')
                    with temp.open('xb') as stream:
                        stream.write(response.read(spec['size'] + 1))
                check_deb(temp, spec)
                dest.mkdir(mode=0o700)
                os.link(temp, dest / 'package.deb')  # exclusive; never replace a previous file
        check_deb(dest / 'package.deb', spec)
        print(f'PASS cache {name}: {spec["size"]} bytes, SHA256 matched', flush=True)


def compiler23(pin, work, env):
    # Never unpack an archive tree or trust an archive path, mode or symlink.
    # Only one regular ELF per package is copied, with a fixed destination.
    libs = {'libclang-cpp23': 'libclang-cpp.so.23.1', 'libllvm23': 'libLLVM.so.23.1',
            'libz3-4': 'libz3.so.4'}
    compiler = work / 'clang-23' / 'clang'
    for name in PACKAGES:
        path = CACHE / name / 'package.deb'
        check_deb(path, pin['packages'][name])
        out = work / name
        out.mkdir(mode=0o700)
        member = ('./usr/lib/llvm-23/bin/clang' if name == 'clang-23'
                  else './usr/lib/x86_64-linux-gnu/' + libs[name])
        dest = out / Path(member).name
        with sp.Popen(['dpkg-deb', '--fsys-tarfile', path], cwd='/', env=ENV, stdout=sp.PIPE) as proc:
            with tarfile.open(fileobj=proc.stdout, mode='r|') as archive:
                for item in archive:
                    if item.name == member and item.isfile():
                        with archive.extractfile(item) as src, dest.open('xb') as dst:
                            require(src.read(4) == b'\x7fELF', 'expected ELF')
                            dst.write(b'\x7fELF')
                            shutil.copyfileobj(src, dst)
            proc.stdout.read()
            require(proc.wait() == 0 and dest.is_file(), f'missing ELF in {name}')
    compiler.chmod(0o700)
    env['LD_LIBRARY_PATH'] = ':'.join(str(work / name) for name in libs)
    return compiler


def probe(pin):
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='clang-check-') as tmp:
        work = Path(tmp)
        env = dict(ENV, HOME=tmp, TMPDIR=tmp)
        cc = compiler23(pin, work, env) if pin else Path('/usr/bin/clang')
        version = sp.check_output([cc, '--version'], cwd=work, env=env, text=True).splitlines()[0]
        print(version)
        if pin:
            require('23.1.8' in version, 'wrong compiler version')
        # The generated objects are inspected, never executed or flashed.
        tests = [('stub', 'c', '17.0', []), ('target', 'c', '27.0', FLAGS),
                 ('target-cxx', 'c++', '27.0', FLAGS)]
        failed = []
        for name, lang, ios, flags in tests:
            code = 'int probe(int x) { return x + 1; }\n'
            if flags:
                code += ('#if !__has_feature(ptrauth_calls)\n#error no ptrauth_calls\n#endif\n'
                         'int (*callback)(int) = probe;\nint (^increment)(int) = ^(int n) { return n+1; };\n')
            obj = work / (name + '.o')
            result = sp.run([cc, '--no-default-config', '-target', f'arm64e-apple-ios{ios}', *flags,
                             '-fblocks', '-ffreestanding', '-x', lang, '-c', '-', '-o', obj],
                            cwd=work, env=env, input=code, text=True, capture_output=True)
            if result.returncode:
                failed.append(name)
                print(f'BLOCKED {name}: {result.stderr.replace(tmp, "<tmp>").strip()[:400]}')
                continue
            magic, cpu, subtype, filetype = struct.unpack_from('<4I', obj.read_bytes())
            require((magic, cpu, subtype & 0xffffff, filetype) == (0xfeedfacf, 0x100000c, 2, 1),
                    f'{name}: expected arm64e Mach-O object')
            print(f'PASS {name}: arm64e-apple-ios{ios} {lang} Mach-O subtype={subtype:#x}')
            if name == 'stub':
                sp.run(['llvm-ar', 'rcs', 'probe.a', obj], cwd=work, env=ENV, check=True)
                symbols = sp.check_output(['llvm-nm', '--defined-only', 'probe.a'], cwd=work, env=ENV, text=True)
                require(' T _probe' in symbols, 'archive missing symbol')
                print('PASS llvm-ar/llvm-nm: _probe')
        return 2 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--fetch', action='store_true', help='download and verify only, never install')
    mode.add_argument('--llvm23', action='store_true', help='test locked packages from the cache offline')
    args = parser.parse_args()
    require(os.geteuid() != 0 and os.uname().machine == 'x86_64', 'run unprivileged on Linux amd64')
    require(ROOT.is_dir() and ROOT.resolve() == ROOT and ROOT.stat().st_uid == os.getuid(), 'unexpected workspace')
    pin = json.loads(LOCK.read_text())['probe_only']
    require(set(pin['packages']) == set(PACKAGES), 'wrong package set')
    if args.fetch:
        stage(pin)
        return 0
    return probe(pin if args.llvm23 else None)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, sp.CalledProcessError, tarfile.TarError) as exc:
        print('STOP:', str(exc).replace(str(Path.home()), '~'), file=sys.stderr)
        sys.exit(1)
