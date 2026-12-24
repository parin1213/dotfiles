# PowerShell 7 (pwsh) 用プロファイル — 日常の対話シェル。
# PS 5.1 (Documents/WindowsPowerShell/...) は bootstrap / フォールバック用の最小版。
# pwsh は winget(Microsoft.PowerShell) で導入。既定シェル化は Windows Terminal の
# 既定プロファイルを PowerShell 7 にして行う。

# --- SSH 対話ログインは herdr へ（常駐セッション・モバイル回線断に強い）---
# herdr の config は %APPDATA%\herdr\config.toml を自分で読むので、環境変数の仕込みは要らない。
$isInteractiveSsh = $env:SSH_CONNECTION -and
                    -not $env:HERDR_ENV -and
                    -not [Console]::IsInputRedirected -and
                    -not [Console]::IsOutputRedirected
if ($isInteractiveSsh -and (Get-Command herdr -ErrorAction SilentlyContinue)) {
    herdr
    [Environment]::Exit($LASTEXITCODE)
}

# 共有サーバーでは最初に起動したペインの ID が他の会話にも使われる。
# Herdr が復元時に送る codex resume も、各ペインの環境で実行する。
if ($env:HERDR_ENV -eq '1' -and $env:HERDR_PANE_ID) {
    function Invoke-HerdrCodex {
        $cli = Get-Command codex -CommandType ExternalScript, Application -ErrorAction Stop | Select-Object -First 1
        if ($MyInvocation.ExpectingInput) {
            $input | & $cli @args
        } elseif ($args -contains '--no-daemon' -or $args -match '^--remote(=|$)' -or
                  $args[0] -in 'agents', 'exec', 'e', 'review', 'app-server', 'remote-control', 'queue') {
            & $cli @args
        } else {
            & $cli --no-daemon @args
        }
    }
    Set-Alias -Name codex -Value Invoke-HerdrCodex
}

Set-Alias -Name sudo -Value gsudo

# postinstall を許可せず、同梱の公式実行ファイルを使う。
Set-Alias -Name opencode -Value (Join-Path $HOME '.local/bin/opencode-personal.ps1')

# 文字エンコーディング（pwsh は UTF-8 既定だが明示して統一）。
$script:Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = $script:Utf8NoBom
[Console]::OutputEncoding = $script:Utf8NoBom
$global:OutputEncoding = $script:Utf8NoBom

# LM Studio (lms) は別ファイルに分離し、初回 lmsi/lmsq 呼び出し時だけ読み込む（起動を軽く保つ）。
# lms.ps1 は 5.1 と共有するため WindowsPowerShell/ 側の実体を参照する（重複を避ける）。
$script:LmsScript = Join-Path (Split-Path $PSScriptRoot -Parent) 'WindowsPowerShell\lms.ps1'
function lmsi { . $script:LmsScript; lmsi @args }
function lmsq { . $script:LmsScript; lmsq @args }

# mise を有効化（shim を PATH に）。pwsh 7 は chpwd フック対応なので 5.1 の警告抑制は不要。
# PATH 切り詰め（legacy 2047 制限）で shims より後方の mise.exe が落ちることがあるため、
# 見つからなければ winget の既知パスから拾い、activate はフルパスで叩く。activate 後も mise 自身を
# PATH に残して `mise` コマンドを叩けるようにする（shim だけでは mise 本体が呼べないため）。.zprofile と同方針。
$miseExe = (Get-Command mise -ErrorAction SilentlyContinue).Source
if (-not $miseExe) {
    $miseExe = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\jdx.mise_*\mise\bin\mise.exe" -ErrorAction SilentlyContinue |
               Select-Object -First 1 -ExpandProperty FullName
}
if ($miseExe) {
    (& $miseExe activate pwsh | Out-String) | Invoke-Expression
    if (-not (Get-Command mise -ErrorAction SilentlyContinue)) {
        $env:Path = (Split-Path $miseExe) + ';' + $env:Path
    }
}

# VS Code内は現在パスだけを表示し、通常のターミナルではStarshipを使う。
if ($env:TERM_PROGRAM -eq 'vscode') {
    . (Join-Path $PSScriptRoot 'vscode-prompt.ps1')
} elseif (Get-Command starship -ErrorAction SilentlyContinue) {
    Invoke-Expression (& { (starship init powershell | Out-String) })
}

# zoxide
if (Get-Command zoxide -ErrorAction SilentlyContinue) {
    Invoke-Expression (& { (zoxide init powershell | Out-String) })
}

# macOS の `open` 相当: ファイル/ディレクトリ/URL を既定アプリで開く。引数なしはカレント。
# Start-Process が拡張子関連付け / URL ハンドラを全部解決してくれるので委譲するだけ。
function open {
    $targets = if ($args.Count) { $args } else { @('.') }
    foreach ($t in $targets) { Start-Process $t }
}

# 日次の pkg-update（mise）が失敗していたら 1 回だけ出す。夜中に落ちてもログを見に行かずに気付けるように。
# 一時的なダウンロード失敗も多く、見た後も毎回出ると邪魔なので、出したら消す（詳細はログに残っている）。
$pkgUpdateFailed = Join-Path $HOME '.local\state\pkg-update.failed'
if ((Test-Path $pkgUpdateFailed) -and (Get-Item $pkgUpdateFailed).Length -gt 0) {
    Write-Host "pkg-update 失敗: $((Get-Content $pkgUpdateFailed -Raw).TrimEnd())" -ForegroundColor Yellow
    Write-Host "  → pkg-update を流し直す（詳細: ~/.local/state/pkg-update.log）" -ForegroundColor Yellow
    Remove-Item -Force $pkgUpdateFailed
}

# eza
if (Get-Command eza -ErrorAction SilentlyContinue) {
    Set-Alias -Name ls -Value eza -Option AllScope
    function ll { eza -l @args }
    function la { eza -la @args }
    function lt { eza --tree @args }
}
