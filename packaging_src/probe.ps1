$ErrorActionPreference='Stop'
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Hosted only' }
New-Item -ItemType Directory 'dist\Field' | Out-Null
Copy-Item "$env:windir\System32\notepad.exe" 'dist\Field\Field.exe'
$src=(Get-Content packaging_src/windows.ps1 -Raw).Split('function Test-Launch')[0].Replace('-lt 10MB','-lt 1KB').Replace('AddSeconds(120)','AddSeconds(25)')
. ([scriptblock]::Create($src))
Build-Msi 13.26.56687 "$pwd\prior.msi"
Build-Msi 13.27.8600 "$pwd\current.msi"
Run-Installer /i "$pwd\prior.msi" -Interactive
if (Test-Path $desktop) {throw 'unchecked shortcut'}
Run-Installer /i "$pwd\current.msi" -Interactive -OptIn
if (!(Test-Path $desktop)) {throw 'missing desktop link'}
Run-Installer /x "$pwd\current.msi"
if (Test-Path $desktop) {throw 'desktop link remains'}
Run-Installer /i "$pwd\prior.msi" -Interactive -OptIn
Run-Installer /i "$pwd\current.msi"
if (!(Test-Path $desktop)) {throw 'upgrade lost desktop link'}
Run-Installer /x "$pwd\current.msi"
if (Test-Path $desktop) {throw 'upgrade uninstall failed'}
