' NetWatch - remove the Startup shortcut.
Option Explicit
Dim fso, sh, startup, path
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
startup = sh.SpecialFolders("Startup")
path = startup & "\NetWatch.lnk"
If fso.FileExists(path) Then
  fso.DeleteFile path, True
  MsgBox "Removed. NetWatch will not start with Windows any more.", 64, "NetWatch"
Else
  MsgBox "There was no NetWatch shortcut in Startup.", 64, "NetWatch"
End If
