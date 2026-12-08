param(
    [Parameter(Mandatory=$true)][string]$Sdk,
    [string]$Output = (Join-Path $PSScriptRoot 'build'),
    [string]$SigningStore
)
$ErrorActionPreference='Stop'
$Sdk=(Resolve-Path -LiteralPath $Sdk).Path
$Platform=@((Join-Path $Sdk 'platforms/android-35/android.jar'),(Join-Path $Sdk 'android-35/android.jar')) | Where-Object {Test-Path -LiteralPath $_} | Select-Object -First 1
$Tools=@((Join-Path $Sdk 'build-tools/35.0.0'),(Join-Path $Sdk 'android-15')) | Where-Object {Test-Path -LiteralPath (Join-Path $_ 'aapt2.exe')} | Select-Object -First 1
if (-not $Platform -or -not $Tools) { throw 'Android SDK Platform 35 and Build Tools 35.0.0 are required.' }
New-Item -ItemType Directory -Path $Output -Force | Out-Null
$Output=(Resolve-Path -LiteralPath $Output).Path
if (-not $SigningStore) { $SigningStore=Join-Path $Output 'debug.keystore' }
$classes=New-Item -ItemType Directory -Path (Join-Path $Output 'classes') -Force
$dex=New-Item -ItemType Directory -Path (Join-Path $Output 'dex') -Force
function Invoke-Checked($Command,[string[]]$Arguments) {
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Command failed with exit code $LASTEXITCODE" }
}
$source=(Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot 'src') -Recurse -Filter '*.java').FullName
Invoke-Checked javac (@('-encoding','UTF-8','-source','8','-target','8','-classpath',$Platform,'-d',$classes.FullName) + $source)
$library=Join-Path $Output 'classes.jar'
Invoke-Checked jar @('--create','--file',$library,'-C',$classes.FullName,'.')
Invoke-Checked java @('-cp',(Join-Path $Tools 'lib/d8.jar'),'com.android.tools.r8.D8','--min-api','28','--lib',$Platform,'--output',$dex.FullName,$library)
$unsigned=Join-Path $Output 'unsigned.apk'
$aligned=Join-Path $Output 'aligned.apk'
$apk=Join-Path $Output 'UDP_Chat_Android.apk'
$compiledResources=Join-Path $Output 'resources.zip'
Push-Location $PSScriptRoot
try {
    $aapt = Join-Path $Tools 'aapt2.exe'
    $base = (Get-Location).Path
    $relativePlatform = [IO.Path]::GetRelativePath($base,$Platform)
    $relativeResources = [IO.Path]::GetRelativePath($base,$compiledResources)
    $relativeUnsigned = [IO.Path]::GetRelativePath($base,$unsigned)
    Invoke-Checked $aapt @('compile','--dir','res','-o',$relativeResources)
    Invoke-Checked $aapt @('link','-I',$relativePlatform,'--manifest','AndroidManifest.xml','-o',$relativeUnsigned,$relativeResources)
} finally { Pop-Location }
Invoke-Checked jar @('--update','--file',$unsigned,'-C',$dex.FullName,'classes.dex')
Invoke-Checked (Join-Path $Tools 'zipalign.exe') @('-f','4',$unsigned,$aligned)
if (-not (Test-Path -LiteralPath $SigningStore)) {
    Invoke-Checked keytool @('-genkeypair','-keystore',$SigningStore,'-storepass','android','-keypass','android','-alias','androiddebugkey','-keyalg','RSA','-keysize','2048','-validity','10000','-dname','CN=Android Debug,O=Android,C=US')
}
$signer=Join-Path $Tools 'lib/apksigner.jar'
Invoke-Checked java @('-jar',$signer,'sign','--ks',$SigningStore,'--ks-key-alias','androiddebugkey','--ks-pass','pass:android','--key-pass','pass:android','--out',$apk,$aligned)
Invoke-Checked java @('-jar',$signer,'verify','--verbose',$apk)
Write-Output $apk
