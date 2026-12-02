<#
.SYNOPSIS
    安装 usbipd-win（winget 装不上时的替代方案）。

.DESCRIPTION
    本机的 winget 走 Windows schannel，访问 GitHub 的 release 资源域名会报
    0x80072f7d / "server closed abruptly"。这不是权限问题，是 TLS 通道问题，
    所以绕开 winget：直接拿 MSI 用 msiexec 装。

    脚本做的事：
      1. 已经装过就直接报版本，不重复装
      2. 本地没有 MSI 就去镜像下（gh-proxy.com -> ghfast.top -> 直连）
      3. 没有管理员权限时用 UAC 提权安装（会弹一次确认框，点"是"）

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\install_usbipd.ps1

.EXAMPLE
    # 已经手动下好 MSI
    .\install_usbipd.ps1 -MsiPath D:\downloads\usbipd-win_5.3.0_x64.msi
#>
[CmdletBinding()]
param(
    [string]$MsiPath = ''
)

$ErrorActionPreference = 'Stop'

# 5.1 的 Invoke-WebRequest 会画进度条，下几 MB 的文件能慢十倍
$ProgressPreference = 'SilentlyContinue'
# 5.1 默认可能还在用 TLS1.0，显式打开 1.2
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }

$Version  = '5.3.0'
$FileName = "usbipd-win_${Version}_x64.msi"
$LocalMsi = Join-Path $PSScriptRoot $FileName
$Programs = Join-Path $env:ProgramFiles 'usbipd-win\usbipd.exe'

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $pr = New-Object Security.Principal.WindowsPrincipal($id)
    return $pr.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

Write-Host '==> 检查是否已安装' -ForegroundColor Cyan
if (Test-Path $Programs) {
    Write-Host "    已安装：$Programs" -ForegroundColor Green
    & $Programs --version
    Write-Host '    不用再装，直接跑 attach_camera.ps1' -ForegroundColor Green
    exit 0
}

# ---- 找 MSI ----
$msi = $null
if ($MsiPath) {
    if (-not (Test-Path $MsiPath)) { Write-Host "指定的 MSI 不存在：$MsiPath" -ForegroundColor Red; exit 1 }
    $msi = $MsiPath
} elseif (Test-Path $LocalMsi) {
    $msi = $LocalMsi
    Write-Host "==> 使用同目录下已有的安装包：$FileName" -ForegroundColor Cyan
} else {
    Write-Host '==> 本地没有安装包，从镜像下载' -ForegroundColor Cyan
    $mirrors = @(
        "https://gh-proxy.com/https://github.com/dorssel/usbipd-win/releases/download/v$Version/$FileName",
        "https://ghfast.top/https://github.com/dorssel/usbipd-win/releases/download/v$Version/$FileName",
        "https://github.com/dorssel/usbipd-win/releases/download/v$Version/$FileName"
    )
    foreach ($u in $mirrors) {
        Write-Host "    $u"
        try {
            Invoke-WebRequest -Uri $u -OutFile $LocalMsi -UseBasicParsing -TimeoutSec 180
            if ((Get-Item $LocalMsi).Length -gt 4000000) { $msi = $LocalMsi; break }
            Write-Host '    文件不完整，换下一个' -ForegroundColor Yellow
        } catch {
            Write-Host "    失败：$($_.Exception.Message)" -ForegroundColor Yellow
        }
    }
    if (-not $msi) { Write-Host '所有源都失败，手动下载后加 -MsiPath 指定' -ForegroundColor Red; exit 1 }
}

# ---- 校验 ----
$size = (Get-Item $msi).Length
$head = Get-Content -Path $msi -Encoding Byte -TotalCount 4
if ($size -lt 4000000 -or ($head -join ',') -ne '208,207,17,224') {
    Write-Host "安装包不完整或不是 MSI（$size 字节）" -ForegroundColor Red
    exit 1
}
$hash = (Get-FileHash -Path $msi -Algorithm SHA256).Hash
Write-Host "    大小 $size 字节，SHA256 $hash" -ForegroundColor DarkGray

$sig = Get-AuthenticodeSignature -FilePath $msi
Write-Host "    签名状态：$($sig.Status)  签名者：$($sig.SignerCertificate.Subject)" -ForegroundColor DarkGray

# ---- 安装 ----
Write-Host '==> 安装' -ForegroundColor Cyan
# 不用 $args：那是 PowerShell 的自动变量，同名会互相干扰
$msiArgs = @('/i', "`"$msi`"", '/passive', '/norestart')

if (Test-Admin) {
    $p = Start-Process msiexec.exe -ArgumentList $msiArgs -Wait -PassThru
    $code = $p.ExitCode
} else {
    Write-Host '    需要管理员权限，正在弹 UAC，请点"是"' -ForegroundColor Yellow
    $p = Start-Process msiexec.exe -ArgumentList $msiArgs -Verb RunAs -Wait -PassThru
    $code = $p.ExitCode
}

if ($code -ne 0 -and $code -ne 3010) {
    Write-Host "安装失败，msiexec 返回 $code" -ForegroundColor Red
    Write-Host '  1603 = 安装被拒（多半是 UAC 点了取消）'
    Write-Host '  1625 = 组策略禁止安装'
    exit 1
}

Start-Sleep -Milliseconds 800
if (-not (Test-Path $Programs)) {
    Write-Host '安装程序返回成功，但找不到可执行文件，检查 Program Files\usbipd-win' -ForegroundColor Red
    exit 1
}

Write-Host ''
Write-Host "装好了：$Programs" -ForegroundColor Green
& $Programs --version
Write-Host ''
Write-Host '注意：当前这个 PowerShell 窗口的 PATH 还是旧的。' -ForegroundColor Yellow
Write-Host '关掉重开一个窗口，或者直接用完整路径调用。attach_camera.ps1 会自动找路径。' -ForegroundColor Yellow
Write-Host ''
Write-Host '下一步：' -ForegroundColor Cyan
Write-Host '    .\attach_camera.ps1 -List' -ForegroundColor Cyan
Write-Host '    .\attach_camera.ps1' -ForegroundColor Cyan
