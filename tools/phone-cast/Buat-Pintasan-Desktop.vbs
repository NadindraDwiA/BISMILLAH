Option Explicit
' Membuat pintasan "PhoneCast" di Desktop yang menjalankan PhoneCast.vbs
' tanpa jendela terminal.
Dim fso, shell, baseDir, vbsPath, pythonw, desktopPath, shortcutPath
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
vbsPath = baseDir & "\PhoneCast.vbs"
pythonw = baseDir & "\.venv\Scripts\pythonw.exe"
desktopPath = shell.SpecialFolders("Desktop")
shortcutPath = desktopPath & "\PhoneCast.lnk"

Dim link
Set link = shell.CreateShortcut(shortcutPath)
link.TargetPath = "wscript.exe"
link.Arguments = """" & vbsPath & """"
link.WorkingDirectory = baseDir
link.Description = "PhoneCast"
If fso.FileExists(pythonw) Then
    link.IconLocation = pythonw & ",0"
End If
link.Save

MsgBox "Pintasan PhoneCast sudah dibuat di Desktop." & vbCrLf & _
       "Klik dua kali ikon PhoneCast untuk membuka aplikasi.", _
       vbInformation, "PhoneCast"
