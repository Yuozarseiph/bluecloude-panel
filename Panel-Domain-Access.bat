@echo off
setlocal DisableDelayedExpansion
set "BLUECLOUDE_PANEL_SELF=%~f0"
powershell.exe -NoLogo -NoProfile -Command "$ErrorActionPreference='Stop'; $s=[IO.File]::ReadAllText($env:BLUECLOUDE_PANEL_SELF); $i=$s.IndexOf([string]::Concat('# BLUECLOUDE','_PANEL_PAYLOAD')); if($i -lt 0){throw 'Missing payload'}; & ([scriptblock]::Create($s.Substring($i)))"
set "rc=%errorlevel%"
if not "%rc%"=="0" echo Panel domain setup failed. Exit code: %rc%
pause
exit /b %rc%
# BLUECLOUDE_PANEL_PAYLOAD
$ErrorActionPreference = 'Stop'
$domain = (Read-Host 'Configured management domain [panel.bluecloude.test]').Trim()
if (!$domain) { $domain = 'panel.bluecloude.test' }
if ($domain.Length -gt 253 -or $domain -cnotmatch '^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+test$') { throw 'Enter the configured lowercase .test management domain.' }
$rawPort = (Read-Host 'Existing local panel tunnel port [8443]').Trim()
if (!$rawPort) { $rawPort = '8443' }
$port = 0
if (![int]::TryParse($rawPort,[ref]$port) -or $port -lt 1024 -or $port -gt 65535 -or $port -in @(8080,8444)) { throw 'Invalid panel port.' }
$hostsAction = @'
$ErrorActionPreference = 'Stop'
try {
    $domain = '__DOMAIN__'
    $path = Join-Path $env:SystemRoot 'System32\drivers\etc\hosts'
    $found = $false
    foreach ($line in [IO.File]::ReadAllLines($path)) {
        $parts = (($line -split '#',2)[0].Trim() -split '\s+')
        if ($parts.Length -lt 2) { continue }
        if ($parts[1..($parts.Length-1)] -contains $domain) {
            if ($parts[0] -ne '127.0.0.1') { throw "Conflicting hosts mapping for $domain. Review the existing entry; no changes made." }
            $found = $true
        }
    }
    if (!$found) {
        $backup = "$path.bluecloude-$(Get-Date -Format 'yyyyMMdd-HHmmss-fff').bak"
        Copy-Item -LiteralPath $path -Destination $backup -ErrorAction Stop
        [IO.File]::AppendAllText($path,"`r`n127.0.0.1`t$domain`t# BlueCloude management panel`r`n",[Text.Encoding]::ASCII)
    }
    & ipconfig.exe /flushdns | Out-Null
    exit 0
} catch { Write-Host $_.Exception.Message -ForegroundColor Red; [void](Read-Host 'Press Enter'); exit 1 }
'@
$hostsAction = $hostsAction.Replace('__DOMAIN__',$domain)
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($hostsAction))
Write-Host "Preparing local DNS mapping for $domain (Windows administrator approval required)." -ForegroundColor Cyan
$p = Start-Process -FilePath "$PSHOME\powershell.exe" -ArgumentList @('-NoLogo','-NoProfile','-EncodedCommand',$encoded) -Verb RunAs -Wait -PassThru
if ($p.ExitCode -ne 0) { throw 'Hosts setup failed or was cancelled.' }
$url = "https://${domain}:${port}/"
Write-Host "Management URL: $url" -ForegroundColor Green
Write-Host 'Keep the existing panel SSH tunnel open (Panel-SSH option 4). This script does not create another tunnel.'
Write-Host 'The panel certificate is local and self-signed. Compare the SHA256 fingerprint on the server before trusting it.'
if ((Read-Host 'Open panel in the browser? [y/N]') -match '^(?i:y|yes)$') { Start-Process $url }
