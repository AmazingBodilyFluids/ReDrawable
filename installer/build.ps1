<#
.SYNOPSIS
  Builds ReDrawable-Setup-<version>.exe and ReDrawable-Portable-<version>.zip in
  installer\dist\. Both carry their own Python runtime, so the user's PC needs no Python, pip or
  admin rights.

.DESCRIPTION
  1. Downloads the embeddable CPython into installer\build\runtime\python, enables site-packages
     and installs pc\requirements-windows.lock into it (every package pinned and hash-checked).
     pip runs from its wheel and is never installed; the build tools are removed afterwards.
  2. Copies pythonw.exe as "ReDrawable.exe" with the app's icon and name (rcedit), so Task
     Manager and the taskbar don't say "Python".
  3. Downloads the WebView2 Evergreen bootstrapper (setup runs it only if WebView2 is missing).
  4. Stages the app in installer\build\app with the repo's folder layout (pc\, tablet\), copying
     the tablet files byte-exact.
  5. Zips a portable copy: a small launcher exe (launcher.cs, compiled with the C# compiler
     that ships with Windows), the app, the runtime and a portable.txt marker.
  6. Compiles redrawable.iss with Inno Setup 6 (ISCC).

  Every download is one fixed version, checked against the SHA-256 written in this file before
  it is used ($Inputs below). The WebView2 bootstrapper has no fixed version: its Microsoft
  signature is checked instead. To take a newer Python, pip or rcedit, change the version and the
  hash together (the hash from the publisher's own page, not from the downloaded file).

  Based on Kallisti's Case Manager\Build recipe. Downloads in steps 1-3 are skipped when already
  done; -Clean starts over.

.EXAMPLE
  .\installer\build.ps1
  .\installer\build.ps1 -Clean
  .\installer\build.ps1 -SkipSetup    # everything except ISCC (the portable zip is still built)
#>

param(
    [string]$PyVersion = "3.13.15",
    [string]$PySha256 = "d1f04d990aee1253d8569e8e5104e30fa9f5fa830899f14843448872d936a2cf",
    [switch]$Clean,
    [switch]$SkipSetup
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # Invoke-WebRequest is many times slower with the bar
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent $Here
$Build = Join-Path $Here "build"
$PyDir = Join-Path $Build "runtime\python"
$Stage = Join-Path $Build "app"
$Prereqs = Join-Path $Build "prereqs"
$Tools = Join-Path $Build "tools"
$Dist = Join-Path $Here "dist"
$Icon = Join-Path $Repo "pc\icons\redrawable.ico"

$m = Select-String -Path (Join-Path $Repo "pc\version.py") -Pattern '__version__\s*=\s*"([^"]+)"'
if (-not $m) { throw "No __version__ in pc\version.py" }
$Version = $m.Matches[0].Groups[1].Value
Write-Host "ReDrawable $Version"

# A copy of the app started from this build's runtime locks its files.
$busy = Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($Build, [StringComparison]::OrdinalIgnoreCase) }
if ($busy) { throw "ReDrawable is running from $Build (process $($busy.Id -join ', ')). Exit it from its tray icon first." }

if ($Clean -and (Test-Path $Build)) {
    Write-Host "Removing $Build..."
    Remove-Item -Recurse -Force $Build
}
New-Item -ItemType Directory -Force -Path $PyDir, $Prereqs, $Tools, $Dist | Out-Null

# What the build downloads and runs. Sources of the hashes:
#   Python: the "SHA-256 checksum" column on https://www.python.org/downloads/release/python-31315/
#   pip:    https://pypi.org/project/pip/26.3/#files
#   rcedit: v2.0.0 on https://github.com/electron/rcedit/releases (hash of the release asset, taken 2026-12-05)
$Inputs = @{
    Python = @{ Url = "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-embed-amd64.zip"; Sha256 = $PySha256 }
    Pip    = @{ Url = "https://files.pythonhosted.org/packages/07/25/ee8c38ae72d66b844ce8eb9711ba905dba21ca1a8a0c960057c41cd23337/pip-26.3-py3-none-any.whl"
                Sha256 = "f3b60b20ffaadd4415ed7957212a38ac63fa4c5fa375bd0f4a797777940fad13" }
    Rcedit = @{ Url = "https://github.com/electron/rcedit/releases/download/v2.0.0/rcedit-x64.exe"
                Sha256 = "3e7801db1a5edbec91b49a24a094aad776cb4515488ea5a4ca2289c400eade2a" }
}

function Download($url, $out, $sha256) {
    # A file from an earlier run is checked again too: the hash is what makes it trusted, not its name.
    if (-not (Test-Path $out)) {
        Write-Host "Downloading $url"
        Invoke-WebRequest -Uri $url -OutFile "$out.part"
        Move-Item -Force "$out.part" $out
    }
    if ($sha256) {
        $got = (Get-FileHash -Algorithm SHA256 $out).Hash.ToLower()
        if ($got -ne $sha256.ToLower()) {
            Remove-Item -Force $out
            throw "SHA-256 mismatch for $url`n  expected $sha256`n  got      $got`nThe file was deleted. Nothing from it was run."
        }
    }
}

# -- 1. Embedded Python + packages -------------------------------------------
$py = Join-Path $PyDir "python.exe"
if (-not (Test-Path $py)) {
    $zip = Join-Path $Build "python-$PyVersion-embed-amd64.zip"
    Download $Inputs.Python.Url $zip $Inputs.Python.Sha256
    Expand-Archive -Path $zip -DestinationPath $PyDir -Force
}

# The embeddable zip ships with site disabled; turn it on and add site-packages. app.py puts its
# own folder on sys.path, so no sitecustomize is needed (unlike Kallisti).
$pth = Get-ChildItem -Path $PyDir -Filter "python3*._pth" | Select-Object -First 1
if (-not $pth) { throw "No python3xx._pth in $PyDir" }
$lines = Get-Content $pth.FullName
$lines = $lines -replace '^#\s*import site', 'import site'
if ($lines -notcontains "Lib\site-packages") { $lines += "Lib\site-packages" }
Set-Content -Path $pth.FullName -Value $lines

# pip runs straight from its wheel (python pip.whl\pip ...): nothing is fetched from
# bootstrap.pypa.io, and pip itself never becomes part of the app.
$pipWhl = Join-Path $Build "pip-26.3-py3-none-any.whl"
Download $Inputs.Pip.Url $pipWhl $Inputs.Pip.Sha256
$pip = Join-Path $pipWhl "pip"
$pipArgs = "--no-warn-script-location", "--disable-pip-version-check", "--no-input"
Write-Host "Installing pc\requirements-windows.lock..."
# proxy_tools (pywebview) ships only as a source package: building it needs setuptools, which the
# embeddable Python lacks. The build tools come from their own hashed list, are used without
# pip's build isolation (which would download unpinned copies), and are removed again below.
& $py $pip install @pipArgs --require-hashes --only-binary ":all:" -r (Join-Path $Repo "pc\requirements-build.lock")
if ($LASTEXITCODE) { throw "pip install of the build tools failed" }
& $py $pip install @pipArgs --require-hashes --no-build-isolation -r (Join-Path $Repo "pc\requirements-windows.lock")
if ($LASTEXITCODE) { throw "pip install failed" }
& $py $pip uninstall --disable-pip-version-check --no-input -y setuptools wheel packaging
if ($LASTEXITCODE) { throw "removing the build tools failed" }
foreach ($left in "pip", "setuptools", "wheel") {
    if (Get-ChildItem (Join-Path $PyDir "Lib\site-packages") -Filter "$left*" -ErrorAction SilentlyContinue) {
        throw "$left is still in the runtime's site-packages"
    }
}
if (Test-Path (Join-Path $PyDir "Scripts")) { Remove-Item -Recurse -Force (Join-Path $PyDir "Scripts") }  # console launchers nobody runs
& $py -c "import webview, paramiko; print('pywebview', webview.__version__ if hasattr(webview, '__version__') else '?', '/ paramiko', paramiko.__version__)"
if ($LASTEXITCODE) { throw "the bundled runtime can't import webview/paramiko" }

# -- 2. Branded launcher exe --------------------------------------------------
$rcedit = Join-Path $Tools "rcedit-x64-2.0.0.exe"
Download $Inputs.Rcedit.Url $rcedit $Inputs.Rcedit.Sha256
$appExe = Join-Path $PyDir "ReDrawable.exe"
Copy-Item (Join-Path $PyDir "pythonw.exe") $appExe -Force
$fileVersion = "$Version.0"
& $rcedit $appExe --set-icon $Icon `
    --set-version-string "FileDescription" "ReDrawable" `
    --set-version-string "ProductName" "ReDrawable" `
    --set-version-string "OriginalFilename" "ReDrawable.exe" `
    --set-version-string "InternalName" "ReDrawable" `
    --set-version-string "CompanyName" "ReDrawable" `
    --set-file-version $fileVersion --set-product-version $fileVersion
if ($LASTEXITCODE) { throw "rcedit failed" }

# -- 3. WebView2 bootstrapper -------------------------------------------------
# Evergreen: Microsoft replaces the file behind this link, so there is no hash to pin. Its
# Authenticode signature is checked instead: valid, and Microsoft's.
$wv2 = Join-Path $Prereqs "MicrosoftEdgeWebView2Setup.exe"
Download "https://go.microsoft.com/fwlink/p/?LinkId=2124703" $wv2 $null
$sig = Get-AuthenticodeSignature $wv2
if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notmatch "O=Microsoft Corporation") {
    Remove-Item -Force $wv2
    throw "The WebView2 bootstrapper is not validly signed by Microsoft (status $($sig.Status), signer $($sig.SignerCertificate.Subject)). The file was deleted."
}

# -- 4. Stage the app ---------------------------------------------------------
# Same layout as the repo: app.py finds web\, icons\ and ..\tablet\ relative to itself.
if (Test-Path $Stage) { Remove-Item -Recurse -Force $Stage }
$pcOut = Join-Path $Stage "pc"
New-Item -ItemType Directory -Force -Path $pcOut, (Join-Path $Stage "tablet\companion") | Out-Null
Get-ChildItem (Join-Path $Repo "pc") -Filter *.py |
    Where-Object { $_.Name -notlike "test_*" } |
    ForEach-Object { Copy-Item $_.FullName $pcOut }
Copy-Item (Join-Path $Repo "pc\requirements.txt") $pcOut
Copy-Item (Join-Path $Repo "pc\web") $pcOut -Recurse
Copy-Item (Join-Path $Repo "pc\swipe") $pcOut -Recurse   # swipe typing word list and its licences
Copy-Item (Join-Path $Repo "pc\icons") $pcOut -Recurse
# Linux binaries and a shell script for the tablet: Copy-Item keeps the bytes (and run.sh's LF).
# One pen helper per CPU (64-bit Paper Pro, 32-bit rM1 / rM2) and one tablet-screen app per model.
$TabletFiles = "tablet\rmpp-pen", "tablet\rmpp-pen-armv7", "tablet\companion\rmpp-companion",
    "tablet\companion\rmpp-companion-rm2", "tablet\companion\rmpp-companion-rm1", "tablet\companion\run.sh"
foreach ($f in $TabletFiles) {
    Copy-Item (Join-Path $Repo $f) (Join-Path $Stage $f)
}
Copy-Item (Join-Path $Repo "tablet\*.pdf") (Join-Path $Stage "tablet")
# The licence, and the notices for everything by others that is in this package (made now, from
# the packages that were really installed above).
Copy-Item (Join-Path $Repo "LICENSE") $Stage
& $py (Join-Path $Repo "pc\notices.py") --site (Join-Path $PyDir "Lib\site-packages") --package windows --out (Join-Path $Stage "THIRD-PARTY-NOTICES.md")
if ($LASTEXITCODE) { throw "notices.py failed" }
foreach ($f in $TabletFiles) {
    $a = (Get-FileHash (Join-Path $Repo $f)).Hash
    $b = (Get-FileHash (Join-Path $Stage $f)).Hash
    if ($a -ne $b) { throw "$f changed while copying" }
}
# Marker files (see pc\paths.py). "installed": log to %LOCALAPPDATA%\ReDrawable instead of next
# to the code. "portable.txt": keep settings, key and log in data\ beside the app.
$Markers = Join-Path $Build "markers"
New-Item -ItemType Directory -Force -Path $Markers | Out-Null
Set-Content -Path (Join-Path $Markers "installed") -Value "Installed by ReDrawable-Setup-$Version.exe"
Set-Content -Path (Join-Path $Markers "portable.txt") -Value @"
This file makes ReDrawable portable: settings, calibration, the app's key and the log stay in
the data folder next to it, and nothing is left on the PC. Delete it to use the normal places
(%APPDATA%\ReDrawable and %USERPROFILE%\.ssh) instead.
"@

# -- 5. Portable zip ----------------------------------------------------------
# ReDrawable-Portable-<version>.zip holds one "ReDrawable" folder: the launcher exe, pc\,
# tablet\, runtime\python\ and portable.txt.
$Portable = Join-Path $Build "portable\ReDrawable"
if (Test-Path (Split-Path $Portable)) { Remove-Item -Recurse -Force (Split-Path $Portable) }
New-Item -ItemType Directory -Force -Path (Join-Path $Portable "runtime") | Out-Null
Copy-Item (Join-Path $Stage "*") $Portable -Recurse
Copy-Item $PyDir (Join-Path $Portable "runtime") -Recurse
Copy-Item (Join-Path $Markers "portable.txt") $Portable

$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) { throw "C# compiler not found: $csc" }
$src = Join-Path $Build "launcher.cs"
(Get-Content (Join-Path $Here "launcher.cs") -Raw).Replace('"0.0.0.0"', "`"$fileVersion`"") | Set-Content $src
& $csc /nologo /target:winexe /optimize+ /win32icon:$Icon "/out:$(Join-Path $Portable 'ReDrawable.exe')" /r:System.Windows.Forms.dll $src
if ($LASTEXITCODE) { throw "launcher compile failed" }

$zip = Join-Path $Dist "ReDrawable-Portable-$Version.zip"
if (Test-Path $zip) { Remove-Item -Force $zip }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory($Portable, $zip, [IO.Compression.CompressionLevel]::Optimal, $true)
$z = Get-Item $zip
Write-Host ("Built {0} ({1:N1} MB)" -f $z.FullName, ($z.Length / 1MB))

if ($SkipSetup) {
    Write-Host "Setup not built (-SkipSetup)."
    exit 0
}

# -- 6. Inno Setup ------------------------------------------------------------
$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    $iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
              "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
              "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $iscc) { throw "Inno Setup 6 (ISCC.exe) not found. Install it from https://jrsoftware.org/isdl.php" }
& $iscc "/DAppVersion=$Version" (Join-Path $Here "redrawable.iss")
if ($LASTEXITCODE) { throw "ISCC failed" }

$out = Get-Item (Join-Path $Dist "ReDrawable-Setup-$Version.exe")
Write-Host ("Built {0} ({1:N1} MB)" -f $out.FullName, ($out.Length / 1MB))
