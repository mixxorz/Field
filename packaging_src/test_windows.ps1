# SPDX-License-Identifier: GPL-3.0-or-later
$ErrorActionPreference = 'Stop'
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:GITHUB_ACTIONS -ne 'true') {throw 'Requires a disposable GitHub runner'}
$programs = [Environment]::GetFolderPath('Programs')
$link = "$programs\Field.lnk"
$desktop = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'Field.lnk'
$root = "$env:LOCALAPPDATA\audio.field.analyzer"
$legacy = "$env:LOCALAPPDATA\Programs\Field"
$path = "$root\current"
$settings = "$env:APPDATA\Field Audio"
$session = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'room.field'
$msi = "$pwd\out\Field-x64.msi"
$setup = "$pwd\out\Field-Setup.exe"
$shell = New-Object -ComObject WScript.Shell
foreach ($file in @($root,$legacy,$settings,$session,$link,$desktop)) {
    if (Test-Path $file) {throw "Unexpected existing file $file"}
}

function Wait-For($condition, $label) {
    $until = (Get-Date).AddSeconds(90)
    while (!( & $condition )) {
        if ((Get-Date) -gt $until) {throw "Timeout: $label"}
        Start-Sleep -Milliseconds 250
    }
}
function Invoke-Setup($exe, $arguments) {
    $p = Start-Process $exe -ArgumentList $arguments -PassThru
    if (!$p.WaitForExit(120000) -or $p.ExitCode) {throw "$exe returned $($p.ExitCode)"}
}
function Invoke-Msi($action, $file) {
    Invoke-Setup msiexec.exe "$action `"$file`" /qn /norestart /l*v installer.log"
}
function Assert-Apps($count) {
    $entries = @(Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -eq 'Field' -and $_.SystemComponent -ne 1 })
    Write-Host "Installed Field entries: $($entries.Count) $($entries.PSChildName) $($entries.DisplayVersion)"
    if ($entries.Count -ne $count) {throw 'Incorrect Installed Apps count'}
    if (Test-Path "$legacy\Field.exe") {throw 'Old install remains'}
    if (Test-Path "$programs\Field (ASIO).lnk") {throw 'Old ASIO shortcut remains'}
    if (@(Get-ChildItem $programs -Recurse -Filter Field.lnk).Count -ne $count) {throw 'Start shortcut count'}
    if (!$count -and (Test-Path "$path\Field.exe")) {throw 'Uninstall failed'}
}
function Close-FirstLaunch {
    Wait-For { Get-Process Field -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -eq 'Field' } } 'First launch'
    $app = Get-Process Field | Where-Object { $_.MainWindowTitle -eq 'Field' } | Select-Object -First 1
    if ($app.Path -ne "$path\Field.exe") {throw 'Unexpected first launch target'}
    Start-Sleep -Seconds 2
    if (!$app.CloseMainWindow() -or !$app.WaitForExit(30000)) {throw 'Could not close Field'}
}
function Assert-Smoke($name) {
    Wait-For { (Test-Path "$path\Field-$name.png") -and !(Get-Process Field -ErrorAction SilentlyContinue) } "Field $name"
    Move-Item "$path\Field-$name.png" "Field-$name.png" -Force
}
function Test-Launch {
    Assert-Apps 1
    $item = $shell.CreateShortcut($link)
    Write-Host "Opening Start shortcut $link -> $($item.TargetPath)"
    if ($item.TargetPath -notin @("$path\Field.exe", "$root\Field.exe") -or !(Test-Path $item.TargetPath)) {throw 'Start target'}
    python packaging_src/check_windows_icon.py "$path\Field.exe"
    if ($LASTEXITCODE) {throw 'Incorrect executable icon'}
    Start-Process $link -ArgumentList '--smoke --spectrogram --require-driver --require-asio --require-updater'
    Assert-Smoke spectrogram
    Assert-Smoke live
}
function Remove-Setup {
    Invoke-Setup "$root\Update.exe" '--uninstall --silent'
    Wait-For { !(Test-Path "$root\Update.exe") } 'Setup cleanup'
    Assert-Apps 0
}
function Test-Data {
    $data = Get-Content "$settings\Field.json" -Raw | ConvertFrom-Json
    if ($data.'offset/fixture' -ne 120 -or $data.'profile/fixture'.offset -ne 120 -or $data.updateChannel -ne 'stable') {throw 'Settings lost'}
    foreach ($file in $files.Keys) {
        if ((Get-FileHash $file).Hash -ne $files[$file]) {throw "User file changed: $file"}
    }
}
function Remove-Legacy($tag, $digest) {
    # Exercise the documented Windows Settings uninstall, using the registered MSI.
    $old = "$pwd\build\$tag.msi"
    Invoke-WebRequest "https://github.com/mixxorz/Field/releases/download/$tag/Field-x64.msi" -OutFile $old
    if ((Get-FileHash $old).Hash -ne $digest) {throw "Unexpected $tag digest"}
    Invoke-Msi /i $old
    if (!(Test-Path "$legacy\Field.exe") -or !(Test-Path $link)) {throw "Legacy $tag missing"}
    Write-Host "Migrating published $tag"
    Invoke-Msi /x $old
    Assert-Apps 0
    Test-Data
}

# Exercise both a previous selection and a user-owned shortcut with the same name.
New-Item -ItemType Directory $settings | Out-Null
Copy-Item fixtures/legacy.ini "$settings\Field.ini"
Set-Content "$settings\Field.json" '{"updateChannel":"stable","offset/fixture":120,"profile/fixture":{"method":"Manual offset","offset":120}}' -NoNewline
Copy-Item fixtures/session.field $session
$other = $shell.CreateShortcut($desktop)
$other.TargetPath = "$env:WINDIR\System32\notepad.exe"
$other.Save()
$files = @{}
foreach ($file in @($desktop,$session,"$settings\Field.ini")) { $files[$file] = (Get-FileHash $file).Hash }

if ($env:TAG -like 'pr-*') {
    Remove-Legacy v1 8e505ec63cc1589a9e9667f06b7155912c8868b126d01830b2149108334ea366
}
# The standard interactive installer starts Field after extraction.
$first = Start-Process $setup -PassThru
if (!$first.WaitForExit(90000) -or $first.ExitCode) {throw 'Setup failed'}
Close-FirstLaunch
Test-Launch
Test-Data
$dll = "$path\FieldASIO.dll"
if ((Get-FileHash $dll).Hash -ne (Get-FileHash 'build/libportaudio64bit-asio.dll').Hash) {throw 'ASIO DLL mismatch'}
Write-Host 'Verified single Field shortcut target and isolated ASIO host discovery'
if ((Get-FileHash "$path\compliance\Field-source.zip").Hash -ne (Get-FileHash 'out/Field-source.zip').Hash) {throw 'Source mismatch'}
$licenses = Get-ChildItem legal -Filter *.txt | ForEach-Object { "legal\$($_.Name)" }
foreach ($file in (@('LICENSE','THIRD_PARTY_NOTICES.md') + $licenses)) {
    if ((Get-FileHash "$path\compliance\$file").Hash -ne (Get-FileHash $file).Hash) {throw "Notice mismatch: $file"}
}
if ((Get-FileHash "$path\compliance\third-party\crates.txt").Hash -ne (Get-FileHash out/notices/crates.txt).Hash) {throw 'Crate inventory mismatch'}
if ((Get-FileHash "$path\compliance\OFL.txt").Hash -ne (Get-FileHash fonts/OFL.txt).Hash) {throw 'Font license mismatch'}
if ((Get-FileHash "$path\portaudio.dll").Hash -ne (Get-FileHash dist/Field/portaudio.dll).Hash) {throw 'PortAudio DLL mismatch'}
if (Get-ChildItem $path -Recurse -File -Include python*.dll,Qt*.dll,*.pyd) {throw 'Unexpected runtime'}
Remove-Setup
Test-Data
if ($env:TAG -like 'pr-*') {
    Remove-Legacy nightly-2026-12-22 9e83407720a85b13bc5c6c0ee5ab4ac1783ff8f13f3f7705632583641704412e
}
Invoke-Msi /i $msi
Test-Launch
Invoke-Msi /x $msi
Assert-Apps 0
Test-Data
Write-Host 'Verified Setup and MSI, Start launch, isolated ASIO, compliance files, data and uninstall.'

if ($env:TAG -notlike 'pr-*') {return}

# Previous package metadata around the same application payload. Exercise the
# normal update prompt, then the release feed handoff from a per-user MSI.
$prior = ([version]$env:VERSION)
$version = if ($prior.Build -gt 0) { "$($prior.Major).$($prior.Minor).$($prior.Build - 1)" } else { '1.0.0' }
New-Package $version dist/previous
Remove-Legacy nightly-2026-12-26 c78572cd50390e4ee03523bf887bdab2879ee477701e17b9ce82d617dc2fba9d
Invoke-Setup "$pwd\dist\previous\$id-$channel-Setup.exe" '--silent'
Assert-Apps 1

Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,System.Drawing
$p = Start-Process $setup -PassThru
Wait-For { $p.Refresh(); $p.MainWindowHandle -ne 0 } 'Setup dialog'
Start-Sleep -Milliseconds 800
$window = [System.Windows.Automation.AutomationElement]::FromHandle($p.MainWindowHandle)
$rect = $window.Current.BoundingRectangle
$bitmap = [System.Drawing.Bitmap]::new([int]$rect.Width,[int]$rect.Height)
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$graphics.CopyFromScreen([int]$rect.X,[int]$rect.Y,0,0,$bitmap.Size)
$bitmap.Save("$pwd\Field-Setup.png",[System.Drawing.Imaging.ImageFormat]::Png)
$graphics.Dispose()
$bitmap.Dispose()
$controls = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
Write-Host "Setup: $($controls | ForEach-Object { $_.Current.Name })"
$button = $controls | Where-Object { $_.Current.Name -eq 'Update' } | Select-Object -First 1
if (!$button) {throw 'Missing Setup update prompt'}
# The native task dialog exposes its button handle but not UIA InvokePattern.
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class SetupButton {
    [DllImport("user32.dll")]
    public static extern bool PostMessage(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
}
'@
$handle = $button.Current.NativeWindowHandle
if (!$handle -or ![SetupButton]::PostMessage($handle, 0x00F5, 0, 0)) {throw 'Could not click Update'}
if (!$p.WaitForExit(90000) -or $p.ExitCode) {throw 'Interactive update failed'}
Close-FirstLaunch
Test-Launch
Remove-Setup
Test-Data

$priorMsi = "$pwd\dist\previous\$id-$channel.msi"
Invoke-Msi /i $priorMsi
Assert-Apps 1
# An ignored test compiled separately, never included in the distribution.
Copy-Item check.exe "$path\check.exe"
& "$path\check.exe" --ignored --exact update::tests::installed_update --nocapture
if ($LASTEXITCODE) {throw 'Update handoff failed'}
Assert-Smoke live
if ((Get-FileHash "$path\Field.exe").Hash -ne (Get-FileHash dist/Field/Field.exe).Hash -or
    (Get-Content "$path\sq.version" -Raw) -notlike "*<version>$env:VERSION</version>*") {throw 'Incorrect update payload'}
Test-Launch
Invoke-Msi /x $priorMsi
Assert-Apps 0
Test-Data
Write-Host 'Verified interactive Setup update and MSI-to-feed upgrade and restart.'
