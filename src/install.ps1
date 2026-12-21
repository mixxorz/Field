# SPDX-License-Identifier: GPL-3.0-or-later

$ErrorActionPreference='Stop'
try {
    Wait-Process -Id $env:FIELD_PID -Timeout 120 -ErrorAction SilentlyContinue
    if (Get-Process -Id $env:FIELD_PID -ErrorAction SilentlyContinue) { throw 'Field still running' }
    if ((Get-FileHash -LiteralPath $env:FIELD_PACKAGE).Hash -ne $env:FIELD_HASH) {throw 'Package changed'}
    $p=Start-Process "$env:SystemRoot\System32\msiexec.exe" -ArgumentList @('/i',('"' + $env:FIELD_PACKAGE + '"'),'/passive','/norestart') -Wait -PassThru
    if ($p.ExitCode -ne 0) {throw "Windows Installer returned $($p.ExitCode)"}
    Start-Process -FilePath $env:FIELD_EXE
} catch {
    Add-Type -AssemblyName PresentationFramework
    [Windows.MessageBox]::Show("Update failed. Reopen Field and retry. $_")
    exit 1
}
