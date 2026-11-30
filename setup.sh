#!/bin/bash
# 初回だけ実行: 依存を入れて ~/Applications/Gemini Bridge.app を作る（Tailscale のインストールで Mac のパスワードを聞かれる）
set -e
cd "$(dirname "$0")"
DIR="$PWD"
command -v brew >/dev/null || { echo "Homebrew が必要です: https://brew.sh"; exit 1; }
[ -d /Applications/Tailscale.app ] || brew install --cask tailscale-app
# .app 化に Python.app を含む Python、MCP SDK に 3.10 以上が要るため Homebrew の Python を使う
[ -x "$(brew --prefix)/bin/python3" ] || brew install python
[ -d .venv ] || "$(brew --prefix)/bin/python3" -m venv .venv
.venv/bin/pip install -q mcp pyobjc-framework-Cocoa pyobjc-framework-WebKit
APP="$HOME/Applications/Gemini Bridge.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
.venv/bin/python icon.py "$APP/Contents/Resources/AppIcon.icns"
cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Gemini Bridge</string>
  <key>CFBundleDisplayName</key><string>Gemini Bridge</string>
  <key>CFBundleIdentifier</key><string>local.gemini-bridge</string>
  <key>CFBundleExecutable</key><string>Gemini Bridge</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.developer-tools</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
EOF
SITE=$(.venv/bin/python -c 'import site; print(site.getsitepackages()[0])')
# Python 本体をこの .app の中にコピーして実行すると、Dock・メニューに "Python" ではなくこのアプリの名前とアイコンが出る
cat > "$APP/Contents/MacOS/Gemini Bridge" <<EOF
#!/bin/sh
B="\$(cd "\$(dirname "\$0")" && pwd)"
SRC="\$('$DIR/.venv/bin/python' -c 'import sys; print(sys.base_prefix)')/Resources/Python.app/Contents/MacOS/Python"
cmp -s "\$SRC" "\$B/python" || cp "\$SRC" "\$B/python"  # Homebrew の Python 更新に追従
# Finder から起動すると PATH に Homebrew が無く、Gemini の run_command で brew のツールが使えないので足す
export PATH="/opt/homebrew/bin:/usr/local/bin:\$PATH" PYTHONPATH='$SITE'
exec "\$B/python" '$DIR/app.py' >>/tmp/gemini-bridge.log 2>&1
EOF
chmod +x "$APP/Contents/MacOS/Gemini Bridge"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$APP"
echo "作成しました: $APP"
echo "次に Tailscale アプリを開いてログインしてから、Gemini Bridge をダブルクリックしてください。"
