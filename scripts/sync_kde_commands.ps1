<#
.SYNOPSIS
    Writes Jarvis Run Command buttons directly into KDE Connect on Windows 11
    for the paired Galaxy A26 (supports both classic %LOCALAPPDATA%\kdeconnect
    and Microsoft Store / MSIX KDE Connect packages).

.PARAMETER DeviceName
    Optional device name filter in trusted_devices (defaults to "Galaxy A26").

.PARAMETER DeviceId
    Optional explicit KDE Connect device ID to target.
#>
param(
    [string]$DeviceName = "Galaxy A26",
    [string]$DeviceId = ""
)

$ErrorActionPreference = "Stop"

# Define exact Run Command buttons (add new Chrome/Brave URLs or .lnk shortcuts here)
$Commands = @(
    @{
        Name    = "Antigravity A1"
        Command = 'cmd /c start "" "C:\Users\Atharv\Desktop\Antigravity IDE - A1 (atharvdeshmukh4.11.2006@gmail.com).lnk"'
    }
    @{
        Name    = "Antigravity A2"
        Command = 'cmd /c start "" "C:\Users\Atharv\Desktop\Antigravity IDE - A2 (atharv.d.718@gmail.com).lnk"'
    }
    @{
        Name    = "Antigravity MNBV"
        Command = 'cmd /c start "" "C:\Users\Atharv\Desktop\Antigravity IDE - (mnbvgmail@gmail.com).lnk"'
    }
    @{
        Name    = "Antigravity B2"
        Command = 'cmd /c start "" "C:\Users\Atharv\Desktop\Antigravity IDE - B2 (apnacollegedsacpp@gmail.com).lnk"'
    }
    @{
        Name    = "Antigravity Mad"
        Command = 'cmd /c start "" "C:\Users\Atharv\Desktop\Antigravity IDE - Mad (madhuraadeshmukh4@gmail.com).lnk"'
    }
    @{
        Name    = "Chrome"
        Command = '"C:\Program Files\Google\Chrome\Application\chrome.exe"'
    }
    @{
        Name    = "GitHub"
        Command = '"C:\Program Files\Google\Chrome\Application\chrome.exe" "https://github.com/atharvd718"'
    }
    @{
        Name    = "Cloudflare"
        Command = '"C:\Program Files\Google\Chrome\Application\chrome.exe" "https://dash.cloudflare.com"'
    }
    @{
        Name    = "PowerShell"
        Command = 'cmd /c start powershell.exe'
    }
)

# 1. Locate KDE Connect config root (classic installer OR Microsoft Store MSIX)
$candidateRoots = @()
$classicRoot = Join-Path $env:LOCALAPPDATA "kdeconnect"
if (Test-Path $classicRoot) {
    $candidateRoots += $classicRoot
}
$msixPackages = Get-ChildItem (Join-Path $env:LOCALAPPDATA "Packages") -Filter "KDEe.V.KDEConnect_*" -ErrorAction SilentlyContinue
foreach ($pkg in $msixPackages) {
    $msixRoot = Join-Path $pkg.FullName "LocalCache\Local\kdeconnect"
    if (Test-Path $msixRoot) {
        $candidateRoots += $msixRoot
    }
}
# Also check C:\Users\Atharv directly in case script runs from a redirected profile
$userClassic = "C:\Users\Atharv\AppData\Local\kdeconnect"
if ((Test-Path $userClassic) -and ($candidateRoots -notcontains $userClassic)) {
    $candidateRoots += $userClassic
}
$userMsix = Get-ChildItem "C:\Users\Atharv\AppData\Local\Packages" -Filter "KDEe.V.KDEConnect_*" -ErrorAction SilentlyContinue
foreach ($pkg in $userMsix) {
    $r = Join-Path $pkg.FullName "LocalCache\Local\kdeconnect"
    if ((Test-Path $r) -and ($candidateRoots -notcontains $r)) {
        $candidateRoots += $r
    }
}

if ($candidateRoots.Count -eq 0) {
    throw "Could not find a KDE Connect configuration folder under AppData\Local."
}

$kdeRoot = $candidateRoots[0]
Write-Output "Using KDE Connect root: $kdeRoot"

# 2. Resolve paired device ID from trusted_devices
if (-not $DeviceId) {
    $trustedFile = Join-Path $kdeRoot "trusted_devices"
    if (-not (Test-Path $trustedFile)) {
        throw "trusted_devices not found at $trustedFile. Pair your phone in KDE Connect first."
    }

    $currentId = ""
    $fallbackId = ""
    foreach ($line in Get-Content $trustedFile) {
        if ($line -match '^\[([^\]]+)\]$') {
            $currentId = $matches[1].Trim()
            if (-not $fallbackId) { $fallbackId = $currentId }
        } elseif ($currentId -and $line -match '^name=(.+)$') {
            $name = $matches[1].Trim()
            if ($name -like "*$DeviceName*") {
                $DeviceId = $currentId
                Write-Output "Matched paired device: $name ($DeviceId)"
                break
            }
        }
    }

    if (-not $DeviceId) {
        $DeviceId = $fallbackId
        Write-Output "Device name '$DeviceName' not matched; using first trusted device: $DeviceId"
    }
}

if (-not $DeviceId) {
    throw "No paired device ID found in trusted_devices."
}

# 3. Build Qt QSettings IniFormat @ByteArray JSON payload
function ConvertTo-JsonString([string]$Value) {
    return $Value.Replace('\', '\\').Replace('"', '\"').Replace("`r", '\r').Replace("`n", '\n').Replace("`t", '\t')
}

# Use deterministic GUIDs derived from index + name so re-running updates cleanly
function Get-CommandKey([int]$Index, [string]$Name) {
    $bytes = [System.Text.Encoding]::UTF8.GetBytes("jarvis-kde-$Index-$Name")
    $hash = [System.Security.Cryptography.MD5]::Create().ComputeHash($bytes)
    $guid = [Guid]::new($hash).ToString("D")
    return $guid.Replace('-', '_')
}

$entries = @()
for ($i = 0; $i -lt $Commands.Count; $i++) {
    $item = $Commands[$i]
    $key = Get-CommandKey -Index $i -Name $item.Name
    $cmdJson = ConvertTo-JsonString $item.Command
    $nameJson = ConvertTo-JsonString $item.Name
    $entries += "`"$key`":{`"command`":`"$cmdJson`",`"name`":`"$nameJson`"}"
}

$rawJson = "{" + ($entries -join ",") + "}"
# Escape backslashes and double quotes for QSettings quoted IniFormat value
$iniEscaped = $rawJson.Replace('\', '\\').Replace('"', '\"')
$iniContent = "[General]`ncommands=`"@ByteArray($iniEscaped)`"`n"

# 4. Restart KDE Connect daemon/app so the new config is not overwritten and reloads immediately
$kdcAppProc = Get-Process -Name "kdeconnect-app" -ErrorAction SilentlyContinue | Select-Object -First 1
$kdcExePath = if ($kdcAppProc -and $kdcAppProc.Path) { $kdcAppProc.Path } else { "" }

Write-Output "Stopping kdeconnect-app.exe and kdeconnectd..."
Get-Process -Name "kdeconnect-app", "kdeconnect-indicator", "kdeconnectd" -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 800

# 5. Write config (UTF-8 without BOM)
$configDir = Join-Path $kdeRoot "$DeviceId\kdeconnect_runcommand"
New-Item -ItemType Directory -Path $configDir -Force | Out-Null
$configPath = Join-Path $configDir "config"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($configPath, $iniContent, $utf8NoBom)
Write-Output "Wrote $($Commands.Count) Run Command buttons to: $configPath"

# 6. Relaunch KDE Connect (MSIX via AppsFolder, or classic executable path)
$startApp = Get-StartApps -ErrorAction SilentlyContinue | Where-Object { $_.AppID -like "KDEe.V.KDEConnect_*" } | Select-Object -First 1
if ($startApp) {
    Write-Output "Restarting KDE Connect (MSIX): $($startApp.AppID)"
    Start-Process "explorer.exe" -ArgumentList "shell:AppsFolder\$($startApp.AppID)"
} elseif ($kdcExePath -and (Test-Path $kdcExePath)) {
    Write-Output "Restarting KDE Connect: $kdcExePath"
    Start-Process $kdcExePath
} else {
    Write-Warning "Please reopen KDE Connect manually to load the updated commands."
}

Write-Output "Done! On your Galaxy A26, open KDE Connect -> Run Command to see all $($Commands.Count) buttons."
