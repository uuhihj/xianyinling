Option Explicit
Dim ws, fs, exe
Set ws = CreateObject("Wscript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
ws.CurrentDirectory = fs.GetParentFolderName(WScript.ScriptFullName)
exe = "pythonw.exe"
If fs.FileExists(".venv\voice-ready") And fs.FileExists(".venv\Scripts\pythonw.exe") Then exe = ".venv\Scripts\pythonw.exe"
If WScript.Arguments.Count > 0 Then
    If WScript.Arguments(0) = "--check" Then
        WScript.Echo exe
        WScript.Quit 0
    End If
End If
ws.Run Chr(34) & exe & Chr(34) & " -E -B voice_input.py", 0, False
