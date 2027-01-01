# SPDX-License-Identifier: GPL-3.0-or-later
$ErrorActionPreference = 'Stop'
$env:DOTNET_ROLL_FORWARD = 'Major'
dotnet tool install vpk --version 1.2.161 --tool-path .build-tools
if ($LASTEXITCODE -or !(dotnet tool list --tool-path .build-tools | Select-String '^vpk\s+1\.2\.161\s')) {
    throw 'Velopack installation failed'
}

# Keep the package identity and install folder constant across channel changes.
$id = 'audio.field.analyzer'
$channel = if ($env:TAG -match '^v\d+$') {'win-x64'} elseif ($env:TAG -like 'test-*') {'win-x64-test'} else {'win-x64-nightly'}
Copy-Item LICENSE .build-tools/LICENSE.txt
function New-Package($version, $folder) {
    if (Test-Path $folder) {throw "Expected fresh package directory: $folder"}
    .\.build-tools\vpk.exe pack --msi --msiVersion $version --instLocation PerUser `
        --runtime win10.0.15063-x64 --channel $channel --packId $id --packTitle Field `
        --mainExe Field.exe --packVersion $version --packAuthors Field --packDir dist/Field `
        --outputDir $folder --icon icons/Field.ico --instLicense .build-tools/LICENSE.txt `
        --shortcuts StartMenuRoot
    if ($LASTEXITCODE) {throw 'Velopack packaging failed'}
}
New-Package $env:VERSION dist/packages
$feed = "releases.$channel.json"
$package = "$id-${env:VERSION}-$channel-full.nupkg"
$assets = (Get-Content "dist/packages/$feed" -Raw | ConvertFrom-Json).Assets
if ($assets.Count -ne 1 -or $assets[0].PackageId -ne $id -or $assets[0].Version -ne $env:VERSION -or
    $assets[0].Type -ne 'Full' -or $assets[0].FileName -cne $package -or
    $assets[0].Size -ne (Get-Item "dist/packages/$package").Length -or
    $assets[0].SHA256 -ne (Get-FileHash "dist/packages/$package").Hash) {throw 'Invalid Windows feed'}
Copy-Item "dist/packages/$feed","dist/packages/$package" out
Copy-Item "dist/packages/$id-$channel-Setup.exe" out/Field-Setup.exe
Copy-Item "dist/packages/$id-$channel.msi" out/Field-x64.msi
