Option Explicit
' Launcher PhoneCast tanpa jendela terminal.
' Klik dua kali file ini untuk membuka aplikasi seperti aplikasi desktop biasa.
Dim fso, shell, baseDir, pythonw, runBat
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = baseDir & "\.venv\Scripts\pythonw.exe"

If Not fso.FileExists(pythonw) Then
    ' Pertama kali: jalankan setup (venv + dependensi) lewat run.bat.
    runBat = baseDir & "\run.bat"
    shell.Run """" & runBat & """", 1, True
    WScript.Quit 0
End If

shell.CurrentDirectory = baseDir
shell.Run """" & pythonw & """ -m phonecast", 0, False
