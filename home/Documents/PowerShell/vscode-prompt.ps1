# プロジェクト内は相対パス、外側は末尾3階層を表示する。
function Get-VSCodePromptPath {
    param([string]$CurrentPath, [string]$ProjectRoot)

    $current = [IO.Path]::GetFullPath($CurrentPath)
    if ($ProjectRoot -and [IO.Path]::IsPathFullyQualified($ProjectRoot)) {
        $relative = [IO.Path]::GetRelativePath($ProjectRoot, $current)
        if ($relative -eq '.') { return '.' }
        if (-not [IO.Path]::IsPathRooted($relative) -and
            $relative -ne '..' -and -not $relative.StartsWith('..\')) {
            return '.\' + $relative
        }
    }

    $root = [IO.Path]::GetPathRoot($current)
    $parts = @($current.Substring($root.Length).Split('\', [StringSplitOptions]::RemoveEmptyEntries))
    if ($parts.Count -gt 3) { return '…\' + ($parts[-3..-1] -join '\') }
    return $current
}

function global:prompt {
    $location = Get-Location
    $shown = if ($location.Provider.Name -eq 'FileSystem') {
        Get-VSCodePromptPath -CurrentPath $location.Path -ProjectRoot $env:VSCODE_PROJECT_ROOT
    } else {
        $location.Path
    }
    # パス中の改行や制御文字をターミナルの命令として出力しない。
    $shown = $shown -replace '[\x00-\x1f\x7f-\x9f]', '?'
    return "$shown > "
}
