Set-StrictMode -Version Latest

function Get-KdeConnectRoots {
    $roots = New-Object System.Collections.Generic.List[string]

    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "kdeconnect"),
        "C:\Users\Atharv\AppData\Local\kdeconnect"
    )
    foreach ($path in $candidates) {
        if ($path -and (Test-Path $path) -and (-not $roots.Contains($path))) {
            $roots.Add($path)
        }
    }

    $pkgRoots = @(
        (Join-Path $env:LOCALAPPDATA "Packages"),
        "C:\Users\Atharv\AppData\Local\Packages"
    ) | Select-Object -Unique

    foreach ($pkgBase in $pkgRoots) {
        if (-not (Test-Path $pkgBase)) { continue }
        $pkgs = Get-ChildItem $pkgBase -Filter "KDEe.V.KDEConnect_*" -ErrorAction SilentlyContinue
        foreach ($pkg in $pkgs) {
            $msixRoot = Join-Path $pkg.FullName "LocalCache\Local\kdeconnect"
            if ((Test-Path $msixRoot) -and (-not $roots.Contains($msixRoot))) {
                $roots.Add($msixRoot)
            }
        }
    }

    return $roots.ToArray()
}

function Get-KdePairedDeviceIds {
    param(
        [Parameter(Mandatory = $true)][string]$KdeRoot,
        [string]$DeviceName = "",
        [string]$DeviceId = ""
    )

    if ($DeviceId) {
        return @($DeviceId)
    }

    $trustedFile = Join-Path $KdeRoot "trusted_devices"
    if (-not (Test-Path $trustedFile)) {
        return @()
    }

    $devices = @()
    $currentId = ""
    $currentName = ""

    foreach ($line in Get-Content $trustedFile) {
        if ($line -match '^\[([^\]]+)\]$') {
            if ($currentId) {
                $devices += [pscustomobject]@{ Id = $currentId; Name = $currentName }
            }
            $currentId = $matches[1].Trim()
            $currentName = ""
        } elseif ($currentId -and $line -match '^name=(.+)$') {
            $currentName = $matches[1].Trim()
        }
    }
    if ($currentId) {
        $devices += [pscustomobject]@{ Id = $currentId; Name = $currentName }
    }

    if ($DeviceName) {
        $matched = $devices | Where-Object { $_.Name -like "*$DeviceName*" }
        if ($matched) {
            return @($matched | ForEach-Object { $_.Id })
        }
        return @()
    }

    return @($devices | ForEach-Object { $_.Id })
}

function ConvertTo-KdeJsonString {
    param([Parameter(Mandatory = $true)][string]$Value)
    return $Value.Replace('\', '\\').Replace('"', '\"').Replace("`r", '\r').Replace("`n", '\n').Replace("`t", '\t')
}

function Get-KdeDeterministicKey {
    param([Parameter(Mandatory = $true)][string]$Seed)
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($Seed)
    $hash = [System.Security.Cryptography.MD5]::Create().ComputeHash($bytes)
    $guid = [Guid]::new($hash).ToString("D")
    return $guid.Replace('-', '_')
}

function Read-KdeRunCommandConfig {
    param([Parameter(Mandatory = $true)][string]$ConfigPath)

    $ordered = [ordered]@{}
    if (-not (Test-Path $ConfigPath)) {
        return $ordered
    }

    $rawText = Get-Content -Path $ConfigPath -Raw -Encoding UTF8
    if (-not $rawText) {
        return $ordered
    }

    if ($rawText -notmatch '(?m)^commands=(.+)$') {
        return $ordered
    }

    $val = $matches[1].Trim()
    if ($val.StartsWith('"') -and $val.EndsWith('"') -and $val.Length -ge 2) {
        $val = $val.Substring(1, $val.Length - 2)
        $val = [regex]::Replace($val, '\\([\\"])', '$1')
    }

    if ($val -match '^@ByteArray\((.*)\)$') {
        $jsonText = $matches[1]
        if ([string]::IsNullOrWhiteSpace($jsonText)) {
            return $ordered
        }
        $parsed = $jsonText | ConvertFrom-Json
        foreach ($prop in $parsed.PSObject.Properties) {
            $ordered[$prop.Name] = @{
                Name    = [string]$prop.Value.name
                Command = [string]$prop.Value.command
            }
        }
    }

    return $ordered
}

function Write-KdeRunCommandConfig {
    param(
        [Parameter(Mandatory = $true)][string]$ConfigPath,
        [Parameter(Mandatory = $true)][System.Collections.Specialized.OrderedDictionary]$CommandMap
    )

    $entries = @()
    foreach ($key in $CommandMap.Keys) {
        $item = $CommandMap[$key]
        $cmdJson = ConvertTo-KdeJsonString $item.Command
        $nameJson = ConvertTo-KdeJsonString $item.Name
        $entries += "`"$key`":{`"command`":`"$cmdJson`",`"name`":`"$nameJson`"}"
    }

    $rawJson = "{" + ($entries -join ",") + "}"
    $iniEscaped = $rawJson.Replace('\', '\\').Replace('"', '\"')
    $iniContent = "[General]`ncommands=`"@ByteArray($iniEscaped)`"`n"

    $configDir = Split-Path -Parent $ConfigPath
    New-Item -ItemType Directory -Path $configDir -Force | Out-Null
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($ConfigPath, $iniContent, $utf8NoBom)
}

function Stop-KdeConnectProcesses {
    $kdcAppProc = Get-Process -Name "kdeconnect-app" -ErrorAction SilentlyContinue | Select-Object -First 1
    $kdcExePath = if ($kdcAppProc -and $kdcAppProc.Path) { $kdcAppProc.Path } else { "" }

    Write-Output "Stopping kdeconnect-app.exe and kdeconnectd..."
    Get-Process -Name "kdeconnect-app", "kdeconnect-indicator", "kdeconnectd" -ErrorAction SilentlyContinue |
        Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 800

    return $kdcExePath
}

function Start-KdeConnectApp {
    param([string]$PreferredExePath = "")

    $classicCandidates = @(
        $PreferredExePath,
        "C:\Program Files\KDE Connect\bin\kdeconnect-app.exe",
        (Join-Path $env:LOCALAPPDATA "Programs\KDE Connect\bin\kdeconnect-app.exe")
    ) | Where-Object { $_ -and (Test-Path $_) }

    $startApp = Get-StartApps -ErrorAction SilentlyContinue |
        Where-Object { $_.AppID -like "KDEe.V.KDEConnect_*" } |
        Select-Object -First 1

    if ($classicCandidates) {
        $exe = $classicCandidates | Select-Object -First 1
        Write-Output "Restarting KDE Connect: $exe"
        Start-Process $exe
    } elseif ($startApp) {
        Write-Output "Restarting KDE Connect (MSIX): $($startApp.AppID)"
        Start-Process "explorer.exe" -ArgumentList "shell:AppsFolder\$($startApp.AppID)"
    } else {
        $cmd = Get-Command "kdeconnect-app.exe" -ErrorAction SilentlyContinue
        if ($cmd) {
            Write-Output "Restarting KDE Connect: $($cmd.Source)"
            Start-Process $cmd.Source
        } else {
            Write-Warning "Please reopen KDE Connect manually to load the updated commands."
        }
    }
}
