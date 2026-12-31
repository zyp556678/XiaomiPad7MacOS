#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build the uke first-install macOS Data seed with the Step 3 first-boot settings applied offline.

Runs on macOS as root (hdiutil/ditto), normally on the GitHub Actions runner from
.github/workflows/make-data-seed-step3.yml. The image work reuses the pinned upstream script
TongHuaQWQ/UniXNU core/scripts/make-macos-data-seed.py (daafee36) as a library, so the seed keeps
the upstream layout; this wrapper adds the settings the upstream uke bring-up notes verified on
hardware (--skip-setup --user --auto-login) and the Step 3 values confirmed by the user
(docs/BUILD-GITHUB-ACTIONS.md, "Step 3"):

  Setup Assistant  /private/var/db/.AppleSetupDone + managed SkipSetupItems + com.apple.SetupAssistant
                   DidSee* booleans and GestureMovieSeen (the image's "defaults write" block)
  time zone        private/etc/localtime -> /var/db/timezone/zoneinfo/<zone> (systemsetup -settimezone)
  locale/language  Library/Preferences/.GlobalPreferences AppleLocale/AppleLanguages, system and account
  admin password   --user with SALTED-SHA512-PBKDF2 ShadowHashData (dscl . -passwd equivalent)
  SecureToken      AuthenticationAuthority gets ";DisabledTags;SecureToken" (dscl . -append equivalent)

The password comes from the DATA_SEED_PASSWORD environment variable and is never printed or put in argv.
"""
import argparse
import importlib.util
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

SETUP_ASSISTANT = 'Library/Preferences/com.apple.SetupAssistant.plist'
GLOBAL = 'Library/Preferences/.GlobalPreferences.plist'
LOCALTIME = 'private/etc/localtime'
ZONEINFO = 'var/db/timezone/zoneinfo'
SECURE_TOKEN = ';DisabledTags;SecureToken'
SETUP_ASSISTANT_SEEN = {
    'DidSeeCloudSetup': True,
    'DidSeeSiriSetup': True,
    'DidSeePrivacy': True,
    'DidSeeTouchIDSetup': True,
    'DidSeeAppearanceSetup': True,
    'DidSeeScreenTime': True,
    'DidSeeActivationLock': True,
    'GestureMovieSeen': 'none',
}


def load_upstream(path):
    if not path.is_file():
        raise SystemExit(f'upstream seed script not found: {path}')
    spec = importlib.util.spec_from_file_location('unixnu_make_macos_data_seed', path)
    if spec is None or spec.loader is None:
        raise SystemExit(f'cannot load upstream seed script: {path}')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_parents(path, uid=0, gid=0):
    """Create missing parent directories; inside a home they must belong to the account, not root."""
    missing = []
    parent = path
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    for directory in reversed(missing):
        directory.mkdir()
        os.chown(directory, uid, gid)
        directory.chmod(0o755)


def merge_plist(path, values, mode=0o644, uid=0, gid=0):
    """Merge values into an existing plist (binary plist written, as `defaults write` does)."""
    make_parents(path.parent, uid, gid)
    current = plistlib.loads(path.read_bytes()) if path.is_file() else {}
    if not isinstance(current, dict):
        raise SystemExit(f'{path}: not a dictionary plist')
    merged = dict(current)
    merged.update(values)
    path.write_bytes(plistlib.dumps(merged, fmt=plistlib.FMT_BINARY))
    os.chown(path, uid, gid)
    path.chmod(mode)


def add_secure_token(dslocal, name):
    path = dslocal / 'users' / (name + '.plist')
    record = plistlib.loads(path.read_bytes())
    authorities = list(record.get('authentication_authority', []))
    if SECURE_TOKEN not in authorities:
        authorities.append(SECURE_TOKEN)
    record['authentication_authority'] = authorities
    path.write_bytes(plistlib.dumps(record, fmt=plistlib.FMT_BINARY))
    os.chown(path, 0, 0)
    path.chmod(0o600)


def write_time_zone(mount, zone):
    path = mount / LOCALTIME
    make_parents(path.parent)
    if path.is_symlink() or path.exists():
        path.unlink()
    os.symlink('/' + ZONEINFO + '/' + zone, path)
    os.lchown(path, 0, 0)


def verify_seed(raw, name, zone, locale, language, auto_login):
    """Attach the finished 512 MiB APFS volume read-only and check the Step 3 state before packing."""
    mount = raw.with_name('verify-mount')
    mount.mkdir()
    attached = plistlib.loads(subprocess.check_output(
        ['hdiutil', 'attach', '-readonly', '-nobrowse', '-noverify', '-mountpoint', str(mount), '-plist', str(raw)]))
    try:
        if not (mount / 'private/var/db/.AppleSetupDone').is_file():
            raise SystemExit('seed verification: .AppleSetupDone missing')
        if not (mount / 'Library/Managed Preferences/com.apple.SetupAssistant.managed.plist').is_file():
            raise SystemExit('seed verification: managed SkipSetupItems missing')
        seen = plistlib.loads((mount / SETUP_ASSISTANT).read_bytes())
        for key, value in SETUP_ASSISTANT_SEEN.items():
            if seen.get(key) != value:
                raise SystemExit(f'seed verification: SetupAssistant.{key} = {seen.get(key)!r}')
        prefs = plistlib.loads((mount / GLOBAL).read_bytes())
        if prefs.get('AppleLocale') != locale or prefs.get('AppleLanguages') != [language]:
            raise SystemExit('seed verification: system global preferences differ')
        localtime = mount / LOCALTIME
        if not localtime.is_symlink() or os.readlink(localtime) != '/' + ZONEINFO + '/' + zone:
            raise SystemExit('seed verification: localtime link differs')
        record = plistlib.loads(
            (mount / 'private/var/db/dslocal/nodes/Default/users' / (name + '.plist')).read_bytes())
        if (record.get('name') != [name] or 'ShadowHashData' not in record
                or SECURE_TOKEN not in record.get('authentication_authority', [])):
            raise SystemExit('seed verification: user record differs')
        if not (mount / 'Users' / name / '.skipbuddy').exists():
            raise SystemExit('seed verification: home .skipbuddy missing')
        home = plistlib.loads((mount / 'Users' / name / GLOBAL).read_bytes())
        if home.get('AppleLocale') != locale or home.get('AppleLanguages') != [language]:
            raise SystemExit('seed verification: account global preferences differ')
        if auto_login:
            login = plistlib.loads((mount / 'Library/Preferences/com.apple.loginwindow.plist').read_bytes())
            if login.get('autoLoginUser') != name or not (mount / 'private/etc/kcpassword').is_file():
                raise SystemExit('seed verification: auto login differs')
    finally:
        subprocess.run(['hdiutil', 'detach', attached['system-entities'][0]['dev-entry']], check=True)


def build(parser, args, upstream, os_mount):
    template = os_mount / upstream.TEMPLATE
    if not (os_mount / 'sbin/launchd').is_file() or not (os_mount / 'usr/share/firmlinks').is_file():
        parser.error('not a macOS IPSW system volume')
    if not template.is_dir():
        parser.error(f'no {upstream.TEMPLATE} in the system volume')
    if not (os_mount / 'usr/share/zoneinfo' / args.timezone).is_file():
        parser.error(f'time zone {args.timezone!r} is not in the OS zoneinfo')
    if args.output.exists():
        parser.error('refuse to overwrite an existing installation seed')
    if not 3 <= args.gib <= 1024:
        parser.error('--gib must be in 3..1024')
    password = os.environ.get('DATA_SEED_PASSWORD', '')
    if not password or '\0' in password:
        parser.error('DATA_SEED_PASSWORD must be set in the environment')
    owner = os.environ.get('SUDO_UID'), os.environ.get('SUDO_GID')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='new-macos-data-step3-', dir=args.output.parent) as td:
        work = Path(td)
        raw = work / 'seed.cdr'
        with upstream.new_volume(work / 'scratch.cdr', '2g') as scratch:
            upstream.copy_template(template, scratch)
            done = scratch / 'private/var/db/.AppleSetupDone'
            done.parent.mkdir(parents=True, exist_ok=True)
            done.touch()
            os.chown(done, 0, 0)
            done.chmod(0o644)
            upstream.add_user(scratch / upstream.DSLOCAL, args.user, password)
            add_secure_token(scratch / upstream.DSLOCAL, args.user)
            merge_plist(scratch / SETUP_ASSISTANT, SETUP_ASSISTANT_SEEN)
            merge_plist(scratch / GLOBAL, {'AppleLocale': args.locale, 'AppleLanguages': [args.language]})
            write_time_zone(scratch, args.timezone)
            upstream.link_template_directories(scratch)
            kept, linked = upstream.link_template_files(scratch)
            # After the links: Library/Managed Preferences is not kept as real files otherwise.
            upstream.write_root(scratch / upstream.SETUP_SKIP,
                                plistlib.dumps({'SkipSetupItems': upstream.SETUP_SKIP_ITEMS}, fmt=plistlib.FMT_XML), 0o644)
            upstream.add_home(template, scratch, args.user)
            merge_plist(scratch / 'Users' / args.user / GLOBAL,
                        {'AppleLocale': args.locale, 'AppleLanguages': [args.language]}, mode=0o600, uid=501, gid=20)
            if args.auto_login:
                upstream.add_auto_login(scratch, args.user, password)
            upstream.remove_volume_logs(scratch)
            with upstream.new_volume(raw, '512m') as mount:
                subprocess.run(['ditto', str(scratch), str(mount)], check=True)
                upstream.remove_volume_logs(mount)
        (work / 'scratch.cdr').unlink()
        print(f'{kept} template files copied, {linked} linked to /{upstream.TEMPLATE}, '
              f'{len(upstream.READONLY)} directories linked', file=sys.stderr)
        if args.volume_uuid:
            upstream.set_volume_uuid(raw, args.volume_uuid)
        verify_seed(raw, args.user, args.timezone, args.locale, args.language, args.auto_login)
        base = work / 'base.dbr'
        upstream.packed_ramdisk.pack(raw, base)
        candidate = work / 'data.dbr'
        subprocess.run([sys.executable, str(Path(upstream.__file__).resolve().parent / 'seed-data-grow.py'),
                        '--gib', str(args.gib), str(base), str(candidate)], check=True)
        if owner[0] and owner[1]:
            os.chown(candidate, int(owner[0]), int(owner[1]))
        candidate.replace(args.output)
    packed, _ = upstream.packed_ramdisk.inspect(args.output)
    return {
        'output': str(args.output),
        'encoded_bytes': args.output.stat().st_size,
        'encoded_sha256': packed['encoded_sha256'],
        'logical_bytes': packed['bytes'],
        'seed_identity': packed['sha256'],
        'packed': packed['packed'],
        'skip_setup': True,
        'auto_login': bool(args.auto_login),
        'user': args.user,
        'timezone': args.timezone,
        'locale': args.locale,
        'language': args.language,
        'volume_uuid': str(args.volume_uuid) if args.volume_uuid else None,
        'secure_token_authority': True,
        'setup_assistant_seen': SETUP_ASSISTANT_SEEN,
        'hardware_tested': False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('os', type=Path, help='system volume mount or its disk image')
    parser.add_argument('output', type=Path)
    parser.add_argument('--gib', type=int, required=True)
    parser.add_argument('--volume-uuid', type=uuid.UUID)
    parser.add_argument('--user', required=True, help='local administrator short name, as in dscl /Users/<name>')
    parser.add_argument('--timezone', required=True, help='IANA time zone, as in Asia/Singapore')
    parser.add_argument('--locale', required=True, help='AppleLocale, as in zh_CN')
    parser.add_argument('--language', required=True, help='first AppleLanguages entry, as in zh-Hans-CN')
    parser.add_argument('--skip-setup', action='store_true', help='accepted for the upstream command line; always on')
    parser.add_argument('--auto-login', action='store_true', help='log the account in at boot (kcpassword)')
    parser.add_argument('--upstream', type=Path, default=Path('core/scripts/make-macos-data-seed.py'),
                        help='pinned TongHuaQWQ/UniXNU seed script used as the image library')
    parser.add_argument('--report', type=Path, help='write the non-secret report JSON here')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z][a-z0-9_]{0,30}', args.user):
        parser.error('--user: invalid local account name')
    if not re.fullmatch(r'[A-Za-z_]+(?:/[A-Za-z0-9_+-]+)*', args.timezone):
        parser.error('--timezone: invalid time zone name')
    if not re.fullmatch(r'[a-z]{2,3}_[A-Z]{2}', args.locale):
        parser.error('--locale: expected LOCALE_REGION such as zh_CN')
    if not re.fullmatch(r'[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*', args.language):
        parser.error('--language: expected a language tag such as zh-Hans-CN')
    if os.geteuid() != 0:
        parser.error('run as root: the Data template keeps its owners')
    upstream = load_upstream(args.upstream)
    if args.os.is_file():
        with upstream.os_mount(args.os) as point:
            report = build(parser, args, upstream, point)
    else:
        report = build(parser, args, upstream, args.os)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
