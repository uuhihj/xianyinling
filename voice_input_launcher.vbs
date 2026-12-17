Option Explicit
Dim ws, fs, exe, checking, code
Set ws = CreateObject("Wscript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
ws.CurrentDirectory = fs.GetParentFolderName(WScript.ScriptFullName)
exe = ".venv\Scripts\pythonw.exe"
checking = False
If WScript.Arguments.Count > 0 Then checking = (WScript.Arguments(0) = "--check")
If Not (fs.FileExists(".venv\voice-ready") And fs.FileExists(exe) And fs.FileExists("voice_input_start.py")) Then
    If checking Then
        WScript.Echo "Run install.bat first."
    Else
        ws.Run "cmd.exe /d /c voice_input_launcher.bat", 1, False
    End If
    WScript.Quit 1
End If
If checking Then
    WScript.Echo exe
    WScript.Quit 0
End If
code = ws.Run(Chr(34) & exe & Chr(34) & " -E -B -X utf8 voice_input_start.py --quiet", 0, True)
If code <> 0 Then ws.Run "cmd.exe /d /c voice_input_launcher.bat", 1, False
