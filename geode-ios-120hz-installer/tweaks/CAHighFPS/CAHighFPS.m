#import <Foundation/Foundation.h>
#import <QuartzCore/QuartzCore.h>
#import <UIKit/UIKit.h>
#import <objc/runtime.h>
#import <stdatomic.h>

#ifndef ENABLE_TRIPLE_BUFFERING
#define ENABLE_TRIPLE_BUFFERING 1
#endif

static atomic_bool gAppInBackground = false;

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

static void apply120HzToDisplayLink(CADisplayLink *link) {
    if (!link) {
        return;
    }
    if (@available(iOS 15.0, *)) {
        if ([link respondsToSelector:@selector(setPreferredFrameRateRange:)]) {
            link.preferredFrameRateRange = CAFrameRateRangeMake(120.0f, 120.0f, 120.0f);
            return;
        }
    }
    if ([link respondsToSelector:@selector(setPreferredFramesPerSecond:)]) {
        link.preferredFramesPerSecond = 120;
    }
}

#pragma mark - CADisplayLink Hooks

static IMP gOrig_DL_displayLinkWithTargetSelector = NULL;
static CADisplayLink *hook_DL_displayLinkWithTargetSelector(id self, SEL _cmd, id target, SEL sel) {
    typedef CADisplayLink *(*OrigFn)(id, SEL, id, SEL);
    CADisplayLink *link = ((OrigFn)gOrig_DL_displayLinkWithTargetSelector)(self, _cmd, target, sel);
    apply120HzToDisplayLink(link);
    return link;
}

static IMP gOrig_DL_setPreferredFrameRateRange = NULL;
static void hook_DL_setPreferredFrameRateRange(id self, SEL _cmd, CAFrameRateRange range) {
    typedef void (*OrigFn)(id, SEL, CAFrameRateRange);
    CAFrameRateRange forced = {120.0f, 120.0f, 120.0f};
    if (gOrig_DL_setPreferredFrameRateRange) {
        ((OrigFn)gOrig_DL_setPreferredFrameRateRange)(self, _cmd, forced);
    }
}

static IMP gOrig_DL_setPreferredFramesPerSecond = NULL;
static void hook_DL_setPreferredFramesPerSecond(id self, SEL _cmd, NSInteger fps) {
    typedef void (*OrigFn)(id, SEL, NSInteger);
    if (gOrig_DL_setPreferredFramesPerSecond) {
        ((OrigFn)gOrig_DL_setPreferredFramesPerSecond)(self, _cmd, 120);
    }
}

static IMP gOrig_DL_setFrameInterval = NULL;
static void hook_DL_setFrameInterval(id self, SEL _cmd, NSInteger interval) {
    typedef void (*OrigFn)(id, SEL, NSInteger);
    if (gOrig_DL_setFrameInterval) {
        ((OrigFn)gOrig_DL_setFrameInterval)(self, _cmd, 1);
    }
    apply120HzToDisplayLink((CADisplayLink *)self);
}

static IMP gOrig_DL_setPaused = NULL;
static void hook_DL_setPaused(id self, SEL _cmd, BOOL paused) {
    typedef void (*OrigFn)(id, SEL, BOOL);
    if (!gOrig_DL_setPaused) {
        return;
    }
    // Keep rendering active in foreground, but allow OS pause in background
    // so iOS 27 does not thermally throttle or watchdog-kill the process.
    BOOL effectivePaused = (paused && atomic_load(&gAppInBackground)) ? YES : NO;
    ((OrigFn)gOrig_DL_setPaused)(self, _cmd, effectivePaused);
}

#pragma mark - CADynamicFrameRateSource Hooks (Private CoreAnimation Class)

static IMP gOrig_DFRS_setPreferredFrameRateRange = NULL;
static void hook_DFRS_setPreferredFrameRateRange(id self, SEL _cmd, CAFrameRateRange range) {
    typedef void (*OrigFn)(id, SEL, CAFrameRateRange);
    CAFrameRateRange forced = {120.0f, 120.0f, 120.0f};
    if (gOrig_DFRS_setPreferredFrameRateRange) {
        ((OrigFn)gOrig_DFRS_setPreferredFrameRateRange)(self, _cmd, forced);
    }
}

static IMP gOrig_DFRS_setPaused = NULL;
static void hook_DFRS_setPaused(id self, SEL _cmd, BOOL paused) {
    typedef void (*OrigFn)(id, SEL, BOOL);
    if (!gOrig_DFRS_setPaused) {
        return;
    }
    BOOL effectivePaused = (paused && atomic_load(&gAppInBackground)) ? YES : NO;
    ((OrigFn)gOrig_DFRS_setPaused)(self, _cmd, effectivePaused);
}

#pragma mark - CAMetalLayer Triple Buffering (ANGLE Metal Backend)

#if ENABLE_TRIPLE_BUFFERING
static IMP gOrig_MetalLayer_init = NULL;
static id hook_MetalLayer_init(id self, SEL _cmd) {
    typedef id (*OrigFn)(id, SEL);
    id layer = ((OrigFn)gOrig_MetalLayer_init)(self, _cmd);
    if (layer && [layer respondsToSelector:@selector(setMaximumDrawableCount:)]) {
        ((CAMetalLayer *)layer).maximumDrawableCount = 3;
    }
    return layer;
}

static IMP gOrig_MetalLayer_setMaxDrawables = NULL;
static void hook_MetalLayer_setMaxDrawables(id self, SEL _cmd, NSUInteger count) {
    typedef void (*OrigFn)(id, SEL, NSUInteger);
    if (gOrig_MetalLayer_setMaxDrawables) {
        NSUInteger clamped = (count < 3) ? 3 : count;
        ((OrigFn)gOrig_MetalLayer_setMaxDrawables)(self, _cmd, clamped);
    }
}
#endif

__attribute__((constructor))
static void CAHighFPSInit(void) {
    @autoreleasepool {
        NSNotificationCenter *nc = [NSNotificationCenter defaultCenter];
        [nc addObserverForName:UIApplicationDidEnterBackgroundNotification
                        object:nil
                         queue:nil
                    usingBlock:^(NSNotification *note) {
                        atomic_store(&gAppInBackground, true);
                    }];
        [nc addObserverForName:UIApplicationWillEnterForegroundNotification
                        object:nil
                         queue:nil
                    usingBlock:^(NSNotification *note) {
                        atomic_store(&gAppInBackground, false);
                    }];
        [nc addObserverForName:UIApplicationDidBecomeActiveNotification
                        object:nil
                         queue:nil
                    usingBlock:^(NSNotification *note) {
                        atomic_store(&gAppInBackground, false);
                    }];

        Class dlClass = [CADisplayLink class];
        swizzleMethod(object_getClass(dlClass),
                      @selector(displayLinkWithTarget:selector:),
                      (IMP)hook_DL_displayLinkWithTargetSelector,
                      &gOrig_DL_displayLinkWithTargetSelector);
        if (@available(iOS 15.0, *)) {
            swizzleMethod(dlClass,
                          @selector(setPreferredFrameRateRange:),
                          (IMP)hook_DL_setPreferredFrameRateRange,
                          &gOrig_DL_setPreferredFrameRateRange);
        }
        swizzleMethod(dlClass,
                      @selector(setPreferredFramesPerSecond:),
                      (IMP)hook_DL_setPreferredFramesPerSecond,
                      &gOrig_DL_setPreferredFramesPerSecond);
        swizzleMethod(dlClass,
                      @selector(setFrameInterval:),
                      (IMP)hook_DL_setFrameInterval,
                      &gOrig_DL_setFrameInterval);
        swizzleMethod(dlClass,
                      @selector(setPaused:),
                      (IMP)hook_DL_setPaused,
                      &gOrig_DL_setPaused);

        // Runtime-guarded for iOS 27 Beta 2 compatibility
        Class dfrsClass = NSClassFromString(@"CADynamicFrameRateSource");
        if (dfrsClass) {
            if (@available(iOS 15.0, *)) {
                swizzleMethod(dfrsClass,
                              @selector(setPreferredFrameRateRange:),
                              (IMP)hook_DFRS_setPreferredFrameRateRange,
                              &gOrig_DFRS_setPreferredFrameRateRange);
            }
            swizzleMethod(dfrsClass,
                          @selector(setPaused:),
                          (IMP)hook_DFRS_setPaused,
                          &gOrig_DFRS_setPaused);
        }

#if ENABLE_TRIPLE_BUFFERING
        Class metalLayerClass = NSClassFromString(@"CAMetalLayer");
        if (metalLayerClass) {
            swizzleMethod(metalLayerClass,
                          @selector(init),
                          (IMP)hook_MetalLayer_init,
                          &gOrig_MetalLayer_init);
            swizzleMethod(metalLayerClass,
                          @selector(setMaximumDrawableCount:),
                          (IMP)hook_MetalLayer_setMaxDrawables,
                          &gOrig_MetalLayer_setMaxDrawables);
        }
#endif
        NSLog(@"[CAHighFPS] Initialized 120Hz ProMotion hooks (triple_buffering=%d)", ENABLE_TRIPLE_BUFFERING);
    }
}
