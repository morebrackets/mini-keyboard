Set WshShell = CreateObject("WScript.Shell")
' Get directory of the current script
ScriptPath = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
' Run listener.py silently (0 hiding window, False returning immediately)
WshShell.Run "python """ & ScriptPath & "\listener.py""", 0, False
