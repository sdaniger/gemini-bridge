#!/usr/bin/env python3
"""Gemini Bridge（Linux / Windows 版）: タブ（作業フォルダ）ごとの URL を管理する小さな窓。
Gemini は普段のブラウザで開いて人が操作する。サーバーと Funnel の管理は core.py。窓を閉じると終了。"""
import time, tkinter as tk, webbrowser
from tkinter import filedialog, ttk

from core import GEMINI, Core

COLORS = {"idle": "gray", "busy": "#d4a72c", "ok": "#2da44e", "error": "#cf222e"}


class App:
    def __init__(self, root):
        self.root, self.core, self.hold = root, Core(), 0.0
        root.title("Gemini Bridge")
        root.minsize(640, 0)
        top = ttk.Frame(root, padding=8)
        top.pack(fill="x")
        self.dot = tk.Label(top, text="●")
        self.dot.pack(side="left")
        self.status = ttk.Label(top, wraplength=420)
        self.status.pack(side="left", fill="x", expand=True)
        ttk.Button(top, text="↻ 再起動", command=self.core.start).pack(side="right")
        ttk.Button(top, text="Gemini を開く", command=lambda: webbrowser.open(GEMINI)).pack(side="right")
        self.rows = ttk.Frame(root, padding=(8, 0))
        self.rows.pack(fill="x")
        ttk.Button(root, text="＋ タブ（作業フォルダ）を追加", command=self.add).pack(anchor="w", padx=8, pady=8)
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self.draw()
        if not self.core.slots:
            root.after(300, self.add)
        self.core.start()
        self.tick()

    def draw(self):
        for w in self.rows.winfo_children():
            w.destroy()
        for i, slot in enumerate(sorted(self.core.slots, key=int)):
            ttk.Label(self.rows, text=f"タブ {slot}").grid(row=i, column=0, sticky="w", padx=(0, 8))
            ttk.Button(self.rows, text=self.core.slots[slot], command=lambda s=slot: self.change(s)).grid(
                row=i, column=1, sticky="ew")
            ttk.Button(self.rows, text="URL をコピー", command=lambda s=slot: self.copy(s)).grid(row=i, column=2)
            ttk.Button(self.rows, text="×", width=2, command=lambda s=slot: self.remove(s)).grid(row=i, column=3)
        self.rows.columnconfigure(1, weight=1)

    def ask(self, slot):
        return filedialog.askdirectory(parent=self.root, title=f"タブ {slot} で Gemini に触らせるフォルダ")

    def add(self):
        slot = self.core.free_slot()
        if folder := self.ask(slot):
            self.core.slots[slot] = folder
            self.core.save()
            self.draw()

    def change(self, slot):
        if folder := self.ask(slot):
            self.core.slots[slot] = folder
            self.core.save()  # サーバーは呼び出しごとに読むので再起動は不要
            self.draw()

    def remove(self, slot):
        del self.core.slots[slot]
        self.core.save()
        self.draw()

    def say(self, text, level, hold=0):
        self.status.config(text=text)
        self.dot.config(fg=COLORS[level])
        self.hold = time.time() + hold

    def copy(self, slot):
        if url := self.core.url(slot):
            self.root.clipboard_clear()
            self.root.clipboard_append(url)
            self.say(f"タブ {slot} の URL をコピーしました", "ok", 2)

    def tick(self):
        text, level = self.core.poll()
        if time.time() >= self.hold:
            if level == "ok":
                text = "公開中 — 各タブの URL で登録した連携アプリを Gemini の Task モードで @ 指定"
                for slot in sorted(self.core.slots, key=int):
                    if self.core.first_time(self.core.url(slot)):  # 初めて公開した URL だけ登録を案内
                        self.copy(slot)
                        self.say(f"タブ {slot} の URL をコピーしました → Gemini の 設定 → アプリ連携 → 連携サービス →"
                                 f"「＋ カスタム」に貼り付け（名前の例: Local Pc {slot}）", "ok", 60)
                        break
                else:
                    self.say(text, level)
            else:
                self.say(text or "作業フォルダを追加してください", level)
        self.root.after(1000, self.tick)

    def quit(self):
        self.core.stop()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
