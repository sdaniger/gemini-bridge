# Gemini Bridge

Gemini の Web チャットから、自分の PC のフォルダを操作できるようにするアプリです。macOS / Linux / Windows で動きます。

- Gemini 公式の「カスタムアプリ連携」(リモート MCP) を使います。Gemini のページを自動操作することはありません。
- 公開 URL は Tailscale Funnel で固定されます。
- Gemini ができること: ファイル一覧・読み取り・作成・編集、コマンド実行。対象は選んだフォルダの中だけです。
- タブを複数作れます。タブごとに別の作業フォルダと URL を持ちます。
  - macOS: ⌘T。各タブに Gemini の画面が入っています。
  - Linux / Windows: 小さな管理窓の「＋」。Gemini は普段のブラウザで開きます。

## 必要なもの

- Tailscale アカウント (無料)
- カスタムアプリ連携が使える Gemini アカウント
- macOS: [Homebrew](https://brew.sh)
- Linux: git、Python 3.10 以上、tkinter (例: `sudo apt install git python3-tk python3-venv`)
- Windows: winget (Windows 10/11 に標準搭載)

## インストール

macOS / Linux (ターミナル):

```sh
git clone https://github.com/sdaniger/gemini-bridge.git ~/gemini-bridge && ~/gemini-bridge/setup.sh
```

Windows (PowerShell):

```powershell
irm https://github.com/sdaniger/gemini-bridge/archive/main.zip -OutFile $env:TEMP\gb.zip; Expand-Archive $env:TEMP\gb.zip $HOME -Force; powershell -ExecutionPolicy Bypass -File $HOME\gemini-bridge-main\setup.ps1
```

できるもの:

- macOS: `~/Applications/Gemini Bridge.app`
- Linux: アプリ一覧の Gemini Bridge
- Windows: スタートメニューとデスクトップの Gemini Bridge

Tailscale と Python は、入っていなければインストールされます。途中でパスワードや管理者の確認を求められます。

## 使い方

1. Tailscale にログインします (初回のみ)。
   - macOS / Windows: Tailscale アプリから。
   - Linux: `sudo tailscale up`。
2. Gemini Bridge をダブルクリックし、作業フォルダを選びます。
   - 初回は Funnel を有効にする承認ページがブラウザで開きます。
   - 公開されると URL が自動でコピーされます。
3. Gemini に URL を登録します (初回のみ)。
   - 場所: 設定 → パーソナル インテリジェンス → アプリ連携 → 連携サービス →「＋ カスタム」
   - URL を貼り付けて接続します。名前は例えば「Local Pc」。
4. チャットで **Task** を選び、`@Local Pc` を候補から選んで依頼します。Chat モードでは動きません。

### タブを複数使う

- Gemini がどのフォルダを触るかは、チャットで `@` 指定した連携アプリ (URL) で決まります。どのタブで入力したかは関係ありません。
- 2 つ目以降のタブの URL は、別の名前で登録してください (例: 「Local Pc 5」)。
- 登録した名前に合わせて `@` 指定してください。

## 注意

- URL を知っている人は、その PC でコマンドを実行できます。URL は秘密にしてください。
  - URL の秘密部分は `.token` にあります。消すと次回起動時に作り直されます。その後は Gemini に登録し直してください。
- Gemini のツール許可で「常に許可」にすると、確認なしでコマンドが実行されます。
- 更新方法:
  - macOS / Linux: `git pull`。macOS で Python を更新したときは `setup.sh` も再実行してください。
  - Windows: インストールと同じコマンドを再実行します。作業フォルダの設定と `.token` は残ります。

## 開発

```sh
.venv/bin/python -m unittest test_server
```
