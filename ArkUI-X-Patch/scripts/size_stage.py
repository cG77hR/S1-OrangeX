"""Stage the stock application profile or check the input APK against this SDK."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

from size_link import ABI, check


PROFILE = Path(__file__).with_name('size_inputs.json')
NODE = 'libarkui_node.so'
ASSETS = 'assets/arkui-x/'
STUB = 'stub/arm64-v8a/stub.an'


def sdk_files(sdk):
    index = defaultdict(list)
    for f in sdk.rglob('*'):
        if f.suffix == '.so' and 'android-arm64-release' in f.parts:
            index[f.name].append(f)
        elif f.suffix == '.jar' and f.is_file():
            index[f.name].append(f)
    profile = json.loads(PROFILE.read_text())
    files = {}
    for n in profile['libraries'] + profile['jars']:
        if n == NODE:
            continue
        matches = index[n]
        check(matches and all(x.read_bytes() == matches[0].read_bytes() for x in matches[1:]),
              'Missing or ambiguous SDK artifact ' + n)
        files[n] = matches[0]
    resources = sdk / 'engine/systemres'
    assets = {'systemres/' + f.relative_to(resources).as_posix(): f
              for f in resources.rglob('*') if f.is_file()}
    check('systemres/resources.index' in assets and 'systemres/icudt74l.dat' in assets,
          'Incomplete SDK systemres')
    assets[STUB] = sdk / 'engine/extras/stub/android-arm64-release/stub.an'
    check(assets[STUB].is_file(), 'Missing SDK stub')
    return profile, files, assets


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('sdk', type=Path)
    action = p.add_mutually_exclusive_group(required=True)
    action.add_argument('--check-apk', type=Path)
    action.add_argument('--stage', type=Path, help='New overlay folder, not the live app directory')
    p.add_argument('--node', type=Path)
    args = p.parse_args()
    profile, files, assets = sdk_files(args.sdk)
    if args.check_apk:
        with zipfile.ZipFile(args.check_apk) as z:
            names = set(z.namelist())
            check({x for x in names if x.startswith('lib/') and x.endswith('.so')} ==
                  {ABI + name for name in profile['libraries']}, 'Wrong ABI/library list, check size_inputs.json')
            check({x for x in names if x.startswith(ASSETS + 'systemres/') and not x.endswith('/')} ==
                  {ASSETS + x for x in assets if x.startswith('systemres/')}, 'Wrong systemres manifest')
            check({ASSETS + f for f in ['entry/module.json', 'entry/ets/modules.abc']} <= names,
                  'Missing entry payload')
            for n, src in files.items():
                if n.endswith('.so'):
                    check(z.read(ABI + n) == src.read_bytes(), 'SDK mismatch ' + n)
            for n, src in assets.items():
                check(z.read(ASSETS + n) == src.read_bytes(), 'Asset mismatch ' + n)
            check(hashlib.sha256(z.read(ABI + NODE)).hexdigest() == profile['node_sha256'], 'Wrong node library')
    else:
        check(args.node and hashlib.sha256(args.node.read_bytes()).hexdigest() == profile['node_sha256'],
              'Supply the matching SDK26 libarkui_node.so with --node')
        files[NODE] = args.node
        args.stage.mkdir(parents=True, exist_ok=False)
        for n, src in files.items():
            folder = args.stage / 'libs'
            if n.endswith('.so'):
                folder /= 'arm64-v8a'
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, folder / n)
        for n, src in assets.items():
            dest = args.stage / 'src/main' / ASSETS / n
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
    print('SDK profile OK:', len(profile['libraries']), 'libraries,', len(assets), 'system files')


if __name__ == '__main__':
    main()
