# Windows PowerShell 5.1。機器とアプリは読み取りのみ。原文やシリアルは保存しない。
param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'

function Get-NeoLabel([string]$Value) {
    if ([string]::IsNullOrWhiteSpace($Value)) { return '不明' }
    if ($Value.Trim() -eq 'Stream Deck Neo') { return '機種名' }
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes($Value.Trim().ToUpperInvariant())
        return [BitConverter]::ToString($sha.ComputeHash($bytes),0,6).Replace('-','')
    } finally { $sha.Dispose() }
}

function Read-NeoEvent([string]$Line) {
    if ($Line -notmatch '\[4057/154/([^\]]*)\]') { return }
    $key = Get-NeoLabel $Matches[1]
    $serial = $null
    if ($Line -match 'serial number:\s*([^,]*)') {
        $serial = Get-NeoLabel $Matches[1]
        $kind = '接続'
    } elseif ($Line -match 'device attached') { $kind = '検出' }
    elseif ($Line -match 'device detached') { $kind = '切断' }
    elseif ($Line -match 'Forget device') { $kind = '登録解除操作' }
    elseif ($Line -match 'onDeviceStatusChanged') { $kind = '状態変化' }
    else { return }
    return [ordered]@{ event=$kind; key=$key; serial=$serial }
}

function Get-NeoUsb {
    $devices = Get-PnpDevice -PresentOnly -Class HIDClass |
        Where-Object { $_.InstanceId -like 'USB\VID_0FD9&PID_009A\*' }
    foreach ($device in $devices) {
        $id = $device.InstanceId
        $props = Get-PnpDeviceProperty -InstanceId $id -KeyName DEVPKEY_Device_LocationPaths,DEVPKEY_Device_Parent,DEVPKEY_Device_LastArrivalDate
        $location = ($props | Where-Object KeyName -eq DEVPKEY_Device_LocationPaths).Data | Select-Object -First 1
        $parent = ($props | Where-Object KeyName -eq DEVPKEY_Device_Parent).Data
        $arrival = ($props | Where-Object KeyName -eq DEVPKEY_Device_LastArrivalDate).Data
        if ($location -notmatch '^PCIROOT[0-9A-F()#PCIUSBROOT]+$') { $location = $null }
        [ordered]@{
            key=Get-NeoLabel ($id -split '\\')[-1]
            status=$device.Status
            path=$location
            hub=Get-NeoLabel $parent
            hubModel=[regex]::Match([string]$parent,'VID_[0-9A-F]{4}&PID_[0-9A-F]{4}').Value
            arrival=if ($arrival -is [datetime]) { $arrival.ToString('o') }
        }
    }
}

function Get-NeoHistory([datetimeoffset]$Since,[datetimeoffset]$Until,$Report) {
    $logs = Join-Path $env:APPDATA 'Elgato\StreamDeck\logs'
    $files = @(Get-ChildItem -LiteralPath $logs -Filter 'StreamDeck*.log' -File |
        Where-Object { $_.Name -match '^StreamDeck(\.\d+)?\.log$' -and $_.LastWriteTimeUtc -ge $Since.UtcDateTime })
    $heal = Join-Path $HOME '.local\state\streamdeck-heal\recovery.log'
    if (Test-Path -LiteralPath $heal) { $files += Get-Item -LiteralPath $heal }
    foreach ($file in $files) {
        # 直近の範囲だけを読む。巨大な連続エラーでも一回の処理量を抑える。
        $handle = [IO.File]::Open($file.FullName,'Open','Read','ReadWrite, Delete')
        try {
            $reader = [IO.StreamReader]::new($handle)
            if ($handle.Length -gt 2MB) {
                $null = $handle.Seek(-2MB,'End')
                $null = $reader.ReadLine()
                $Report.gaps += '末尾2MiBのみ'
            }
            while ($null -ne ($line = $reader.ReadLine())) {
                if ($line -notmatch '4057/154/|再接続不良を検出|再起動後の接続を確認|SetRGB.+FAILED|Upload (Full )?Image.+FAILED') { continue }
                if ($line -notmatch '^(\d{4}-\d\d-\d\dT[\d:.+-]+) ') { continue }
                $at = [datetimeoffset]::MinValue
                if (![datetimeoffset]::TryParse($Matches[1],[ref]$at) -or $at -lt $Since -or $at -gt $Until) { continue }
                if ($file.Name -eq 'recovery.log') {
                    $kind = if ($line -match '再接続不良を検出') { '自動復旧開始' } else { '再接続確認' }
                    $item = [ordered]@{event=$kind}
                } elseif ($line -match 'SetRGB.+FAILED|Upload (Full )?Image.+FAILED') {
                    $Report.writeErrors++
                    continue
                } else { $item = Read-NeoEvent $line }
                if ($null -ne $item) {
                    $item.at = $at.ToString('o')
                    [pscustomobject]$item
                }
            }
        } finally { $handle.Dispose() }
    }
}

function Get-NeoPowerEvents([datetimeoffset]$Since,[datetimeoffset]$Until) {
    $query = @{LogName='System';StartTime=$Since.LocalDateTime;EndTime=$Until.LocalDateTime
        ProviderName=@('Microsoft-Windows-Kernel-Power','Microsoft-Windows-Power-Troubleshooter')
        Id=@(1,42,107,506,507)}
    try {
        Get-WinEvent -FilterHashtable $query | ForEach-Object {
            if (($_.ProviderName -eq 'Microsoft-Windows-Power-Troubleshooter') -eq ($_.Id -eq 1)) {
                [ordered]@{at=$_.TimeCreated.ToString('o');event="電源$($_.Id)"}
            }
        }
    } catch { if ($_.FullyQualifiedErrorId -notlike 'NoMatchingEventsFound*') { throw } }
}

function Write-NeoRecord($Directory,$Record,[int]$Limit=4MB) {
    $encoding = [Text.UTF8Encoding]::new($false)
    $row = ($Record | ConvertTo-Json -Depth 7 -Compress) + [Environment]::NewLine
    $bytes = $encoding.GetByteCount($row)
    if ($bytes -gt $Limit) { throw '一回の記録が上限を超えました' }
    $active = Join-Path $Directory 'neo.jsonl'
    $previous = Join-Path $Directory 'neo.previous.jsonl'
    [void][IO.Directory]::CreateDirectory($Directory)
    foreach ($path in @($Directory,$active,$previous)) {
        if ((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw '記録先にリンクがあります'
        }
    }
    if ((Test-Path -LiteralPath $active) -and (Get-Item -LiteralPath $active).Length + $bytes -gt $Limit) {
        # 同じ記録器が作った前世代を更新する。
        [IO.File]::Copy($active,$previous,$true)
        [IO.File]::WriteAllText($active,$row,$encoding)
    } else { [IO.File]::AppendAllText($active,$row,$encoding) }
}

function Invoke-NeoObservation {
    $dir = Join-Path $HOME '.local\state\streamdeck-observe'
    $active = Join-Path $dir 'neo.jsonl'
    $now = [datetimeoffset]::Now
    $since = $now.AddMinutes(-5)
    $report = [ordered]@{ at=$now.ToString('o'); gaps=@(); writeErrors=0 }
    if (Test-Path -LiteralPath $active) {
        try {
            $last = Get-Content -LiteralPath $active -Encoding UTF8 -Tail 1 | ConvertFrom-Json
            $since = ([datetimeoffset]::Parse($last.at)).AddSeconds(-10)
            if ($since -lt $now.AddHours(-1) -or $since -gt $now) {
                $since = $now.AddHours(-1)
                $report.gaps += '遡及1時間'
            }
        } catch { $report.gaps += '前回時刻不明' }
    }
    $report.since = $since.ToString('o')
    $session = (Get-Process -Id $PID).SessionId
    $apps = @(Get-Process -Name StreamDeck -ErrorAction SilentlyContinue | Where-Object SessionId -eq $session)
    $report.version = @($apps | ForEach-Object { $_.ProductVersion } | Where-Object { $_ -match '^[\d.]+$' })
    $report.appStart = @($apps | ForEach-Object { $_.StartTime.ToString('o') })
    try { $report.usb = @(Get-NeoUsb) } catch { $report.gaps += 'USB' }
    try {
        $health = Get-Content -LiteralPath "$HOME\.local\state\streamdeck-device-health.json" -Raw -Encoding UTF8 | ConvertFrom-Json
        $neo = @($health.devices | Where-Object type -eq 9)
        $report.desk = [ordered]@{ connected=@($neo | Where-Object connected -eq $true).Count
            offline=@($neo | Where-Object connected -eq $false).Count
            ageSec=[math]::Floor(($now.ToUnixTimeMilliseconds()-$health.observedAt)/1000)
            current=$apps.Id -contains $health.parentPid }
    } catch { $report.gaps += 'Desk' }
    try {
        $root = Join-Path $env:APPDATA 'Elgato\StreamDeck\ProfilesV3'
        $keys = @(Get-ChildItem -LiteralPath $root -Directory -Filter '*.sdProfile' | ForEach-Object {
            $top = Get-Content -LiteralPath (Join-Path $_.FullName 'manifest.json') -Encoding UTF8 -Raw | ConvertFrom-Json
            if ($top.Device.UUID -match '\[4057/154/([^\]]*)\]') { Get-NeoLabel $Matches[1] }
        })
        $report.profiles = @($keys | Group-Object | Select-Object Name,Count)
    } catch { $report.gaps += 'プロファイル' }
    $events = @()
    try { $events += @(Get-NeoHistory $since $now $report) } catch { $report.gaps += '機器ログ' }
    try { $events += @(Get-NeoPowerEvents $since $now) } catch { $report.gaps += '電源' }
    if ($events.Count -gt 150) { $report.gaps += 'イベント上限' }
    $report.events = @($events | Sort-Object { [datetimeoffset]$_.at } | Select-Object -Last 150)
    if ($CheckOnly) { $report | ConvertTo-Json -Depth 7 }
    else { Write-NeoRecord $dir $report }
}

if ($MyInvocation.InvocationName -ne '.') { Invoke-NeoObservation }
