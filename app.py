#!/usr/bin/env python3
"""Gemini Bridge: Gemini を表示する内蔵ブラウザ（macOS 標準のウィンドウタブ。タブごとに作業フォルダ）
+ MCP サーバーと Tailscale Funnel（固定 URL）の起動・停止。最後のタブを閉じると終了。
タブ n の URL は https://<host>/<token>/<n>/mcp（タブ 1 は従来の /<token>/mcp）で、Gemini には別々の連携アプリとして登録する。
内蔵ブラウザは人が操作するただの表示窓で、ページへのスクリプト注入や自動操作はしない（規約順守のため）。"""
import json, os, pathlib, re, shutil, signal, subprocess, sys, threading, time, webbrowser

import AppKit, WebKit, objc
from AppKit import NSApp, NSButton, NSMakeRect, NSTextField

from server import SLOTS, token

HERE = pathlib.Path(__file__).resolve().parent
LAST = HERE / ".last_folder"  # 旧形式（タブ 1 つだけ）。起動時に .slots.json へ移す
SHOWN = HERE / ".shown_url"  # 登録案内を出し済みの URL（1 行 1 つ）
PORT = os.environ.get("PORT", "8765")
GEMINI = "https://gemini.google.com/"
# /usr/local/bin/tailscale は本体を呼ぶ sh ラッパーで、terminate しても本体の funnel が残るため本体を直接使う
APP_CLI = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
TAILSCALE = APP_CLI if os.path.exists(APP_CLI) else (shutil.which("tailscale") or APP_CLI)
GREEN, ORANGE, RED, GRAY = (AppKit.NSColor.systemGreenColor(), AppKit.NSColor.systemOrangeColor(),
                            AppKit.NSColor.systemRedColor(), AppKit.NSColor.tertiaryLabelColor())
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


def load_slots():
    if not SLOTS.exists() and LAST.exists():
        SLOTS.write_text(json.dumps({"1": LAST.read_text().strip()}, ensure_ascii=False))
        LAST.unlink()
    return json.loads(SLOTS.read_text()) if SLOTS.exists() else {}


class Tab(AppKit.NSObject):
    """1 タブ = 1 ウィンドウ。Gemini の画面と、タブ番号（= 専用 URL）に結びつく作業フォルダを持つ。"""

    @objc.python_method
    def setup(self, bridge, slot):
        self.bridge, self.slot, self.hold = bridge, slot, 0.0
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
        return self.bridge.slots.get(self.slot)

    @objc.python_method
    def url(self):
        base = self.bridge.base
        return base and (f"{base}/{token()}/mcp" if self.slot == "1" else f"{base}/{token()}/{self.slot}/mcp")

    @objc.python_method
    def refresh(self):
        folder = self.folder()
        name = pathlib.Path(folder).name if folder else "作業フォルダを選択"
        self.window.setTitle_(f"{name}（タブ {self.slot}）" if folder else f"新しいタブ（タブ {self.slot}）")
        self.folder_btn.setTitle_(name)
        self.folder_btn.setToolTip_(f"作業フォルダ: {folder}（クリックで変更）" if folder else "Gemini に触らせるフォルダを選ぶ")

    @objc.python_method
    def set_status(self, text, color):
        self.status.setStringValue_(text)
        self.status.setToolTip_(text)
        self.dot.setContentTintColor_(color)

    @objc.python_method
    def show(self, text, color, public):
        if time.time() < self.hold:  # コピー完了などの案内を残す
            return
        if not self.folder():
            return self.set_status("作業フォルダを選んでください", GRAY)
        if public:
            url = self.url()
            self.copy_btn.setToolTip_(f"タブ {self.slot} 用の URL をコピー\n{url}")
            shown = set(SHOWN.read_text().split()) if SHOWN.exists() else set()
            if url not in shown:  # このタブの URL を初めて公開した時だけ登録を案内
                SHOWN.write_text("\n".join(sorted(shown | {url})))
                self.copyURL_(None)
                self.web.loadRequest_(gemini())
                self.set_status("URL をコピーしました → Gemini の 設定 → アプリ連携 → 連携サービス →"
                                f"「＋ カスタム」に貼り付け（名前の例: Local Pc {self.slot}）", GREEN)
                self.hold = time.time() + 60
                return
            text = f"公開中 — タブ {self.slot} の URL で登録した連携アプリを Gemini の Task モードで使えます"
        self.set_status(text, color)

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
        if url := self.url():
            subprocess.run(["pbcopy"], input=url.encode())
            self.set_status(f"タブ {self.slot} の URL をコピーしました", GREEN)
            self.hold = time.time() + 2

    def change_(self, _):
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setCanChooseDirectories_(True)
        panel.setCanChooseFiles_(False)
        panel.setMessage_(f"タブ {self.slot} で Gemini に触らせるフォルダ")
        if panel.runModal() == AppKit.NSModalResponseOK:
            self.bridge.slots[self.slot] = panel.URL().path()
            self.bridge.save()  # サーバーは呼び出しごとに読むので再起動は不要
            self.hold = 0.0
            self.refresh()

    def windowWillClose_(self, _):
        self.bridge.close_tab(self)


class Bridge(AppKit.NSObject):
    """全タブ共通の MCP サーバーと Funnel を管理する（アプリのデリゲート）。"""

    @objc.python_method
    def setup(self):
        self.procs, self.base, self.last, self.opened, self.gen, self.tabs = [], None, "", set(), 0, []
        self.state = ("", GRAY, False)
        self.slots = load_slots()
        for slot in sorted(self.slots, key=int) or ["1"]:
            self.open_tab(slot)
        self.tabs[0].window.makeKeyAndOrderFront_(None)
        AppKit.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(1.0, self, "tick:", None, True)
        self.start()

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
        used = set(self.slots) | {t.slot for t in self.tabs}
        n = 1
        while str(n) in used:
            n += 1
        self.open_tab(str(n))

    @objc.python_method
    def close_tab(self, tab):
        self.tabs.remove(tab)
        if self.tabs:  # 最後のタブ（= アプリ終了）は次回起動で復元するため残す
            self.slots.pop(tab.slot, None)
            self.save()

    @objc.python_method
    def save(self):
        SLOTS.write_text(json.dumps(self.slots, ensure_ascii=False, indent=1))

    @objc.python_method
    def start(self):
        self.stop()
        self.last = ""
        self.procs.append(subprocess.Popen([sys.executable, str(HERE / "server.py")], env={**os.environ, "PORT": PORT},
                                           cwd=HERE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not os.path.exists(TAILSCALE):
            self.stop()
            self.state = ("Tailscale が見つかりません。setup.sh を実行してください", RED, False)
            return
        self.state = ("Tailscale を起動中…", ORANGE, False)
        threading.Thread(target=self.watch, args=(self.gen,), daemon=True).start()

    @objc.python_method
    def watch(self, gen):  # 別スレッド: UI は触らず値だけ置き、tick が反映する。gen が変わったら（停止・再起動）手を引く
        subprocess.run(["open", "-g", "-a", "Tailscale"])  # 起動済みなら何もしない
        tried_up = False
        while gen == self.gen:
            r = subprocess.run([TAILSCALE, "status", "--json"], capture_output=True, text=True)
            try:
                state = json.loads(r.stdout)["BackendState"]
            except (ValueError, KeyError):
                state = None  # デーモン起動前
            if state == "Running":
                break
            if state == "Stopped" and not tried_up:  # ログイン済みだが切断中なら接続する
                tried_up = True
                try:
                    subprocess.run([TAILSCALE, "up"], capture_output=True, timeout=30)
                except subprocess.TimeoutExpired:
                    pass
            self.last = {"NeedsLogin": "Tailscale にログインしてください（メニューバーの Tailscale から。ログイン後に自動で続行します）",
                         "Stopped": "Tailscale を接続中…"}.get(state, "Tailscale の起動を待っています…")
            time.sleep(2)
        if gen != self.gen:
            return
        # 前回の異常終了で残った同じポートの Funnel が 443 を握っていると起動できない
        subprocess.run(["pkill", "-f", f"[Tt]ailscale funnel {PORT}$"])
        funnel = subprocess.Popen([TAILSCALE, "funnel", PORT], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.procs.append(funnel)
        if gen != self.gen:  # append 直前に停止された場合の取り残し防止
            funnel.terminate()
            return
        self.last = "Funnel を起動中…"
        for line in funnel.stdout:
            if m := re.search(r"https://login\.tailscale\.com/\S+", line):
                if m[0] not in self.opened:  # Funnel 有効化などの承認ページ
                    self.opened.add(m[0])
                    webbrowser.open(m[0])
                self.last = "ブラウザで Tailscale の承認をしてください（承認後に自動で続行します）"
            elif m := re.search(r"https://[\w-]+(\.[\w-]+)*\.ts\.net", line):
                self.base = m[0]
            elif line.strip() and not self.base:
                self.last = line.strip()[-200:]

    def tick_(self, _):
        if any(p.poll() is not None for p in self.procs):
            self.stop()
            self.state = (f"停止しました: {self.last or '原因不明'}（↻ で再試行）", RED, False)
        elif self.base:
            self.state = ("", GREEN, True)
        elif self.procs and self.last:
            self.state = (self.last, ORANGE, False)
        for t in self.tabs:
            t.show(*self.state)

    def restart_(self, _):
        self.start()

    @objc.python_method
    def stop(self):
        self.gen += 1
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            try:  # uvicorn は開いた接続が閉じるまで終わらず、終了・再起動が固まるため打ち切る
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self.procs, self.base = [], None

    def applicationShouldTerminateAfterLastWindowClosed_(self, _):
        return True

    def applicationWillTerminate_(self, _):
        self.stop()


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
