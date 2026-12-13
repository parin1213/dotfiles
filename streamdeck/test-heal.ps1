param([string]$ScriptPath = (Join-Path $PSScriptRoot '..\home\dot_local\bin\streamdeck-heal.ps1'))
$ErrorActionPreference = 'Stop'
. $ScriptPath
$script:checks = 0
function Assert($Condition, $Message) {
    if (-not $Condition) { throw $Message }
    $script:checks++
}
function Observation($Now, $Missing = @('TESTNEO0000001'), $Valid = $true, $AppId = 54004) {
    @{ Now=$Now; Missing=$Missing; Valid=$Valid; ProcessId=$AppId }
}
$first = Get-StreamDeckRecoveryDecision (Observation 1000) $null
Assert (-not $first.Restart) '最初の観測では再起動しない'
$early = Get-StreamDeckRecoveryDecision (Observation 1059) $first.State
Assert (-not $early.Restart) '60秒未満では再起動しない'
$ready = Get-StreamDeckRecoveryDecision (Observation 1060) $first.State
Assert $ready.Restart '60秒継続した不一致を復旧する'
$healthy = Get-StreamDeckRecoveryDecision (Observation 1060 @()) $first.State
Assert (-not $healthy.Restart -and $healthy.State.MismatchSince -eq 0) '正常接続・本体不在では継続時間を消す'
$invalid = Get-StreamDeckRecoveryDecision (Observation 1060 @('TESTNEO0000001') $false) $first.State
Assert (-not $invalid.Restart -and $invalid.State.MismatchSince -eq 0) '古い接続情報では再起動しない'
$changed = Get-StreamDeckRecoveryDecision (Observation 1060 @('TESTNEO0000001') $true 55000) $first.State
Assert (-not $changed.Restart) 'アプリが変わったら待ち直す'
$gap = Get-StreamDeckRecoveryDecision (Observation 2000) $first.State
Assert (-not $gap.Restart) 'スリープなど監視の空白を継続時間に含めない'
$backward = Get-StreamDeckRecoveryDecision (Observation 900) $first.State
Assert (-not $backward.Restart) '時計が戻ったら待ち直す'
$cooldown = @{ProcessId=54004; CheckedAt=1299; MismatchSince=1000; LastRestartAt=1000}
Assert (-not (Get-StreamDeckRecoveryDecision (Observation 1299) $cooldown).Restart) '再起動後5分は再実行しない'
Assert (Get-StreamDeckRecoveryDecision (Observation 1300) $cooldown).Restart '5分後も不一致なら再試行できる'

# 実際の観測処理を通し、SDK の不透明な ID と USB シリアルを混同していないことを確認する。
$script:health = @{observedAt=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds(); parentPid=54004; devices=@(@{id='00000000000000000000000000000001'; type=9; connected=$true})}
$script:usbPresent = $true
function Get-Process { param($Id, $Name, $ErrorAction)
    if ($Name) { return [pscustomobject]@{Id=54004;SessionId=1;StartTime=(Get-Date).AddMinutes(-5)} }
    return [pscustomobject]@{SessionId=1}
}
function Test-Path { param($LiteralPath) return $true }
function Get-Content { param($LiteralPath, [switch]$Raw) return ($script:health | ConvertTo-Json -Depth 5) }
function Get-PnpDevice { param([switch]$PresentOnly,$InstanceId,$ErrorAction)
    if ($script:usbPresent) { return [pscustomobject]@{Status='OK';InstanceId='USB\VID_0FD9&PID_009A\TESTNEO0000001'} }
}
$o = Get-StreamDeckObservation
Assert ($o.Valid -and $o.Missing.Count -eq 0) '同じNeoの正常接続は再起動対象外'
$script:health.devices[0].connected = $false
$o = Get-StreamDeckObservation
Assert ($o.Valid -and $o.Missing.Count -eq 1) 'USB接続中でSDK切断なら不一致を検出'
$script:usbPresent = $false
Assert ((Get-StreamDeckObservation).Missing.Count -eq 0) 'USB切替先が別PCなら再起動しない'
$script:health.parentPid = 12345
Assert (-not (Get-StreamDeckObservation).Valid) '別プロセスの記録は使わない'
$script:health.parentPid = 54004
$script:health.observedAt -= 60000
Assert (-not (Get-StreamDeckObservation).Valid) '更新が止まった記録は使わない'
Write-Host "成功: $script:checks 件"
