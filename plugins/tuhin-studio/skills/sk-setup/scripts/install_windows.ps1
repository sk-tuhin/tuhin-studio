<#
  install_windows.ps1 - Tuhin Studio setup for Windows
  Part of Tuhin Studio by SK Tuhin Islam. MIT License.

  Usage:
    powershell -NoProfile -ExecutionPolicy Bypass -File install_windows.ps1 -Mode check
    powershell -NoProfile -ExecutionPolicy Bypass -File install_windows.ps1 -Mode install [-Components "ffmpeg,latex"]

  Output contract:
    stdout -> exactly one JSON report (see SKILL.md, Step 2)
    stderr -> progress messages
  The script is idempotent: anything already installed is skipped.
#>
[CmdletBinding()]
param(
    [ValidateSet('check', 'install')]
    [string]$Mode = 'check',
    [string]$Components = ''
)

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

$Order = @('pkgmgr', 'git', 'sysdeps', 'uv', 'ffmpeg', 'latex', 'blender', 'engine')
$Required = @{ pkgmgr = $true; git = $true; sysdeps = $true; uv = $true; ffmpeg = $true; latex = $true; blender = $false; engine = $true }
$NeedsAdmin = @{ pkgmgr = $false; git = $true; sysdeps = $true; uv = $false; ffmpeg = $false; latex = $false; blender = $true; engine = $false }
$WingetId = @{
    git     = 'Git.Git'
    sysdeps = 'Microsoft.VCRedist.2015+.x64'
    uv      = 'astral-sh.uv'
    ffmpeg  = 'Gyan.FFmpeg'
    latex   = 'MiKTeX.MiKTeX'
    blender = 'BlenderFoundation.Blender'
}
# Manim's LaTeX package list (same as the macOS script), as MiKTeX package ids.
# Installed up front so renders never pause to download packages or fail offline.
$TexPackages = @(
    'amsmath', 'amsfonts', 'babel-english', 'cbfonts-fd', 'cm-super', 'count1to', 'ctex',
    'doublestroke', 'everysel', 'fontspec', 'frcursive', 'fundus-calligra', 'gnu-freefont',
    'jknappen', 'lm', 'mathastext', 'microtype', 'multitoc', 'physics', 'preview', 'prelim2e',
    'ragged2e', 'relsize', 'rsfs', 'setspace', 'standalone', 'tipa', 'wasy', 'wasysym',
    'xcolor', 'xkeyval'
)
$TexProbeFiles = @('standalone.cls', 'preview.sty', 'dsfont.sty', 'physics.sty', 'relsize.sty', 'mathastext.sty', 'setspace.sty')
$BlenderMinVersion = [version]'4.2'
$ManualCommands = New-Object System.Collections.ArrayList
$Pending = @{}
$Attempted = @()

function Log([string]$Message) { [Console]::Error.WriteLine("[sk-setup] $Message") }

function Refresh-Path {
    $parts = @()
    foreach ($scope in @('Machine', 'User')) {
        $value = [Environment]::GetEnvironmentVariable('Path', $scope)
        if ($value) { $parts += $value.Split(';') }
    }
    $parts += @(
        (Join-Path $env:USERPROFILE '.local\bin'),
        (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links'),
        (Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps'),
        (Join-Path $env:LOCALAPPDATA 'Programs\MiKTeX\miktex\bin\x64'),
        (Join-Path $env:ProgramFiles 'MiKTeX\miktex\bin\x64')
    )
    $clean = @()
    foreach ($raw in $parts) {
        # Windows accepts quoted PATH entries ("C:\x\"); Test-Path does not.
        $p = if ($raw) { $raw.Trim().Trim('"') } else { '' }
        if (-not $p -or ($clean -contains $p)) { continue }
        try { if (Test-Path -LiteralPath $p -ErrorAction Stop) { $clean += $p } } catch { }
    }
    $env:Path = ($clean -join ';')
}

function Find-Exe([string]$Name) {
    $cmd = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    return $null
}

function Get-FirstLine([string]$Exe, [string[]]$ArgList) {
    try {
        $out = & $Exe @ArgList 2>&1 | Select-Object -First 1
        if ($out) { return ("$out").Trim() }
    } catch { }
    return ''
}

function Get-Version([string]$Text) {
    if ($Text -match '(\d+(\.\d+)+)') { return $Matches[1] }
    return ''
}

function New-State([string]$Status, [string]$Version = '', [string]$Path = '', [string]$Note = '') {
    return @{ status = $Status; version = $Version; path = $Path; note = $Note }
}

function Find-Blender {
    $exe = Find-Exe 'blender'
    if ($exe) { return $exe }
    $root = Join-Path $env:ProgramFiles 'Blender Foundation'
    if (Test-Path -LiteralPath $root) {
        $dirs = Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending
        foreach ($d in $dirs) {
            $candidate = Join-Path $d.FullName 'blender.exe'
            if (Test-Path -LiteralPath $candidate) { return $candidate }
        }
    }
    return $null
}

function Test-Component([string]$Id) {
    switch ($Id) {
        'pkgmgr' {
            $exe = Find-Exe 'winget'
            if (-not $exe) { return (New-State 'missing' '' '' 'winget not found. Install or update "App Installer" from the Microsoft Store.') }
            return (New-State 'ok' (Get-Version (Get-FirstLine $exe @('--version'))) $exe)
        }
        'git' {
            $exe = Find-Exe 'git'
            if (-not $exe) { return (New-State 'missing') }
            return (New-State 'ok' (Get-Version (Get-FirstLine $exe @('--version'))) $exe)
        }
        'sysdeps' {
            $keys = @(
                'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64',
                'HKLM:\SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes\x64'
            )
            foreach ($k in $keys) {
                $item = Get-ItemProperty -LiteralPath $k -ErrorAction SilentlyContinue
                if ($item -and $item.Installed -eq 1) {
                    return (New-State 'ok' ("$($item.Version)".TrimStart('v')) '' 'Microsoft Visual C++ Redistributable (x64)')
                }
            }
            return (New-State 'missing' '' '' 'Microsoft Visual C++ Redistributable (x64)')
        }
        'uv' {
            $exe = Find-Exe 'uv'
            if (-not $exe) { return (New-State 'missing') }
            return (New-State 'ok' (Get-Version (Get-FirstLine $exe @('--version'))) $exe)
        }
        'ffmpeg' {
            $exe = Find-Exe 'ffmpeg'
            if (-not $exe) { return (New-State 'missing') }
            return (New-State 'ok' (Get-Version (Get-FirstLine $exe @('-version'))) $exe)
        }
        'latex' {
            $latex = Find-Exe 'latex'
            $dvisvgm = Find-Exe 'dvisvgm'
            if (-not $latex) { return (New-State 'missing' '' '' 'MiKTeX') }
            if (-not $dvisvgm) { return (New-State 'incomplete' '' $latex 'dvisvgm is missing.') }
            $version = Get-Version (Get-FirstLine $latex @('--version'))
            $missingTex = @(Get-MissingTexFiles)
            if ($missingTex.Count -gt 0) {
                return (New-State 'incomplete' $version $latex "Missing LaTeX files: $($missingTex -join ', ')")
            }
            $initexmf = Find-Exe 'initexmf'
            if ($initexmf) {
                $auto = Get-FirstLine $initexmf @('--show-config-value=[MPM]AutoInstall')
                if ($auto -ne '1') {
                    return (New-State 'incomplete' $version $latex 'MiKTeX is not set to install missing packages automatically.')
                }
            }
            return (New-State 'ok' $version $latex)
        }
        'blender' {
            $exe = Find-Blender
            if (-not $exe) { return (New-State 'missing' '' '' 'Optional. Only needed for realistic 3D shots.') }
            $version = Get-Version (Get-FirstLine $exe @('--version'))
            try { $tooOld = ([version]$version -lt $BlenderMinVersion) } catch { $tooOld = $false }
            if ($tooOld) {
                return (New-State 'incomplete' $version $exe "Blender $version is too old; Tuhin Studio needs $BlenderMinVersion or newer. Installing upgrades it.")
            }
            return (New-State 'ok' $version $exe)
        }
        'engine' {
            $exe = Find-Exe 'tuhin'
            if (-not $exe) { return (New-State 'missing' '' '' 'Installed by sk-setup Step 5, not by this script.') }
            return (New-State 'ok' (Get-Version (Get-FirstLine $exe @('--version'))) $exe)
        }
    }
}

function Invoke-Winget([string]$PackageId) {
    Log "Installing $PackageId with winget..."
    & winget install --id $PackageId --exact --silent --accept-source-agreements --accept-package-agreements --disable-interactivity 2>&1 |
        ForEach-Object { [Console]::Error.WriteLine("  $_") }
    return $LASTEXITCODE
}

function Get-MissingTexFiles {
    $kpsewhich = Find-Exe 'kpsewhich'
    if (-not $kpsewhich) { return $TexProbeFiles }
    $missing = @()
    foreach ($f in $TexProbeFiles) {
        $found = (& $kpsewhich $f 2>$null | Select-Object -First 1)
        if (-not $found) { $missing += $f }
    }
    return $missing
}

function Install-MiktexPackages {
    $miktex = Find-Exe 'miktex'
    if (-not $miktex) { Log 'miktex command not found; packages will be installed on first use instead.'; return }
    Log 'Checking for MiKTeX updates...'
    & $miktex packages check-update 2>&1 | ForEach-Object { [Console]::Error.WriteLine("  $_") }
    Log 'Installing updates (this can take a few minutes)...'
    & $miktex packages update 2>&1 | ForEach-Object { [Console]::Error.WriteLine("  $_") }
    Log "Installing Manim's LaTeX packages ($($TexPackages.Count), about 100-200 MB)..."
    & $miktex packages require @TexPackages 2>&1 | ForEach-Object { [Console]::Error.WriteLine("  $_") }
}

function Set-MiktexAutoInstall {
    $initexmf = Find-Exe 'initexmf'
    if (-not $initexmf) { return }
    Log 'Setting MiKTeX to install missing packages automatically...'
    & $initexmf '--set-config-value=[MPM]AutoInstall=1' 2>&1 | ForEach-Object { [Console]::Error.WriteLine("  $_") }
}

function Install-Component([string]$Id) {
    switch ($Id) {
        'pkgmgr' {
            Log 'winget is missing. Trying to re-register App Installer (no admin needed)...'
            try {
                Add-AppxPackage -RegisterByFamilyName -MainPackage 'Microsoft.DesktopAppInstaller_8wekyb3d8bbwe' -ErrorAction Stop
            } catch {
                Log "Re-registering did not work: $($_.Exception.Message)"
            }
            Refresh-Path
            if (-not (Find-Exe 'winget')) {
                Log 'Opening App Installer in the Microsoft Store...'
                try { Start-Process 'ms-windows-store://pdp/?productid=9NBLGGH4NNS1' } catch { }
                $Pending['pkgmgr'] = 'The Microsoft Store opened on "App Installer". Click Get or Update, wait for it to finish, then continue.'
            }
        }
        'uv' {
            [void](Invoke-Winget $WingetId['uv'])
            Refresh-Path
            if (-not (Find-Exe 'uv')) {
                Log 'winget could not install uv. Trying the official uv installer...'
                try {
                    & powershell -NoProfile -ExecutionPolicy Bypass -Command 'irm https://astral.sh/uv/install.ps1 | iex' 2>&1 |
                        ForEach-Object { [Console]::Error.WriteLine("  $_") }
                } catch { Log "uv installer failed: $_" }
            }
        }
        'latex' {
            if (-not (Find-Exe 'latex')) { [void](Invoke-Winget $WingetId['latex']) }
            Refresh-Path
            Set-MiktexAutoInstall
            Install-MiktexPackages
        }
        'blender' {
            if (Find-Blender) {
                Log 'Upgrading Blender with winget...'
                & winget upgrade --id $WingetId['blender'] --exact --silent --accept-source-agreements --accept-package-agreements --disable-interactivity 2>&1 |
                    ForEach-Object { [Console]::Error.WriteLine("  $_") }
            } else {
                [void](Invoke-Winget $WingetId['blender'])
            }
        }
        'engine' { }
        default {
            [void](Invoke-Winget $WingetId[$Id])
        }
    }
    Refresh-Path
}

function Test-AppDataRedirected {
    # True when writes to AppData\Roaming are redirected into a packaged
    # (MSIX) app's private storage, as happens in the Claude desktop app.
    # That breaks uv's Python links and hides tools from other programs.
    # Tested by writing a probe file and looking for it in the package caches.
    $name = "sk_probe_$([guid]::NewGuid().ToString('N')).txt"
    $probe = Join-Path $env:APPDATA $name
    try {
        Set-Content -LiteralPath $probe -Value 'probe' -ErrorAction Stop
        $copies = @(Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA "Packages\*\LocalCache\Roaming\$name") -ErrorAction SilentlyContinue)
        return ($copies.Count -gt 0)
    } catch {
        return $false
    } finally {
        Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue
    }
}

function Set-UvFolders {
    # Point uv's Python and tool folders outside AppData when AppData is
    # redirected. Saved as user environment variables so later updates
    # (uv tool upgrade) use the same folders. Existing values are kept.
    if (-not (Test-AppDataRedirected)) { return }
    $targets = @{
        UV_PYTHON_INSTALL_DIR = (Join-Path $env:USERPROFILE '.uv\python')
        UV_TOOL_DIR           = (Join-Path $env:USERPROFILE '.uv\tools')
    }
    foreach ($name in $targets.Keys) {
        $saved = [Environment]::GetEnvironmentVariable($name, 'User')
        if (-not $saved) {
            $saved = $targets[$name]
            New-Item -ItemType Directory -Force -Path $saved | Out-Null
            [Environment]::SetEnvironmentVariable($name, $saved, 'User')
            Log "Set $name=$saved (this app redirects AppData, which breaks uv)."
        }
        Set-Item -Path "Env:$name" -Value $saved
    }
}

function Get-SystemInfo {
    $info = [ordered]@{
        os = 'windows'; os_version = ''; supported = $false; arch = "$env:PROCESSOR_ARCHITECTURE"
        cpu = ''; ram_gb = 0; gpu = ''; free_disk_gb = 0
    }
    try {
        $os = Get-CimInstance Win32_OperatingSystem
        $info.os_version = "$($os.Caption) (build $($os.BuildNumber))".Trim()
        $info.supported = ([int]$os.BuildNumber -ge 17763)
    } catch { }
    try { $info.cpu = "$((Get-CimInstance Win32_Processor | Select-Object -First 1).Name)".Trim() } catch { }
    try { $info.ram_gb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB) } catch { }
    try { $info.gpu = ((Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }) -join '; ') } catch { }
    try {
        $drive = (Split-Path -Qualifier $env:USERPROFILE -ErrorAction Stop).TrimEnd(':')
        $info.free_disk_gb = [math]::Round((Get-PSDrive -Name $drive -ErrorAction Stop).Free / 1GB)
    } catch { }
    return $info
}

# ---------------- main ----------------
try {
    Refresh-Path
    $states = @{}
    foreach ($id in $Order) { $states[$id] = Test-Component $id }

    if ($Mode -eq 'install') {
        if ($Components.Trim()) {
            $targets = @($Components.Split(',') | ForEach-Object { $_.Trim() } | Where-Object { $_ })
        } else {
            $targets = @($Order | Where-Object { $Required[$_] -and $_ -ne 'engine' })
        }
        Set-UvFolders
        $wingetOk = ($states['pkgmgr'].status -eq 'ok')
        foreach ($id in $Order) {
            if ($targets -notcontains $id) { continue }
            if ($id -eq 'engine') { continue }
            if ($states[$id].status -eq 'ok') { Log "$id already installed, skipping."; continue }
            if ($id -ne 'pkgmgr' -and -not $wingetOk) {
                Log "Skipping $id because winget is not available."
                continue
            }
            if ($NeedsAdmin[$id]) { Log "Installing $id. Windows may show an 'Allow changes?' prompt: click Yes." }
            $Attempted += $id
            Install-Component $id
            if ($id -eq 'pkgmgr') { $wingetOk = [bool](Find-Exe 'winget') }
        }
        foreach ($id in $Order) { $states[$id] = Test-Component $id }
        foreach ($m in $ManualCommands) {
            if ($states[$m.for].status -ne 'ok') { $states[$m.for].status = 'manual' }
        }
        foreach ($k in $Pending.Keys) {
            if ($states[$k].status -ne 'ok') { $states[$k].status = 'pending'; $states[$k].note = $Pending[$k] }
        }
        foreach ($id in $Attempted) {
            if (@('ok', 'manual', 'pending') -notcontains $states[$id].status) {
                $states[$id].note = 'Install did not finish: the Windows prompt was declined or the install failed. See the log.'
            }
        }
    }

    $list = @()
    foreach ($id in $Order) {
        $s = $states[$id]
        $list += [ordered]@{
            id = $id; required = $Required[$id]; status = $s.status; version = $s.version
            path = $s.path; needs_admin = $NeedsAdmin[$id]; note = $s.note
        }
    }

    $report = Get-SystemInfo
    $report['mode'] = $Mode
    $report['components'] = $list
    $report['manual_commands'] = @($ManualCommands)
    Write-Output ($report | ConvertTo-Json -Depth 6 -Compress)
    exit 0
} catch {
    $err = [ordered]@{ os = 'windows'; mode = $Mode; error = "$($_.Exception.Message)" }
    Write-Output ($err | ConvertTo-Json -Compress)
    exit 1
}
