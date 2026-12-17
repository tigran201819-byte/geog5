ARCHS := arm64
TARGET := iphone:clang:16.5:15.0

include $(THEOS)/makefiles/common.mk

LIBRARY_NAME = Geode120HzFix

Geode120HzFix_FILES = Geode120HzFix.m
Geode120HzFix_CFLAGS = -fobjc-arc
Geode120HzFix_FRAMEWORKS = Foundation UIKit
Geode120HzFix_LDFLAGS = -install_name @rpath/Geode120HzFix.dylib

include $(THEOS_MAKE_PATH)/library.mk
