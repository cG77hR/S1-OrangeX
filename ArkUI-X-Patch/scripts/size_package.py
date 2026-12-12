"""Make comparable unsigned APKs and validate the SDK variants. Run in WSL."""
import argparse
import copy
import ctypes as ct
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess as sp
import zipfile
import zlib
import os
import shutil

from size_link import ABI, CORE, CRYPTO, EFFECT, PHOTO, PREFIX, RDB, build_id, check, output


class DenseDeflate:
    """Use standard raw DEFLATE streams. writestr passes one complete entry."""
    def __init__(self):
        self.data = None

    def compress(self, data):
        check(self.data is None, 'Expected one writestr buffer')
        self.data = bytes(data)
        return b''

    def flush(self):
        src = self.data
        lib = ct.CDLL('libdeflate.so.0')
        ptr, size = ct.c_void_p, ct.c_size_t
        lib.libdeflate_alloc_compressor.argtypes = [ct.c_int]
        lib.libdeflate_alloc_compressor.restype = ptr
        lib.libdeflate_free_compressor.argtypes = [ptr]
        lib.libdeflate_free_compressor.restype = None
        lib.libdeflate_deflate_compress.argtypes = [ptr, ptr, size, ptr, size]
        lib.libdeflate_deflate_compress.restype = size
        handle = lib.libdeflate_alloc_compressor(12)
        check(handle, 'libdeflate allocation failed')
        try:
            fallback = zlib.compress(src, 6)[2:-4]
            buf = ct.create_string_buffer(len(fallback))
            n = lib.libdeflate_deflate_compress(handle, src, len(src), buf, len(buf))
            return buf[:n] if n else fallback
        finally:
            lib.libdeflate_free_compressor(handle)


class DenseZip(zipfile.ZipFile):
    # CPython zipfile controls headers, CRC and offsets. Only replace the
    # compressor on this archive's DEFLATED entries, never STORED entries.
    def _open_to_write(self, zinfo, force_zip64=False):
        handle = super()._open_to_write(zinfo, force_zip64=force_zip64)
        if zinfo.compress_type == zipfile.ZIP_DEFLATED and zinfo.file_size >= 65536:
            check(hasattr(handle, '_compressor'), 'Use CPython 3.10 for dense packing')
            handle._compressor = DenseDeflate()
        return handle


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def loads(data):
    # Stripping changes the ELF section table offset, count and shstrndx only.
    check(data[:6] == b'\x7fELF\x02\x01' and data[18:20] == b'\xb7\x00', 'Not AArch64')
    data = bytearray(data)
    data[40:48] = bytes(8)
    data[60:64] = bytes(4)
    off, = struct.unpack_from('<Q', data, 32)
    size, count = struct.unpack_from('<HH', data, 54)
    for i in range(count):
        kind, flags, pos, va, _, length, mem, align = struct.unpack_from('<II6Q', data, off + i * size)
        if kind == 1:
            yield va, flags, mem, align, data[pos:pos+length]


def symbols(path, defined=True):
    opt = '--defined-only' if defined else '--undefined-only'
    return set(output('nm', '-D', opt, '--format=just-symbols', path).split())


def validate(folder, original, meta):
    included = {p.name for p in folder.glob('*.so')}
    removed = set(meta['components'])
    check(included == {p.name for p in original.glob('*.so')} - removed, 'Unexpected library set')
    funcs = {PREFIX + s for group in meta['components'].values() for s in group}
    exports = symbols(folder / CORE)
    before = symbols(original / CORE)
    check(before <= exports and funcs <= exports, 'Missing engine export or factory')
    check(build_id(folder / CORE) == meta['result'], 'Wrong engine')
    if meta.get('crypto_objects'):
        check(CRYPTO in included, 'Missing OpenSSL provider')
        check(symbols(original / RDB) <= symbols(folder / RDB), 'RDB exports changed')
        added = symbols(folder / RDB, False) - symbols(original / RDB, False)
        check(added and added <= symbols(folder / CRYPTO), 'Unexpected RDB imports ' + str(added - symbols(folder / CRYPTO)))
    for name in sorted(included):
        path = folder / name
        elf = output('readelf', '-dW', path)
        check(f'Library soname: [{name}]' in elf, 'SONAME ' + name)
        needed = set(re.findall(r'Shared library: \[(.*?)\]', elf))
        check(not removed & needed, 'References removed DSO ' + name)
        if name in meta.get('narrow', {}):
            check(symbols(path) == set(meta['narrow'][name]), 'Component exports ' + name)
        if name in (EFFECT, PHOTO) and meta.get('plugins'):
            check(CORE in needed and 'napi_module_register' in symbols(path, False), 'NAPI ' + name)
            check(symbols(original / name) <= symbols(path), 'Missing plugin export')
            if name == EFFECT:
                init = {x for x in symbols(path, False) if 'Napi4InitE' in x}
                check(len(init) == 2 and init <= exports, 'effectKit imports')
            else:
                check('libdata_datasharepredicates.so' in needed, 'Photo predicates')
    return dict(libraries=len(included), factories=len(funcs), original_exports=len(before),
                added_exports=len(exports - before))


def package(apk, folder, dest, align, dense=False):
    raw = dest.with_suffix('.unaligned')
    archive = DenseZip if dense else zipfile.ZipFile
    with zipfile.ZipFile(apk) as src, archive(raw, 'x') as dst:
        for entry in src.infolist():
            name = entry.filename
            if re.fullmatch(r'META-INF/([^/]+\.(SF|RSA|DSA|EC)|MANIFEST.MF)', name, re.I):
                continue
            if name.startswith(ABI):
                path = folder / Path(name).name
                if not path.is_file():
                    continue
                data = path.read_bytes()
            else:
                data = src.read(entry)
            info = copy.copy(entry)
            info.extra = b''
            dst.writestr(info, data, compresslevel=6)
    sp.run([align, '4', raw, dest], check=True)
    sp.run([align, '-c', '4', dest], check=True)
    raw.unlink()
    with zipfile.ZipFile(apk) as src, zipfile.ZipFile(dest) as z:
        for entry in src.infolist():
            name = entry.filename
            if name.startswith(ABI) or re.fullmatch(r'META-INF/([^/]+\.(SF|RSA|DSA|EC)|MANIFEST.MF)', name, re.I):
                continue
            check(z.getinfo(name).compress_type == entry.compress_type and z.read(name) == src.read(entry),
                  'Changed APK payload ' + name)
        libs = {Path(i.filename).name: [i.file_size, i.compress_size] for i in z.infolist()
                if i.filename.startswith(ABI)}
        check(set(libs) == {f.name for f in folder.glob('*.so')}, 'APK library list mismatch')
        for name in libs:
            check(z.read(ABI + name) == (folder / name).read_bytes(), 'Library mismatch ' + name)
        return dict(apk_bytes=dest.stat().st_size, sha256=digest(dest),
                    native_raw=sum(x[0] for x in libs.values()),
                    native_zip=sum(x[1] for x in libs.values()), files=libs)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('apk', type=Path)
    p.add_argument('dest', type=Path)
    p.add_argument('variants', type=Path, nargs='+')
    p.add_argument('--align', type=Path, default=os.getenv('ZIPALIGN') or shutil.which('zipalign'))
    p.add_argument('--dense', action='store_true', help='Also build final with libdeflate')
    args = p.parse_args()
    check(args.align and args.align.is_file(), 'Set ZIPALIGN to the Android build-tools zipalign executable')
    root = args.dest
    root.mkdir(parents=True, exist_ok=False)
    original = root / 'original'
    slim = root / 'slim'
    original.mkdir()
    slim.mkdir()
    objcopy = Path('prebuilts/clang/ohos/linux-x86_64/llvm/bin/llvm-objcopy')
    sha = digest(args.apk)
    with zipfile.ZipFile(args.apk) as src:
        check(len(src.namelist()) == len(set(src.namelist())), 'Duplicate ZIP entry')
        for i in src.infolist():
            if not i.filename.endswith('.so'):
                continue
            name = Path(i.filename).name
            check(i.filename == ABI + name and not (original / name).exists(), 'Expected single ABI')
            data = src.read(i)
            (original / name).write_bytes(data)
            sp.run([objcopy, '--remove-section=.gnu_debugdata', original / name, slim / name], check=True)
            check(list(loads(data)) == list(loads((slim / name).read_bytes())), 'PT_LOAD changed ' + name)
    rows = {}
    for variant in [None, *args.variants]:
        if variant is None:
            label, folder = 'original', original
            stats = dict(libraries=len(list(original.glob('*.so'))), factories=0)
        else:
            label = variant.name
            folder = root / label
            meta = json.loads((variant / 'variant.json').read_text())
            check(meta['apk_sha256'] == sha and meta['original'] == build_id(original / CORE), 'Wrong APK')
            folder.mkdir()
            replaced = {CORE, EFFECT, PHOTO} if meta.get('plugins') else {CORE}
            replaced.update(meta.get('narrow', {}))
            if meta.get('crypto_objects'):
                replaced.add(RDB)
            for f in slim.glob('*.so'):
                if f.name not in meta['components']:
                    (folder / f.name).hardlink_to(variant / f.name if f.name in replaced else f)
            if meta['mode'] == 'control':
                check((folder / CORE).read_bytes() == (slim / CORE).read_bytes(), 'Control mismatch')
            stats = validate(folder, original, meta)
        rows[label] = stats | package(args.apk, folder, root / (label + '-unsigned.apk'), args.align)
        print(label, stats, rows[label]['apk_bytes'], rows[label]['native_zip'], flush=True)
        if variant and args.dense and meta.get('crypto_objects'):
            label += '-dense'
            rows[label] = stats | package(args.apk, folder, root / (label + '-unsigned.apk'), args.align, True)
            print(label, rows[label]['apk_bytes'], rows[label]['native_zip'], flush=True)
        (root / 'sizes.json').write_text(json.dumps(rows, indent=2))


if __name__ == '__main__':
    main()
