#!/usr/bin/env python3
"""Patch an official Geode iOS Launcher .ipa for stable 120Hz on LiveContainer + iOS 27."""

from __future__ import annotations

import argparse
import os
import plistlib
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path

MH_MAGIC_64 = 0xFEEDFACF
MH_MAGIC_32 = 0xFEEDFACE
FAT_MAGIC = 0xCAFEBABE
FAT_CIGAM = 0xBEBAFECA
LC_SEGMENT_64 = 0x19
LC_LOAD_DYLIB = 0x0C
LC_ID_DYLIB = 0x0D
LC_LOAD_WEAK_DYLIB = 0x80000018
LC_REEXPORT_DYLIB = 0x8000001F

FIX_DYLIB_LOAD_PATH = "@loader_path/Frameworks/Geode120HzFix.dylib"
ANGLE_FRAMEWORKS = (
    "ANGLEGLKit.framework",
    "libEGL.framework",
    "libGLESv2.framework",
)


def align8(value: int) -> int:
    return (value + 7) & ~7


def read_cstr(data: bytearray | bytes, offset: int, limit: int) -> str:
    end = data.find(b"\x00", offset, limit)
    if end == -1:
        end = limit
    return data[offset:end].decode("utf-8", errors="replace")


def inject_load_dylib(binary_path: Path, load_path: str) -> bool:
    """Append an LC_LOAD_DYLIB command into a 64-bit Mach-O binary if not already present."""
    data = bytearray(binary_path.read_bytes())
    if len(data) < 32:
        raise ValueError(f"{binary_path} is too small to be a Mach-O binary")

    magic = struct.unpack_from("<I", data, 0)[0]
    if magic != MH_MAGIC_64:
        raise ValueError(f"{binary_path} is not a 64-bit Mach-O binary (magic=0x{magic:08x})")

    ncmds, sizeofcmds = struct.unpack_from("<II", data, 16)
    header_end = 32 + sizeofcmds
    if header_end > len(data):
        raise ValueError(f"{binary_path} has corrupt Mach-O header")

    min_sect_off = len(data)
    off = 32
    for _ in range(ncmds):
        if off + 8 > header_end:
            raise ValueError(f"{binary_path} load command table truncated")
        cmd, cmdsize = struct.unpack_from("<II", data, off)
        if cmdsize < 8 or off + cmdsize > header_end:
            raise ValueError(f"{binary_path} invalid load command size {cmdsize}")

        if cmd == LC_SEGMENT_64:
            nsects = struct.unpack_from("<I", data, off + 64)[0]
            for s in range(nsects):
                sect_off = off + 72 + s * 80
                if sect_off + 80 <= off + cmdsize:
                    fileoff = struct.unpack_from("<I", data, sect_off + 48)[0]
                    if 0 < fileoff < min_sect_off:
                        min_sect_off = fileoff
        elif cmd in (LC_LOAD_DYLIB, LC_ID_DYLIB, LC_LOAD_WEAK_DYLIB, LC_REEXPORT_DYLIB):
            name_off = struct.unpack_from("<I", data, off + 8)[0]
            if name_off < cmdsize:
                existing = read_cstr(data, off + name_off, off + cmdsize)
                if existing == load_path:
                    return False

        off += cmdsize

    raw_name = load_path.encode("utf-8") + b"\x00"
    padded_name_len = align8(len(raw_name))
    new_cmdsize = 24 + padded_name_len
    free_padding = min_sect_off - header_end
    if free_padding < new_cmdsize:
        raise RuntimeError(
            f"Not enough Mach-O header padding in {binary_path.name}: "
            f"need {new_cmdsize} bytes, have {free_padding}"
        )

    dylib_cmd = struct.pack(
        "<IIIIII",
        LC_LOAD_DYLIB,
        new_cmdsize,
        24,       # name offset
        2,        # timestamp
        0x10000,  # current_version 1.0.0
        0x10000,  # compatibility_version 1.0.0
    ) + raw_name.ljust(padded_name_len, b"\x00")

    data[header_end : header_end + new_cmdsize] = dylib_cmd
    struct.pack_into("<II", data, 16, ncmds + 1, sizeofcmds + new_cmdsize)
    binary_path.write_bytes(data)
    return True


def is_executable_file(path: Path) -> bool:
    if path.suffix == ".dylib":
        return True
    try:
        with path.open("rb") as f:
            head = f.read(4)
        if len(head) < 4:
            return False
        if head.startswith(b"#!"):
            return True
        magic_le = struct.unpack("<I", head)[0]
        return magic_le in (MH_MAGIC_64, MH_MAGIC_32, FAT_MAGIC, FAT_CIGAM)
    except OSError:
        return False


def find_app_dir(payload_dir: Path) -> Path:
    apps = [p for p in payload_dir.iterdir() if p.is_dir() and p.name.endswith(".app")]
    if not apps:
        raise FileNotFoundError(f"No .app bundle found under {payload_dir}")
    for app in apps:
        if app.name == "Geode.app":
            return app
    return apps[0]


def patch_info_plist(plist_path: Path) -> None:
    with plist_path.open("rb") as f:
        plist = plistlib.load(f)

    plist["CADisableMinimumFrameDurationOnPhone"] = True
    plist["CADisableMinimumFrameDuration"] = True
    plist["GCSupportsGameMode"] = True
    plist["UIApplicationSupportsIndirectInputEvents"] = True

    with plist_path.open("wb") as f:
        plistlib.dump(plist, f, sort_keys=False)


def copy_angle_frameworks(app_dir: Path) -> list[str]:
    gd_frameworks = app_dir / "GDFrameworks"
    frameworks_dir = app_dir / "Frameworks"
    frameworks_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []

    for fw in ANGLE_FRAMEWORKS:
        src = gd_frameworks / fw
        dst = frameworks_dir / fw
        if src.exists():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst, symlinks=True)
            copied.append(fw)
        elif not dst.exists():
            print(f"[warn] Missing {fw} in both GDFrameworks/ and Frameworks/")
    return copied


def adhoc_sign_with_ldid(ldid_bin: str, app_dir: Path, geode_bin: Path, targets: list[Path]) -> None:
    ent_proc = subprocess.run([ldid_bin, "-e", str(geode_bin)], capture_output=True, text=True)
    ent_xml = ent_proc.stdout.strip() if ent_proc.returncode == 0 else ""

    for dylib in targets:
        subprocess.run([ldid_bin, "-S", str(dylib)], check=True)

    if ent_xml and "<plist" in ent_xml:
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False, encoding="utf-8") as tf:
            tf.write(ent_xml)
            ent_path = Path(tf.name)
        try:
            subprocess.run([ldid_bin, f"-S{ent_path}", str(geode_bin)], check=True)
        finally:
            ent_path.unlink(missing_ok=True)
    else:
        subprocess.run([ldid_bin, "-S", str(geode_bin)], check=True)

    codesig_dir = app_dir / "_CodeSignature"
    if codesig_dir.exists():
        shutil.rmtree(codesig_dir)


def repack_ipa(root_dir: Path, output_ipa: Path) -> None:
    output_ipa.parent.mkdir(parents=True, exist_ok=True)
    payload_dir = root_dir / "Payload"
    with zipfile.ZipFile(output_ipa, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for current, dirs, files in os.walk(payload_dir, followlinks=False):
            current_path = Path(current)
            dirs.sort()
            files.sort()

            rel_dir = current_path.relative_to(root_dir).as_posix() + "/"
            dir_info = zipfile.ZipInfo(rel_dir)
            dir_info.create_system = 3
            dir_info.external_attr = (0o040755 << 16) | 0x10
            zf.writestr(dir_info, b"")

            for dname in list(dirs):
                dpath = current_path / dname
                if dpath.is_symlink():
                    dirs.remove(dname)
                    rel_link = dpath.relative_to(root_dir).as_posix()
                    link_info = zipfile.ZipInfo(rel_link)
                    link_info.create_system = 3
                    link_info.external_attr = (0o120777 << 16)
                    zf.writestr(link_info, os.readlink(dpath).encode("utf-8"))

            for fname in files:
                fpath = current_path / fname
                rel_file = fpath.relative_to(root_dir).as_posix()
                info = zipfile.ZipInfo(rel_file)
                info.create_system = 3
                if fpath.is_symlink():
                    info.external_attr = (0o120777 << 16)
                    zf.writestr(info, os.readlink(fpath).encode("utf-8"))
                else:
                    mode = 0o100755 if is_executable_file(fpath) else 0o100644
                    info.external_attr = (mode << 16)
                    zf.writestr(info, fpath.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)


def main() -> int:
    parser = argparse.ArgumentParser(description="Patch official Geode iOS Launcher IPA for 120Hz.")
    parser.add_argument("--input", required=True, help="Path to official Geode .ipa")
    parser.add_argument("--output", required=True, help="Path for patched .ipa")
    parser.add_argument("--cahighfps", required=True, help="Path to compiled CAHighFPS.dylib")
    parser.add_argument("--fix-dylib", required=True, help="Path to compiled Geode120HzFix.dylib")
    parser.add_argument("--ldid", default="", help="Optional path to ldid binary for ad-hoc re-signing")
    args = parser.parse_args()

    input_ipa = Path(args.input).resolve()
    output_ipa = Path(args.output).resolve()
    cahighfps_src = Path(args.cahighfps).resolve()
    fix_dylib_src = Path(args.fix_dylib).resolve()

    if not input_ipa.is_file():
        raise FileNotFoundError(f"Input IPA not found: {input_ipa}")
    if not cahighfps_src.is_file():
        raise FileNotFoundError(f"CAHighFPS.dylib not found: {cahighfps_src}")
    if not fix_dylib_src.is_file():
        raise FileNotFoundError(f"Geode120HzFix.dylib not found: {fix_dylib_src}")

    with tempfile.TemporaryDirectory(prefix="geode_patch_") as tmp:
        tmp_dir = Path(tmp)
        with zipfile.ZipFile(input_ipa, "r") as zf:
            zf.extractall(tmp_dir)

        payload_dir = tmp_dir / "Payload"
        app_dir = find_app_dir(payload_dir)
        frameworks_dir = app_dir / "Frameworks"
        frameworks_dir.mkdir(parents=True, exist_ok=True)

        copied_fws = copy_angle_frameworks(app_dir)
        print(f"[patch] Copied ANGLE frameworks into Frameworks/: {copied_fws}")

        cahighfps_dst = frameworks_dir / "CAHighFPS.dylib"
        fix_dylib_dst = frameworks_dir / "Geode120HzFix.dylib"
        shutil.copy2(cahighfps_src, cahighfps_dst)
        shutil.copy2(fix_dylib_src, fix_dylib_dst)
        print("[patch] Installed CAHighFPS.dylib and Geode120HzFix.dylib")

        info_plist = app_dir / "Info.plist"
        with info_plist.open("rb") as f:
            plist_data = plistlib.load(f)
        exec_name = plist_data.get("CFBundleExecutable", "Geode")
        patch_info_plist(info_plist)
        print("[patch] Updated Info.plist (120Hz + Game Mode keys)")

        geode_bin = app_dir / exec_name
        injected = inject_load_dylib(geode_bin, FIX_DYLIB_LOAD_PATH)
        print(f"[patch] LC_LOAD_DYLIB ({FIX_DYLIB_LOAD_PATH}) injected={injected}")

        if args.ldid:
            adhoc_sign_with_ldid(args.ldid, app_dir, geode_bin, [cahighfps_dst, fix_dylib_dst])
            print(f"[patch] Re-signed binaries with {args.ldid}")

        repack_ipa(tmp_dir, output_ipa)
        print(f"[patch] Wrote patched IPA: {output_ipa}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
