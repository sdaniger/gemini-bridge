# 初回だけ実行（Windows）: 依存を入れて、スタートメニューとデスクトップに Gemini Bridge のショートカットを作る
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$winget = @("--exact", "--silent", "--accept-source-agreements", "--accept-package-agreements")
if (-not (Test-Path "C:\Program Files\Tailscale\tailscale.exe")) { winget install --id Tailscale.Tailscale @winget }
# py ランチャーはインストール直後だと PATH に無いので既定の場所も見る
$py = (Get-Command py -ErrorAction SilentlyContinue).Source
if (-not $py) {
    $py = "$env:LOCALAPPDATA\Programs\Python\Launcher\py.exe"
    if (-not (Test-Path $py)) { winget install --id Python.Python.3.13 --scope user @winget }
}
if (-not (Test-Path .venv)) { & $py -3 -m venv .venv }
& .venv\Scripts\python.exe -m pip install -q mcp
$shell = New-Object -ComObject WScript.Shell
foreach ($dir in [Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("Desktop")) {
    $s = $shell.CreateShortcut("$dir\Gemini Bridge.lnk")
    $s.TargetPath = "$PSScriptRoot\.venv\Scripts\pythonw.exe"  # pythonw: 黒いコンソール窓を出さない
    $s.Arguments = "`"$PSScriptRoot\gui.py`""
    $s.WorkingDirectory = $PSScriptRoot
    $s.Save()
}
Write-Host "作成しました: スタートメニューとデスクトップの Gemini Bridge"
Write-Host "次にタスクバーの Tailscale からログインしてから、Gemini Bridge を起動してください。"
