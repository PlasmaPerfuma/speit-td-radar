' TD Radar hidden task launcher.
' Resolves the repo/install folder, pins data to that folder's data directory,
' and starts the poll without a console window.
'
' Launch through cmd.exe instead of ShellExecute-ing tdradar.exe directly.
' WScript.Shell.Run on the exe goes through Explorer's file-association path
' and triggers the "Open File - Security Warning" dialog; cmd.exe is trusted
' and starts the child with CreateProcess, so no warning appears.
'
' Every launch is written to data\logs\task_launch.log together with the exit
' code, and the exit code is propagated via WScript.Quit.  Without that,
' Task Scheduler reports LastTaskResult=0 even when the poll never started,
' which is exactly how a missing TD went unnoticed.
'
' For a cheap smoke test set TD_RADAR_TASK_ARGS=doctor before running this
' script directly; the scheduled task never sets it.
Option Explicit
Dim fso, sh, base, exe, data, cmd, q, args, code

Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

base = fso.GetParentFolderName(WScript.ScriptFullName)
exe = base & "\dist\tdradar\tdradar.exe"
If Not fso.FileExists(exe) Then exe = base & "\tdradar.exe"

data = base & "\data"
If Not fso.FolderExists(data) Then fso.CreateFolder data
If Not fso.FolderExists(data & "\logs") Then fso.CreateFolder data & "\logs"

args = "canvas poll --once --download --process"
If Len(sh.Environment("PROCESS")("TD_RADAR_TASK_ARGS")) > 0 Then
    args = sh.Environment("PROCESS")("TD_RADAR_TASK_ARGS")
End If

sh.Environment("PROCESS")("TD_RADAR_DATA") = data

q = Chr(34)
' Run the child from a temporary .cmd file instead of a hand-quoted
' "cmd.exe /c" line.  Putting the redirect inside a script file avoids
' cmd.exe's quote-stripping rules entirely, and it captures the poll's own
' stdout/stderr into data\logs\poll_last.log.  A silent exit=1 with no
' traceback is how a missing TD went unnoticed for days; every run now
' leaves the child's last words on disk.
Dim tmpCmd, fh, logFile
tmpCmd = sh.ExpandEnvironmentStrings("%TEMP%") & "\tdradar_poll.cmd"
logFile = data & "\logs\poll_last.log"

Set fh = fso.CreateTextFile(tmpCmd, True)
fh.WriteLine "@echo off"
fh.WriteLine "cd /d " & q & base & q
fh.WriteLine "echo ==== %DATE% %TIME% ==== >> " & q & logFile & q
fh.WriteLine q & exe & q & " " & args & " >> " & q & logFile & q & " 2>&1"
fh.WriteLine "exit /b %ERRORLEVEL%"
fh.Close

cmd = "cmd.exe /c " & q & tmpCmd & q

LogLine "launch exe=" & exe & " args=" & args & " log=" & logFile
code = sh.Run(cmd, 0, True)
LogLine "exit=" & code

WScript.Quit code

Sub LogLine(text)
    On Error Resume Next
    Dim stamp, f
    stamp = Year(Now) & "-" & Right("0" & Month(Now), 2) & "-" & Right("0" & Day(Now), 2) & " " & _
            Right("0" & Hour(Now), 2) & ":" & Right("0" & Minute(Now), 2) & ":" & Right("0" & Second(Now), 2)
    Set f = fso.OpenTextFile(data & "\logs\task_launch.log", 8, True)
    f.WriteLine "[" & stamp & "] " & text
    f.Close
End Sub
