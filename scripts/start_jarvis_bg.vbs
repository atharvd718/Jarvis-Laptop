' Silently launches Jarvis phone_server.py with no visible console window.
Option Explicit

Dim fso, shell, scriptsDir, repoDir, pythonExe, serverScript, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptsDir = fso.GetParentFolderName(WScript.ScriptFullName)
repoDir = fso.GetParentFolderName(scriptsDir)
pythonExe = fso.BuildPath(repoDir, ".venv\Scripts\python.exe")
serverScript = fso.BuildPath(repoDir, "phone_server.py")

If Not fso.FileExists(pythonExe) Then
    WScript.Quit 1
End If

shell.CurrentDirectory = repoDir
cmd = """" & pythonExe & """ """ & serverScript & """"
' Window style 0 = hidden, False = do not wait for exit
shell.Run cmd, 0, False
