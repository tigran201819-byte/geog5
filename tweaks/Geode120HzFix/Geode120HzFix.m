#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <fcntl.h>
#import <mach-o/loader.h>
#import <objc/runtime.h>
#import <string.h>
#import <sys/mman.h>
#import <sys/stat.h>
#import <unistd.h>

static NSString *const kOpenGLESPath = @"/System/Library/Frameworks/OpenGLES.framework/OpenGLES";
static NSString *const kANGLEPath = @"@executable_path/Frameworks/ANGLEGLKit.framework/ANGLEGLKit";

static uint32_t rnd32(uint32_t v, uint32_t r) {
    r--;
    return (v + r) & ~r;
}

static BOOL swizzleMethod(Class cls, SEL sel, IMP replacement, IMP *outOrig) {
    if (!cls || !sel || !replacement || !outOrig) {
        return NO;
    }
    Method m = class_getInstanceMethod(cls, sel);
    if (!m) {
        return NO;
    }
    if (class_addMethod(cls, sel, replacement, method_getTypeEncoding(m))) {
        Method superMethod = class_getInstanceMethod(class_getSuperclass(cls), sel);
        *outOrig = superMethod ? method_getImplementation(superMethod) : NULL;
    } else {
        *outOrig = method_setImplementation(m, replacement);
    }
    return YES;
}

static void ensureANGLEFrameworksInBundle(NSURL *gdBundleURL) {
    if (!gdBundleURL) {
        return;
    }
    NSFileManager *fm = [NSFileManager defaultManager];
    NSURL *destFrameworksURL = [gdBundleURL URLByAppendingPathComponent:@"Frameworks" isDirectory:YES];
    if (![fm fileExistsAtPath:destFrameworksURL.path]) {
        [fm createDirectoryAtURL:destFrameworksURL withIntermediateDirectories:YES attributes:nil error:nil];
    }

    NSString *launcherBundlePath = NSBundle.mainBundle.bundlePath;
    NSArray<NSString *> *frameworkNames = @[
        @"ANGLEGLKit.framework",
        @"libEGL.framework",
        @"libGLESv2.framework"
    ];

    for (NSString *fwName in frameworkNames) {
        NSURL *destURL = [destFrameworksURL URLByAppendingPathComponent:fwName isDirectory:YES];
        if ([fm fileExistsAtPath:destURL.path]) {
            continue;
        }
        NSString *srcPrimary = [[launcherBundlePath stringByAppendingPathComponent:@"Frameworks"] stringByAppendingPathComponent:fwName];
        NSString *srcFallback = [[launcherBundlePath stringByAppendingPathComponent:@"GDFrameworks"] stringByAppendingPathComponent:fwName];
        NSString *srcPath = [fm fileExistsAtPath:srcPrimary] ? srcPrimary : ([fm fileExistsAtPath:srcFallback] ? srcFallback : nil);
        if (srcPath) {
            NSError *copyErr = nil;
            [fm copyItemAtPath:srcPath toPath:destURL.path error:&copyErr];
            if (copyErr) {
                NSLog(@"[Geode120HzFix] Failed to copy %@: %@", fwName, copyErr.localizedDescription);
            } else {
                NSLog(@"[Geode120HzFix] Copied %@ to %@", fwName, destURL.path);
            }
        }
    }
}

// Returns: 0 = failed/missing, 1 = already patched, 2 = newly patched
static int patchBinaryOpenGLESToANGLE(NSString *execPath) {
    if (!execPath || execPath.length == 0) {
        return 0;
    }
    int fd = open(execPath.UTF8String, O_RDWR);
    if (fd < 0) {
        NSLog(@"[Geode120HzFix] Failed to open %@ for RW", execPath);
        return 0;
    }

    struct stat st;
    if (fstat(fd, &st) != 0 || st.st_size < (off_t)sizeof(struct mach_header_64)) {
        close(fd);
        return 0;
    }

    void *map = mmap(NULL, (size_t)st.st_size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (map == MAP_FAILED) {
        close(fd);
        return 0;
    }

    int result = 0;
    struct mach_header_64 *header = (struct mach_header_64 *)map;
    if (header->magic != MH_MAGIC_64) {
        munmap(map, (size_t)st.st_size);
        close(fd);
        return 0;
    }

    uint8_t *imageHeaderPtr = (uint8_t *)header + sizeof(struct mach_header_64);
    uint8_t *endOfCmds = imageHeaderPtr + header->sizeofcmds;
    if ((size_t)(endOfCmds - (uint8_t *)map) > (size_t)st.st_size) {
        munmap(map, (size_t)st.st_size);
        close(fd);
        return 0;
    }

    const char *oldPath = kOpenGLESPath.UTF8String;
    const char *newPath = kANGLEPath.UTF8String;
    uint32_t minSectOff = UINT32_MAX;
    struct dylib_command *targetCmd = NULL;
    BOOL hasANGLE = NO;

    struct load_command *cmd = (struct load_command *)imageHeaderPtr;
    for (uint32_t i = 0; i < header->ncmds; i++) {
        if ((uint8_t *)cmd + sizeof(struct load_command) > endOfCmds ||
            (uint8_t *)cmd + cmd->cmdsize > endOfCmds) {
            break;
        }
        if (cmd->cmd == LC_SEGMENT_64) {
            struct segment_command_64 *seg = (struct segment_command_64 *)cmd;
            struct section_64 *sect = (struct section_64 *)(seg + 1);
            for (uint32_t s = 0; s < seg->nsects; s++) {
                if (sect[s].offset > 0 && sect[s].offset < minSectOff) {
                    minSectOff = sect[s].offset;
                }
            }
        } else if (cmd->cmd == LC_LOAD_DYLIB) {
            struct dylib_command *dylib = (struct dylib_command *)cmd;
            if (dylib->dylib.name.offset < dylib->cmdsize) {
                const char *dylibName = (const char *)dylib + dylib->dylib.name.offset;
                if (strcmp(dylibName, newPath) == 0) {
                    hasANGLE = YES;
                    break;
                }
                if (strcmp(dylibName, oldPath) == 0) {
                    targetCmd = dylib;
                }
            }
        }
        cmd = (struct load_command *)((uint8_t *)cmd + cmd->cmdsize);
    }

    if (hasANGLE) {
        result = 1;
    } else if (targetCmd) {
        uint32_t newNameLen = (uint32_t)strlen(newPath) + 1;
        uint32_t newCmdSize = (uint32_t)sizeof(struct dylib_command) + rnd32(newNameLen, 8);
        int32_t sizeDiff = (int32_t)newCmdSize - (int32_t)targetCmd->cmdsize;
        uint64_t newHeaderEnd = (uint64_t)sizeof(struct mach_header_64) + (uint64_t)header->sizeofcmds + (uint64_t)sizeDiff;

        if (minSectOff != UINT32_MAX && newHeaderEnd <= minSectOff) {
            uint8_t *nextCmd = (uint8_t *)targetCmd + targetCmd->cmdsize;
            size_t remainingSize = (size_t)(endOfCmds - nextCmd);
            if (sizeDiff != 0 && remainingSize > 0) {
                memmove(nextCmd + sizeDiff, nextCmd, remainingSize);
            }
            header->sizeofcmds = (uint32_t)((int32_t)header->sizeofcmds + sizeDiff);
            memset((uint8_t *)targetCmd + sizeof(struct dylib_command), 0, newCmdSize - sizeof(struct dylib_command));
            targetCmd->cmdsize = newCmdSize;
            targetCmd->dylib.name.offset = (uint32_t)sizeof(struct dylib_command);
            strcpy((char *)targetCmd + targetCmd->dylib.name.offset, newPath);
            msync(map, (size_t)st.st_size, MS_SYNC);
            result = 2;
            NSLog(@"[Geode120HzFix] Patched OpenGLES -> ANGLEGLKit in %@", execPath);
        } else {
            NSLog(@"[Geode120HzFix] Not enough Mach-O header padding to inject ANGLEGLKit in %@", execPath);
        }
    }

    munmap(map, (size_t)st.st_size);
    close(fd);
    return result;
}

#pragma mark - Patcher Hooks

typedef void (^PatchCompletionBlock)(BOOL success, NSString *error);

static IMP gOrig_patchGDBinary = NULL;
static void hook_patchGDBinary(id self,
                               SEL _cmd,
                               NSURL *from,
                               NSURL *to,
                               uint64_t handlerAddress,
                               BOOL force,
                               BOOL safeMode,
                               BOOL entitlements,
                               PatchCompletionBlock completionHandler) {
    typedef void (*OrigFn)(id, SEL, NSURL *, NSURL *, uint64_t, BOOL, BOOL, BOOL, PatchCompletionBlock);
    PatchCompletionBlock wrapped = ^(BOOL success, NSString *error) {
        NSString *effectiveError = error;
        if (success && [[NSUserDefaults standardUserDefaults] boolForKey:@"USE_MAX_FPS"]) {
            NSURL *gdBundleURL = [to URLByDeletingLastPathComponent];
            ensureANGLEFrameworksInBundle(gdBundleURL);
            if (to.path) {
                int status = patchBinaryOpenGLESToANGLE(to.path);
                if (status == 2 && effectiveError == nil) {
                    effectiveError = @"force";
                }
            }
        }
        if (completionHandler) {
            completionHandler(success, effectiveError);
        }
    };
    ((OrigFn)gOrig_patchGDBinary)(self, _cmd, from, to, handlerAddress, force, safeMode, entitlements, wrapped);
}

static IMP gOrig_getPatchChecksum = NULL;
static NSString *hook_getPatchChecksum(id self, SEL _cmd, NSURL *from, BOOL safeMode) {
    typedef NSString *(*OrigFn)(id, SEL, NSURL *, BOOL);
    NSString *hash = ((OrigFn)gOrig_getPatchChecksum)(self, _cmd, from, safeMode);
    if (hash && [[NSUserDefaults standardUserDefaults] boolForKey:@"USE_MAX_FPS"]) {
        return [hash stringByAppendingString:@"-angle120"];
    }
    return hash;
}

__attribute__((constructor))
static void Geode120HzFixInit(void) {
    @autoreleasepool {
        NSUserDefaults *prefs = [NSUserDefaults standardUserDefaults];
        if (![prefs boolForKey:@"GEODE120_INIT_DONE"]) {
            [prefs setBool:YES forKey:@"FORCE_ANGLE"];
            [prefs setBool:YES forKey:@"GEODE120_INIT_DONE"];
            [prefs synchronize];
        }

        Class patcherClass = NSClassFromString(@"Patcher");
        if (patcherClass) {
            Class patcherMeta = object_getClass(patcherClass);
            swizzleMethod(patcherMeta,
                          @selector(patchGDBinary:to:withHandlerAddress:force:withSafeMode:withEntitlements:completionHandler:),
                          (IMP)hook_patchGDBinary,
                          &gOrig_patchGDBinary);
            swizzleMethod(patcherMeta,
                          @selector(getPatchChecksum:withSafeMode:),
                          (IMP)hook_getPatchChecksum,
                          &gOrig_getPatchChecksum);
            NSLog(@"[Geode120HzFix] Installed Patcher JIT-less 120Hz hooks");
        }
    }
}
