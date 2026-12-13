param(
    [Parameter(Mandatory)][string]$Herdr,
    [Parameter(Mandatory)][string]$Session
)

# OSC 7501 は Core 端末自身の出力に書く。idle は TUI が入力を待てることを表す。
$title = if ($Session -ceq 'default') { 'Herdr TUI' } else { "Herdr TUI ($Session)" }
$encodedTitle = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($title))
[Console]::Write(([string][char]27 + "]7501;state=idle:app=herdr-tui:title=$encodedTitle" + [char]7))
& $Herdr --session $Session
exit $LASTEXITCODE
