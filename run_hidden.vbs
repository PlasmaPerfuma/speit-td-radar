' TD Radar hidden task launcher.
' Resolves the repo/install folder, pins data to that folder's data directory,
' and starts the poll without a console window.
'
' Launch through cmd.exe instead of ShellExecute-ing tdradar.exe directly.
' WScript.Shell.Run on the exe goes through Explorer's file-association path
' and triggers the "Open File - Security Warning" dialog; cmd.exe is trusted
' and starts the child with CreateProcess, so no warning appears.
Option Explicit
Dim fso, sh, base, exe, data, cmd, q
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

base = fso.GetParentFolderName(WScript.ScriptFullName)
exe = base & "\dist\tdradar\tdradar.exe"
If Not fso.FileExists(exe) Then exe = base & "\tdradar.exe"

data = base & "\data"
If Not fso.FolderExists(data) Then fso.CreateFolder data

sh.Environment("PROCESS")("TD_RADAR_DATA") = data
q = Chr(34)
cmd = q & "cmd.exe" & q & " /c " & q & q & exe & q & " canvas poll --once --download --process" & q
sh.Run cmd, 0, False
