param([string]$NodeVersion = '22.24.0')
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($NodeVersion -notmatch '^22\.\d+\.\d+$') { throw 'Use a pinned Node 22 version.' }
$projectRoot = Split-Path -Parent $PSScriptRoot
$distRoot = Join-Path $projectRoot 'dist'
$buildId = Get-Date -Format 'yyyyMMdd-HHmmss'
$packageName = "Christmas-Radio-Windows-x64-$buildId"
$packageRoot = Join-Path $distRoot $packageName
if (Test-Path -LiteralPath $packageRoot) { throw 'Package directory already exists.' }
$cacheRoot = Join-Path $distRoot 'runtime-cache'
New-Item -ItemType Directory -Path $cacheRoot -Force | Out-Null
$archiveName = "node-v$NodeVersion-win-x64.zip"
$archivePath = Join-Path $cacheRoot $archiveName
$releaseUrl = "https://nodejs.org/dist/v$NodeVersion"
$checksums = (Invoke-WebRequest -UseBasicParsing -Uri "$releaseUrl/SHASUMS256.txt" -TimeoutSec 60).Content
$checksumLine = @($checksums -split "`n" | Where-Object { $_.Trim().EndsWith("  $archiveName") })
if ($checksumLine.Count -ne 1) { throw 'Official runtime checksum not found.' }
$expectedHash = ($checksumLine[0] -split '\s+')[0].ToLowerInvariant()
if (!(Test-Path -LiteralPath $archivePath)) {
    Invoke-WebRequest -UseBasicParsing -Uri "$releaseUrl/$archiveName" -OutFile $archivePath -TimeoutSec 300
}
if ((Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expectedHash) {
    throw "Runtime checksum mismatch: $archivePath"
}
$runtimeRoot = Join-Path $cacheRoot "node-v$NodeVersion-win-x64"
if (!(Test-Path -LiteralPath (Join-Path $runtimeRoot 'node.exe'))) {
    Expand-Archive -LiteralPath $archivePath -DestinationPath $cacheRoot
}
$runtimeExe = Join-Path $runtimeRoot 'node.exe'
$signature = Get-AuthenticodeSignature -LiteralPath $runtimeExe
if ($signature.Status -ne 'Valid') { throw "Node runtime signature is not valid: $($signature.Status)" }
& $runtimeExe (Join-Path $PSScriptRoot 'stage.mjs') $packageRoot
if ($LASTEXITCODE -ne 0) { throw 'Staging failed.' }
$packageRuntime = Join-Path $packageRoot 'app/runtime'
New-Item -ItemType Directory -Path $packageRuntime | Out-Null
Copy-Item -LiteralPath $runtimeExe -Destination (Join-Path $packageRuntime 'node.exe')
Copy-Item -LiteralPath (Join-Path $runtimeRoot 'LICENSE') -Destination (Join-Path $packageRuntime 'LICENSE')
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
if (!(Test-Path -LiteralPath $compiler)) { throw '.NET Framework C# compiler was not found.' }
& $compiler /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /reference:System.Windows.Forms.dll /reference:System.Drawing.dll "/out:$packageRoot/Christmas Radio.exe" (Join-Path $PSScriptRoot 'Launcher.cs')
if ($LASTEXITCODE -ne 0) { throw 'Launcher compilation failed.' }
$buildInfo = [ordered]@{
    builtAt = (Get-Date).ToUniversalTime().ToString('o')
    nodeVersion = $NodeVersion
    nodeSource = "$releaseUrl/$archiveName"
    nodeArchiveSha256 = $expectedHash
    nodeSigner = $signature.SignerCertificate.Subject
    sourceCommit = (git -C $projectRoot rev-parse HEAD)
    sourceModified = [bool](git -C $projectRoot status --porcelain)
}
$buildInfo | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $packageRoot 'build-info.json') -Encoding UTF8
$zipPath = Join-Path $distRoot "$packageName.zip"
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($packageRoot, $zipPath, [System.IO.Compression.CompressionLevel]::Optimal, $true)
$zipHash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
"$zipHash  $([IO.Path]::GetFileName($zipPath))" | Set-Content -LiteralPath "$zipPath.sha256" -Encoding ASCII
Write-Output "Package: $zipPath"
Write-Output "SHA256: $zipHash"
Write-Output "Bytes: $((Get-Item -LiteralPath $zipPath).Length)"
