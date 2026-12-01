#!/usr/bin/env python3
"""Gemini Bridge（macOS 版）: Gemini を表示する内蔵ブラウザ（macOS 標準のウィンドウタブ。タブごとに作業フォルダ）。
サーバーと Funnel の管理は core.py。最後のタブを閉じると終了。
内蔵ブラウザは人が操作するただの表示窓で、ページへのスクリプト注入や自動操作はしない（規約順守のため）。"""
import pathlib, signal, subprocess, time

import AppKit, WebKit, objc
from AppKit import NSApp, NSButton, NSMakeRect, NSTextField

from core import GEMINI, Core

COLORS = {"idle": AppKit.NSColor.tertiaryLabelColor(), "busy": AppKit.NSColor.systemOrangeColor(),
          "ok": AppKit.NSColor.systemGreenColor(), "error": AppKit.NSColor.systemRedColor()}
TOOLBAR = ["status", AppKit.NSToolbarFlexibleSpaceItemIdentifier, "folder", "copy", "restart"]


def symbol(name, size=13):
    img = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    return img.imageWithSymbolConfiguration_(
        AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, AppKit.NSFontWeightRegular))


def button(title, sym, target, action, tip):
    b = (NSButton.buttonWithTitle_image_target_action_(title, symbol(sym), target, action) if title
         else NSButton.buttonWithImage_target_action_(symbol(sym), target, action))
    b.setBezelStyle_(AppKit.NSBezelStyleTexturedRounded)
    b.setImagePosition_(AppKit.NSImageLeading if title else AppKit.NSImageOnly)
    b.setToolTip_(tip)
    return b


def gemini():
    return AppKit.NSURLRequest.requestWithURL_(AppKit.NSURL.URLWithString_(GEMINI))


class Tab(AppKit.NSObject):
    """1 タブ = 1 ウィンドウ。Gemini の画面と、タブ番号（= 専用 URL）に結びつく作業フォルダを持つ。"""

    @objc.python_method
    def setup(self, bridge, slot):
        self.bridge, self.core, self.slot, self.hold = bridge, bridge.core, slot, 0.0
        w = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 1100, 820),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
            | AppKit.NSWindowStyleMaskMiniaturizable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered, False)
        w.setReleasedWhenClosed_(False)  # 解放は Python 側の参照に任せる
        w.setTitleVisibility_(AppKit.NSWindowTitleHidden)  # タイトル（フォルダ名）はタブにだけ出す
        w.setMinSize_((720, 480))
        w.setTabbingMode_(AppKit.NSWindowTabbingModePreferred)
        w.setDelegate_(self)
        self.dot = AppKit.NSImageView.imageViewWithImage_(symbol("circle.fill", 9))
        self.status = NSTextField.labelWithString_("")
        self.status.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        self.status.setContentCompressionResistancePriority_forOrientation_(
            250, AppKit.NSLayoutConstraintOrientationHorizontal)  # 長いメッセージは末尾を省略（全文はツールチップ）
        self.status.widthAnchor().constraintLessThanOrEqualToConstant_(460).setActive_(True)
        status = AppKit.NSStackView.stackViewWithViews_([self.dot, self.status])
        status.setSpacing_(6)
        self.folder_btn = button("作業フォルダを選択", "folder", self, "change:", "Gemini に触らせるフォルダを選ぶ")
        self.copy_btn = button("URL をコピー", "link", self, "copyURL:", "Gemini に登録する URL をコピー")
        restart = button(None, "arrow.clockwise", bridge, "restart:", "サーバーと Funnel を再起動（全タブ共通）")
        self.items = {}
        for ident, view in [("status", status), ("folder", self.folder_btn), ("copy", self.copy_btn), ("restart", restart)]:
            self.items[ident] = AppKit.NSToolbarItem.alloc().initWithItemIdentifier_(ident)
            self.items[ident].setView_(view)
        toolbar = AppKit.NSToolbar.alloc().initWithIdentifier_("main")
        toolbar.setDelegate_(self)
        toolbar.setDisplayMode_(AppKit.NSToolbarDisplayModeIconOnly)
        w.setToolbar_(toolbar)
        w.setToolbarStyle_(AppKit.NSWindowToolbarStyleUnified)
        # 設定は既定のまま = 既定のデータストアを全タブで共有（ログインも共通）
        self.web = WebKit.WKWebView.alloc().initWithFrame_configuration_(
            w.contentView().bounds(), WebKit.WKWebViewConfiguration.alloc().init())
        self.web.setUIDelegate_(self)
        self.web.setAllowsBackForwardNavigationGestures_(True)
        self.web.loadRequest_(gemini())
        w.setContentView_(self.web)
        self.window = w
        self.refresh()
        return self

    @objc.python_method
    def folder(self):
        return self.core.slots.get(self.slot)

    @objc.python_method
    def refresh(self):
        folder = self.folder()
        name = pathlib.Path(folder).name if folder else "作業フォルダを選択"
        self.window.setTitle_(f"{name}（タブ {self.slot}）" if folder else f"新しいタブ（タブ {self.slot}）")
        self.folder_btn.setTitle_(name)
        self.folder_btn.setToolTip_(f"作業フォルダ: {folder}（クリックで変更）" if folder else "Gemini に触らせるフォルダを選ぶ")

    @objc.python_method
    def set_status(self, text, level):
        self.status.setStringValue_(text)
        self.status.setToolTip_(text)
        self.dot.setContentTintColor_(COLORS[level])

    @objc.python_method
    def show(self, text, level):
        if time.time() < self.hold:  # コピー完了などの案内を残す
            return
        if not self.folder():
            return self.set_status("作業フォルダを選んでください", "idle")
        if level == "ok":
            url = self.core.url(self.slot)
            self.copy_btn.setToolTip_(f"タブ {self.slot} 用の URL をコピー\n{url}")
            if self.core.first_time(url):  # このタブの URL を初めて公開した時だけ登録を案内
                self.copyURL_(None)
                self.web.loadRequest_(gemini())
                self.set_status("URL をコピーしました → Gemini の 設定 → アプリ連携 → 連携サービス →"
                                f"「＋ カスタム」に貼り付け（名前の例: Local Pc {self.slot}）", "ok")
                self.hold = time.time() + 60
                return
            text = f"公開中 — タブ {self.slot} の URL で登録した連携アプリを Gemini の Task モードで @ 指定"
        self.set_status(text, level)

    def toolbarDefaultItemIdentifiers_(self, _):
        return TOOLBAR

    def toolbarAllowedItemIdentifiers_(self, _):
        return TOOLBAR

    def toolbar_itemForItemIdentifier_willBeInsertedIntoToolbar_(self, _, ident, __):
        return self.items.get(ident)

    # 内蔵ブラウザ: 新しいウィンドウを開くリンクは同じ画面で開く
    def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(self, web, config, action, features):
        web.loadRequest_(action.request())
        return None

    # 内蔵ブラウザ: Gemini へのファイル添付
    def webView_runOpenPanelWithParameters_initiatedByFrame_completionHandler_(self, web, params, frame, handler):
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setAllowsMultipleSelection_(params.allowsMultipleSelection())
        handler(panel.URLs() if panel.runModal() == AppKit.NSModalResponseOK else None)

    def copyURL_(self, _):
        if url := self.core.url(self.slot):
            subprocess.run(["pbcopy"], input=url.encode())
            self.set_status(f"タブ {self.slot} の URL をコピーしました", "ok")
            self.hold = time.time() + 2

    def change_(self, _):
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setCanChooseDirectories_(True)
        panel.setCanChooseFiles_(False)
        panel.setMessage_(f"タブ {self.slot} で Gemini に触らせるフォルダ")
        if panel.runModal() == AppKit.NSModalResponseOK:
            self.core.slots[self.slot] = panel.URL().path()
            self.core.save()  # サーバーは呼び出しごとに読むので再起動は不要
            self.hold = 0.0
            self.refresh()

    def windowWillClose_(self, _):
        self.bridge.close_tab(self)


class Bridge(AppKit.NSObject):
    """アプリのデリゲート。タブ（ウィンドウ）を管理し、1 秒ごとに共通の状態を各タブへ配る。"""

    @objc.python_method
    def setup(self):
        self.core, self.tabs, self.quitting = Core(), [], False
        for slot in sorted(self.core.slots, key=int) or ["1"]:
            self.open_tab(slot)
        self.tabs[0].window.makeKeyAndOrderFront_(None)
        AppKit.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(1.0, self, "tick:", None, True)
        self.core.start()

    @objc.python_method
    def open_tab(self, slot):
        tab = Tab.alloc().init().setup(self, slot)
        if self.tabs:  # 今見ているタブの隣に追加
            key = next((t.window for t in self.tabs if t.window.isKeyWindow()), self.tabs[-1].window)
            key.addTabbedWindow_ordered_(tab.window, AppKit.NSWindowAbove)
        else:
            tab.window.center()
            tab.window.setFrameAutosaveName_("main")  # 前回の位置と大きさを復元
        tab.window.makeKeyAndOrderFront_(None)
        if not tab.window.tabGroup().isTabBarVisible():  # タブが 1 つでもタブバー（＋ボタン）を出す
            tab.window.toggleTabBar_(None)
        self.tabs.append(tab)
        if not tab.folder():  # 表示直後にフォルダ選択を出す
            tab.performSelector_withObject_afterDelay_("change:", None, 0.5)

    def newWindowForTab_(self, _):  # タブバーの「＋」と ⌘T
        self.open_tab(self.core.free_slot({t.slot for t in self.tabs}))

    @objc.python_method
    def close_tab(self, tab):
        self.tabs.remove(tab)
        if self.tabs and not self.quitting:  # アプリ終了時（⌘Q は全タブを閉じる）と最後のタブは次回起動で復元するため残す
            self.core.slots.pop(tab.slot, None)
            self.core.save()

    def tick_(self, _):
        state = self.core.poll()
        for t in self.tabs:
            t.show(*state)

    def restart_(self, _):
        self.core.start()

    def applicationShouldTerminate_(self, _):
        self.quitting = True
        return AppKit.NSTerminateNow

    def applicationShouldTerminateAfterLastWindowClosed_(self, _):
        return True

    def applicationWillTerminate_(self, _):
        self.core.stop()


def main_menu():
    """⌘C/⌘V/⌘Q などのショートカットはメニュー項目経由でしか効かないので最小限のメニューを作る。"""
    bar = AppKit.NSMenu.alloc().init()
    for title, items in [
        ("Gemini Bridge", [("Gemini Bridge を終了", "terminate:", "q")]),
        ("ファイル", [("新しいタブ", "newWindowForTab:", "t"), ("タブを閉じる", "performClose:", "w")]),
        ("編集", [("取り消す", "undo:", "z"), ("やり直す", "redo:", "Z"), ("カット", "cut:", "x"),
                 ("コピー", "copy:", "c"), ("ペースト", "paste:", "v"), ("すべてを選択", "selectAll:", "a")]),
        ("表示", [("戻る", "goBack:", "["), ("進む", "goForward:", "]"), ("再読み込み", "reload:", "r")]),
    ]:
        menu = AppKit.NSMenu.alloc().initWithTitle_(title)
        for name, action, key in items:
            menu.addItemWithTitle_action_keyEquivalent_(name, action, key)
        bar.addItemWithTitle_action_keyEquivalent_(title, None, "").setSubmenu_(menu)
    return bar


if __name__ == "__main__":
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    b = Bridge.alloc().init()
    app.setDelegate_(b)
    app.setMainMenu_(main_menu())
    b.setup()
    # pkill（.app の再起動）でも子プロセスを残さないよう正規の終了経路に乗せる
    signal.signal(signal.SIGTERM, lambda *_: NSApp.terminate_(None))
    app.activateIgnoringOtherApps_(True)
    app.run()
