# Windows PowerShell 5.1 で実行。タスク登録、ファイアウォール、転送先には触れない。
$ErrorActionPreference = 'Stop'
$path = Join-Path $PSScriptRoot '..\home\dot_local\bin\install-herdr-mobile-ssh.ps1.tmpl'
$src = Get-Content -Raw -Encoding UTF8 -LiteralPath $path
$body = $src.Substring($src.IndexOf('#Requires')).Split([string[]]@('{{ end -}}'), 'None')[0]
$errors = $null
$ast = [Management.Automation.Language.Parser]::ParseInput($body, [ref]$null, [ref]$errors)
if ($errors) { throw $errors[0] }
$task = $ast.Find({param($n) $n -is [Management.Automation.Language.AssignmentStatementAst] -and $n.Left.Extent.Text -eq '$repair'}, $false)
if ($task.Right.Extent.Text.Contains('"')) { throw 'タスクのコマンドライン内で二重引用符を使えません。' }
# 取得と判定だけを読み込む。変更系の関数とインストーラ本体は実行しない。
foreach ($name in 'Get-HerdrEndpoints','Get-OneIPv4','Get-AdjacentIPv4') {
    $fn = $task.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name}, $true)
    . ([scriptblock]::Create($fn.Extent.Text))
}
$ts = 'Read-TestTailnet'
$PhoneId = 'paired'
$listen = '100.64.0.1'
$phone = '100.64.0.2'
$peer = @{ ID='paired'; OS='android'; TailscaleIPs=@($phone,'fd00::2'); InNetworkMap=$true }
$other = @{ ID='other'; OS='android'; TailscaleIPs=@('100.64.0.3'); InNetworkMap=$true }
$state = @{ BackendState='Running'; Self=@{TailscaleIPs=@($listen)}; Peer=@{ a=$peer; b=$other } }
$serviceIPs = @('192.0.2.1','::1')
function Read-TestTailnet { $script:LASTEXITCODE = 0; $state | ConvertTo-Json -Depth 6 }
function Get-NetIPAddress { $true }
function Get-CimInstance { @{ State='Running'; ProcessId=42 } }
function Get-NetTCPConnection {
    param($State, $LocalPort, $OwningProcess)
    if ($OwningProcess -ne 42 -or $State -ne 'Listen' -or $LocalPort -ne 22) { throw 'sshd の待ち受け以外を検索しています。' }
    @{ LocalAddress=$serviceIPs }
}
function Assert-Denied($case) {
    try { Get-HerdrEndpoints | Out-Null } catch { return }
    throw ('拒否されませんでした。' + $case)
}
$ip = Get-HerdrEndpoints
if ($ip.Listen -ne $listen -or $ip.Phone -ne $phone -or $ip.Backend -ne '192.0.2.1') { throw '転送先が不一致です。' }
$peer.TailscaleIPs = @('100.64.0.4')
if ((Get-HerdrEndpoints).Phone -ne '100.64.0.4') { throw '変更後のスマホの IP を取得できません。' }
if ((Get-AdjacentIPv4 '100.64.1.0' -1) -ne '100.64.0.255') { throw '拒否する IP 範囲が不正です。' }
$state.Peer = @{ b=$other }
Assert-Denied '別のスマホだけが存在'
$state.Peer = @{ a=$peer; b=$peer }
Assert-Denied '端末IDが重複'
$state.Peer = @{ a=$peer }
$peer.Expired = $true
Assert-Denied '端末の有効期限切れ'
$peer.Expired = $false
$peer.InNetworkMap = $false
Assert-Denied '接続対象から削除'
$peer.InNetworkMap = $true
$serviceIPs = @('192.0.2.1','192.0.2.2')
Assert-Denied 'sshd の待ち受けが複数'
$serviceIPs = @('0.0.0.0','::')
Assert-Denied '全アドレス待ち受け'
Write-Output '端末の照合と転送先の検証に成功しました。'
