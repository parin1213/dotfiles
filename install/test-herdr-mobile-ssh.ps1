# スマホだけを拒否範囲から除外できるか、管理者権限なしで検証する。
$ErrorActionPreference = 'Stop'
$path = Join-Path $PSScriptRoot '..\home\dot_local\bin\install-herdr-mobile-ssh.ps1.tmpl'
$src = Get-Content -Raw -Encoding UTF8 -LiteralPath $path
$body = $src.Substring($src.IndexOf('#Requires')).Split([string[]]@('{{ end -}}'), 'None')[0]
$errors = $null
$ast = [Management.Automation.Language.Parser]::ParseInput($body, [ref]$null, [ref]$errors)
if ($errors) { throw $errors[0] }
$fn = $ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Get-OtherAddresses'}, $false)
. ([scriptblock]::Create($fn.Extent.Text))

foreach ($case in @(
    @('100.64.1.0', '100.64.0.255', '100.64.1.1'),
    @('100.127.0.255', '100.127.0.254', '100.127.1.0')
)) {
    $ranges = Get-OtherAddresses $case[0]
    if ($ranges.Count -ne 2 -or $ranges[0] -ne "0.0.0.1-$($case[1])" -or $ranges[1] -ne "$($case[2])-255.255.255.254") {
        throw 'スマホ以外を拒否する範囲が不正です。'
    }
}
foreach ($ip in '100.63.255.255','100.128.0.0','0.0.0.0','::1') {
    try { Get-OtherAddresses $ip | Out-Null } catch { continue }
    throw "対象外のアドレスを受け付けました。$ip"
}
Write-Output 'スマホの IPv4 と拒否範囲を検証しました。'
