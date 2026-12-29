"""Prepare and run the pinned uke XNU tree using only B/xnu-build and its private prefix.
Called from Windows project root with python3 -I -S -B. Does not call sudo/apt or write the original seven checkouts.
"""
import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

B = Path.home() / 'unixnu-work/build/uke-8g-26C5035r'
V = B / 'xnu-build'
CORE, DEV, SOC = V / 'core', V / 'device', V / 'soc'
P = B / 'prefix'
OUT = V / 'out'
TREE = OUT / 'uke/macos-27.3-uke/uke-macos/tree'


def runtime_env():
    e = dict(os.environ)
    llvm = B / 'host/llvm-23'
    bins = [V / 'out/bin', P / 'bin', P / 'CommandLineTools/usr/bin',
            P / 'XcodeDefault.xctoolchain/usr/bin', Path('/usr/bin'), Path('/bin')]
    e.update(PATH=':'.join(map(str, bins)), HOME=str(V / 'tmp'), TMPDIR=str(V / 'tmp'),
             LC_ALL='C', LD_LIBRARY_PATH=f'{P}/lib:{llvm}/lib',
             UNIXNU_TOOLCHAIN=str(P), UNIXNU_SHIM=str(P / 'bin'),
             CLT_PREFIX=str(P / 'CommandLineTools/usr'),
             XCTOOLCHAIN_PREFIX=str(P / 'XcodeDefault.xctoolchain/usr'),
             XNU_TOOLCHAIN_BIN=f'{P}/CommandLineTools/usr/bin {P}/bin {P}/XcodeDefault.xctoolchain/usr/bin',
             XNU_LINUX_CLANG=str(llvm / 'bin/clang'), CROSS_CLANG=str(llvm / 'bin/clang'),
             DARWIN_TRIPLE='arm64e-apple-ios27.0', UNIXNU_XNU_ARCH='arm64e', UNIXNU_IOS_VERSION='27.0',
             UNIXNU_XNU_TARGET='macosx', UNIXNU_XNU_TAG='xnu-12377.121.6',
             UNIXNU_XNU_COMMIT='ac9718fb1af618d5ce8678d0dc6e8a58f252216f', UNIXNU_XNU_DARWIN='25.5.0',
             UNIXNU_XNU_VERSION='12377.121.6', UNIXNU_LIBPLATFORM_TAG='libplatform-316.100.10',
             UNIXNU_LIBDISPATCH_TAG='libdispatch-1477.100.9', UNIXNU_AVAILABILITYVERSIONS_TAG='AvailabilityVersions-141.1',
             UNIXNU_LIBPLATFORM_COMMIT='a00a4cc36da2110578bcf3b8eeeeb93dcc7f4e11',
             UNIXNU_LIBDISPATCH_COMMIT='30fe6a7d945340ce69cef121132f049e810089a5',
             UNIXNU_AVAILABILITYVERSIONS_COMMIT='933f9360f1b70dfbda5548386a3d65e0358b4f7d',
             UNIXNU_IOSTORAGEFAMILY_COMMIT='7edb88fbae296fb7c8ce2f64e115e116e566d51c',
             UNIXNU_DRIVERKIT_TAG='xnu-12377.121.6', UNIXNU_TRUSTCACHE_TAG='xnu-8796.101.5',
             UNIXNU_SDKROOT=str(TREE / '.cache/fakeroot'), UNIXNU_SDK_VERSION='27.0',
             UNIXNU_PLATFORM_PATH=str(TREE / '.cache/fakeroot/Platforms/iPhoneOS.platform'),
             UNIXNU_HOST_CCTOOLS_INCLUDE=str(P / 'cctools/include'),
             UNIXNU_HOST_COMPAT_INCLUDE=str(P / 'include/compat'),
             HOST_COMPAT_CFLAGS=f'-include {P}/include/compat/hostcompat.h -I{P}/include/compat -I{P}/cctools/include -I{ B }/host/ubuntu-dev-sysroot/usr/include -I$(SRCROOT)/EXTERNAL_HEADERS',
             HOST_COMPAT_LIBS=f'-L{P}/lib -L{ B }/host/ubuntu-dev-sysroot/usr/lib/x86_64-linux-gnu -lhostcompat -luuid', ZERO_AR_DATE='1', JOBS='2',
             XNU_BUILD_LTO='0', XNU_QCOM_USB_DEBUG='0', XNU_BOOT_PROGRESS='0', CCC_OVERRIDE_OPTIONS='',
             XNU_BUILD_ARCHIVES='0', XNU_NATIVE_CS_HASH_CACHE='0', UNIXNU_DEVICE=str(DEV),
             HOST_BISON='/usr/bin/bison', HOST_FLEX='/usr/bin/flex', HOST_GM4='/usr/bin/m4',
             HOST_CODESIGN=str(P / 'bin/codesign'), HOST_CODESIGN_ALLOCATE=str(P / 'bin/codesign_allocate'),
             CROSS_EXTRA_FLAGS='-fptrauth-function-pointer-type-discrimination -mllvm -disable-atexit-based-global-dtor-lowering',
             UNIXNU_GENERATED_DIR=str(TREE / 'build/generated'), PYTHONDONTWRITEBYTECODE='1')
    return e


def apply_linux_compat():
    compat = DEV / 'patches/linux-xnu-12377'
    names = ('linux-host-tools.patch', 'portable-kalloc-type-builtins.patch',
             'linux-ptrauth-compat.patch', 'linux-link-shims.patch',
             'llvm-clang-arm64-crypto-asm.patch', 'linux-iokit-vtable-compare.patch')
    work = TREE / '.cache/xnu-work'
    # Skip the crypto header only if it already matches the patch intent after prepare-xnu.py's source rewrite.
    for name in names:
        patch = compat / name
        check = subprocess.run(['git', '-C', str(work), 'apply', '--reverse', '--check', str(patch)], capture_output=True)
        if check.returncode == 0:
            continue
        if name == 'llvm-clang-arm64-crypto-asm.patch':
            text = (work / 'osfmk/arm64/corecrypto/arm64_isa_compatibility.h').read_text()
            if '(!defined(__apple_build_version__) || \\\n    (__apple_build_version__ > 5010000))' in text or \
               '(!defined(__apple_build_version__) || __apple_build_version__ > 5010000)' in text:
                continue
        subprocess.run(['git', '-C', str(work), 'apply', str(patch)], check=True)
        print('applied Linux XNU compat:', name, flush=True)


def prepare():
    # The previous unpatched shell run left a partial tree; patches.prepare replaces it if signature differs.
    os.chdir(TREE)
    sys.path.insert(0, str(CORE / 'scripts'))
    from unixnu import cli, config, feeds, kernel, patches
    args = cli.parser().parse_args(['build', 'kernel', '-D', str(DEV), '--out', str(OUT),
                                   '--local-module', 'soc:sm7675=' + str(SOC)])
    ctx = config.Context(args)
    modules = feeds.resolve(ctx)
    plist = patches.prepare(ctx, modules)
    apply_linux_compat()
    env = {**kernel.xnu_env(ctx), **kernel.version_env(modules, ctx)}
    env.update(UNIXNU_PATCH_LIST=str(plist), UNIXNU_GENERATED_DIR=str(ctx.tree / 'build/generated'))
    (OUT / 'local-linux-env.sh').write_text(''.join(f'export {k}={shlex.quote(str(v))}\n' for k, v in sorted(env.items())))
    print(f'prepared {len(plist.read_text().splitlines())} patches in {ctx.tree}', flush=True)


def script_env():
    e = runtime_env()
    e.pop('XNU_BOOTSTRAP', None)
    for line in (OUT / 'local-linux-env.sh').read_text().splitlines():
        if line.startswith('export ') and '=' in line:
            key, value = line[7:].split('=', 1)
            e[key] = shlex.split(value)[0]
    work = next(OUT.glob('uke/macos-27.3-uke/uke-macos'))
    # CI applies these after sourcing local-linux-env.sh; the rendered defconfig keeps LTO=1.
    e.update(XNU_BUILD_LTO='0', XNU_QCOM_USB_DEBUG='0', XNU_BOOT_PROGRESS='0',
             CCC_OVERRIDE_OPTIONS='# +-Wno-error=missing-designated-field-initializers +-Wno-error=unused-but-set-global +-Wno-shadow-header +-Wno-unknown-warning-option')
    e['UNIXNU_PATCH_LIST'] = str(work / 'xnu-patches.list')
    e['UNIXNU_GENERATED_DIR'] = str(TREE / 'build/generated')
    (work / 'build/generated').mkdir(parents=True, exist_ok=True)
    return e


def context():
    os.chdir(TREE)
    if str(CORE / 'scripts') not in sys.path:
        sys.path.insert(0, str(CORE / 'scripts'))
    from unixnu import cli, config, feeds
    args = cli.parser().parse_args(['build', 'kernel', '-D', str(DEV), '--out', str(OUT),
                                   '--local-module', 'soc:sm7675=' + str(SOC)])
    ctx = config.Context(args)
    modules = feeds.resolve(ctx)
    return ctx, modules


def run_archives():
    e = script_env()
    (OUT / 'run-archives-env.sh').write_text(''.join(f'export {k}={shlex.quote(str(v))}\n' for k, v in sorted(e.items())))
    ctx, modules = context()
    ctx.modules = modules
    from unixnu import kernel
    log = OUT / 'archives.log'
    # kernel.build_archives logs each recipe under ctx.logs; keep the process stdout too.
    os.chdir(TREE)
    import contextlib
    with log.open('w') as f, contextlib.redirect_stdout(f), contextlib.redirect_stderr(f):
        kernel.build_archives(ctx, e)
    print('archives complete; log', log, 'recipe logs', ctx.logs)


def run(bootstrap=False):
    e = script_env()
    if bootstrap:
        e['XNU_BOOTSTRAP'] = '1'
    (OUT / 'run-kernel-env.sh').write_text(''.join(f'export {k}={shlex.quote(str(v))}\n' for k, v in sorted(e.items())))
    log = OUT / ('kernel-bootstrap.log' if bootstrap else 'kernel-first.log')
    os.chdir(TREE)
    with log.open('w') as f:
        result = subprocess.run(['bash', 'scripts/build-xnu-4k-baseline.sh'], env=e, stdout=f, stderr=subprocess.STDOUT)
    print('kernel script rc', result.returncode, 'log', log)
    print('\n'.join(log.read_text(errors='replace').splitlines()[-45:]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'run', 'bootstrap', 'archives'])
    action = parser.parse_args().action
    if action == 'prepare':
        prepare()
    elif action == 'archives':
        run_archives()
    else:
        run(bootstrap=action == 'bootstrap')


if __name__ == '__main__':
    main()
