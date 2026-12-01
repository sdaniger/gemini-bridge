"""Gemini Bridge の画面以外の部分（全 OS 共通）: タブ番号と作業フォルダの対応、MCP サーバーと Tailscale Funnel の起動・停止。
タブ n の URL は https://<host>/<token>/<n>/mcp（タブ 1 は従来の /<token>/mcp）。画面は app.py（macOS）と gui.py（Linux / Windows）。"""
import json, os, pathlib, re, shutil, subprocess, sys, threading, time, webbrowser

from server import SLOTS, token

HERE = pathlib.Path(__file__).resolve().parent
LAST = HERE / ".last_folder"  # 旧形式（タブ 1 つだけ）。初回に SLOTS へ移す
SHOWN = SLOTS.parent / ".shown_url"  # 登録案内を出し済みの URL（1 行 1 つ）
PORT = os.environ.get("PORT", "8765")
GEMINI = "https://gemini.google.com/"
MAC, WIN = sys.platform == "darwin", os.name == "nt"
NO_WINDOW = subprocess.CREATE_NO_WINDOW if WIN else 0  # Windows で子プロセスごとに黒い窓が開かないように


def find_tailscale():
    # macOS の /usr/local/bin/tailscale は本体を呼ぶ sh ラッパーで、terminate しても本体の funnel が残るため本体を直接使う
    for p in ["/Applications/Tailscale.app/Contents/MacOS/Tailscale", r"C:\Program Files\Tailscale\tailscale.exe"]:
        if os.path.exists(p):
            return p
    return shutil.which("tailscale")


TAILSCALE = find_tailscale()


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, creationflags=NO_WINDOW, **kw)


class Core:
    def __init__(self):
        self.procs, self.base, self.last, self.opened, self.gen = [], None, "", set(), 0
        self.state = ("", "idle")  # (表示文, "idle" | "busy" | "ok"（公開中） | "error")
        if not SLOTS.exists() and LAST.exists():
            SLOTS.write_text(json.dumps({"1": LAST.read_text().strip()}, ensure_ascii=False))
            LAST.unlink()
        self.slots = json.loads(SLOTS.read_text()) if SLOTS.exists() else {}

    def save(self):
        SLOTS.write_text(json.dumps(self.slots, ensure_ascii=False, indent=1))

    def free_slot(self, used=()):
        n = 1
        while str(n) in self.slots or str(n) in used:
            n += 1
        return str(n)

    def url(self, slot):
        return self.base and (f"{self.base}/{token()}/mcp" if slot == "1" else f"{self.base}/{token()}/{slot}/mcp")

    def first_time(self, url):
        """この URL の登録案内がまだなら記録して True。"""
        shown = set(SHOWN.read_text().split()) if SHOWN.exists() else set()
        if url in shown:
            return False
        SHOWN.write_text("\n".join(sorted(shown | {url})))
        return True

    def start(self):
        self.stop()
        self.last = ""
        # stdin のパイプはサーバーの寿命綱: この GUI がどう終わっても閉じ、サーバーも終わる（server.py の exit_with_parent）
        self.procs.append(subprocess.Popen([sys.executable, str(HERE / "server.py")], env={**os.environ, "PORT": PORT},
                                           cwd=HERE, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL, creationflags=NO_WINDOW))
        if MAC:  # 放置中に Mac がスリープすると Gemini から届かなくなり、そのチャットは接続不可のまま戻らない。起動中はスリープさせない
            # shortcut: macOS のアイドルスリープだけ防ぐ。蓋を閉じたスリープと Linux / Windows は未対応、必要になったら OS ごとに足す
            self.procs.append(subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())]))
        if not TAILSCALE:
            self.stop()
            self.state = ("Tailscale が見つかりません。setup を実行してください", "error")
            return
        self.state = ("Tailscale を起動中…", "busy")
        threading.Thread(target=self.watch, args=(self.gen,), daemon=True).start()

    def watch(self, gen):  # 別スレッド: 値だけ置き、poll が反映する。gen が変わったら（停止・再起動）手を引く
        if MAC:
            run(["open", "-g", "-a", "Tailscale"])  # 起動済みなら何もしない（Linux / Windows はデーモンが常駐）
        tried_up = False
        while gen == self.gen:
            try:
                state = json.loads(run([TAILSCALE, "status", "--json"]).stdout)["BackendState"]
            except (ValueError, KeyError):
                state = None  # デーモン起動前
            if state == "Running":
                break
            if state == "Stopped" and not tried_up:  # ログイン済みだが切断中なら接続する
                tried_up = True
                try:
                    run([TAILSCALE, "up"], timeout=30)
                except subprocess.TimeoutExpired:
                    pass
            self.last = {"NeedsLogin": "Tailscale にログインしてください（ログイン後に自動で続行します）",
                         "Stopped": "Tailscale を接続中…"}.get(state, "Tailscale の起動を待っています…")
            time.sleep(2)
        if gen != self.gen:
            return
        # 前回の異常終了で残った Funnel が 443 を握っていると起動できない
        if WIN:  # shortcut: Windows はコマンドラインで絞れないので tailscale.exe（CLI）を全部止める。常駐の GUI とデーモンは別名なので無事
            run(["taskkill", "/F", "/IM", "tailscale.exe"])
        else:
            run(["pkill", "-f", f"[Tt]ailscale funnel {PORT}$"])
        funnel = subprocess.Popen([TAILSCALE, "funnel", PORT], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, errors="replace", creationflags=NO_WINDOW)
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

    def poll(self):
        """1 秒ごとに GUI から呼ぶ。止まったプロセスを片付けて今の状態を返す。"""
        if any(p.poll() is not None for p in self.procs):
            self.stop()
            self.state = (f"停止しました: {self.last or '原因不明'}（↻ で再試行）", "error")
        elif self.base:
            self.state = ("公開中", "ok")
        elif self.procs and self.last:
            self.state = (self.last, "busy")
        return self.state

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
