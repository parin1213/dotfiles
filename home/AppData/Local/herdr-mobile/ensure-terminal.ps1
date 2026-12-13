# Android の受信箱から、このフックを起動した TUI セッションを開けるようにする。
$ErrorActionPreference = 'Stop'
$core = Join-Path $env:LOCALAPPDATA 'Programs\herdr-core\hc.exe'
if (-not (Test-Path -LiteralPath $core -PathType Leaf)) { exit 0 }
$herdr = $env:HERDR_BIN_PATH
$session = $env:HERDR_SESSION
if (-not $session) { $session = 'default' }

$name = 'inbox-herdr-tui'
if ($session -cne 'default') {
    if ($session -cmatch '^[a-z0-9_-]{1,16}$') {
        $name = "inbox-herdr-tui-$session"
    } else {
        # Core の端末名は小文字・数字・ハイフン・アンダースコアで最大32文字。
        $sha = [Security.Cryptography.SHA256]::Create()
        try { $hash = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($session)) }
        finally { $sha.Dispose() }
        $name = 'inbox-id-' + [BitConverter]::ToString($hash, 0, 10).Replace('-', '').ToLowerInvariant()
    }
}

# Core がここで初めて起動しても、その後の端末にプラグインの環境を引き継がせない。
Get-ChildItem Env:HERDR_* | Where-Object {
    $_.Name -match '^HERDR_(PLUGIN_|(ENV|SESSION|BIN_PATH|SOCKET_PATH|CLIENT_SOCKET_PATH|WORKSPACE_ID|TAB_ID|PANE_ID)$)'
} | ForEach-Object { [Environment]::SetEnvironmentVariable($_.Name, $null, 'Process') }
function Test-MobileTerminal {
    $list = & $core ls --json
    if ($LASTEXITCODE -ne 0) { throw 'Herdr Core の端末一覧を取得できませんでした。' }
    return $name -in ($list | ConvertFrom-Json).terminals.name
}

if (Test-MobileTerminal) { exit 0 }
$launcher = Join-Path $PSScriptRoot 'open-tui.ps1'
& $core run --bg --rm --no-parent --name $name --cwd $env:USERPROFILE -- powershell.exe -NoProfile -NoLogo -File $launcher -Herdr $herdr -Session $session
# 起動直後にタブを開くと、もう一方のフックが先に同名の端末を作ることがある。
if ($LASTEXITCODE -ne 0 -and -not (Test-MobileTerminal)) { exit 1 }
exit 0
