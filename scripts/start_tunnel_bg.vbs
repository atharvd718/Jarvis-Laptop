' Silently launches a permanent Cloudflare named tunnel ("jarvis-laptop") with no console window.
'
' Quick tunnel fallback (if you haven't set up a permanent named tunnel yet):
'   Replace the cmd line below with:
'     cmd = """" & cfExe & """ tunnel --url http://127.0.0.1:5000"
'   Note: quick tunnel URLs (*.trycloudflare.com) change on every restart, so a named
'   tunnel (configured per CLOUDFLARE_SETUP.md) is recommended for silent auto-start.
Option Explicit

Dim fso, shell, cfExe, candidates, i, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

candidates = Array( _
    "C:\Program Files (x86)\cloudflared\cloudflared.exe", _
    "C:\Program Files\cloudflared\cloudflared.exe" _
)

cfExe = "cloudflared.exe"
For i = 0 To UBound(candidates)
    If fso.FileExists(candidates(i)) Then
        cfExe = candidates(i)
        Exit For
    End If
Next

cmd = """" & cfExe & """ tunnel run jarvis-laptop"
' Window style 0 = hidden, False = do not wait for exit
shell.Run cmd, 0, False
