$ErrorActionPreference='Stop'
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Hosted only' }
$dir="$env:LOCALAPPDATA\Programs\Field"
$link=Join-Path ([Environment]::GetFolderPath('Programs')) 'Field.lnk'
if ((Test-Path $dir) -or (Test-Path $link)) { throw 'Already installed' }
function Get-Release($tag,$name,$hash) {
    curl.exe -fsSL --retry 3 "https://github.com/mixxorz/Field/releases/download/$tag/Field-x64.msi" -o "$name.msi"
    if ($LASTEXITCODE -or (Get-FileHash "$name.msi").Hash -ne $hash) {throw $name}
    Write-Host "Verified $tag SHA256=$hash"
}
Get-Release test-2026-12-19-a8e90aa9e87b prior bdc22c312e4d489bb4feb1c569d725fc6cfd84008b36c6edd7133e2386fb513c
Get-Release test-2026-12-20-2b12fedb7f7c current 5bd2c0a84ca5c991895bdb82cea4078c6ce945b7c6817f1fd204a5d45f561b69
Get-Release nightly-2026-12-20 newer a9387ada3650dff7d0e77a0f097ce9951c8b0a80e0e0d79b321356f43d7b599c
function Run-Msi($stage,$package,$action='/i',$ui='',$expect=0) {
    $log="$stage.log"
    Write-Host "$stage $action $package $ui"
    $p=Start-Process msiexec.exe -ArgumentList "$action `"$pwd\$package.msi`" $ui /norestart /l*v $log" -PassThru
    $title=''
    for ($i=0; $i -lt 450 -and !$p.HasExited; $i++) {
        $p.Refresh()
        if ($p.MainWindowTitle -and $title -ne $p.MainWindowTitle) {
            $title=$p.MainWindowTitle
            Write-Host "MSI window: $title"
        }
        Start-Sleep -Milliseconds 200
    }
    if (Test-Path $log) {
        Select-String -Path $log -Pattern 'Return value 3|MainEngineThread is returning|Installation success or error status|newer Field|WIX_(UPGRADE|DOWNGRADE)_DETECTED|PROPERTY CHANGE: Adding UILevel|Property\(C\): UILevel|RemoveExistingProducts. Return' | ForEach-Object {Write-Host $_.Line}
    }
    if (!$p.HasExited -or $p.ExitCode -ne $expect) {throw "MSI exit $($p.ExitCode)"}
    Write-Host "$stage exit $($p.ExitCode)"
    if ($action -eq '/x' -and ((Test-Path $link) -or (Test-Path "$dir\Field.exe"))) {throw 'Incomplete uninstall'}
}
function Check-App($version) {
    if ((Get-ItemProperty 'HKCU:\Software\Field\Installer').Version -ne $version) {throw 'Registry version'}
    if ((Get-Content "$dir\_internal\compliance\revision.json"|ConvertFrom-Json).version -ne $version) {throw 'Wrong payload'}
    $target=(New-Object -ComObject WScript.Shell).CreateShortcut($link).TargetPath
    if ($target -ne "$dir\Field.exe" -or !(Test-Path $target)) {throw 'Shortcut'}
    Write-Host "$version installed at $target. Shortcut $link"
    if (Get-Process Field -ErrorAction SilentlyContinue) {throw 'Unexpected automatic launch'}
    Start-Process $link
    for ($i=0; $i -lt 90; $i++) {
        Start-Sleep 1
        $proc=Get-Process Field -ErrorAction SilentlyContinue|Where-Object {$_.MainWindowTitle -like 'Field*'}
        if ($proc -and $proc.Responding) {break}
    }
    if (!$proc -or !$proc.Responding) {throw 'Shortcut launch failed'}
    Write-Host "Shortcut opened responsive window $($proc.MainWindowTitle)"
    if (!$proc.CloseMainWindow() -or !$proc.WaitForExit(30000)) {throw 'Close failed'}
}
function Shell-Open($file) {
    $p=Start-Process -FilePath "$pwd\$file.msi" -Verb Open -PassThru
    if (!$p) {throw "No installer process returned"}
    $title=''
    for ($i=0; $i -lt 450 -and !$p.HasExited; $i++) {
        $p.Refresh()
        if ($p.MainWindowTitle -and $title -ne $p.MainWindowTitle) {
            $title=$p.MainWindowTitle
            Write-Host "Shell Open: $file.msi $title"
        }
        Start-Sleep -Milliseconds 200
    }
    if (!$p.HasExited -or $p.ExitCode) {throw "MSI exit $($p.ExitCode)"}
    Write-Host "Shell Open: $file.msi exit $($p.ExitCode)"
}
Shell-Open current
Check-App 13.26.56687
Run-Msi uninstall current /x /qn
Run-Msi previous prior /i /qn
Shell-Open current
Check-App 13.26.56687
Shell-Open newer
Check-App 13.27.7812
Run-Msi remove newer /x /qn
