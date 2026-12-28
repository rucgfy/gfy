param(
    [switch]$NoDesktop
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$exe = Join-Path $root '星门.exe'
if (-not (Test-Path -LiteralPath $exe)) {
    throw "未找到 星门.exe：$exe"
}

$shell = New-Object -ComObject WScript.Shell

function New-Shortcut {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [string]$Arguments = '',
        [string]$Description = ''
    )
    $lnk = $shell.CreateShortcut($Path)
    $lnk.TargetPath = $exe
    $lnk.Arguments = $Arguments
    $lnk.WorkingDirectory = $root
    $lnk.IconLocation = "$exe,0"
    if ($Description) { $lnk.Description = $Description }
    $lnk.Save()
}

$previewDir = Join-Path $root '主题预览'
New-Item -ItemType Directory -Force -Path $previewDir | Out-Null

$themes = @(
    @{ Name = '极光星海'; Arg = '--aurora' },
    @{ Name = '龙娘（原版画面）'; Arg = '--dragon' },
    @{ Name = '星际穿越'; Arg = '--warp' },
    @{ Name = '赛博朋克'; Arg = '--neon' }
)

foreach ($theme in $themes) {
    $linkPath = Join-Path $previewDir ($theme.Name + '.lnk')
    New-Shortcut -Path $linkPath -Arguments ('--preview ' + $theme.Arg) -Description ('星门主题预览：' + $theme.Name)
}

Write-Host "已创建 4 个主题预览快捷方式：$previewDir"

if (-not $NoDesktop) {
    $desktop = [Environment]::GetFolderPath('Desktop')
    if ($desktop -and (Test-Path -LiteralPath $desktop)) {
        $desktopLink = Join-Path $desktop 'Codex 星门.lnk'
        New-Shortcut -Path $desktopLink -Description '星门 — Codex 四景启动器'
        Write-Host "已创建桌面快捷方式：$desktopLink"
    } else {
        Write-Warning '未找到桌面目录，跳过桌面快捷方式。'
    }
}

Write-Host '完成。'
