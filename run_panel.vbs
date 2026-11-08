' TD Radar silent panel launcher.
' Starts the control panel without a console window and without going
' through Explorer's executable launch path (which triggers SmartScreen
' for unsigned builds).
Option Explicit
Dim fso, sh, base, exe, data, cmd, localAppData
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

base = fso.GetParentFolderName(WScript.ScriptFullName)

exe = base & "\dist\tdradar\tdradar.exe"
If Not fso.FileExists(exe) Then
    localAppData = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%")
    exe = localAppData & "\Programs\TD Radar\tdradar.exe"
End If

If Not fso.FileExists(exe) Then
    MsgBox "TD Radar was not found." & vbCrLf & _
           "Expected dist\tdradar\tdradar.exe or an installed TD Radar.", _
           16, "TD Radar"
    WScript.Quit 1
End If

' Repo checkout: keep data next to the source. Installed app: let the
' frozen build use %APPDATA%\TD Radar.
data = base & "\data"
If fso.FolderExists(data) Then
    sh.Environment("PROCESS")("TD_RADAR_DATA") = data
End If

' Go through cmd.exe so Explorer's "Open File - Security Warning" is not
' triggered for the directly-launched exe.
Dim q
q = Chr(34)
cmd = q & "cmd.exe" & q & " /c " & q & q & exe & q & " panel --hide-console" & q
sh.Run cmd, 0, False
