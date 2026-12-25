$ErrorActionPreference = 'Stop'
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:GITHUB_ACTIONS -ne 'true') {throw 'Requires a disposable GitHub runner'}
$asioLink = Join-Path ([Environment]::GetFolderPath('Programs')) 'Field (ASIO).lnk'
if (Test-Path $asioLink) {throw 'Existing ASIO shortcut'}
$path = "$env:LOCALAPPDATA\Programs\Field"
$link = Join-Path ([Environment]::GetFolderPath('Programs')) 'Field.lnk'
$desktop = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'Field.lnk'
if ((Test-Path $path) -or (Test-Path $link) -or (Test-Path $desktop)) {throw 'Existing installation'}
dotnet tool install wix --version 5.0.2 --tool-path .build-tools
if ($LASTEXITCODE) {throw 'WiX install'}
$vs = & "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$vs) {throw 'Visual C++ tools missing'}
cmd.exe /d /c "call `"$vs\Common7\Tools\VsDevCmd.bat`" -no_logo -arch=x64 && cl /nologo /LD /MT /O1 /EHsc packaging_src/desktop.cpp /Fo.build-tools\desktop.obj /link /OUT:.build-tools\desktop.dll shell32.lib ole32.lib advapi32.lib user32.lib uuid.lib"
if ($LASTEXITCODE) {throw 'Desktop shortcut actions'}
function Build-Msi($Ver,$File) {
    Write-Host "Building version $Ver"
    .\.build-tools\wix.exe build -arch x64 -d "Version=$Ver" -d "Payload=$pwd\dist\Field" -o $File packaging_src/installer.wxs
    if ($LASTEXITCODE -or (Get-Item $File).Length -lt 2MB) {throw "WiX build failed or empty installer"}
}
function Confirm-Setup($process,$optIn) {
    Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
    if (!('SetupButton' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class SetupButton {
    [DllImport("user32.dll")]
    public static extern IntPtr SendMessage(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
    [DllImport("user32.dll")]
    public static extern bool PostMessage(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
}
'@
    }
    $deadline = (Get-Date).AddSeconds(120)
    while (!$process.HasExited -and (Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 250
        $process.Refresh()
        $hwnd = $process.MainWindowHandle
        if ($hwnd -eq [IntPtr]::Zero) {continue}
        try {
            $window = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
            $controls = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
            $labels = @($controls | ForEach-Object {$_.Current.Name})
            if ($prev -ne "$labels") {Write-Host "UI: $labels"; $prev = "$labels"}
            if ($labels -contains 'Field is installed' -and $labels -like '*Start menu*') {
                $finish = $controls | Where-Object {$_.Current.Name -eq 'Finish'} | Select-Object -First 1
                if (!$finish) {continue}
                $check = ($controls | Where-Object {$_.Current.Name -eq 'Create a desktop shortcut'} | Select-Object -First 1).Current.NativeWindowHandle
                if (!$check) {continue}
                # BM_GETCHECK, BM_CLICK. Inspect the actual checkbox before touching it.
                if ([SetupButton]::SendMessage($check, 0x00F0, 0, 0) -ne [IntPtr]::Zero) {throw 'Desktop shortcut must default off'}
                if ($optIn) {
                    [void][SetupButton]::SendMessage($check, 0x00F5, 0, 0)
                    if ([SetupButton]::SendMessage($check, 0x00F0, 0, 0).ToInt64() -ne 1) {throw 'Checkbox did not toggle'}
                }
                Write-Host "Verified completion screen (opt-in=$optIn): $labels"
                # Windows Installer buttons do not always expose UIA InvokePattern.
                $handle = $finish.Current.NativeWindowHandle
                if ($handle -eq 0 -or ![SetupButton]::PostMessage($handle, 0x00F5, 0, 0)) {throw 'Cannot click Finish'}
                return
            }
        } catch [System.Windows.Automation.ElementNotAvailableException], [System.ArgumentException] {
            # The progress dialog can disappear while we inspect it.
        }
    }
    throw "Missing interactive installer confirmation: $labels"
}
function Run-Installer($Action,$File,[switch]$Interactive,[switch]$OptIn,[switch]$Passive) {
    Write-Host "Windows Installer $Action $File interactive=$Interactive"
    $log = "installer-$([IO.Path]::GetFileNameWithoutExtension($File))-$($Action.TrimStart('/')).log"
    $options = @($Action,"`"$File`"",'/norestart','/l*v',$log)
    if ($Passive) {$options += '/passive'} elseif (!$Interactive) {$options += '/qn'}
    $process = Start-Process msiexec.exe -ArgumentList $options -PassThru
    try {
        if ($Interactive) {Confirm-Setup $process $OptIn}
        if (!$process.WaitForExit(120000) -or $process.ExitCode) {throw "MSI $($process.ExitCode)"}
    } catch {
        Select-String 'Return value 3|MainEngineThread is returning|FieldComplete|FatalError' -Path $log -Context 2
        throw
    }
}
function Test-Launch {
    $item = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
    if ($item.TargetPath -ne "$path\Field.exe") {throw 'Start menu target'}
    if ($item.IconLocation -notin @('', ',0', "$path\Field.exe,0")) {throw "Unexpected shortcut icon $($item.IconLocation)"}
    python packaging_src/check_windows_icon.py $item.TargetPath
    if ($LASTEXITCODE) {throw 'Incorrect executable icon'}
    Write-Host "Testing shortcut target $($item.TargetPath)"
    if (Test-Path Field-live.png) {Move-Item Field-live.png prior-live.png}
    $p = Start-Process $item.TargetPath -ArgumentList '--smoke --spectrogram --require-driver --require-asio --require-updater' -PassThru
    if (!$p.WaitForExit(90000)) {
        Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
        $window = [System.Windows.Automation.AutomationElement]::FromHandle($p.MainWindowHandle)
        $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition) | ForEach-Object {$_.Current.Name}
        throw 'Installed app timeout'
    }
    if ($p.ExitCode -or !(Test-Path Field-live.png)) {throw 'Installed smoke failed'}
}
$msi="$pwd\out\Field-x64.msi"
# Exercise a major upgrade within the same MSI major/minor range.
$previous = ([version]$env:VERSION)
$priorVersion = if ($previous.Build -gt 0) { "$($previous.Major).$($previous.Minor).$($previous.Build - 1)" } else { '0.1.0' }
Build-Msi $priorVersion "$pwd\prior.msi"
Build-Msi $env:VERSION $msi
function Assert-DesktopCopy {
    if (!(Test-Path $desktop) -or (Get-FileHash $desktop).Hash -ne (Get-FileHash $link).Hash) {
        throw 'Desktop shortcut differs from the current Start shortcut'
    }
}
Run-Installer /i "$pwd\prior.msi" -Interactive -OptIn
Assert-DesktopCopy
Test-Launch
Run-Installer /i $msi -Interactive -OptIn
Assert-DesktopCopy
$desktopItem = (New-Object -ComObject WScript.Shell).CreateShortcut($desktop)
if (!(Test-Path $desktop) -or $desktopItem.TargetPath -ne "$path\Field.exe") {throw 'Desktop shortcut missing or incorrect'}
Write-Host "Verified desktop shortcut to $($desktopItem.TargetPath)"
if ((Get-ItemProperty 'HKCU:\Software\Field\Installer').Version -ne $env:VERSION) {throw 'Upgrade failed'}
Test-Launch
if (Test-Path $asioLink) {throw "Legacy ASIO shortcut left behind"}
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
Write-Host "Installed bytes: $((Get-ChildItem $path -Recurse -File | Measure-Object Length -Sum).Sum) MSI bytes: $((Get-Item $msi).Length)"
# Reject a downgrade and leave the working install untouched.
$older = Start-Process msiexec.exe -ArgumentList "/i `"$pwd\prior.msi`" /qn /norestart /l*v installer-downgrade.log" -PassThru -Wait
if ($older.ExitCode -ne 1603 -or !(Select-String -Quiet -SimpleMatch 'A newer Field version is already installed.' -Path installer-downgrade.log)) {throw 'Downgrade guard failed'}
if ((Get-ItemProperty 'HKCU:\Software\Field\Installer').Version -ne $env:VERSION) {throw 'Downgrade changed the installed version'}
Run-Installer /x $msi
if (Test-Path $asioLink) {throw 'ASIO shortcut left after uninstall'}
if ((Test-Path $link) -or (Test-Path "$path\Field.exe")) {throw 'Uninstall failed'}
if (Test-Path $desktop) {throw 'Desktop shortcut left after uninstall'}
Run-Installer /i "$pwd\prior.msi"
if ((Test-Path $desktop) -or !(Test-Path $link)) {throw 'Silent install shortcuts'}
Run-Installer /i $msi -Passive
if ((Test-Path $desktop) -or !(Test-Path $link)) {throw 'Passive upgrade shortcuts'}
Run-Installer /x $msi
# Refresh the existing registered file on a passive upgrade without Finish.
Run-Installer /i "$pwd\prior.msi" -Interactive -OptIn
Assert-DesktopCopy
[IO.File]::AppendAllText($desktop, 'stale')
Run-Installer /i $msi -Passive
Assert-DesktopCopy
Run-Installer /x $msi
if (Test-Path $desktop) {throw 'Updated shortcut not removed'}
# A user replacement at the same path must survive both upgrade and uninstall.
Run-Installer /i "$pwd\prior.msi" -Interactive -OptIn
Move-Item $desktop "$pwd\original.lnk"
$other = (New-Object -ComObject WScript.Shell).CreateShortcut($desktop)
$other.TargetPath = "$env:WINDIR\System32\notepad.exe"
$other.Save()
$hash = (Get-FileHash $desktop).Hash
Run-Installer /i $msi -Interactive
if ((Get-FileHash $desktop).Hash -ne $hash) {throw 'Replaced unrelated desktop shortcut'}
Run-Installer /x $msi
if ((Get-FileHash $desktop).Hash -ne $hash) {throw 'Removed unrelated desktop shortcut'}
Remove-Item $desktop
Write-Host 'Verified repeat opt-in, passive refresh, unrelated desktop shortcut and uninstall'
if ($env:GITHUB_HEAD_REF -eq 'rust/gpui' -or $env:GITHUB_REF -eq 'refs/heads/rust/gpui') {
    $old = "$pwd\old-field.msi"
    Invoke-WebRequest -Uri 'https://github.com/mixxorz/Field/releases/download/nightly-2026-12-22/Field-x64.msi' -OutFile $old
    if ((Get-FileHash $old).Hash -ne '9e83407720a85b13bc5c6c0ee5ab4ac1783ff8f13f3f7705632583641704412e') {throw 'Baseline digest mismatch'}
    python -m pip install --only-binary=:all: --require-hashes -r fixtures/profile.txt
    if ($LASTEXITCODE) {throw 'Performance sampler dependency'}
    Run-Installer /i $old
    python fixtures/packages.py original "$path\Field.exe"
    if ($LASTEXITCODE) {throw 'Nightly measurement'}
    Write-Host "Previous installed bytes: $((Get-ChildItem $path -Recurse -File | Measure-Object Length -Sum).Sum)"
    Run-Installer /i $msi -Passive
    if ((Test-Path "$path\_internal") -or (Test-Path $asioLink)) {throw 'Legacy runtime remains'}
    python fixtures/packages.py out "$path\Field.exe"
    if ($LASTEXITCODE) {throw 'Candidate measurement'}
    if (Test-Path prior-live.png) {Move-Item prior-live.png first-live.png}
    Test-Launch
    Run-Installer /x $msi
}
