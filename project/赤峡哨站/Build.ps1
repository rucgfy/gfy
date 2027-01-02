# Windows preview. No Unity installation or NuGet restore required.
param([switch]$Test)
$ErrorActionPreference = "Stop"
$compiler = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $compiler)) {
    $compiler = Join-Path $env:SystemRoot 'Microsoft.NET\Framework\v4.0.30319\csc.exe'
}
$source = Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot 'UnityProject\Assets\RedMesa\Scripts'),(Join-Path $PSScriptRoot 'Desktop') -File -Filter '*.cs'
$options = @('/nologo','/utf8output','/codepage:65001','/optimize+','/r:System.Windows.Forms.dll','/r:System.Drawing.dll')
$icon = Join-Path $PSScriptRoot 'Desktop\RedMesa.ico'
$name = -join [char[]](0x8d64, 0x5ce1, 0x54e8, 0x7ad9)
$target = Join-Path $PSScriptRoot ($name+'.exe')
& $compiler @options /target:winexe "/win32icon:$icon" "/out:$target" $source.FullName
if ($LASTEXITCODE -ne 0) { throw 'Preview compilation failed.' }
Write-Output "Built $target"
if ($Test) {
    $tests = Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot 'Tests') -Filter '*.cs' -File
    $pilot = Join-Path $PSScriptRoot 'Tools\RoutePilot.cs'
    $runner = Join-Path $PSScriptRoot 'Tests\Playtest.exe'
    & $compiler @options /main:RedMesa.Tests.Playtest "/out:$runner" $source.FullName $tests.FullName $pilot
    if ($LASTEXITCODE -ne 0) { throw 'Test compilation failed.' }
    & $runner (Join-Path $PSScriptRoot 'Preview')
    if ($LASTEXITCODE -ne 0) { throw 'Test failure.' }
}
