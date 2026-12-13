param([switch]$CheckOnly)

$ErrorActionPreference = 'Stop'

function Get-StreamDeckObservation {
    $now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $session = (Get-Process -Id $PID).SessionId
    $apps = @(Get-Process -Name StreamDeck -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $session })
    if ($apps.Count -ne 1) { return @{ Now=$now; Valid=$false; Reason='アプリが未起動、または複数起動'; ProcessId=0 } }
    $app = $apps[0]
    $snapshotPath = Join-Path $HOME '.local\state\streamdeck-device-health.json'
    if (-not (Test-Path -LiteralPath $snapshotPath)) { return @{ Now=$now; Valid=$false; Reason='接続状態の記録なし'; ProcessId=$app.Id } }
    $health = Get-Content -LiteralPath $snapshotPath -Raw | ConvertFrom-Json
    $age = $now - [math]::Floor($health.observedAt / 1000)
    if ($health.parentPid -ne $app.Id -or $age -lt 0 -or $age -gt 45 -or ((Get-Date) - $app.StartTime).TotalSeconds -lt 60) {
        return @{ Now=$now; Valid=$false; Reason='起動直後、または接続状態が古い'; ProcessId=$app.Id }
    }
    # この監視は Neo を対象とする。別の Elgato 機器や HID の子デバイスは数えない。
    $present = @(Get-PnpDevice -PresentOnly -InstanceId 'USB\VID_0FD9&PID_009A\*' -ErrorAction SilentlyContinue |
        Where-Object { $_.Status -eq 'OK' } | ForEach-Object { ($_.InstanceId -split '\\')[-1] })
    # SDK の ID は USB シリアルと別物。Neo（SDK type=9）の接続台数を比較する。
    $connected = @($health.devices | Where-Object { $_.type -eq 9 -and $_.connected -eq $true })
    $missing = @()
    if ($present.Count -gt $connected.Count) { $missing = $present }
    return @{ Now=$now; Valid=$true; ProcessId=$app.Id; Missing=$missing; PresentCount=$present.Count; Reason='接続状態を取得' }
}

function Get-StreamDeckRecoveryDecision($Observation, $Previous) {
    $state = @{ ProcessId=$Observation.ProcessId; CheckedAt=$Observation.Now; MismatchSince=0; LastRestartAt=0; RecoveryPending=$false }
    if ($null -ne $Previous) {
        $state.LastRestartAt = [long]$Previous.LastRestartAt
        $state.RecoveryPending = [bool]$Previous.RecoveryPending
    }
    if (-not $Observation.Valid -or @($Observation.Missing).Count -eq 0) {
        return @{ Restart=$false; State=$state }
    }
    # USB の切替・スリープ復帰は待つ。監視の間隔が空いた場合も連続とは数えない。
    $state.MismatchSince = $Observation.Now
    if ($null -ne $Previous -and $Previous.ProcessId -eq $Observation.ProcessId -and
        $Previous.MismatchSince -gt 0 -and $Observation.Now -ge $Previous.CheckedAt -and
        ($Observation.Now - $Previous.CheckedAt) -le 90) {
        $state.MismatchSince = $Previous.MismatchSince
    }
    $restart = ($Observation.Now - $state.MismatchSince) -ge 60 -and
        ($Observation.Now - $state.LastRestartAt) -ge 300
    return @{ Restart=$restart; State=$state }
}

function Restart-StreamDeckApp([int]$ProcessId) {
    $app = Get-Process -Id $ProcessId -ErrorAction Stop
    $exe = Join-Path $env:ProgramFiles 'Elgato\StreamDeck\StreamDeck.exe'
    if ($app.ProcessName -ne 'StreamDeck' -or $app.Path -ne $exe -or
        $app.SessionId -ne (Get-Process -Id $PID).SessionId) { throw '再起動対象のプロセスが一致しません' }
    Stop-Process -Id $app.Id -ErrorAction Stop
    if (-not $app.WaitForExit(10000)) { throw 'Stream Deck の終了を確認できません' }
    Start-Process -FilePath $exe -WindowStyle Hidden
}

function Write-StreamDeckRecoveryLog([string]$Directory, [string]$Message) {
    New-Item -ItemType Directory -Path $Directory -Force | Out-Null
    $logPath = Join-Path $Directory 'recovery.log'
    if ((Test-Path -LiteralPath $logPath) -and (Get-Item -LiteralPath $logPath).Length -gt 1MB) {
        $tail = Get-Content -LiteralPath $logPath -Tail 300
        $tail | Set-Content -LiteralPath $logPath -Encoding UTF8
    }
    Add-Content -LiteralPath $logPath -Encoding UTF8 -Value "$(Get-Date -Format o) $Message"
}

function Invoke-StreamDeckHeal([switch]$CheckOnly, [string]$StateDirectory = (Join-Path $HOME '.local\state\streamdeck-heal')) {
    # タスクの重複起動禁止に加え、手動実行との競合も防ぐ。
    $mutex = New-Object System.Threading.Mutex($false, 'Local\StreamDeckHeal')
    $locked = $false
    try {
        try { $locked = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $locked = $true }
        if (-not $locked) { return }
        $observation = Get-StreamDeckObservation
        if ($CheckOnly) { $observation | ConvertTo-Json -Depth 5; return }
        New-Item -ItemType Directory -Path $StateDirectory -Force | Out-Null
        $statePath = Join-Path $StateDirectory 'state.json'
        $previous = $null
        if (Test-Path -LiteralPath $statePath) { $previous = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json }
        $decision = Get-StreamDeckRecoveryDecision $observation $previous
        if ($decision.Restart) {
            $decision.State.LastRestartAt = $observation.Now
            $decision.State.RecoveryPending = $true
        } elseif ($decision.State.RecoveryPending -and $observation.Valid -and $observation.PresentCount -gt 0 -and @($observation.Missing).Count -eq 0) {
            Write-StreamDeckRecoveryLog $StateDirectory '再起動後の接続を確認'
            $decision.State.RecoveryPending = $false
        }
        $decision.State | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding UTF8
        if ($decision.Restart) {
            Write-StreamDeckRecoveryLog $StateDirectory "再接続不良を検出: $($observation.Missing -join ', ')。アプリを再起動"
            Restart-StreamDeckApp $observation.ProcessId
        }
    } catch {
        if (-not $CheckOnly) { Write-StreamDeckRecoveryLog $StateDirectory "監視処理に失敗: $($_.Exception.Message)" }
        throw
    } finally {
        if ($locked) { $mutex.ReleaseMutex() }
        $mutex.Dispose()
    }
}

if ($MyInvocation.InvocationName -ne '.') { Invoke-StreamDeckHeal -CheckOnly:$CheckOnly }
