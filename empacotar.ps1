# SPDX-License-Identifier: GPL-3.0-or-later
# Compiles everything and writes the extension zip that Blender installs.
param([string]$blender = 'C:\Program Files\Blender Foundation\Blender 5.3', [string]$target = "$env:TEMP\adreno-motor-target", [switch]$so_pacote)
$ErrorActionPreference = 'Stop'
if (-not $so_pacote) { & "$PSScriptRoot\motor\build.ps1" -blender $blender -target $target }
$version = (Select-String "$PSScriptRoot\blender\blender_manifest.toml" -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
Get-ChildItem "$PSScriptRoot\blender" -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
Copy-Item "$PSScriptRoot\LICENSE", "$PSScriptRoot\CREDITS.md" "$PSScriptRoot\blender"; Copy-Item "$PSScriptRoot\LICENSES" "$PSScriptRoot\blender" -Recurse -Force      # they go along with the program
$env:BLENDER_USER_RESOURCES = "$target\blender-vazio"; New-Item -ItemType Directory -Force $env:BLENDER_USER_RESOURCES | Out-Null
$out = & "$blender\blender.exe" --factory-startup --command extension build --source-dir "$PSScriptRoot\blender" --output-filepath "$PSScriptRoot\adreno_render-$version.zip" 2>&1
if ($LASTEXITCODE) { throw "$out" }; $out | Where-Object { "$_" -match 'created|error' } | ForEach-Object { "$_" }
