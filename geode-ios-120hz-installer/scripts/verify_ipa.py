#!/usr/bin/env python3
"""Verify that a patched Geode iOS Launcher .ipa contains all 120Hz and LiveContainer fixes."""

from __future__ import annotations

import argparse
import plistlib
import struct
import zipfile
from pathlib import Path

MH_MAGIC_64 = 0xFEEDFACF
LC_SEGMENT_64 = 0x19
LC_LOAD_DYLIB = 0x0C
FIX_DYLIB_LOAD_PATH = "@loader_path/Frameworks/Geode120HzFix.dylib"

REQUIRED_FRAMEWORKS = (
    "Frameworks/ANGLEGLKit.framework/ANGLEGLKit",
    "Frameworks/libEGL.framework/libEGL",
    "Frameworks/libGLESv2.framework/libGLESv2",
    "Frameworks/CAHighFPS.dylib",
)


def find_app_prefix(names: list[str]) -> str:
    for name in names:
        parts = name.split("/")
        if len(parts) >= 2 and parts[0] == "Payload" and parts[1].endswith(".app"):
            return f"Payload/{parts[1]}/"
    raise RuntimeError("No Payload/*.app found in IPA")


def verify_macho_header(data: bytes, require_fix_dylib: bool) -> list[str]:
    if len(data) < 32:
        raise RuntimeError("Main executable is too small")
    magic = struct.unpack_from("<I", data, 0)[0]
    if magic != MH_MAGIC_64:
        raise RuntimeError(f"Main executable is not 64-bit Mach-O (0x{magic:08x})")

    ncmds, sizeofcmds = struct.unpack_from("<II", data, 16)
    header_end = 32 + sizeofcmds
    if header_end > len(data):
        raise RuntimeError("Mach-O sizeofcmds exceeds file length")

    min_sect_off = len(data)
    dylibs: list[str] = []
    off = 32
    for idx in range(ncmds):
        if off + 8 > header_end:
            raise RuntimeError(f"Load command {idx} exceeds sizeofcmds")
        cmd, cmdsize = struct.unpack_from("<II", data, off)
        if cmdsize < 8 or off + cmdsize > header_end:
            raise RuntimeError(f"Load command {idx} has invalid size {cmdsize}")

        if cmd == LC_SEGMENT_64:
            nsects = struct.unpack_from("<I", data, off + 64)[0]
            for s in range(nsects):
                sect_off = off + 72 + s * 80
                if sect_off + 80 <= off + cmdsize:
                    fileoff = struct.unpack_from("<I", data, sect_off + 48)[0]
                    if 0 < fileoff < min_sect_off:
                        min_sect_off = fileoff
        elif cmd == LC_LOAD_DYLIB:
            name_off = struct.unpack_from("<I", data, off + 8)[0]
            end = data.find(b"\x00", off + name_off, off + cmdsize)
            if end == -1:
                end = off + cmdsize
            dylibs.append(data[off + name_off : end].decode("utf-8", errors="replace"))

        off += cmdsize

    if off != header_end:
        raise RuntimeError(f"Load command traversal ended at {off}, expected {header_end}")
    if header_end > min_sect_off:
        raise RuntimeError(f"Mach-O header ({header_end}) overlaps first section ({min_sect_off})")
    if require_fix_dylib and FIX_DYLIB_LOAD_PATH not in dylibs:
        raise RuntimeError(f"Missing LC_LOAD_DYLIB for {FIX_DYLIB_LOAD_PATH}")
    return dylibs


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify patched Geode 120Hz IPA.")
    parser.add_argument("ipa", help="Path to .ipa file to verify")
    parser.add_argument(
        "--skip-fix-dylib",
        action="store_true",
        help="Do not require Geode120HzFix.dylib (for source-patched builds)",
    )
    args = parser.parse_args()

    ipa_path = Path(args.ipa).resolve()
    if not ipa_path.is_file():
        raise FileNotFoundError(f"IPA not found: {ipa_path}")

    with zipfile.ZipFile(ipa_path, "r") as zf:
        names = zf.namelist()
        app_prefix = find_app_prefix(names)

        info_bytes = zf.read(app_prefix + "Info.plist")
        plist = plistlib.loads(info_bytes)
        for key in (
            "CADisableMinimumFrameDurationOnPhone",
            "CADisableMinimumFrameDuration",
            "GCSupportsGameMode",
        ):
            if plist.get(key) is not True:
                raise RuntimeError(f"Info.plist key {key} is not True (got {plist.get(key)!r})")
        print("[verify] Info.plist 120Hz + Game Mode keys: OK")

        name_set = set(names)
        required_files = list(REQUIRED_FRAMEWORKS)
        if not args.skip_fix_dylib:
            required_files.append("Frameworks/Geode120HzFix.dylib")
        for rel in required_files:
            full = app_prefix + rel
            if full not in name_set:
                raise RuntimeError(f"Missing required bundle file: {full}")
            info = zf.getinfo(full)
            if info.file_size == 0:
                raise RuntimeError(f"Bundle file is empty: {full}")
        print(f"[verify] Bundle frameworks & dylibs ({len(required_files)} files): OK")

        exec_name = plist.get("CFBundleExecutable", "Geode")
        exec_full = app_prefix + exec_name
        exec_bytes = zf.read(exec_full)
        dylibs = verify_macho_header(exec_bytes, require_fix_dylib=not args.skip_fix_dylib)
        exec_info = zf.getinfo(exec_full)
        unix_mode = (exec_info.external_attr >> 16) & 0o777
        if unix_mode and (unix_mode & 0o111) == 0:
            raise RuntimeError(f"Main executable {exec_full} lacks execute bit (mode={oct(unix_mode)})")
        print(f"[verify] Mach-O header & load commands ({len(dylibs)} LC_LOAD_DYLIB): OK")

    print(f"[verify] ALL CHECKS PASSED: {ipa_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
