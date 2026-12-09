' NetWatch - create a shortcut in the user's Startup folder (runs hidden, no browser).
Option Explicit
Dim fso, sh, base, startup, lnk
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
base = fso.GetParentFolderName(WScript.ScriptFullName)
startup = sh.SpecialFolders("Startup")
Set lnk = sh.CreateShortcut(startup & "\NetWatch.lnk")
lnk.TargetPath = sh.ExpandEnvironmentStrings("%WINDIR%") & "\System32\wscript.exe"
lnk.Arguments = """" & base & "\start-hidden.vbs""
lnk.WorkingDirectory = base
lnk.WindowStyle = 7
lnk.Description = "NetWatch"
lnk.Save
MsgBox "Done. NetWatch will start with Windows, hidden, without opening the browser." & vbCrLf & _
       "To undo: run startup-disable.bat", 64, "NetWatch"
