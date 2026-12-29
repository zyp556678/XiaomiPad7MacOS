"""Stage a private, version-matched LLVM 23 development subset on WSL amd64.
Run with /usr/bin/python3 -I -S -B. --stage fetches only missing pinned LLVM
packages. No apt installation, maintainer scripts, shell profiles or root access.
"""
import argparse
from email.parser import Parser
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen

WS = Path.home() / 'unixnu-work'
BASE = WS / 'build' / 'uke-8g-26C5035r'
DIST = BASE / 'distfiles'
HOST = BASE / 'host'
TMP = BASE / 'tmp'
LLVM = HOST / 'llvm-23'
LOCK = json.loads(Path(__file__).with_name('uke-linux-toolchain.lock.json').read_text())
PIN = LOCK['probe_only']
EXTRA = ('libclang-common-23-dev', 'libclang1-23', 'libclang-23-dev', 'llvm-23',
         'llvm-23-dev', 'llvm-23-tools', 'llvm-23-linker-tools', 'llvm-23-runtime', 'lld-23')
URL = 'https://apt.llvm.org/noble/'
ENV = dict(PATH='/usr/bin:/bin', LC_ALL='C', TMPDIR=str(TMP))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def private_dir(path):
    require(path.resolve() == path, 'redirected directory')
    path.mkdir(mode=0o700, exist_ok=True)
    st = path.stat()
    require(st.st_uid == os.getuid() and not st.st_mode & 0o022, 'unsafe directory permissions')


def fetch(path, url, size, sha):
    require(not path.is_symlink() and path.resolve() == path, 'redirected download')
    if not path.exists():
        with TemporaryDirectory(dir=TMP) as t:
            temp = Path(t) / 'download'
            with urlopen(url, timeout=75) as response, temp.open('xb') as out:
                require(response.url.startswith(URL), 'unexpected download host')
                out.write(response.read(size + 1))
            require(temp.stat().st_size == size and digest(temp) == sha, 'reject mismatched download: ' + path.parent.name)
            os.link(temp, path)
    require(path.is_file() and path.stat().st_size == size and digest(path) == sha, 'reject cache: ' + path.parent.name)


def stage(offline=False):
    for path in (BASE.parent, BASE, DIST, TMP, HOST, BASE / 'src', BASE / 'prefix', BASE / 'stage'):
        private_dir(path)
    # The exact compressed index hash came from the gpgv-verified InRelease.
    # Do not substitute a newer index or mix versions if upstream rotates it.
    private_dir(DIST / 'index')
    index = DIST / 'index/Packages.gz'
    if offline:
        require(index.is_file() and all((DIST / name / 'package.deb').is_file() for name in EXTRA),
                'incomplete local cache; run --stage first')
    fetch(index, URL + 'dists/llvm-toolchain-noble-23/main/binary-amd64/Packages.gz',
          13408, PIN['packages_gz_sha256'])
    packages = dict(PIN['packages'])
    for block in gzip.decompress(index.read_bytes()).decode().split('\n\n'):
        row = Parser().parsestr(block)
        name = row['Package']
        if name not in EXTRA:
            continue
        require(name not in packages and row['Architecture'] == 'amd64' and row['Version'] == PIN['llvm_version'], 'package version mismatch')
        filename = f"pool/main/l/llvm-toolchain-23/{name}_{row['Version'].removeprefix('1:')}_amd64.deb"
        require(row['Filename'] == filename, 'unexpected package path')
        packages[name] = dict(size=int(row['Size']), sha256=row['SHA256'], filename=filename)
    require(set(packages) == set(EXTRA) | {'libz3-4', 'libllvm23', 'libclang-cpp23', 'clang-23'}, 'package set mismatch')
    for name, spec in packages.items():
        folder = DIST / name
        private_dir(folder)
        deb = folder / 'package.deb'
        if name in EXTRA:
            fetch(deb, URL + spec['filename'], spec['size'], spec['sha256'])
        elif not deb.exists():
            old = WS / 'probe-llvm23' / name / 'package.deb'
            require(old.resolve() == old and digest(old) == spec['sha256'], 'probe input missing or changed')
            with old.open('rb') as src, deb.open('xb') as out:
                shutil.copyfileobj(src, out)
        require(deb.resolve() == deb and deb.stat().st_size == spec['size'] and digest(deb) == spec['sha256'], 'bad input ' + name)
        metadata = sp.check_output(['dpkg-deb', '--show', '--showformat=${Package} ${Version} ${Architecture}', deb], cwd='/', env=ENV, text=True)
        ver = PIN['ubuntu_libz3_version' if name == 'libz3-4' else 'llvm_version']
        require(metadata == f'{name} {ver} amd64', 'wrong binary package')
        print('PASS', name, spec['size'], 'bytes', flush=True)
    return packages


# Only these subtrees and regular ELF libraries are needed for the development
# prefix. Never overlay .debs on the host, or preserve arbitrary package links.
TREES = {
    'usr/lib/llvm-23/bin': 'bin',
    'usr/lib/llvm-23/include': 'include',
    'usr/include/llvm-23/llvm': 'include/llvm',
    'usr/include/llvm-c-23/llvm-c': 'include/llvm-c',
    'usr/lib/llvm-23/lib/clang/23/include': 'lib/clang/23/include',
    'usr/lib/llvm-23/lib/clang/23/share': 'lib/clang/23/share',
}
LIBS = ('libclang-23.so.23', 'libLLVM.so.23.1', 'libclang-cpp.so.23.1', 'libz3.so.4')
LINKS = {'bin/clang++': 'clang', 'bin/clang-23': 'clang', 'bin/clang++-23': 'clang',
         'bin/llvm-config-23': 'llvm-config', 'bin/llvm-strip': 'llvm-objcopy',
         'bin/llvm-ranlib': 'llvm-ar', 'bin/llvm-readelf': 'llvm-readobj',
         'bin/ld.lld': 'lld', 'bin/ld64.lld': 'lld',
         'lib/libclang.so': 'libclang-23.so.23', 'lib/libLLVM.so': 'libLLVM.so.23.1'}


def copy_member(src, dst, root):
    require(src.is_file() and src.resolve() == src and src.is_relative_to(root), 'unexpected package path')
    if dst.parent.name == 'bin' or dst.name in LIBS:
        with src.open('rb') as f:
            if f.read(4) != b'\x7fELF':
                return
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        require(digest(dst) == digest(src), 'different files at ' + dst.name)
    else:
        os.link(src, dst)
        dst.chmod(0o700 if dst.parent.name == 'bin' else 0o600)


def assemble(packages):
    require(not LLVM.exists() and not LLVM.is_symlink(), 'existing prefix: use --check; never overwrite')
    with TemporaryDirectory(dir=TMP) as t:
        tree = Path(t) / 'llvm-23'
        tree.mkdir()
        for name in packages:
            deb = DIST / name / 'package.deb'
            with TemporaryDirectory(dir=TMP) as d:
                root = Path(d)
                sp.run(['dpkg-deb', '--extract', deb, root], cwd='/', env=ENV, check=True)
                for before, after in TREES.items():
                    directory = root / before
                    if not directory.exists() or directory.resolve() != directory:
                        continue
                    for path in directory.rglob('*'):
                        if not path.is_symlink() and path.is_file():
                            copy_member(path, tree / after / path.relative_to(directory), root)
                for lib in LIBS:
                    src = root / 'usr/lib/x86_64-linux-gnu' / lib
                    if src.is_file():
                        copy_member(src, tree / 'lib' / lib, root)
        for rel, target in LINKS.items():
            link = tree / rel
            require((link.parent / target).is_file(), 'missing ' + target)
            link.symlink_to(target)
        for rel in ('bin/llvm-nm', 'bin/dsymutil', 'include/clang-c/Index.h', 'lib/clang/23/include/stdint.h',
                    'lib/clang/23/include/ptrauth.h', 'include/llvm/Config/llvm-config.h', 'include/llvm-c/Core.h'):
            require((tree / rel).is_file(), f'missing {rel}')
        files = {str(f.relative_to(tree)): digest(f) for f in tree.rglob('*') if f.is_file() and not f.is_symlink()}
        (tree / 'manifest.json').write_text(json.dumps({'packages': packages, 'files': files}, sort_keys=True, indent=2))
        # Only opt in for a subshell. Do not set XNU_LINUX_CLANG to one driver for both languages.
        (tree / 'env.sh').write_text('''# Source in Bash inside a subshell; no persistent host changes.
export UKE_LLVM="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
export PATH="$UKE_LLVM/bin:/usr/bin:/bin"
export LD_LIBRARY_PATH="$UKE_LLVM/lib"
export LLVM_CONFIG="$UKE_LLVM/bin/llvm-config"
export CC="$UKE_LLVM/bin/clang" CXX="$UKE_LLVM/bin/clang++"
export TMPDIR="$UKE_LLVM/../../tmp"
unset XNU_LINUX_CLANG CCC_OVERRIDE_OPTIONS CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH LIBRARY_PATH
''')
        tree.rename(LLVM)
        print(f'Assembled {len(files)} files, {len(LINKS)} local links; no system installation.')


def check():
    require(LLVM.resolve() == LLVM and TMP.resolve() == TMP, 'redirected work directory')
    manifest = json.loads((LLVM / 'manifest.json').read_text())
    files = manifest['files']
    require(all((LLVM / path).resolve() == LLVM / path and (LLVM / path).is_relative_to(LLVM)
                and digest(LLVM / path) == sha for path, sha in files.items()), 'prefix file changed')
    links = {str(p.relative_to(LLVM)): str(p.readlink()) for p in LLVM.rglob('*') if p.is_symlink()}
    require(links == LINKS, 'unexpected symlink in prefix')
    regular = {str(p.relative_to(LLVM)) for p in LLVM.rglob('*') if p.is_file() and not p.is_symlink()}
    require(regular == set(files) | {'manifest.json', 'env.sh'}, 'unexpected file in prefix')
    print('PASS local inventory:', len(files), 'hashes,', len(links), 'private links')
    with TemporaryDirectory(dir=TMP) as tmp:
        env = dict(ENV, PATH=f'{LLVM}/bin:/usr/bin:/bin', LD_LIBRARY_PATH=str(LLVM / 'lib'), HOME=tmp)

        def run(*argv, code=None):
            return sp.check_output(argv, cwd=tmp, env=env, text=True, input=code).strip()

        version = run('llvm-config', '--version')
        require(version == '23.1.8', 'unexpected llvm-config version: ' + version)
        for opt, rel in [('bindir', 'bin'), ('libdir', 'lib'), ('includedir', 'include')]:
            require(Path(run('llvm-config', '--' + opt)).resolve() == LLVM / rel, opt + ' escaped prefix')
        resource = Path(run('clang', '-print-resource-dir'))
        require(resource.resolve() == LLVM / 'lib/clang/23', 'wrong resource directory')
        for tool in ['clang', 'clang++', 'llvm-ar', 'llvm-nm', 'ld.lld', 'dsymutil']:
            require(version in run(tool, '--version'), 'wrong version for ' + tool)
        print('PASS LLVM', version, 'bin/lib/include, resource headers and tools')
        for cc, lang in [('clang', 'c'), ('clang++', 'c++')]:
            record, obj = cc + '.json', cc + '.o'
            run(cc, '--no-default-config', '-target', 'arm64e-apple-ios27.0', '-ffreestanding', '-fblocks',
                '-fptrauth-function-pointer-type-discrimination', '-Xclang', '-fptrauth-block-descriptor-pointers',
                '-D__PTRAUTH_INTRINSICS__=1', '-mllvm', '-disable-atexit-based-global-dtor-lowering',
                '-MJ', record, '-x', lang, '-c', '-', '-o', obj,
                code='''#include <stdint.h>
#include <ptrauth.h>
#if !__has_feature(ptrauth_calls)
#error arm64e feature missing
#endif
uint32_t add_one(uint32_t n) { return n + 1; }
uint32_t (*callback)(uint32_t) = add_one;
uint32_t (^block)(uint32_t) = ^(uint32_t n) { return n + 1; };
''')
            args = json.loads((Path(tmp) / record).read_text().rstrip().removesuffix(','))['arguments']
            require(Path(args[0]).resolve() == LLVM / 'bin/clang', '-MJ driver escaped prefix')
            require(not any('/usr/lib/llvm-18' in arg for arg in args), 'system LLVM in -MJ')
            import struct
            header = struct.unpack_from('<4I', (Path(tmp) / obj).read_bytes())
            require(header == (0xfeedfacf, 0x100000c, 0x80000002, 1), 'unexpected Mach-O header')
            print('PASS', lang, 'arm64e Mach-O subtype=0x80000002, -MJ compiler in private prefix')
        run('llvm-ar', 'rcs', 'test.a', 'clang.o')
        require(' T _add_one' in run('llvm-nm', '--defined-only', 'test.a'), 'archive check failed')
        # Native validation of the same libclang C API, LLVM headers and link flags IIG uses.
        import shlex
        flags = shlex.split(run('llvm-config', '--cxxflags', '--ldflags'))
        run('clang++', *flags, '-std=c++17', '-x', 'c++', '-', '-o', 'host', '-lclang', '-ldl',
            code='''#include <clang-c/Index.h>
#include <llvm/Config/llvm-config.h>
#include <cstdio>
static_assert(LLVM_VERSION_MAJOR == 23);
int main() {
    CXIndex index = clang_createIndex(0, 0);
    if (!index) return 1;
    CXString ver = clang_getClangVersion();
    puts(clang_getCString(ver));
    clang_disposeString(ver);
    clang_disposeIndex(index);
}
''')
        loaded = run('/lib64/ld-linux-x86-64.so.2', '--list', './host')
        for lib in ('libclang-23.so.23', 'libLLVM.so.23.1', 'libz3.so.4'):
            require(str(LLVM / 'lib' / lib) in loaded, 'unexpected runtime path: ' + lib)
        require(version in run('./host'), 'libclang version mismatch')
        print('PASS llvm-ar/nm, C++17 host link and runtime: private libclang, libLLVM and libz3')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--stage', action='store_true', help='stage and verify pinned input packages')
    mode.add_argument('--assemble', action='store_true', help='assemble a fresh private tree from verified local packages')
    mode.add_argument('--check', action='store_true', help='validate private tree and run offline C/C++ checks')
    args = parser.parse_args()
    require(os.geteuid() != 0 and os.uname().machine == 'x86_64', 'run as regular user in Ubuntu amd64')
    require(WS.resolve() == WS and WS.is_dir() and WS.stat().st_uid == os.getuid(), 'unexpected workspace')
    os.umask(0o077)
    if args.check:
        check()
    else:
        packages = stage(offline=args.assemble)
        if args.assemble:
            assemble(packages)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, sp.CalledProcessError) as exc:
        print('STOP:', str(exc).replace(str(Path.home()), '~'), file=sys.stderr)
        sys.exit(1)
