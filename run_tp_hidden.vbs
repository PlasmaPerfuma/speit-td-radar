' TP Radar hidden daily launcher.
' Mirrors run_hidden.vbs: start through cmd.exe, never ShellExecute the exe
' directly, and keep the console hidden.
Option Explicit
Dim fso, sh, base, exe, data, cmd, q, localAppData
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

base = fso.GetParentFolderName(WScript.ScriptFullName)
exe = base & "\dist\tdradar\tdradar.exe"
If Not fso.FileExists(exe) Then
    localAppData = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%")
    exe = localAppData & "\Programs\TD Radar\tdradar.exe"
End If
If Not fso.FileExists(exe) Then WScript.Quit 1

' Development checkout keeps data next to the source; installed app lets
' paths.py choose %APPDATA%\TD Radar.
data = base & "\data"
If fso.FolderExists(data) Then sh.Environment("PROCESS")("TD_RADAR_DATA") = data

q = Chr(34)
cmd = q & "cmd.exe" & q & " /c " & q & q & exe & q & " tp-scan" & q
sh.Run cmd, 0, False
