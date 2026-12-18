<#
.SYNOPSIS
    Writes all 9 Jarvis Run Command buttons into every paired device's KDE Connect
    Run Command config on Windows 11, then restarts KDE Connect.

.PARAMETER DeviceName
    Optional device name filter in trusted_devices (if omitted, updates all paired devices).

.PARAMETER DeviceId
    Optional explicit KDE Connect device ID to target.
#>
param(
    [string]$DeviceName = "",
    [string]$DeviceId = ""
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "_kde_common.ps1")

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

$roots = @(Get-KdeConnectRoots)
if ($roots.Count -eq 0) {
    throw "Could not find a KDE Connect configuration folder under AppData\Local."
}

$commandMap = [ordered]@{}
for ($i = 0; $i -lt $Commands.Count; $i++) {
    $item = $Commands[$i]
    $key = Get-KdeDeterministicKey -Seed "jarvis-kde-$i-$($item.Name)"
    $commandMap[$key] = @{
        Name    = $item.Name
        Command = $item.Command
    }
}

$preferredExe = Stop-KdeConnectProcesses
$writtenCount = 0

foreach ($kdeRoot in $roots) {
    $deviceIds = @(Get-KdePairedDeviceIds -KdeRoot $kdeRoot -DeviceName $DeviceName -DeviceId $DeviceId)
    if ($deviceIds.Count -eq 0) {
        Write-Warning "No matching paired devices found in $kdeRoot"
        continue
    }

    foreach ($id in $deviceIds) {
        $configPath = Join-Path $kdeRoot "$id\kdeconnect_runcommand\config"
        Write-KdeRunCommandConfig -ConfigPath $configPath -CommandMap $commandMap
        Write-Output "Wrote $($Commands.Count) Run Command buttons to: $configPath"
        $writtenCount++
    }
}

if ($writtenCount -eq 0) {
    throw "No paired device Run Command configs were updated."
}

Start-KdeConnectApp -PreferredExePath $preferredExe
Write-Output "Done! Synced $($Commands.Count) buttons across $writtenCount paired device config(s)."
