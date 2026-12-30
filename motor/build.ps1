# SPDX-License-Identifier: GPL-3.0-or-later
# Compiles the shaders (with the shaderc that ships with Blender) and the engine. Nothing is downloaded.
param([string]$blender = 'C:\Program Files\Blender Foundation\Blender 5.3', [string]$target = "$env:TEMP\adreno-motor-target")
$ErrorActionPreference = 'Stop'; $here = $PSScriptRoot; $s = "$here\shaders"
$py = Get-ChildItem "$blender\*\python\bin\python.exe" | Select-Object -First 1 -ExpandProperty FullName
New-Item -ItemType Directory -Force "$s\spv" | Out-Null
if (-not (Test-Path "$s\ggx.bin")) { & $py "$here\ferramentas\ggx.py" "$s\ggx.bin" }
$tmp = Join-Path $target 'glsl'; New-Item -ItemType Directory -Force $tmp | Out-Null
$read = { param($f) (Get-Content "$s\$f" -Raw).Replace("`r`n", "`n") }
foreach ($k in 1..7) {
  $t = "#version 460`n#define STAGE $k`n" + (& $read 'common.glsl') + $(if ($k -eq 3) { & $read 'nodes.glsl' }) + (& $read 'stages.glsl')
  Set-Content "$tmp\$k.comp" $t -NoNewline; $out = & $py "$here\ferramentas\spv.py" "$blender\blender.shared\shaderc_shared.dll" "$tmp\$k.comp" "$s\spv\$k.spv" 2>&1; if ($LASTEXITCODE) { throw "shader $k : $out" }
}
$env:CARGO_TARGET_DIR = $target; $env:RUSTFLAGS = '-C target-feature=+crt-static'; # no Visual C++ runtime to install $ErrorActionPreference = 'Continue'
cargo build --release --offline --manifest-path "$here\Cargo.toml" 2>&1 | ForEach-Object { "$_" } | Where-Object { $_ -match '^(error|warning)|-->|Finished|^\s*\d* \|' }
if ($LASTEXITCODE) { throw 'cargo' }
New-Item -ItemType Directory -Force "$here\..\blender\bin" | Out-Null; Copy-Item "$target\release\adreno-motor.exe" "$here\..\blender\bin\adreno-motor.exe"
