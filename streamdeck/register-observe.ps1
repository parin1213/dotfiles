# 現在のユーザーのログオン中だけ、毎分1回、別プロセスで記録する。
$ErrorActionPreference = 'Stop'
$file = Join-Path $HOME '.local\bin\streamdeck-observe.ps1'
if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw '記録器を先に配置してください' }
$action = New-ScheduledTaskAction -Execute "$env:WINDIR\System32\conhost.exe" -Argument ('--headless powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -File "{0}"' -f $file)
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddSeconds(15) -RepetitionInterval (New-TimeSpan -Minutes 1)
$user = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Seconds 50)
Register-ScheduledTask -TaskName 'streamdeck-observe' -Principal $user -Action $action -Trigger $trigger -Settings $settings -Description 'Neo の接続状態をローカルに記録する' | Out-Null
