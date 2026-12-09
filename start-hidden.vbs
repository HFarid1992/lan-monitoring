' NetWatch - start hidden: tray icon next to the clock + the app, no console window.
' Right-click the tray icon for: open / restart / exit.
Option Explicit
Dim fso, sh, base, ps1, pyw, app, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
base = fso.GetParentFolderName(WScript.ScriptFullName)
ps1 = base & "\tray.ps1"
pyw = base & "\python\pythonw.exe"
app = base & "\app.py"
If Not fso.FileExists(app) Then
  MsgBox "app.py is missing next to start-hidden.vbs. Extract the whole ZIP again.", 16, "NetWatch"
  WScript.Quit 1
End If
If fso.FileExists(ps1) Then
  cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & ps1 & """"
  sh.Run cmd, 0, False
ElseIf fso.FileExists(pyw) Then
  sh.CurrentDirectory = base
  sh.Run """" & pyw & """ """ & app & """ --no-browser", 0, False
Else
  MsgBox "python\pythonw.exe is missing. Extract the whole ZIP into a folder first.", 16, "NetWatch"
  WScript.Quit 1
End If
