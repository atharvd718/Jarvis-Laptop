<#
.SYNOPSIS
    Installs Windows Startup shortcuts so Jarvis-Laptop starts silently at login.
.PARAMETER IncludeTunnel
    Also install a Startup shortcut for start_tunnel_bg.vbs (for permanent named tunnels).
#>
param(
    [switch]$IncludeTunnel
)

$ErrorActionPreference = "Stop"

$scriptsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$startupDir = [Environment]::GetFolderPath("Startup")
$wsh = New-Object -ComObject WScript.Shell

function New-StartupShortcut {
    param(
        [string]$ShortcutName,
        [string]$TargetVbs,
        [string]$Description
    )
    $lnkPath = Join-Path $startupDir $ShortcutName
    $shortcut = $wsh.CreateShortcut($lnkPath)
    $shortcut.TargetPath = "wscript.exe"
    $shortcut.Arguments = "`"$TargetVbs`""
    $shortcut.WorkingDirectory = (Split-Path -Parent $scriptsDir)
    $shortcut.Description = $Description
    $shortcut.Save()
    Write-Output "Created startup shortcut: $lnkPath"
}

$serverVbs = Join-Path $scriptsDir "start_jarvis_bg.vbs"
if (-not (Test-Path $serverVbs)) {
    throw "Missing $serverVbs"
}
New-StartupShortcut `
    -ShortcutName "JarvisLaptopServer.lnk" `
    -TargetVbs $serverVbs `
    -Description "Silently starts Jarvis phone_server.py on login"

if ($IncludeTunnel) {
    $tunnelVbs = Join-Path $scriptsDir "start_tunnel_bg.vbs"
    if (-not (Test-Path $tunnelVbs)) {
        throw "Missing $tunnelVbs"
    }
    New-StartupShortcut `
        -ShortcutName "JarvisCloudflareTunnel.lnk" `
        -TargetVbs $tunnelVbs `
        -Description "Silently starts Cloudflare named tunnel jarvis-laptop on login"
} else {
    Write-Output ""
    Write-Output "Tip: Once your permanent named tunnel 'jarvis-laptop' is set up (see CLOUDFLARE_SETUP.md),"
    Write-Output "re-run with -IncludeTunnel to auto-start Cloudflare Tunnel too:"
    Write-Output "  .\scripts\install_autostart.ps1 -IncludeTunnel"
}
