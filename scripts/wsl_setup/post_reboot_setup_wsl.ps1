#Requires -Version 5.1
param(
    [string]$AutoLaunchExe = "",
    [string]$CondaEnv = "mutmap",
    [string]$InstallDrive = ""
)
<#
  SeqFree · 重启后自动续装 WSL2 (Ubuntu 24.04) 与上游生信工具链
  特点：
  1. 自动适配 Windows 10 / 11（含 LTSC，无需 Microsoft Store）
  2. 自动检测并静默安装 WSL2 Linux 内核组件（wsl_update_x64.msi / wsl --update）
  3. 智能挑选剩余空间最充裕的非 C 盘（D/E/F...）安装 Ubuntu 虚拟磁盘，绝不占满 C 盘
  4. 自动优化秒级冷启动（systemd=false），并自动安装 Miniforge3 + fastp / minibwa / bwa-mem2 / samtools / bcftools
  5. 完成后自动启动 SeqFree.exe 网页工作台，无需用户手动操作
#>

$ErrorActionPreference = "Stop"
$RunsDir = Join-Path (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)) "runs"
if (-not (Test-Path -LiteralPath $RunsDir)) { New-Item -ItemType Directory -Force -Path $RunsDir | Out-Null }
$TranscriptPath = Join-Path $RunsDir "wsl_post_reboot.log"
try { Start-Transcript -Path $TranscriptPath -Append | Out-Null } catch {}
$PhenoEnglish = $false
try {
    $PhenoPreference = Join-Path $PSScriptRoot "..\..\runs\.ui-language"
    if (Test-Path -LiteralPath $PhenoPreference) {
        $PhenoEnglish = ([IO.File]::ReadAllText($PhenoPreference).Trim() -eq "en")
    }
} catch { $PhenoEnglish = $false }

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$SetupShWin = Join-Path $ScriptDir "setup_bioenv.sh"

function Convert-WinToWslPath([string]$WinPath) {
    $full = [System.IO.Path]::GetFullPath($WinPath)
    if ($full -match '^([A-Za-z]):\\(.*)$') {
        $drive = $Matches[1].ToLower()
        $rest = $Matches[2] -replace '\\', '/'
        return "/mnt/$drive/$rest"
    }
    return ($full -replace '\\', '/')
}

function Decode-ConsoleBytes([byte[]]$Bytes) {
    if (-not $Bytes -or $Bytes.Length -eq 0) { return "" }
    # WSL 在 Windows 上常输出 UTF-16LE（可能带或不带 BOM），Linux 子进程输出 UTF-8
    if ($Bytes.Length -ge 2 -and $Bytes[0] -eq 0xFF -and $Bytes[1] -eq 0xFE) {
        return [System.Text.Encoding]::Unicode.GetString($Bytes).TrimStart([char]0xFEFF)
    }
    if ($Bytes.Length -ge 2 -and $Bytes[0] -eq 0xFE -and $Bytes[1] -eq 0xFF) {
        return [System.Text.Encoding]::BigEndianUnicode.GetString($Bytes).TrimStart([char]0xFEFF)
    }
    if ($Bytes -contains 0) {
        return [System.Text.Encoding]::Unicode.GetString($Bytes).TrimStart([char]0xFEFF)
    }
    return [System.Text.Encoding]::UTF8.GetString($Bytes)
}

function Format-ProcessArg([string]$Arg) {
    if ($null -eq $Arg -or $Arg -eq "") { return '""' }
    if ($Arg -notmatch '[\s"]') { return $Arg }
    return '"' + ($Arg -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
}

function Invoke-WslCommand([string[]]$WslArgs, [switch]$Silent) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = "wsl.exe"
    $psi.Arguments = ($WslArgs | ForEach-Object { Format-ProcessArg $_ }) -join " "
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $p = [System.Diagnostics.Process]::Start($psi)
    $msOut = New-Object System.IO.MemoryStream
    $msErr = New-Object System.IO.MemoryStream
    $tOut = $p.StandardOutput.BaseStream.CopyToAsync($msOut)
    $tErr = $p.StandardError.BaseStream.CopyToAsync($msErr)
    $p.WaitForExit()
    $tOut.Wait()
    $tErr.Wait()
    $outTxt = (Decode-ConsoleBytes $msOut.ToArray()).Replace("`0", "").Trim()
    $errTxt = (Decode-ConsoleBytes $msErr.ToArray()).Replace("`0", "").Trim()
    $combined = (@($outTxt, $errTxt) | Where-Object { $_ }) -join "`n"
    if (-not $Silent -and $combined) {
        Write-Host $combined -ForegroundColor Gray
    }
    return @{ ExitCode = $p.ExitCode; Output = $combined }
}

function Test-Wsl2KernelError([string]$Text) {
    if (-not $Text) { return $false }
    return ($Text -match '(?i)(wsl2kernel|内核组件|requires an update to its kernel|kernel component)')
}

function Test-Wsl2KernelPresent {
    $legacyKernel = Join-Path $env:SystemRoot "System32\lxss\tools\kernel"
    if (Test-Path -LiteralPath $legacyKernel) {
        $res = Invoke-WslCommand -WslArgs @("--status") -Silent
        if (-not (Test-Wsl2KernelError $res.Output)) { return $true }
    }
    $modernWsl = Join-Path $env:ProgramFiles "WSL\wsl.exe"
    if (Test-Path -LiteralPath $modernWsl) {
        $res = Invoke-WslCommand -WslArgs @("--status") -Silent
        if ($res.ExitCode -eq 0 -and -not (Test-Wsl2KernelError $res.Output)) { return $true }
    }
    return $false
}

function Test-IsAdministrator {
    try {
        $id = [Security.Principal.WindowsIdentity]::GetCurrent()
        $principal = New-Object Security.Principal.WindowsPrincipal($id)
        return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    } catch {
        return $false
    }
}

function Install-Wsl2Kernel([string]$CacheDir) {
    $isArm = ($env:PROCESSOR_ARCHITECTURE -match '(?i)ARM64')
    $msiName = if ($isArm) { "wsl_update_arm64.msi" } else { "wsl_update_x64.msi" }
    $msiUrl = "https://wslstorestorage.blob.core.windows.net/wslblob/$msiName"
    $offlineMsi = Join-Path (Split-Path -Parent (Split-Path -Parent $ScriptDir)) "wsl_offline_cache\$msiName"
    $cacheMsi = Join-Path $CacheDir $msiName

    $msiPath = ""
    if ((Test-Path -LiteralPath $offlineMsi) -and ((Get-Item -LiteralPath $offlineMsi).Length -gt 10000000)) {
        $msiPath = $offlineMsi
    } elseif ((Test-Path -LiteralPath $cacheMsi) -and ((Get-Item -LiteralPath $cacheMsi).Length -gt 10000000)) {
        $msiPath = $cacheMsi
    } else {
        New-Item -ItemType Directory -Force -Path $CacheDir | Out-Null
        $msiPath = $cacheMsi
        Write-Host $(if ($PhenoEnglish) { "  - Downloading Microsoft WSL2 kernel update ($msiName)..." } else { "  - 正在下载微软官方 WSL2 内核更新包（$msiName，约 16 MB）..." }) -ForegroundColor Gray
        & curl.exe -fL -C - --retry 2 --connect-timeout 15 --speed-time 30 --speed-limit 10240 --max-time 300 --progress-bar "$msiUrl" -o "$msiPath"
        if (($LASTEXITCODE -ne 0) -or -not (Test-Path -LiteralPath $msiPath) -or ((Get-Item -LiteralPath $msiPath).Length -le 10000000)) {
            Write-Host $(if ($PhenoEnglish) { "  - curl failed; retrying with Invoke-WebRequest..." } else { "  - curl 下载失败，正在切换 Invoke-WebRequest 重试..." }) -ForegroundColor Yellow
            try {
                Invoke-WebRequest -Uri $msiUrl -OutFile $msiPath -UseBasicParsing -TimeoutSec 180
            } catch {
                Write-Host "  - Invoke-WebRequest failed: $($_.Exception.Message)" -ForegroundColor Yellow
            }
        }
    }

    if ((Test-Path -LiteralPath $msiPath) -and ((Get-Item -LiteralPath $msiPath).Length -gt 10000000)) {
        Write-Host $(if ($PhenoEnglish) { "  - Installing WSL2 kernel package silently (approve UAC if prompted)..." } else { "  - 正在静默安装 WSL2 内核组件（如弹出管理员授权窗请点「是」）..." }) -ForegroundColor Gray
        $msiArgs = @("/i", "`"$msiPath`"", "/qn", "/norestart")
        try {
            if (Test-IsAdministrator) {
                $proc = Start-Process -FilePath "msiexec.exe" -ArgumentList $msiArgs -Wait -PassThru
            } else {
                $proc = Start-Process -FilePath "msiexec.exe" -ArgumentList $msiArgs -Verb RunAs -Wait -PassThru
            }
            if ($proc.ExitCode -eq 0 -or $proc.ExitCode -eq 3010) {
                Write-Host $(if ($PhenoEnglish) { "  - WSL2 kernel update package installed." } else { "  - WSL2 内核组件安装完成！" }) -ForegroundColor Green
            } else {
                Write-Host "  - msiexec exit code: $($proc.ExitCode)" -ForegroundColor Yellow
            }
        } catch {
            Write-Host "  - msiexec failed: $($_.Exception.Message)" -ForegroundColor Yellow
        }
    }

    if (-not (Test-Wsl2KernelPresent)) {
        Write-Host $(if ($PhenoEnglish) { "  - Fallback: running wsl --update --web-download..." } else { "  - 回退尝试：wsl --update --web-download..." }) -ForegroundColor Yellow
        $u1 = Invoke-WslCommand -WslArgs @("--update", "--web-download")
        if ($u1.ExitCode -ne 0 -and -not (Test-Wsl2KernelPresent)) {
            Write-Host $(if ($PhenoEnglish) { "  - Fallback: running wsl --update..." } else { "  - 回退尝试：wsl --update..." }) -ForegroundColor Yellow
            $null = Invoke-WslCommand -WslArgs @("--update")
        }
    }
    return (Test-Wsl2KernelPresent)
}

function Format-ByteSize([double]$Bytes) {
    if ($Bytes -lt 0) { $Bytes = 0 }
    if ($Bytes -ge 1GB) { return ("{0:N2} GB" -f ($Bytes / 1GB)) }
    if ($Bytes -ge 1MB) { return ("{0:N1} MB" -f ($Bytes / 1MB)) }
    if ($Bytes -ge 1KB) { return ("{0:N0} KB" -f ($Bytes / 1KB)) }
    return ("{0} B" -f [int64]$Bytes)
}

function Format-EtaSeconds([double]$Seconds) {
    if ($Seconds -le 0 -or [double]::IsNaN($Seconds) -or [double]::IsInfinity($Seconds)) {
        return $(if ($PhenoEnglish) { "calculating..." } else { "计算中..." })
    }
    $sec = [int][Math]::Round($Seconds)
    if ($sec -lt 60) {
        $s = [Math]::Max(1, $sec)
        return $(if ($PhenoEnglish) { "~${s}s" } else { "约 $s 秒" })
    }
    $mins = [int][Math]::Floor($sec / 60)
    $rem = $sec % 60
    if ($mins -lt 60) {
        if ($rem -gt 0) { return $(if ($PhenoEnglish) { "~${mins}m ${rem}s" } else { "约 $mins 分 $rem 秒" }) }
        return $(if ($PhenoEnglish) { "~${mins}m" } else { "约 $mins 分钟" })
    }
    $hrs = [int][Math]::Floor($mins / 60)
    $remM = $mins % 60
    return $(if ($PhenoEnglish) { "~${hrs}h ${remM}m" } else { "约 $hrs 小时 $remM 分" })
}

function Get-RemoteFileSize([string]$Url) {
    try {
        $hdr = & curl.exe -fsSLI --connect-timeout 8 --max-time 10 -A "Mozilla/5.0" "$Url" 2>$null
        if ($LASTEXITCODE -ne 0) { return @{ Reachable = $false; Size = [int64]0 } }
        $txt = ($hdr -join "`n")
        $m = [regex]::Matches($txt, '(?im)^content-length\s*:\s*(\d+)\s*$')
        if ($m.Count -gt 0) {
            return @{ Reachable = $true; Size = [int64]$m[$m.Count - 1].Groups[1].Value }
        }
        return @{ Reachable = $true; Size = [int64]0 }
    } catch {
        return @{ Reachable = $false; Size = [int64]0 }
    }
}

function Invoke-DownloadWithProgress {
    param(
        [string]$DestPath,
        [hashtable[]]$Sources,
        [int64]$MinBytes = 250000000,
        [int64]$ExpectedBytes = 356736729,
        [string]$Label = "Ubuntu 24.04 LTS WSL"
    )
    $totalSrc = $Sources.Count
    for ($i = 0; $i -lt $totalSrc; $i++) {
        $src = $Sources[$i]
        $name = if ($PhenoEnglish) { $src.NameEn } else { $src.NameZh }
        $url = $src.Url
        $isLast = ($i -eq ($totalSrc - 1))

        $probe = Get-RemoteFileSize -Url $url
        if (-not $probe.Reachable -and -not $isLast) {
            Write-Host $(if ($PhenoEnglish) { "  - Skipping unreachable source: $name ($($i+1)/$totalSrc)" } else { "  - 跳过暂不可达镜像源：$name ($($i+1)/$totalSrc)" }) -ForegroundColor Yellow
            continue
        }
        $totalBytes = if ($probe.Size -gt 0) { $probe.Size } else { $ExpectedBytes }

        if (Test-Path -LiteralPath $DestPath) {
            $existLen = (Get-Item -LiteralPath $DestPath).Length
            if ($probe.Size -gt 0 -and $existLen -eq $probe.Size -and $existLen -ge $MinBytes) {
                Write-Host $(if ($PhenoEnglish) { "  - Already complete: $Label ($(Format-ByteSize $existLen))" } else { "  - 已完整缓存：$Label ($(Format-ByteSize $existLen))" }) -ForegroundColor Green
                return $true
            }
            if ($probe.Size -gt 0 -and $existLen -gt $probe.Size) {
                Remove-Item -LiteralPath $DestPath -Force -ErrorAction SilentlyContinue
            }
        }

        Write-Host $(if ($PhenoEnglish) { "  - Downloading $Label from $name ($($i+1)/$totalSrc)..." } else { "  - 正在通过 $name ($($i+1)/$totalSrc) 下载 $Label（支持断点续传）..." }) -ForegroundColor Cyan

        foreach ($resume in @($true, $false)) {
            $argList = @("-fL")
            if ($resume) { $argList += @("-C", "-") }
            if ($isLast) {
                $argList += @("--retry", "2", "--retry-delay", "3", "--connect-timeout", "20", "--speed-time", "60", "--speed-limit", "5120", "--max-time", "2400", "-sS", $url, "-o", $DestPath)
            } else {
                $argList += @("--retry", "1", "--retry-delay", "2", "--connect-timeout", "15", "--speed-time", "25", "--speed-limit", "30720", "--max-time", "1800", "-sS", $url, "-o", $DestPath)
            }

            $psi = New-Object System.Diagnostics.ProcessStartInfo
            $psi.FileName = "curl.exe"
            $psi.Arguments = ($argList | ForEach-Object { Format-ProcessArg $_ }) -join " "
            $psi.RedirectStandardError = $true
            $psi.RedirectStandardOutput = $true
            $psi.UseShellExecute = $false
            $psi.CreateNoWindow = $true

            $proc = [System.Diagnostics.Process]::Start($psi)
            $errTask = $proc.StandardError.ReadToEndAsync()
            $sw = [System.Diagnostics.Stopwatch]::StartNew()
            $samples = New-Object System.Collections.Generic.List[object]
            $lastLogSec = 0.0

            while (-not $proc.HasExited) {
                Start-Sleep -Milliseconds 500
                $curBytes = [int64]0
                if (Test-Path -LiteralPath $DestPath) {
                    try { $curBytes = (Get-Item -LiteralPath $DestPath).Length } catch { $curBytes = [int64]0 }
                }
                $nowSec = $sw.Elapsed.TotalSeconds
                $samples.Add([PSCustomObject]@{ T = $nowSec; B = $curBytes })
                if ($samples.Count -gt 8) { $samples.RemoveAt(0) }
                $speedBps = 0.0
                if ($samples.Count -ge 2) {
                    $dt = $samples[$samples.Count - 1].T - $samples[0].T
                    $db = $samples[$samples.Count - 1].B - $samples[0].B
                    if ($dt -gt 0.05 -and $db -ge 0) { $speedBps = $db / $dt }
                }
                $pct = if ($totalBytes -gt 0) { [Math]::Min(99.9, [Math]::Max(0.0, ($curBytes * 100.0) / $totalBytes)) } else { 0.0 }
                $etaSec = if ($totalBytes -gt 0 -and $speedBps -gt 1024) { ([Math]::Max(0, $totalBytes - $curBytes)) / $speedBps } else { -1 }
                $line = if ($PhenoEnglish) {
                    "    [{0,5:N1}%] {1} / {2}  |  {3}/s  |  ETA {4}" -f $pct, (Format-ByteSize $curBytes), (Format-ByteSize $totalBytes), (Format-ByteSize $speedBps), (Format-EtaSeconds $etaSec)
                } else {
                    "    [{0,5:N1}%] 已下载 {1} / {2}  |  速度 {3}/s  |  预计剩余 {4}" -f $pct, (Format-ByteSize $curBytes), (Format-ByteSize $totalBytes), (Format-ByteSize $speedBps), (Format-EtaSeconds $etaSec)
                }
                [Console]::Write("`r" + $line.PadRight(76))
                if (($nowSec - $lastLogSec) -ge 15.0 -and $curBytes -gt 0) {
                    $lastLogSec = $nowSec
                    [Console]::WriteLine("")
                }
            }
            $proc.WaitForExit()
            $errText = ""
            try { $errText = $errTask.Result } catch {}
            [Console]::WriteLine("")

            $finalLen = if (Test-Path -LiteralPath $DestPath) { (Get-Item -LiteralPath $DestPath).Length } else { [int64]0 }
            if ($proc.ExitCode -eq 0 -and $finalLen -ge $MinBytes) {
                Write-Host $(if ($PhenoEnglish) { "  - [100.0%] Download complete: $(Format-ByteSize $finalLen) ($name)" } else { "  - [100.0%] 下载完成：$(Format-ByteSize $finalLen)（来源：$name）" }) -ForegroundColor Green
                return $true
            }
            if ($resume -and ($proc.ExitCode -eq 33 -or $errText -match '(?i)(416|range)')) {
                Write-Host $(if ($PhenoEnglish) { "  - Range conflict detected; restarting clean download..." } else { "  - 检测到断点续传范围冲突（HTTP 416），清理残留后重新下载..." }) -ForegroundColor Yellow
                Remove-Item -LiteralPath $DestPath -Force -ErrorAction SilentlyContinue
                continue
            }
            break
        }
        if (-not $isLast) {
            Write-Host $(if ($PhenoEnglish) { "  - Source failed or too slow; switching to next mirror..." } else { "  - 当前源中断或速度过慢，正在自动切换下一高速镜像源..." }) -ForegroundColor Yellow
        }
    }
    return $false
}

function Get-WslDistros {
    $res = Invoke-WslCommand -WslArgs @("-l", "-q") -Silent
    $txt = $res.Output
    if ($res.ExitCode -ne 0 -or -not $txt -or $txt -match 'wsl\.exe') { return @() }
    $list = @()
    foreach ($line in ($txt -split "`r?`n")) {
        $n = $line.Trim().Replace("`0", "")
        if ($n -and -not $n.StartsWith("Windows") -and -not $n.StartsWith("适用于") -and ($n -notmatch '^(?i)(docker-desktop|rancher-desktop|podman-machine|k3d-|minikube)')) {
            $list += $n
        }
    }
    return $list
}

try {
Write-Host "==================================================================" -ForegroundColor Cyan
Write-Host $(if ($PhenoEnglish) { "  SeqFree · WSL2 Ubuntu and analysis tools" } else { "  SeqFree · WSL2 Ubuntu + 上游生信工具链一键部署" }) -ForegroundColor Cyan
Write-Host "==================================================================" -ForegroundColor Cyan

# 提前完成智能选盘，以便 WSL2 内核更新包与 Ubuntu 镜像共用 $cacheDir
$baseDrive = "C:"
if ($InstallDrive -and ($InstallDrive -match '^([A-Za-z])')) {
    $candDrv = "$($Matches[1].ToUpper()):"
    if (Test-Path (Join-Path $candDrv "\")) { $baseDrive = $candDrv }
}
if ($baseDrive -eq "C:") {
    $bestFree = 0
    foreach ($drv in (Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Used -ne $null -and $_.Name.Length -eq 1 })) {
        $freeGb = $drv.Free / 1GB
        if ($drv.Name -eq "D" -and $freeGb -ge 20) { $baseDrive = "D:"; break }
        if ($drv.Name -ne "C" -and $freeGb -ge 15 -and $freeGb -gt $bestFree) {
            $bestFree = $freeGb
            $baseDrive = "$($drv.Name):"
        }
    }
}
$wslRoot = Join-Path $baseDrive "WSL\Ubuntu"
$cacheDir = Join-Path $baseDrive "WSL\cache"
New-Item -ItemType Directory -Force -Path $cacheDir | Out-Null

# 启动 WSL2 前预先写入 .wslconfig 内存上限，保证首次冷启动即按推荐配置生效
$PkgRootForMem = Split-Path -Parent (Split-Path -Parent $ScriptDir)
$EmbeddedPy = Join-Path $PkgRootForMem "runtime\python.exe"
if (Test-Path -LiteralPath $EmbeddedPy) {
    try {
        $env:PYTHONPATH = $PkgRootForMem
        $memOut = & $EmbeddedPy -s -c "from app.wsl_memory_config import ensure_wsl_memory_config; r = ensure_wsl_memory_config(require_wsl_exe=False, check_running=False); print(r.get('message','') if r.get('changed') else '')" 2>$null
        if ($memOut) {
            Write-Host "  - $memOut" -ForegroundColor Green
        }
    } catch {}
}

Write-Host $(if ($PhenoEnglish) { "`n[1/4] Checking the WSL2 kernel and default version..." } else { "`n[1/4] 校验 WSL2 内核与默认版本..." }) -ForegroundColor Yellow
$verRes = Invoke-WslCommand -WslArgs @("--set-default-version", "2")
if ((-not (Test-Wsl2KernelPresent)) -or ($verRes.ExitCode -ne 0) -or (Test-Wsl2KernelError $verRes.Output)) {
    Write-Host $(if ($PhenoEnglish) { "WSL2 kernel component missing or outdated; installing automatically..." } else { "检测到 WSL2 内核组件缺失或需更新，正在自动安装..." }) -ForegroundColor Yellow
    $null = Install-Wsl2Kernel -CacheDir $cacheDir
    $null = Invoke-WslCommand -WslArgs @("--set-default-version", "2")
}

$distros = Get-WslDistros
$targetDistro = "Ubuntu"

if ($distros -contains "Ubuntu") {
    Write-Host $(if ($PhenoEnglish) { "[2/4] Using the existing Ubuntu distribution." } else { "[2/4] 检测到已存在 WSL 发行版：Ubuntu，直接复用。" }) -ForegroundColor Green
} elseif ($distros.Count -gt 0) {
    $targetDistro = $distros[0]
    Write-Host $(if ($PhenoEnglish) { "[2/4] Using the existing WSL distribution ${targetDistro}." } else { "[2/4] 检测到已存在 WSL 发行版：$targetDistro，直接复用。" }) -ForegroundColor Green
} else {
    Write-Host $(if ($PhenoEnglish) { "[2/4] Preparing to install Ubuntu on an available drive..." } else { "[2/4] 尚未安装 Ubuntu，准备部署到充裕磁盘空间..." }) -ForegroundColor Yellow
    New-Item -ItemType Directory -Force -Path $wslRoot, $cacheDir | Out-Null

    $rootfsTar = Join-Path $cacheDir "ubuntu-noble-wsl-amd64-24.04lts.rootfs.tar.gz"
    $offlineTar = Join-Path (Split-Path -Parent (Split-Path -Parent $ScriptDir)) "wsl_offline_cache\ubuntu-noble-wsl-amd64-24.04lts.rootfs.tar.gz"
    if ((Test-Path $offlineTar) -and ((Get-Item $offlineTar).Length -gt 250000000)) {
        $rootfsTar = $offlineTar
    }
    $ubuntuSources = @(
        @{ NameZh = "南京大学国内镜像"; NameEn = "NJU Mirror (CN)"; Url = "https://mirrors.nju.edu.cn/ubuntu-cloud-images/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-24.04lts.rootfs.tar.gz" },
        @{ NameZh = "兰州大学国内镜像"; NameEn = "LZU Mirror (CN)"; Url = "https://mirror.lzu.edu.cn/ubuntu-cloud-images/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-24.04lts.rootfs.tar.gz" },
        @{ NameZh = "中科院软件所镜像"; NameEn = "ISCAS Mirror (CN)"; Url = "https://mirror.iscas.ac.cn/ubuntu-cloud-images/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-24.04lts.rootfs.tar.gz" },
        @{ NameZh = "浙江大学国内镜像"; NameEn = "ZJU Mirror (CN)"; Url = "https://mirrors.zju.edu.cn/ubuntu-cloud-images/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-24.04lts.rootfs.tar.gz" },
        @{ NameZh = "Ubuntu 官方源"; NameEn = "Ubuntu Official"; Url = "https://cloud-images.ubuntu.com/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-24.04lts.rootfs.tar.gz" }
    )

    Write-Host $(if ($PhenoEnglish) { "  - Installation directory · ${wslRoot}" } else { "  - 目标安装目录：$wslRoot（保护 C 盘空间）" }) -ForegroundColor Gray
    if ((Test-Path $rootfsTar) -and ((Get-Item $rootfsTar).Length -gt 250000000)) {
        Write-Host $(if ($PhenoEnglish) { "  - Using the cached Ubuntu 24.04 LTS image." } else { "  - 检测到已预下载的 Ubuntu 24.04 LTS 镜像，跳过下载直接导入！" }) -ForegroundColor Green
    } else {
        Write-Host $(if ($PhenoEnglish) { "  - Downloading the Ubuntu 24.04 LTS WSL image (approx. 340.2 MB, multi-mirror + resume)..." } else { "  - 正在下载官方 Ubuntu 24.04 LTS WSL 镜像（约 340.2 MB，多国内高速镜像自动切换 + 断点续传）..." }) -ForegroundColor Gray
        $dlOk = Invoke-DownloadWithProgress -DestPath $rootfsTar -Sources $ubuntuSources -MinBytes 250000000 -ExpectedBytes 356736729 -Label "Ubuntu 24.04 LTS"
        if (-not $dlOk) {
            throw $(if ($PhenoEnglish) { "Unable to download the Ubuntu 24.04 WSL image. Check the network and try again." } else { "下载 Ubuntu 24.04 WSL 镜像失败（已尝试全部高速镜像源），请检查网络连接后重试。" })
        }
    }

    Write-Host $(if ($PhenoEnglish) { "  - Importing Ubuntu into WSL2 (about 10–30 seconds)..." } else { "  - 正在导入 Ubuntu 到 WSL2（约 10-30 秒）..." }) -ForegroundColor Gray
    if (@(Get-ChildItem -LiteralPath $wslRoot -Force).Count -gt 0) {
        throw "Ubuntu install directory is not empty: $wslRoot. Existing data preserved; check WSL registration or use another empty directory."
    }
    $impRes = Invoke-WslCommand -WslArgs @("--import", "Ubuntu", $wslRoot, $rootfsTar, "--version", "2")
    if ($impRes.ExitCode -ne 0 -and (Test-Wsl2KernelError $impRes.Output) -and (@(Get-ChildItem -LiteralPath $wslRoot -Force).Count -eq 0)) {
        Write-Host $(if ($PhenoEnglish) { "  - Import requested WSL2 kernel update; installing and retrying once..." } else { "  - 导入提示需要更新 WSL2 内核组件，正在自动安装并重试一次..." }) -ForegroundColor Yellow
        $null = Install-Wsl2Kernel -CacheDir $cacheDir
        $null = Invoke-WslCommand -WslArgs @("--set-default-version", "2")
        $impRes = Invoke-WslCommand -WslArgs @("--import", "Ubuntu", $wslRoot, $rootfsTar, "--version", "2")
    }
    if ($impRes.ExitCode -ne 0) {
        throw $(if ($PhenoEnglish) { "wsl --import failed (exit code $($impRes.ExitCode)). See the actual WSL error above." } else { "wsl --import 导入失败（退出码 $($impRes.ExitCode)）。请依据上方实际 WSL 错误检查系统服务、内核、虚拟化和目标目录。" })
    }
    $null = Invoke-WslCommand -WslArgs @("--set-default", "Ubuntu")
    # 关闭非必要 systemd，避免 Ubuntu 24.04 WSL 冷启动等待 60 秒
    & wsl -d Ubuntu -- bash -lc "printf '[boot]\nsystemd=false\n' > /etc/wsl.conf"
    $null = Invoke-WslCommand -WslArgs @("--terminate", "Ubuntu") -Silent
    Start-Sleep -Seconds 2
    Write-Host $(if ($PhenoEnglish) { "  - Ubuntu 24.04 LTS installed in ${wslRoot}." } else { "  - Ubuntu 24.04 LTS 已成功部署至 $wslRoot！" }) -ForegroundColor Green
}

Write-Host $(if ($PhenoEnglish) { "`n[3/4] Installing Miniforge3 and the mutmap environment in ${targetDistro}..." } else { "`n[3/4] 在 $targetDistro 中安装 Miniforge3 与 BSA 上游工具链 (mutmap 环境)..." }) -ForegroundColor Yellow
foreach ($lfFile in @($SetupShWin, (Join-Path $ScriptDir "environment_upstream.yml"))) {
    if (Test-Path -LiteralPath $lfFile) {
        $rawBytes = [IO.File]::ReadAllBytes($lfFile)
        $rawText = [System.Text.Encoding]::UTF8.GetString($rawBytes)
        if ($rawText.Contains("`r")) {
            $cleanBytes = [System.Text.Encoding]::UTF8.GetBytes($rawText.Replace("`r`n", "`n").Replace("`r", "`n"))
            [IO.File]::WriteAllBytes($lfFile, $cleanBytes)
        }
    }
}
$setupShWsl = Convert-WinToWslPath $SetupShWin
$PhenoLocale = if ($PhenoEnglish) { "en" } else { "zh" }
$wslEnvArgs = @("PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "PHENOBSA_UI_LANG=$PhenoLocale")
$pkgRoot = Split-Path -Parent (Split-Path -Parent $ScriptDir)
$offlineBioenv = Join-Path $pkgRoot "wsl_offline_cache\seqfree-bioenv-linux-x86_64.tar.gz"
$cacheBioenv = Join-Path $cacheDir "seqfree-bioenv-linux-x86_64.tar.gz"
if ((Test-Path -LiteralPath $offlineBioenv) -and ((Get-Item -LiteralPath $offlineBioenv).Length -gt 5000000)) {
    $wslEnvArgs += "BIOENV_OFFLINE_TAR=$(Convert-WinToWslPath $offlineBioenv)"
} elseif ((Test-Path -LiteralPath $cacheBioenv) -and ((Get-Item -LiteralPath $cacheBioenv).Length -gt 5000000)) {
    $wslEnvArgs += "BIOENV_OFFLINE_TAR=$(Convert-WinToWslPath $cacheBioenv)"
}
$offlineMf = Join-Path $pkgRoot "wsl_offline_cache\Miniforge3-Linux-x86_64.sh"
if ((Test-Path -LiteralPath $offlineMf) -and ((Get-Item -LiteralPath $offlineMf).Length -gt 60000000)) {
    $wslEnvArgs += "MINIFORGE_CACHE_SH=$(Convert-WinToWslPath $offlineMf)"
}
& wsl -d $targetDistro env @wslEnvArgs bash "$setupShWsl" $CondaEnv
if ($LASTEXITCODE -ne 0) {
    throw $(if ($PhenoEnglish) { "Tool installation failed. Check the log above for details." } else { "生信环境安装脚本执行失败，请查看上方报错日志。" })
}

Write-Host $(if ($PhenoEnglish) { "`n[4/4] Verifying the analysis tools..." } else { "`n[4/4] 最终验证全部上游命令..." }) -ForegroundColor Yellow
$verifyCmd = @'
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$HOME/miniforge3/envs/__ENV__/bin"; source "$HOME/miniforge3/etc/profile.d/conda.sh" 2>/dev/null || true; conda activate "__ENV__" 2>/dev/null || true; for t in fastp minibwa bwa-mem2 bwa samtools bcftools tabix; do command -v "$t" >/dev/null 2>&1 && echo "  [OK] $t" || echo "  [MISSING] $t"; done
'@.Replace("__ENV__", $CondaEnv)
& wsl -d $targetDistro bash -lc $verifyCmd

Write-Host "`n==================================================================" -ForegroundColor Green
Write-Host $(if ($PhenoEnglish) { "  Setup complete. You can now process FASTQ files in SeqFree." } else { "  全部就绪！现在可在 SeqFree 中一键从 FASTQ 跑到定位图！" }) -ForegroundColor Green
Write-Host "==================================================================" -ForegroundColor Green
if ($AutoLaunchExe -and (Test-Path $AutoLaunchExe)) {
    Write-Host $(if ($PhenoEnglish) { "Reopening the SeqFree workspace..." } else { "正在自动为您打开 SeqFree 工作台..." }) -ForegroundColor Cyan
    Start-Process -FilePath $AutoLaunchExe -WorkingDirectory (Split-Path -Parent $AutoLaunchExe)
}
} catch {
    Write-Host "`n[ERROR] $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Log saved to: $TranscriptPath" -ForegroundColor Yellow
    try { Stop-Transcript | Out-Null } catch {}
    Read-Host "Press Enter to close / 按回车键关闭窗口"
    exit 1
}
try { Stop-Transcript | Out-Null } catch {}
