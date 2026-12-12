"""Re-link an isolated Android arm64 SDK variant from the current GN/Ninja graph."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess as sp
import zipfile

CPU = 'aosp_clang_arm64_release'
ACE = Path('foundation/arkui/ace_engine')
BUILD = Path(CPU) / 'obj' / ACE / 'adapter/android/build'
LLVM = Path('../../prebuilts/clang/ohos/linux-x86_64/llvm/bin')
NINJA = '../../prebuilts/build-tools/linux-x86/bin/ninja'
CORE = 'libarkui_android.so'
PREFIX = 'OHOS_ACE_DynamicModule_Create_'
ABI = 'lib/arm64-v8a/'


def check(ok, message):
    if not ok:
        raise ValueError(message)


def output(*cmd):
    return sp.check_output(cmd, text=True)


def edge(name):
    target = name[:-3] if name == CORE else name[3:-3]
    data = (BUILD / (target + '.ninja')).read_text()
    line, = [ln for ln in data.splitlines() if ': ' + CPU + '_solink ' in ln]
    path = Path(line.split()[1])
    fields = dict(re.findall(r'^  (\w+) = *(.*)$', data, re.M))
    inputs = line.split('_solink ', 1)[1].split(' |')[0].split()
    check(path.name == name and not fields.get('solibs') and '$' not in ''.join(inputs),
          'Unexpected GN rule ' + name)
    return path, inputs, fields


def link(name, inputs, dest, version=None):
    _, _, fields = edge(name)
    rules = (Path(CPU) / 'toolchain.ninja').read_text()
    rule = rules.split('rule ' + CPU + '_solink\n')[1].split('\nrule ')[0]
    rsp = re.search(r'  rspfile_content = (.*)', rule)[1]
    rsp = rsp.replace('${in}', ' '.join(map(str, inputs))).replace('${solibs}', '')
    rsp = rsp.replace('${libs}', fields['libs'])
    check('$' not in rsp and 'clang++ -shared ${ldflags} -o' in rule, 'Changed toolchain')
    response = dest.with_suffix('.rsp')
    response.write_text(rsp)
    flags = shlex.split(fields['ldflags'])
    if version:
        flags = [f for f in flags if not f.startswith('-Wl,--version-script=')]
        flags.append('-Wl,--version-script=' + str(version))
    cmd = [LLVM / 'clang++', '-shared', *flags,
           '-o', dest, '@' + str(response), '-Wl,-soname=' + name]
    sp.run(cmd, check=True)


def compile_helper(work, obj, factories):
    src = Path('../..') / ACE / 'adapter/android/osal/dynamic_module_helper.cpp'
    original = src.read_text()
    decls = ''.join(f'extern "C" void* {PREFIX}{n}();\n' for n in factories)
    entries = ''.join(f'        {{"{n}", &{PREFIX}{n}}},\n' for n in factories)
    # Keep the original cache, lock boundaries and the dlopen fallback for other modules.
    s = original.replace('namespace OHOS::Ace {', decls + '\nnamespace OHOS::Ace {', 1)
    start = s.index('    auto libName =')
    end = s.index('    if (module == nullptr)', start)
    dynamic = s[start:end].replace('auto* handle =', 'handle =').replace(
        'DynamicModule* module = createSym();', 'module = createSym();')
    s = s[:start] + '''    using BuiltinFactory = void* (*)();
    static const std::unordered_map<std::string, BuiltinFactory> builtins = {
''' + entries + '''    };
    void* handle = nullptr;
    DynamicModule* module = nullptr;
    auto factory = builtins.find(name);
    if (factory != builtins.end()) {
        module = static_cast<DynamicModule*>(factory->second());
    } else {
''' + ''.join('    ' + ln + '\n' for ln in dynamic.splitlines()) + '    }\n' + s[end:]
    s = re.sub(r'^( +)dlclose\(handle\);', r'\1if (handle != nullptr) {\n\1    dlclose(handle);\n\1}', s, flags=re.M)
    check(s.count('module = createSym();') == 1 and s.count('if (handle != nullptr)') == 3,
          'Loader implementation changed')
    copy = work / src.name
    copy.write_text(s)
    cmd = shlex.split(output(NINJA, '-w', 'dupbuild=warn', '-t', 'commands', obj).splitlines()[-1])
    cmd = cmd[cmd.index(str(LLVM / 'clang++')):]
    check(cmd[-4:] == ['-c', str(src), '-o', obj], 'Unexpected compiler command')
    result = work / 'dynamic_module_helper.o'
    cmd[cmd.index('-MF') + 1] = str(result) + '.d'
    sp.run([*cmd[:-4], f'-ffile-prefix-map={work}=arkui_builtin', '-c', copy, '-o', result], check=True)
    return str(result)


def build_id(path):
    return re.search('Build ID: (\\w+)', output('readelf', '-n', path))[1]


def isolate(work, mod, objects):
    # Strong definitions such as NG::CreateFrameNode(int) have different bodies
    # in separate DSOs. Rename definitions AND references within that component.
    folder = work / mod
    folder.mkdir()
    symbols = output(LLVM / 'llvm-nm', '-g', '--defined-only', '--format=posix', *objects)
    strong = set()
    for row in symbols.splitlines():
        tokens = row.split()
        if len(tokens) >= 2 and tokens[1] in ('T', 'B', 'R', 'D', 'S', 'G'):
            if not tokens[0].startswith(PREFIX):
                strong.add(tokens[0])
    rules = folder / 'rename.txt'
    rules.write_text(''.join(f'{s} ax_{mod}_{s}\n' for s in sorted(strong)))
    for i, obj in enumerate(objects):
        dst = folder / (str(i) + '_' + Path(obj).name)
        sp.run([LLVM / 'llvm-objcopy', '--redefine-syms=' + str(rules), obj, dst], check=True)
        yield str(dst)


EFFECT = 'libeffectkit.so'
PHOTO = 'libfile_photoaccesshelper.so'
RDB = 'libdata_relationalstore.so'
CRYPTO = 'libcrypto_openssl.so'


def shared_crypto(work, apk):
    directory = Path(CPU) / 'obj/third_party/openssl'

    def graph(name, kind):
        data = (directory / (name + '.ninja')).read_text()
        rule = ': ' + CPU + '_' + kind + ' '
        row, = [line for line in data.splitlines() if rule in line]
        return row.split(rule)[0].split()[1], set(row.split(rule)[1].split(' |')[0].split())

    archive, static_inputs = graph('libcrypto_static', 'alink')
    shared, shared_inputs = graph('libcrypto_shared', 'solink')
    check(static_inputs and static_inputs == shared_inputs, 'OpenSSL object sets differ')
    check(Path(shared).name == CRYPTO, 'Unexpected OpenSSL provider')
    with zipfile.ZipFile(apk) as z:
        check(Path(shared).read_bytes() == z.read(ABI + CRYPTO), 'OpenSSL SDK/APK mismatch')
    items = edge(RDB)[1]
    check(items.count(archive) == 1, 'Unexpected RDB graph')
    items[items.index(archive)] = shared
    full = work / 'rdb.full'
    link(RDB, items, full)
    sp.run([LLVM / 'llvm-strip', '--strip-all', full, '-o', work / RDB], check=True)
    check('Shared library: [' + CRYPTO + ']' in output('readelf', '-dW', work / RDB),
          'Expected shared OpenSSL in RDB')
    return len(shared_inputs)


def effect_inputs(work, base):
    items = edge(EFFECT)[1]
    entry, = [x for x in items if x.endswith('/native_module_ohos_effect.o')]
    impl = [x for x in items if x not in base and x != entry and x.endswith('.o')]
    symbols = output('nm', '-u', '--format=just-symbols', entry).split()
    init = [x for x in symbols if re.search('(FilterNapi|ColorPickerNapi)4InitE', x)]
    check(len(init) == 2 and len(impl) == 7, 'Unexpected effectKit graph')
    source = Path('../..') / ACE / 'adapter/android/build/libarkui_android.map'
    version = work / 'engine.map'
    version.write_text(source.read_text().replace('global:', 'global:\n    ' + ';\n    '.join(init) + ';', 1))
    return impl, version, entry


def plugins(work, entry):
    # Keep the original NAPI constructor in its own DSO, loaded by the normal path.
    link(EFFECT, [entry, str(work / CORE)], work / 'effect.full')
    shared = set(edge(RDB)[1])
    items = edge(PHOTO)[1]
    # Only the common native database implementation becomes lazy. Keep all
    # photo JNI/NAPI objects and all DT_NEEDED edges in the normal link.
    required = [x for x in items if x not in shared or x.endswith('.so')]
    optional = [x for x in items if x in shared and x.endswith('.o')]
    archives = [x for x in items if x in shared and x.endswith('.a')]
    check(any(x.endswith('native_module_ohos_photoaccess_helper.o') for x in required)
          and optional and archives, 'Unexpected photo graph')
    link(PHOTO, required + ['-Wl,--no-whole-archive', '-Wl,--start-lib'] +
         optional + ['-Wl,--end-lib'] + archives, work / 'photo.full')
    for file, name in [('effect.full', EFFECT), ('photo.full', PHOTO)]:
        sp.run([LLVM / 'llvm-strip', '--strip-all', work / file, '-o', work / name], check=True)


def narrow_components(work, names, apk):
    # These libraries are application-specific. Preserve every import seen in
    # this APK, including weak ones, and the dlsym factories from the loader.
    imports = set()
    with zipfile.ZipFile(apk) as z:
        for path in z.namelist():
            if path.startswith(ABI) and path.endswith('.so'):
                tmp = work / 'inspect.so'
                tmp.write_bytes(z.read(path))
                imports.update(output('nm', '-D', '--undefined-only', '--format=just-symbols', tmp).split())
                tmp.unlink()
    keep = {}
    original_core = str(edge(CORE)[0])
    for name in names:
        path, items, flags = edge(name)
        check('version-script' not in flags['ldflags'], 'Already mapped ' + name)
        exports = set(output('nm', '-D', '--defined-only', '--format=just-symbols', path).split())
        wanted = sorted(s for s in exports if s.startswith(PREFIX) or s in imports)
        check(any(s.startswith(PREFIX) for s in wanted), name)
        version = work / (name + '.map')
        version.write_text('{ global:\n' + ''.join(f'  {s};\n' for s in wanted) + 'local: *; };\n')
        full = work / (name + '.full')
        items = [str(work / CORE) if x == original_core else x for x in items]
        link(name, items, full, version)
        sp.run([LLVM / 'llvm-strip', '--strip-all', full, '-o', work / name], check=True)
        keep[name] = wanted
    return keep


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('apk', type=Path)
    p.add_argument('work', type=Path)
    p.add_argument('--mode', choices=['control', 'canvas', 'all'], default='all')
    p.add_argument('--plugins', action='store_true')
    p.add_argument('--share-crypto', action='store_true')
    p.add_argument('--narrow', action='store_true', help='Limit other component exports with --mode canvas')
    args = p.parse_args()
    work = args.work.resolve()
    check(not any(c.isspace() for c in str(work)), 'Use a WSL work directory without spaces')
    check(not args.plugins or args.mode != 'control', 'Control must be unmodified')
    check(not args.narrow or args.mode == 'canvas', 'Use --mode canvas with --narrow')
    check(not args.share_crypto or args.plugins, 'Use --plugins with --share-crypto')
    apk = args.apk.resolve()
    work.mkdir(parents=True, exist_ok=False)
    os.chdir('out/arkui-x')
    core, base, _ = edge(CORE)
    helper = (Path('../..') / ACE / 'adapter/android/osal/dynamic_module_helper.cpp').read_text()
    mapping = dict(re.findall(r'\{\s*"(\w+)",\s*"(\w+)"\s*\}', helper))
    check(mapping.get('Canvas') == 'canvas', 'Unexpected Android component map')
    modules = {}
    dynamic = []
    inputs = list(base)
    with zipfile.ZipFile(apk) as z:
        if args.plugins:
            for name in (EFFECT, PHOTO, RDB):
                check(edge(name)[0].read_bytes() == z.read(ABI + name), 'SDK/APK mismatch ' + name)
        check(ABI + CORE in z.namelist(), 'Missing original engine')
        for mod in sorted(set(mapping.values()) | {'android'}):
            name = 'libarkui_' + mod + '.so'
            if ABI + name not in z.namelist():
                continue
            path, items, _ = edge(name)
            check(path.read_bytes() == z.read(ABI + name), 'SDK/APK mismatch ' + name)
            if name == CORE or args.mode == 'control' or (args.mode == 'canvas' and mod != 'canvas'):
                if name != CORE:
                    dynamic.append(name)
                continue
            found = sorted(re.findall(PREFIX + r'(\w+)', output('nm', '-D', '--defined-only', path)))
            check(found and found == sorted(n for n in mapping if mapping[n] == mod), name)
            modules[name] = found
            check(str(core) in items, name + ' missing core')
            unique = [x for x in items if x != str(core) and x not in base]
            if args.mode == 'all':
                objects = [x for x in unique if x.endswith('.o')]
                inputs.extend(isolate(work, mod, objects))
                unique = [x for x in unique if not x.endswith('.o')]
            inputs.extend(unique)
    check(len(base) == len(set(base)), 'Repeated core inputs')
    inputs = list(dict.fromkeys(inputs))
    factories = sorted(n for names in modules.values() for n in names)
    print('Mode', args.mode, 'modules', len(modules), 'factories', len(factories),
          'inputs', len(base), '->', len(inputs), flush=True)
    if args.mode != 'control':
        check(factories, 'No components')
        obj, = [x for x in base if x.endswith('/dynamic_module_helper.o')]
        inputs[inputs.index(obj)] = compile_helper(work, obj, factories)
    full = work / 'engine.full'
    version = None
    if args.plugins:
        impl, version, entry = effect_inputs(work, base)
        inputs.extend(impl)
    link(CORE, inputs, full, version)
    if args.mode == 'control':
        check(build_id(core) == build_id(full), 'Control build ID mismatch')
    sp.run([LLVM / 'llvm-strip', '--strip-all', full, '-o', work / CORE], check=True)
    if args.plugins:
        plugins(work, entry)
    crypto_objects = shared_crypto(work, apk) if args.share_crypto else 0
    narrow = narrow_components(work, dynamic, apk) if args.narrow else {}
    info = dict(mode=args.mode, plugins=args.plugins, crypto_objects=crypto_objects,
                narrow=narrow, components=modules,
                original=build_id(core), result=build_id(full),
                apk_sha256=hashlib.sha256(apk.read_bytes()).hexdigest())
    (work / 'variant.json').write_text(json.dumps(info, indent=2))
    print('Build ID', info['result'], 'bytes', (work / CORE).stat().st_size)


if __name__ == '__main__':
    main()
