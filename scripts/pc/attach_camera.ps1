<#
.SYNOPSIS
    把摄像头从 Windows 直通到 WSL2（基于 usbipd-win）。

.DESCRIPTION
    WSL2 是轻量虚拟机，看不到 Windows 的 USB 设备。必须用 usbipd-win 把设备"借"过去：
      Windows 侧 usbipd 把 USB 流量转成网络包 -> WSL 内的 USB/IP 客户端还原成 USB 设备
      -> Linux 的 uvcvideo 驱动接管，注册出 /dev/videoN。

    两个动作的区别：
      bind   一次性，需要管理员权限，标记"这个设备允许被共享"
      attach 每次都要，插拔/重启 WSL 后失效，不需要管理员

.NOTES
    本脚本所有 usbipd 调用都走 Invoke-Usbipd。
    原因：usbipd 会往 stderr 打 warning（比如 "Unknown USB filter 'hrdevmon'"），
    而 Windows PowerShell 5.1 在 $ErrorActionPreference='Stop' 下把 2>&1 的 stderr
    变成 NativeCommandError 并直接中断脚本。所以必须临时把 EAP 降成 Continue。

.EXAMPLE
    .\attach_camera.ps1 -List

.EXAMPLE
    .\attach_camera.ps1

.EXAMPLE
    .\attach_camera.ps1 -Vid 3277:00b9

.EXAMPLE
    .\attach_camera.ps1 -Detach
#>
[CmdletBinding()]
param(
    [string]$Vid = '32e6:9221',
    [string]$Distro = 'Ubuntu-22.04',
    [switch]$List,
    [switch]$Detach,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'

function Get-UsbipdPath {
    $cmd = Get-Command usbipd -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }

    $guess = Join-Path $env:ProgramFiles 'usbipd-win\usbipd.exe'
    if (Test-Path $guess) { return $guess }

    Write-Host '没找到 usbipd。先装：' -ForegroundColor Yellow
    Write-Host '    powershell -ExecutionPolicy Bypass -File .\install_usbipd.ps1' -ForegroundColor Cyan
    Write-Host '装完关掉这个窗口重新开一个，PATH 才会刷新。' -ForegroundColor Yellow
    exit 1
}

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $pr = New-Object Security.Principal.WindowsPrincipal($id)
    return $pr.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# 调 usbipd：stderr 合并进输出但不抛异常，退出码单独返回
function Invoke-Usbipd {
    param(
        [string]$Exe,
        [string[]]$Arguments
    )

    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $lines = @()
    $code = 0
    try {
        $lines = @(& $Exe @Arguments 2>&1 | ForEach-Object { "$_" })
        $code = $LASTEXITCODE
    } catch {
        $lines = @("$($_.Exception.Message)")
        $code = 1
    } finally {
        $ErrorActionPreference = $prev
    }

    [pscustomobject]@{ Output = $lines; Code = $code }
}

# usbipd list 的表格用两个以上空格分列，设备名里可能带逗号和中文，
# 所以按 BUSID / VID:PID / 其余 三列切，再把"其余"按多空格拆成名称与状态。
function Get-UsbDevices {
    param([string]$Exe)

    $res = Invoke-Usbipd -Exe $Exe -Arguments @('list')

    # 把 usbipd 的 warning 单独提出来提示一次，别让它混进表格解析
    $warnings = @($res.Output | Where-Object { $_ -match 'warning' })

    $rows = @()
    foreach ($line in $res.Output) {
        if ($line -notmatch '^(\d+-\d+)\s+([0-9a-fA-F]{4}:[0-9a-fA-F]{4})\s+(.+)$') {
            continue
        }
        $busId = $matches[1]
        $vidPid = $matches[2].ToLower()
        $rest = $matches[3].TrimEnd()

        $parts = $rest -split '\s{2,}'
        $name = $parts[0]
        $state = if ($parts.Count -gt 1) { $parts[-1] } else { '' }

        $rows += [pscustomobject]@{
            BusId = $busId
            VidPid = $vidPid
            Name = $name
            State = $state
        }
    }

    [pscustomobject]@{ Rows = @($rows); Warnings = $warnings; Code = $res.Code }
}

$exe = Get-UsbipdPath
$scan = Get-UsbDevices -Exe $exe
$devices = $scan.Rows

if ($scan.Warnings.Count -gt 0) {
    Write-Host '注意 usbipd 的告警：' -ForegroundColor Yellow
    $scan.Warnings | ForEach-Object { Write-Host "    $_" -ForegroundColor DarkYellow }
    Write-Host '    hrdevmon 是第三方 USB 设备控制驱动（安全软件带的），可能拦截重定向；' -ForegroundColor DarkYellow
    Write-Host '    若 attach 后 WSL 里看不到设备，先临时退出该安全软件再试。' -ForegroundColor DarkYellow
    Write-Host ''
}

if ($List -or $devices.Count -eq 0) {
    Write-Host '当前 USB 设备（usbipd list）：' -ForegroundColor Cyan
    $devices | Format-Table BusId, VidPid, State, Name -AutoSize | Out-String -Width 200 | Write-Host
    if ($devices.Count -eq 0) {
        Write-Host '一条都解析不到。可能是 usbipd 版本太老，先升级。' -ForegroundColor Yellow
    }
    if ($List) { exit 0 }
}

$target = $devices | Where-Object { $_.VidPid -eq $Vid.ToLower() } | Select-Object -First 1
if (-not $target) {
    Write-Host "没找到 $Vid 这个设备。上面表格里挑一个，用 -Vid <VID:PID> 指定。" -ForegroundColor Red
    Write-Host '摄像头一般是带 Camera / 摄像头 / USB 视频 字样的那几行。' -ForegroundColor Yellow
    exit 1
}

if ($Detach) {
    Write-Host "把 $($target.Name) 还给 Windows ..." -ForegroundColor Cyan
    $r = Invoke-Usbipd -Exe $exe -Arguments @('detach', '--busid', $target.BusId)
    $r.Output | ForEach-Object { Write-Host "    $_" }
    exit $r.Code
}

Write-Host "目标设备：$($target.Name)  [$($target.VidPid)]  总线 $($target.BusId)" -ForegroundColor Cyan

$isAdmin = Test-Admin

# ---- bind（一次性，需要管理员）----
Write-Host '==> bind（允许被 WSL 共享）' -ForegroundColor Cyan
$bindArgs = @('bind', '--busid', $target.BusId)
if ($Force) { $bindArgs += '--force' }
$bind = Invoke-Usbipd -Exe $exe -Arguments $bindArgs
$bindText = ($bind.Output -join ' ')

if ($bind.Code -eq 0) {
    Write-Host '    已共享' -ForegroundColor Green
} elseif ($bindText -match 'already|已经|已共享') {
    Write-Host '    已经是共享状态，跳过' -ForegroundColor Green
} elseif (-not $isAdmin) {
    Write-Host '    bind 需要管理员权限。做一次就行，之后不用再管。' -ForegroundColor Yellow
    Write-Host '    以管理员身份打开 PowerShell，执行：' -ForegroundColor Yellow
    Write-Host "        usbipd bind --force --busid $($target.BusId)" -ForegroundColor Cyan
    Write-Host '    然后再跑一遍这个脚本。' -ForegroundColor Yellow
    $bind.Output | ForEach-Object { Write-Host "        $_" -ForegroundColor DarkGray }
    exit 1
} else {
    # 有滤波器冲突时 usbipd 会拒绝普通 bind，--force 是官方给的解法
    Write-Host '    普通 bind 失败，改用 --force 重试' -ForegroundColor Yellow
    $bind = Invoke-Usbipd -Exe $exe -Arguments @('bind', '--force', '--busid', $target.BusId)
    $bind.Output | ForEach-Object { Write-Host "        $_" -ForegroundColor DarkGray }
    if ($bind.Code -ne 0) {
        Write-Host '    bind --force 也失败，把上面的输出发出来' -ForegroundColor Red
        exit 1
    }
    Write-Host '    已强制共享' -ForegroundColor Green
}

# ---- attach（每次都要）----
# usbipd 各版本 CLI 不一样，按新到旧依次试：
#   5.x      usbipd attach --wsl <DISTRO> --busid <ID>
#   4.x      usbipd attach --wsl --distribution <DISTRO> --busid <ID>
#   2.x/3.x  usbipd wsl attach --busid <ID>
Write-Host "==> attach 到 $Distro" -ForegroundColor Cyan
$forms = @(
    @{ Name = '5.x';     Args = @('attach', '--wsl', $Distro, '--busid', $target.BusId) },
    @{ Name = '4.x';     Args = @('attach', '--wsl', '--distribution', $Distro, '--busid', $target.BusId) },
    @{ Name = '2.x/3.x'; Args = @('wsl', 'attach', '--busid', $target.BusId) }
)

$att = $null
foreach ($f in $forms) {
    Write-Host ("    尝试[$($f.Name)]: usbipd " + ($f.Args -join ' ')) -ForegroundColor DarkGray
    $r = Invoke-Usbipd -Exe $exe -Arguments $f.Args
    if ($r.Code -eq 0) { $att = $r; break }

    $text = ($r.Output -join ' ')
    if ($text -match 'Unrecognized|not recognized|Unknown command') {
        Write-Host '        当前版本不认这个写法，换下一种' -ForegroundColor DarkGray
        continue
    }
    # 不是"写法不认"，是真实错误（没 bind、设备忙等），直接拿它当结果
    $att = $r
    break
}

if ($null -eq $att) {
    Write-Host '    三种写法都不被接受，把 usbipd attach --help 的输出发出来' -ForegroundColor Red
    exit 1
}

$att.Output | ForEach-Object { Write-Host "    $_" -ForegroundColor DarkGray }
if ($att.Code -ne 0) {
    Write-Host '    attach 失败。常见原因：' -ForegroundColor Red
    Write-Host '      - 没 bind 过或 bind 被拦：usbipd bind --force --busid <ID>' -ForegroundColor Yellow
    Write-Host '      - 发行版名字不对：wsl -l -v' -ForegroundColor Yellow
    Write-Host '      - 安全软件的 USB 管控在拦（hrdevmon）' -ForegroundColor Yellow
    exit 1
}

Start-Sleep -Milliseconds 800

# ---- 在 WSL 里验收 ----
Write-Host "==> 在 $Distro 里检查 /dev/video*" -ForegroundColor Cyan

$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$result = @(& wsl.exe -d $Distro -- bash -lc 'ls -l /dev/video* 2>/dev/null || echo NO_VIDEO_NODE' 2>&1 | ForEach-Object { "$_" })
$ErrorActionPreference = $prevEap

if (-not $result -or ($result -join '') -match 'NO_VIDEO_NODE') {
    Write-Host '    没生成 /dev/video*。依次确认：' -ForegroundColor Red
    Write-Host '      1) usbipd list 里该设备 State 是不是 Attached' -ForegroundColor Yellow
    Write-Host '      2) WSL 里 lsusb 能不能看到这个 VID:PID' -ForegroundColor Yellow
    Write-Host '      3) dmesg | tail -20 有没有 uvcvideo 报错' -ForegroundColor Yellow
    Write-Host '      4) 有没有安全软件的 USB 管控驱动（hrdevmon）在拦，临时退出再试' -ForegroundColor Yellow
    $result | ForEach-Object { Write-Host "    $_" -ForegroundColor DarkGray }
    exit 1
}

$result | ForEach-Object { Write-Host "    $_" -ForegroundColor Green }
Write-Host ''
Write-Host '直通完成。接下来在 WSL 里跑体检：' -ForegroundColor Green
Write-Host '    ~/ros2-vision-stack/ros2_ws/install/usb_cam_link/lib/usb_cam_link/cam_probe' -ForegroundColor Cyan
Write-Host ''
Write-Host '注意：拔插 USB 线、重启 WSL、重启电脑之后都要重新 attach（本脚本再跑一次即可）。' -ForegroundColor DarkGray
