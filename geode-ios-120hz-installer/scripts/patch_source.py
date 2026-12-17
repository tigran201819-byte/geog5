#!/usr/bin/env python3
"""Apply 120Hz + LiveContainer fixes directly to a clone of geode-sdk/ios-launcher."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path


def replace_once(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise RuntimeError(f"Expected snippet not found while patching {label}")
    if text.count(old) != 1:
        raise RuntimeError(f"Snippet matched {text.count(old)} times while patching {label}")
    return text.replace(old, new, 1)


def patch_settings_vc(path: Path) -> None:
    text = path.read_text(encoding="utf-8")

    old_visibility = (
        '\t\t[Setting create:@"Enable 120hz (Experimental)".loc type:SettingTypeToggle disabled:^BOOL() {\n'
        '\t\t\t//return ![Utils isSandboxed] || [[Utils getPrefs] integerForKey:@"ENTERPRISE_MODE"];\n'
        '\t\t\treturn ![Utils isSandboxed] || ![Utils isDevCert];\n'
        '\t\t\t// return YES;\n'
        '\t\t} visible:^BOOL() {\n'
        '\t\t\treturn [[Utils getPrefs] boolForKey:@"FORCE_ANGLE"];\n'
        '\t\t} prefsKey:@"USE_MAX_FPS" switchTag:20 action:nil custom:nil],'
    )
    new_visibility = (
        '\t\t[Setting create:@"Enable 120hz (Experimental)".loc type:SettingTypeToggle disabled:^BOOL() {\n'
        '\t\t\treturn ![Utils isSandboxed] || ![Utils isDevCert];\n'
        '\t\t} visible:^BOOL() {\n'
        '\t\t\treturn YES;\n'
        '\t\t} prefsKey:@"USE_MAX_FPS" switchTag:20 action:nil custom:nil],'
    )
    text = replace_once(text, old_visibility, new_visibility, "SettingsVC.m visibility")

    old_copy = (
        '\t\t\t\t\t\t[fm copyItemAtPath:[NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"Frameworks/ANGLEGLKit.framework"] toPath:[frameworksPath stringByAppendingPathComponent:@"ANGLEGLKit.framework"] error:nil];\n'
        '\t\t\t\t\t\t[fm copyItemAtPath:[NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"Frameworks/libEGL.framework"] toPath:[frameworksPath stringByAppendingPathComponent:@"libEGL.framework"] error:nil];\n'
        '\t\t\t\t\t\t[fm copyItemAtPath:[NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"Frameworks/libGLESv2.framework"] toPath:[frameworksPath stringByAppendingPathComponent:@"libGLESv2.framework"] error:nil];'
    )
    new_copy = (
        '\t\t\t\t\t\tfor (NSString *fwName in @[@"ANGLEGLKit.framework", @"libEGL.framework", @"libGLESv2.framework"]) {\n'
        '\t\t\t\t\t\t\tNSString *srcA = [NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:[@"Frameworks" stringByAppendingPathComponent:fwName]];\n'
        '\t\t\t\t\t\t\tNSString *srcB = [NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:[@"GDFrameworks" stringByAppendingPathComponent:fwName]];\n'
        '\t\t\t\t\t\t\tNSString *src = [fm fileExistsAtPath:srcA] ? srcA : srcB;\n'
        '\t\t\t\t\t\t\t[fm copyItemAtPath:src toPath:[frameworksPath stringByAppendingPathComponent:fwName] error:nil];\n'
        '\t\t\t\t\t\t}'
    )
    text = replace_once(text, old_copy, new_copy, "SettingsVC.m ANGLE framework copy")
    path.write_text(text, encoding="utf-8")


def patch_patcher_mm(path: Path) -> None:
    text = path.read_text(encoding="utf-8")

    old_tail = (
        '\t// why i have to do it twice? i have NO idea but it works\n'
        '\tif (entitlements) {\n'
        '\t\tNSString* execPath = to.path;\n'
        '\t\tNSString* error = LCParseMachO(execPath.UTF8String, false, ^(const char* path, struct mach_header_64* header, int fd, void* filePtr) {\n'
        '\t\t\tLCPatchExecSlice(path, header, true, [[Utils getPrefs] boolForKey:@"USE_MAX_FPS"]);\n'
        '\t\t});\n'
        '\t\tif (error) {\n'
        '\t\t\treturn completionHandler(NO, error);\n'
        '\t\t}\n'
        '\t}'
    )
    new_tail = (
        '\t// why i have to do it twice? i have NO idea but it works\n'
        '\tif (entitlements || [[Utils getPrefs] boolForKey:@"USE_MAX_FPS"]) {\n'
        '\t\tNSString* execPath = to.path;\n'
        '\t\tNSString* error = LCParseMachO(execPath.UTF8String, false, ^(const char* path, struct mach_header_64* header, int fd, void* filePtr) {\n'
        '\t\t\tLCPatchExecSlice(path, header, entitlements, [[Utils getPrefs] boolForKey:@"USE_MAX_FPS"]);\n'
        '\t\t});\n'
        '\t\tif (error) {\n'
        '\t\t\treturn completionHandler(NO, error);\n'
        '\t\t}\n'
        '\t}'
    )
    text = replace_once(text, old_tail, new_tail, "Patcher.mm ANGLE patch preservation")

    old_hash = 'NSString* hash = [Utils sha256sumWithString:[NSString stringWithFormat:@"%@-%@+%@",PATCH_VER,[modIDSorted componentsJoinedByString:@","], modHashSorted]];'
    new_hash = 'NSString* hash = [Utils sha256sumWithString:[NSString stringWithFormat:@"%@-%@-%@+%@",PATCH_VER,([[Utils getPrefs] boolForKey:@"USE_MAX_FPS"] ? @"120" : @"60"),[modIDSorted componentsJoinedByString:@","], modHashSorted]];'
    text = replace_once(text, old_hash, new_hash, "Patcher.mm getPatchChecksum")

    old_hash2 = 'NSString* toHash = [NSString stringWithFormat:@"%@-%@+%@",PATCH_VER,[modIDSorted componentsJoinedByString:@","], modHashSorted];'
    new_hash2 = 'NSString* toHash = [NSString stringWithFormat:@"%@-%@-%@+%@",PATCH_VER,([[Utils getPrefs] boolForKey:@"USE_MAX_FPS"] ? @"120" : @"60"),[modIDSorted componentsJoinedByString:@","], modHashSorted];'
    text = replace_once(text, old_hash2, new_hash2, "Patcher.mm patchGDBinary entitlements checksum")

    old_hash3 = 'hash = [Utils sha256sumWithString:[NSString stringWithFormat:@"%@-%@",PATCH_VER,[keys componentsJoinedByString:@","]]];'
    new_hash3 = 'hash = [Utils sha256sumWithString:[NSString stringWithFormat:@"%@-%@-%@",PATCH_VER,([[Utils getPrefs] boolForKey:@"USE_MAX_FPS"] ? @"120" : @"60"),[keys componentsJoinedByString:@","]]];'
    text = replace_once(text, old_hash3, new_hash3, "Patcher.mm patchGDBinary non-entitlements checksum")

    path.write_text(text, encoding="utf-8")


def patch_makefile(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    addition = (
        "\nbefore-package::\n"
        '\t@mkdir -p "$(THEOS_STAGING_DIR)/Applications/Geode.app/Frameworks"\n'
        '\t@cp -R Resources/GDFrameworks/*.framework "$(THEOS_STAGING_DIR)/Applications/Geode.app/Frameworks/"\n'
    )
    if "Resources/GDFrameworks/*.framework" not in text:
        text += addition
        path.write_text(text, encoding="utf-8")


def patch_cahighfps(repo: Path, custom_cahighfps: Path) -> None:
    dest_dir = repo / "CAHighFPS"
    shutil.copy2(custom_cahighfps, dest_dir / "CAHighFPS.m")
    makefile = (
        "ARCHS := arm64\n"
        "TARGET := iphone:clang:latest:15.0\n"
        "include $(THEOS)/makefiles/common.mk\n\n"
        "LIBRARY_NAME = CAHighFPS\n"
        "CAHighFPS_FILES = CAHighFPS.m\n"
        "CAHighFPS_CFLAGS = -fobjc-arc -DENABLE_TRIPLE_BUFFERING=1\n"
        "CAHighFPS_FRAMEWORKS = Foundation UIKit QuartzCore\n"
        "CAHighFPS_INSTALL_PATH = /Applications/Geode.app/Frameworks\n"
        "include $(THEOS_MAKE_PATH)/library.mk\n"
    )
    (dest_dir / "Makefile").write_text(makefile, encoding="utf-8")


def patch_root_vc_local_url(path: Path, gd_ipa_url: str) -> None:
    text = path.read_text(encoding="utf-8")
    text = replace_once(text, "#define LOCAL_BUILD 0", "#define LOCAL_BUILD 1", "RootViewController.m LOCAL_BUILD")
    old_line = '#define LOCAL_URL "http://192.168.1.22:3000/Geometry-2.209.ipa"'
    if old_line in text:
        text = replace_once(text, old_line, f'#define LOCAL_URL "{gd_ipa_url}"', "RootViewController.m LOCAL_URL")
    else:
        for line in text.splitlines():
            if line.startswith("#define LOCAL_URL "):
                text = replace_once(text, line, f'#define LOCAL_URL "{gd_ipa_url}"', "RootViewController.m LOCAL_URL")
                break
        else:
            raise RuntimeError("Could not find #define LOCAL_URL in RootViewController.m")
    path.write_text(text, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Patch geode-sdk/ios-launcher source tree.")
    parser.add_argument("--repo", required=True, help="Path to cloned geode-sdk/ios-launcher")
    parser.add_argument("--cahighfps-src", required=True, help="Path to custom CAHighFPS.m")
    parser.add_argument("--gd-ipa-url", default="", help="Optional Geometry Dash IPA URL for LOCAL_BUILD=1")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    patch_settings_vc(repo / "src" / "SettingsVC.m")
    patch_patcher_mm(repo / "src" / "Patcher.mm")
    patch_makefile(repo / "Makefile")
    patch_cahighfps(repo, Path(args.cahighfps_src).resolve())

    if args.gd_ipa_url.strip():
        patch_root_vc_local_url(repo / "src" / "RootViewController.m", args.gd_ipa_url.strip())

    print("[patch_source] Successfully patched geode-sdk/ios-launcher source tree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
