# Gemini Bridge

Gemini の Web チャットから、自分の Mac のフォルダを操作できるようにする macOS アプリです。

- Gemini 公式の「カスタムアプリ連携」(リモート MCP) を使います。Gemini のページを自動操作することはありません。
- 公開 URL は Tailscale Funnel で固定されます。
- Gemini ができること: ファイル一覧・読み取り・作成・編集、コマンド実行。対象は選んだフォルダの中だけです。
- タブを複数開けます (⌘T)。タブごとに別の作業フォルダと URL を持ちます。

## 必要なもの

- macOS
- [Homebrew](https://brew.sh)
- Tailscale アカウント (無料)
- カスタムアプリ連携が使える Gemini アカウント

## インストール

```sh
git clone https://github.com/sdaniger/gemini-bridge.git ~/gemini-bridge && ~/gemini-bridge/setup.sh
```

`~/Applications/Gemini Bridge.app` ができます。Tailscale が入っていなければインストールされ、その途中で Mac のパスワードを聞かれます。

## 使い方

1. Tailscale アプリを開いてログインします (初回のみ)。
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

- URL を知っている人は、その Mac でコマンドを実行できます。URL は秘密にしてください。
  - URL の秘密部分は `.token` にあります。消すと次回起動時に作り直されます。その後は Gemini に登録し直してください。
- Gemini のツール許可で「常に許可」にすると、確認なしでコマンドが実行されます。
- 更新するには `git pull` を実行してください。Python を更新したときは `setup.sh` も再実行してください。

## 開発

```sh
.venv/bin/python -m unittest test_server
```
