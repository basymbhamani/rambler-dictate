Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
pyw = scriptDir & "\.venv\Scripts\pythonw.exe"
app = scriptDir & "\app.py"
cmd = """" & pyw & """ """ & app & """"
sh.Run cmd, 0, False
