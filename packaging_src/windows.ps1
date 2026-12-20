$ErrorActionPreference = 'Stop'
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:GITHUB_ACTIONS -ne 'true') {throw 'Requires a disposable GitHub runner'}
$asioLink = Join-Path ([Environment]::GetFolderPath('Programs')) 'Field (ASIO).lnk'
if (Test-Path $asioLink) {throw 'Existing ASIO shortcut'}
$path = "$env:LOCALAPPDATA\Programs\Field"
$link = Join-Path ([Environment]::GetFolderPath('Programs')) 'Field.lnk'
if ((Test-Path $path) -or (Test-Path $link)) {throw 'Existing installation'}
dotnet tool install wix --version 5.0.2 --tool-path .build-tools
if ($LASTEXITCODE) {throw 'WiX install'}
function Build-Msi($Ver,$File) {
    Write-Host "Building version $Ver"
    .\.build-tools\wix.exe build -arch x64 -d "Version=$Ver" -d "Payload=$pwd\dist\Field" -o $File packaging_src/installer.wxs
    if ($LASTEXITCODE -or (Get-Item $File).Length -lt 10MB) {throw "WiX build failed or empty installer"}
}
function Run-Installer($Action,$File) {
    Write-Host "Windows Installer $Action $File"
    $process = Start-Process msiexec.exe -ArgumentList @($Action,"`"$File`"",'/qn','/norestart','/l*v','installer.log') -PassThru -Wait
    if ($process.ExitCode) {Select-String 'Return value 3' -Path installer.log -Context 10; throw "MSI $($process.ExitCode)"}
}
function Test-Launch {
    $item = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
    if ($item.TargetPath -ne "$path\Field.exe") {throw 'Start menu target'}
    if ($item.IconLocation -notin @('', ',0', "$path\Field.exe,0")) {throw "Unexpected shortcut icon $($item.IconLocation)"}
    python packaging_src/check_windows_icon.py $item.TargetPath
    if ($LASTEXITCODE) {throw 'Incorrect executable icon'}
    Write-Host "Testing shortcut target $($item.TargetPath)"
    if (Test-Path Field-live.png) {Move-Item Field-live.png prior-live.png}
    $p = Start-Process $item.TargetPath -ArgumentList '--smoke --spectrogram --require-driver --require-updater' -PassThru
    if (!$p.WaitForExit(90000)) {
        Add-Type -AssemblyName UIAutomationClient
        $window = [System.Windows.Automation.AutomationElement]::FromHandle($p.MainWindowHandle)
        $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition) | ForEach-Object {$_.Current.Name}
        throw 'Installed app timeout'
    }
    if ($p.ExitCode -or !(Test-Path Field-live.png)) {throw 'Installed smoke failed'}
}
$msi="$pwd\out\Field-x64.msi"
Build-Msi '0.1.0' "$pwd\prior.msi"
Build-Msi $env:VERSION $msi
Run-Installer /i "$pwd\prior.msi"
Test-Launch
Run-Installer /i $msi
if ((Get-ItemProperty 'HKCU:\Software\Field\Installer').Version -ne $env:VERSION) {throw 'Upgrade failed'}
Test-Launch
$asio = (New-Object -ComObject WScript.Shell).CreateShortcut($asioLink)
if ($asio.TargetPath -ne "$path\Field.exe" -or $asio.Arguments -ne '--asio') {throw 'ASIO shortcut'}
$dll = "$path\_internal\_sounddevice_data\portaudio-binaries\libportaudio64bit-asio.dll"
if ((Get-FileHash $dll).Hash -ne (Get-FileHash 'build/libportaudio64bit-asio.dll').Hash) {throw 'ASIO DLL mismatch'}
Move-Item Field-live.png standard-live.png
$p = Start-Process $asio.TargetPath -ArgumentList "$($asio.Arguments) --smoke --require-driver --require-updater" -PassThru
if (!$p.WaitForExit(90000) -or $p.ExitCode -or !(Test-Path Field-live.png)) {throw 'Installed ASIO host smoke failed'}
Write-Host 'Verified installed Field (ASIO) shortcut target and ASIO host discovery'
if ((Get-FileHash "$path\_internal\compliance\Field-source.zip").Hash -ne (Get-FileHash 'out/Field-source.zip').Hash) {throw 'Source mismatch'}
foreach ($file in 'LICENSE','NOTICE.md','legal/Steinberg.txt','legal/PortAudio.txt','legal/README.md','legal/LGPL-3.txt','legal/Qt-notices.txt','legal/Apache-2.0.txt','legal/MPL-2.0.txt','legal/PSF-3.7.0.txt') {
    if ((Get-FileHash "$path\_internal\compliance\$file").Hash -ne (Get-FileHash $file).Hash) {throw "Notice mismatch: $file"}
}
Run-Installer /x $msi
if (Test-Path $asioLink) {throw 'ASIO shortcut left after uninstall'}
if ((Test-Path $link) -or (Test-Path "$path\Field.exe")) {throw 'Uninstall failed'}
