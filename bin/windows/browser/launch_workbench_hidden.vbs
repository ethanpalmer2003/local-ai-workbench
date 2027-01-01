'Run launch_workbench.bat without a console window.
Set shell = CreateObject("WScript.Shell")
args = ""
For index = 1 To WScript.Arguments.Count - 1
  args = args & " " & Chr(34) & Replace(WScript.Arguments(index), Chr(34), Chr(34) & Chr(34)) & Chr(34)
Next
command = "cmd.exe /c set " & Chr(34) & "WORKBENCH_HIDDEN_PARENT=1" & Chr(34) & " && call " & Chr(34) & WScript.Arguments(0) & Chr(34) & args
shell.Run command, 0, False
