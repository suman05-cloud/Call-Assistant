param([string]$Flutter = 'flutter')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$mobile = Join-Path $projectRoot 'mobile_app'
# Generate version-compatible Gradle wrapper and Flutter build files in a temporary
# directory, then copy only missing files. Existing diagnostic source is preserved.
$temporary = Join-Path $projectRoot ('.flutter-scaffold-' + [Guid]::NewGuid().ToString('N'))
& $Flutter create --platforms=android --android-language=kotlin --org=com.suman --project-name=callassistant $temporary
if ($LASTEXITCODE -ne 0) { throw 'Flutter scaffold failed. Install Flutter stable and run flutter doctor first.' }
foreach ($file in Get-ChildItem -LiteralPath (Join-Path $temporary 'android') -File -Recurse) {
    $relative = $file.FullName.Substring((Join-Path $temporary 'android').Length + 1)
    $destination = Join-Path (Join-Path $mobile 'android') $relative
    if (-not (Test-Path -LiteralPath $destination)) {
        New-Item -ItemType Directory -Force -Path (Split-Path $destination -Parent) | Out-Null
        Copy-Item -LiteralPath $file.FullName -Destination $destination
    }
}
$buildFile = Join-Path $mobile 'android/app/build.gradle.kts'
if (-not (Test-Path -LiteralPath $buildFile)) { throw 'Expected current Flutter Kotlin Gradle template. Review generated scaffold.' }
$build = Get-Content -Raw -LiteralPath $buildFile
$build = $build.Replace('minSdk = flutter.minSdkVersion', 'minSdk = 29')
Set-Content -LiteralPath $buildFile -Value $build -Encoding utf8
Push-Location $mobile
try {
    & $Flutter pub get
    if ($LASTEXITCODE -ne 0) { throw 'flutter pub get failed' }
} finally { Pop-Location }
Write-Host "Generated Android build files. Temporary scaffold retained at $temporary"
Write-Host 'Run flutter analyze, flutter test and flutter build apk --debug in mobile_app.'
