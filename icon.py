#!/usr/bin/env python3
"""setup.sh 用: Gemini 風グラデーションに </> 記号のアプリアイコン (.icns) を作る。使い方: icon.py 出力.icns"""
import pathlib, subprocess, sys, tempfile

import AppKit
from AppKit import NSColor, NSMakeRect


def png(size, path):
    rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, size, size, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0)
    AppKit.NSGraphicsContext.saveGraphicsState()
    AppKit.NSGraphicsContext.setCurrentContext_(AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    inset = size * 0.1  # macOS アイコンの標準余白
    side = size - 2 * inset
    shape = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
        NSMakeRect(inset, inset, side, side), side * 0.225, side * 0.225)
    colors = [NSColor.colorWithSRGBRed_green_blue_alpha_(r / 255, g / 255, b / 255, 1)
              for r, g, b in [(66, 133, 244), (155, 114, 203), (217, 101, 112)]]
    AppKit.NSGradient.alloc().initWithColors_(colors).drawInBezierPath_angle_(shape, -45)
    config = AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(side * 0.4, AppKit.NSFontWeightSemibold)
    config = config.configurationByApplyingConfiguration_(
        AppKit.NSImageSymbolConfiguration.configurationWithPaletteColors_([NSColor.whiteColor()]))
    mark = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(
        "chevron.left.forwardslash.chevron.right", None).imageWithSymbolConfiguration_(config)
    w, h = mark.size()
    mark.drawInRect_(NSMakeRect((size - w) / 2, (size - h) / 2, w, h))
    AppKit.NSGraphicsContext.restoreGraphicsState()
    rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(str(path), True)


with tempfile.TemporaryDirectory() as tmp:
    iconset = pathlib.Path(tmp) / "AppIcon.iconset"
    iconset.mkdir()
    for pt in [16, 32, 128, 256, 512]:
        png(pt, iconset / f"icon_{pt}x{pt}.png")
        png(pt * 2, iconset / f"icon_{pt}x{pt}@2x.png")
    subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", sys.argv[1]], check=True)
