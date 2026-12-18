[CmdletBinding()]
param([string]$Destination = (Join-Path $HOME '.agents\skills'))
$ErrorActionPreference = 'Stop'
$dest = $Destination
$src = Join-Path $PSScriptRoot 'plugins\complete-mark\skills'
$names = @('done','drop','undone')
foreach ($name in $names) {
    if (Test-Path -LiteralPath (Join-Path $dest $name)) { throw "Already exists: $dest\$name" }
    if (-not (Test-Path -LiteralPath (Join-Path $src "$name\SKILL.md") -PathType Leaf)) { throw "Missing skill: $name" }
}
New-Item -ItemType Directory -Path $dest -Force | Out-Null
foreach ($name in $names) {
    $folder = New-Item -ItemType Directory -Path (Join-Path $dest $name)
    Copy-Item -LiteralPath (Join-Path $src "$name\SKILL.md") -Destination $folder.FullName
    Write-Output "Installed $($folder.FullName)"
}
