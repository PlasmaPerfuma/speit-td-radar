' TP Radar hidden daily launcher.
' Mirrors run_hidden.vbs: start through cmd.exe, never ShellExecute the exe
' directly, and keep the console hidden.
'
' The child is started from a temporary .cmd file so the redirect lives
' inside a script body instead of a hand-quoted "cmd /c" line -- the old
' ""<exe>" tp-scan" form failed instantly under Task Scheduler and, because
' the exit code was never propagated, the task still reported success while
' no scan ran.  Both the child's output (data\logs\tp_last.log) and its
' exit code now survive, so a missing TP cannot pass unnoticed again.
Option Explicit
Dim fso, sh, base, exe, data, cmd, q, localAppData
Dim tmpCmd, fh, logFile, code, args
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
If Not fso.FolderExists(data) Then fso.CreateFolder data
If Not fso.FolderExists(data & "\logs") Then fso.CreateFolder data & "\logs"
sh.Environment("PROCESS")("TD_RADAR_DATA") = data

' Same escape hatch as run_hidden.vbs: TD_RADAR_TASK_ARGS overrides the
' default command, so the launcher can be exercised without a full scan.
args = sh.Environment("PROCESS")("TD_RADAR_TASK_ARGS")
If args = "" Then args = "tp-scan"

q = Chr(34)
logFile = data & "\logs\tp_last.log"
tmpCmd = sh.ExpandEnvironmentStrings("%TEMP%") & "\tdradar_tp_scan.cmd"

Set fh = fso.CreateTextFile(tmpCmd, True)
fh.WriteLine "@echo off"
fh.WriteLine "cd /d " & q & base & q
fh.WriteLine "echo ==== %DATE% %TIME% ==== >> " & q & logFile & q
fh.WriteLine q & exe & q & " " & args & " >> " & q & logFile & q & " 2>&1"
fh.WriteLine "exit /b %ERRORLEVEL%"
fh.Close

cmd = "cmd.exe /c " & q & tmpCmd & q
' Keep wscript alive so Task Scheduler cannot start an overlapping scan,
' and propagate the real exit code to LastTaskResult.
code = sh.Run(cmd, 0, True)
WScript.Quit code
