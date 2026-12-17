ARCHS := arm64
TARGET := iphone:clang:16.5:15.0

include $(THEOS)/makefiles/common.mk

LIBRARY_NAME = CAHighFPS

CAHighFPS_FILES = CAHighFPS.m
CAHighFPS_FRAMEWORKS = Foundation UIKit QuartzCore
CAHighFPS_LDFLAGS = -install_name @rpath/CAHighFPS.dylib

ifeq ($(TRIPLE_BUFFER),0)
CAHighFPS_CFLAGS = -fobjc-arc -DENABLE_TRIPLE_BUFFERING=0
else
CAHighFPS_CFLAGS = -fobjc-arc -DENABLE_TRIPLE_BUFFERING=1
endif

include $(THEOS_MAKE_PATH)/library.mk
