$ErrorActionPreference='Stop'
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Hosted only' }
New-Item -ItemType Directory 'dist\Field' | Out-Null
Copy-Item "$env:windir\System32\notepad.exe" 'dist\Field\Field.exe'
$src=(Get-Content packaging_src/windows.ps1 -Raw).Split('function Test-Launch')[0].Replace('-lt 10MB','-lt 1KB')
. ([scriptblock]::Create($src))
Build-Msi 13.26.56687 "$pwd\prior.msi"
Build-Msi 13.27.8600 "$pwd\current.msi"
Run-Installer /i "$pwd\prior.msi" -Interactive
Run-Installer /i "$pwd\current.msi" -Interactive
Run-Installer /x "$pwd\current.msi"
