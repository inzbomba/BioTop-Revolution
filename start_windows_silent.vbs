Set WshShell = CreateObject("WScript.Shell")
Set Fso = CreateObject("Scripting.FileSystemObject")
ScriptDir = Fso.GetParentFolderName(WScript.ScriptFullName)
StartBat = Fso.BuildPath(ScriptDir, "start_windows.bat")
WshShell.CurrentDirectory = ScriptDir
WshShell.Environment("PROCESS")("BIOTOP_NO_PAUSE") = "1"
WshShell.Run """" & StartBat & """", 0, False
