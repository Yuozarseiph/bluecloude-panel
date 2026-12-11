@echo off
setlocal DisableDelayedExpansion
set "PANEL_EXPORT_SELF=%~f0"
set "PANEL_EXPORT_ROOT=%~dp0"
powershell.exe -NoLogo -NoProfile -Command "$ErrorActionPreference='Stop'; $s=[IO.File]::ReadAllText($env:PANEL_EXPORT_SELF); $i=$s.IndexOf([string]::Concat('# PANEL','_EXPORT_PAYLOAD')); if($i -lt 0){throw 'Missing export payload'}; & ([scriptblock]::Create($s.Substring($i)))"
set "rc=%errorlevel%"
echo.
if not "%rc%"=="0" echo Export failed. Exit code: %rc%
pause
exit /b %rc%
# PANEL_EXPORT_PAYLOAD
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $env:PANEL_EXPORT_ROOT
$root = [IO.Path]::GetFullPath((Get-Location).Path).TrimEnd('\','/')
$git = (Get-Command git.exe -CommandType Application -ErrorAction Stop).Source
function ReadGit([string]$arguments) {
    $p = New-Object System.Diagnostics.Process
    $p.StartInfo.FileName = $git
    $p.StartInfo.Arguments = $arguments
    $p.StartInfo.WorkingDirectory = $root
    $p.StartInfo.UseShellExecute = $false
    $p.StartInfo.RedirectStandardOutput = $true
    $p.StartInfo.StandardOutputEncoding = [Text.Encoding]::UTF8
    $p.StartInfo.CreateNoWindow = $true
    try {
        if (!$p.Start()) { throw 'Could not start Git.' }
        $value = $p.StandardOutput.ReadToEnd()
        $p.WaitForExit()
        if ($p.ExitCode -ne 0) { throw "Git failed: $arguments (exit $($p.ExitCode))" }
        return $value
    } finally { $p.Dispose() }
}
$repo = [IO.Path]::GetFullPath((ReadGit 'rev-parse --show-toplevel').Trim()).TrimEnd('\','/')
if (![string]::Equals($repo,$root,[StringComparison]::OrdinalIgnoreCase)) { throw 'Place Panel-AI-Export.bat in the Git repository root.' }
$commit = (ReadGit 'rev-parse --short HEAD').Trim()
$paths = (ReadGit 'ls-files -z --cached --others --exclude-standard') -split [char]0
# Only product source and selected root metadata. Extend this list for new source trees.
$sourceTrees = @('panel-api','panel-agent','panel-cli','panel-ui','contracts','installer','tests','docs','.github')
$rootFiles = @('AGENT.md','AGENTS.md','PLAN.md','README.md','LICENSE','LICENSE.md','LICENSE.txt','NOTICE','NOTICE.md','CHANGELOG.md','CONTRIBUTING.md','SECURITY.md','go.mod','go.sum','go.work','go.work.sum','.gitignore','.gitattributes','.editorconfig','.dockerignore','Dockerfile','Makefile','VERSION')
$blockedDirs = @('.git','node_modules','build','dist','coverage','test-results','playwright-report','.cache','.vite','.idea','.vscode','.venv','venv','__pycache__','backups','secrets','credentials','certs','private','logs','.ssh','vendor')
function IsIncluded([string]$path) {
    $parts = $path -split '/'
    $name = $parts[-1]
    if ($parts.Count -eq 1) { if ($rootFiles -notcontains $name) { return $false } }
    elseif ($sourceTrees -notcontains $parts[0]) { return $false }
    # Keep the Go embed placeholder, not compiled frontend assets.
    if ($path -ceq 'panel-api/web/dist/.keep') { return $true }
    foreach ($part in $parts) {
        if ($blockedDirs -contains $part -or $part -match '^\.env(?:\.|$)') { return $false }
    }
    # Preserve authentication source and tests; only exclude sensitive-looking data files.
    $isCode = $name -match '(?i)\.(?:go|ts|tsx|js|jsx|mjs|cjs|py|sh|css|html|sql|md|rs|c|h|cpp|java|cs)$'
    if ((!$isCode -and $name -match '(?i)(?:^|[._-])(secret[s]?|credential[s]?|password[s]?|private[-_]?key|token[s]?)(?:[._-]|$)') -or
        $name -match '^(?:id_rsa|id_ed25519|id_ecdsa|\.npmrc|\.netrc|\.pypirc|\.htpasswd|auth\.json|config\.local\..*|.*\.local\..*)$' -or
        $name -match '(?i)\.(?:pem|key|pfx|p12|crt|cer|der|jks|kdbx|sqlite[0-9]?|sqlite[0-9]?-(?:wal|shm|journal)|db|db-(?:wal|shm|journal)|log|zip|7z|rar|tar|gz|xz|exe|dll|so|o|obj|pyc|dmp|bak|backup)$') { return $false }
    return $true
}
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$parent = [IO.Directory]::GetParent($root)
if ($null -eq $parent) { throw 'Repository cannot be at the drive root.' }
$outDir = Join-Path $parent.FullName 'BlueCloude-AI-Exports'
[IO.Directory]::CreateDirectory($outDir) | Out-Null
if ((Get-Item -LiteralPath $outDir -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Export directory cannot be a symbolic link or junction.' }
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$final = Join-Path $outDir "BlueCloude-source-$commit-$stamp.zip"
$tmp = "$final.partial"
$seen = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
$included = 0
$excluded = 0
$archive = $null
$stream = $null
Write-Host "Exporting working tree based on $commit (including uncommitted source changes)." -ForegroundColor Cyan
try {
    $stream = [IO.File]::Open($tmp,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    $archive = New-Object IO.Compression.ZipArchive($stream,[IO.Compression.ZipArchiveMode]::Create,$true)
    foreach ($path in $paths) {
        if ([string]::IsNullOrEmpty($path) -or !$seen.Add($path)) { continue }
        if (!(IsIncluded $path)) { $excluded++; continue }
        $parts = $path -split '/'
        $full = $root
        $skip = $false
        foreach ($part in $parts) {
            if ($part -eq '.' -or $part -eq '..' -or $part -match '[\\:]' -or !$part) { throw "Unsafe Git path: $path" }
            $full = Join-Path $full $part
            $item = Get-Item -LiteralPath $full -Force -ErrorAction SilentlyContinue
            if ($null -eq $item -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { $skip = $true; break }
        }
        if ($skip -or $item.PSIsContainer) { $excluded++; continue }
        [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,$full,$path,[IO.Compression.CompressionLevel]::Optimal) | Out-Null
        $included++
    }
    $archive.Dispose(); $archive = $null
    $stream.Dispose(); $stream = $null
    if ($included -eq 0) { throw 'No source files found.' }
    $check = [IO.Compression.ZipFile]::OpenRead($tmp)
    try {
        if ($check.Entries.Count -ne $included) { throw 'ZIP entry count mismatch.' }
        foreach ($entry in $check.Entries) {
            $read = $entry.Open()
            try { $read.CopyTo([IO.Stream]::Null) } finally { $read.Dispose() }
        }
    } finally { $check.Dispose() }
    [IO.File]::Move($tmp,$final)
} catch {
    if ($null -ne $archive) { $archive.Dispose() }
    if ($null -ne $stream) { $stream.Dispose() }
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force }
    throw
}
Write-Host 'Export completed.' -ForegroundColor Green
Write-Host "Included: $included | Skipped: $excluded | Size: $([math]::Round((Get-Item -LiteralPath $final).Length / 1KB,1)) KiB"
Write-Host "ZIP: $final"
Write-Warning 'Path-based filtering is not secret scanning. Review the ZIP before sharing; source files can contain secrets.'
Start-Process explorer.exe -ArgumentList ('/select,"' + $final + '"')
