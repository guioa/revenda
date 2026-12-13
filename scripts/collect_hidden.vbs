' Executa a coleta do Revenda Radar sem console e desacoplada da sessão.
' O Task Scheduler chama este script via wscript.exe; ele inicia o PowerShell
' escondido e retorna na hora, então a coleta não morre quando um terminal
' (ou o opencode) fecha.
'
' Uso: wscript.exe collect_hidden.vbs [limite]
Dim fso, root, limit, cmd

Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))

limit = "4"
If WScript.Arguments.Count > 0 Then
    limit = WScript.Arguments(0)
End If

cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & _
      root & "\scripts\collect.ps1"" -Limit " & limit

CreateObject("WScript.Shell").Run cmd, 0, False
