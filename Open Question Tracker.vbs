Option Explicit

Dim shell, fso, projectDir, pythonPath, appCommand
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
projectDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonPath = fso.BuildPath(projectDir, ".venv\Scripts\pythonw.exe")

If Not fso.FileExists(pythonPath) Then
    MsgBox "Question Tracker could not find its Python environment. Set up the project environment, then try again.", vbExclamation, "Question Tracker"
    WScript.Quit 1
End If

shell.CurrentDirectory = projectDir
shell.Environment("Process")("PYTHONPATH") = fso.BuildPath(projectDir, "src")
appCommand = Chr(34) & pythonPath & Chr(34) & " -m question_tracker"
shell.Run appCommand, 0, False
