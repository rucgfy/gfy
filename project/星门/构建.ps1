$ErrorActionPreference = 'Stop'
$fw = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$refs = 'System','System.Core','System.Xaml','System.Web.Extensions','System.Drawing','System.Windows.Forms' | ForEach-Object { "/reference:$_.dll" }
$refs += 'WindowsBase','PresentationCore','PresentationFramework' | ForEach-Object { "/reference:$fw\WPF\$_.dll" }
& "$fw\csc.exe" /nologo /platform:x64 /target:winexe /optimize+ /codepage:65001 "/win32manifest:$PSScriptRoot\src\app.manifest" "/win32icon:$PSScriptRoot\src\Stargate.ico" "/out:$PSScriptRoot\星门.exe" @refs "$PSScriptRoot\src\Native.cs" "$PSScriptRoot\src\Scene.cs" "$PSScriptRoot\src\Launcher.cs"
if ($LASTEXITCODE -ne 0) {throw "Build failed"}
