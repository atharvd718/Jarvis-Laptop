<#
.SYNOPSIS
    Appends (or updates by Name) a browser URL button in KDE Connect Run Command
    without overwriting existing saved commands, then restarts KDE Connect.

.EXAMPLE
    .\scripts\add_kde_link.ps1 -Name "YouTube" -Url "https://www.youtube.com" -Browser chrome

.EXAMPLE
    .\scripts\add_kde_link.ps1 -Name "ChatGPT" -Url "https://chatgpt.com" -Browser brave
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$Name,

    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$Url,

    [ValidateSet("chrome", "brave")]
    [string]$Browser = "chrome",

    [string]$DeviceName = "",
    [string]$DeviceId = ""
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "_kde_common.ps1")

function Resolve-BrowserExe {
    param([string]$BrowserName)

    $candidates = switch ($BrowserName.ToLowerInvariant()) {
        "chrome" {
            @(
                "C:\Program Files\Google\Chrome\Application\chrome.exe",
                "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                (Join-Path $env:LOCALAPPDATA "Google\Chrome\Application\chrome.exe")
            )
        }
        "brave" {
            @(
                "C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
                "C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
                (Join-Path $env:LOCALAPPDATA "BraveSoftware\Brave-Browser\Application\brave.exe")
            )
        }
    }

    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }
    return $candidates[0]
}

$roots = @(Get-KdeConnectRoots)
if ($roots.Count -eq 0) {
    throw "Could not find a KDE Connect configuration folder under AppData\Local."
}

$browserExe = Resolve-BrowserExe -BrowserName $Browser
$newCommand = "`"$browserExe`" `"$Url`""

$preferredExe = Stop-KdeConnectProcesses
$updatedCount = 0

foreach ($kdeRoot in $roots) {
    $deviceIds = @(Get-KdePairedDeviceIds -KdeRoot $kdeRoot -DeviceName $DeviceName -DeviceId $DeviceId)
    if ($deviceIds.Count -eq 0) {
        Write-Warning "No matching paired devices found in $kdeRoot"
        continue
    }

    foreach ($id in $deviceIds) {
        $configPath = Join-Path $kdeRoot "$id\kdeconnect_runcommand\config"
        $existingMap = Read-KdeRunCommandConfig -ConfigPath $configPath

        $matchedKey = $null
        foreach ($k in $existingMap.Keys) {
            if ($existingMap[$k].Name -ieq $Name) {
                $matchedKey = $k
                break
            }
        }

        if ($matchedKey) {
            $existingMap[$matchedKey] = @{
                Name    = $Name
                Command = $newCommand
            }
            $action = "Updated existing"
        } else {
            $newKey = Get-KdeDeterministicKey -Seed "jarvis-link-$Name"
            $existingMap[$newKey] = @{
                Name    = $Name
                Command = $newCommand
            }
            $action = "Appended"
        }

        Write-KdeRunCommandConfig -ConfigPath $configPath -CommandMap $existingMap
        Write-Output "$action button '$Name' ($Browser -> $Url). Total buttons ($($existingMap.Count)) written to: $configPath"
        $updatedCount++
    }
}

if ($updatedCount -eq 0) {
    throw "No paired device Run Command configs were updated."
}

Start-KdeConnectApp -PreferredExePath $preferredExe
Write-Output "Done! KDE Connect restarted with '$Name' added."
