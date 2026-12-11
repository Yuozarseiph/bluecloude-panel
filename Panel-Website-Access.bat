@echo off
setlocal DisableDelayedExpansion
set "BLUECLOUDE_WEBSITE_SELF=%~f0"
powershell.exe -NoLogo -NoProfile -Command "$ErrorActionPreference='Stop'; $s=[IO.File]::ReadAllText($env:BLUECLOUDE_WEBSITE_SELF); $i=$s.IndexOf([string]::Concat('# BLUECLOUDE','_WEBSITE_PAYLOAD')); if($i -lt 0){throw 'Missing payload'}; & ([scriptblock]::Create($s.Substring($i)))"
set "rc=%errorlevel%"
if not "%rc%"=="0" echo Website access failed. Exit code: %rc%
pause
exit /b %rc%
# BLUECLOUDE_WEBSITE_PAYLOAD
$ErrorActionPreference = 'Stop'
$domain = (Read-Host 'Local website domain [bluecloude.test]').Trim()
if (!$domain) { $domain = 'bluecloude.test' }
if ($domain.Length -gt 253 -or $domain -cnotmatch '^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+test$') { throw 'Enter a lowercase .test domain.' }
$server = '192.168.250.10'; $user = 'yousef'; $port = 22; $key = ''
$configPath = Join-Path $env:LOCALAPPDATA 'HostingPanelSSH\settings.json'
if (Test-Path -LiteralPath $configPath -PathType Leaf) {
    $cfg = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    if ($cfg.Server -and $cfg.Server -match '^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$') { $server = [string]$cfg.Server }
    if ($cfg.User -and $cfg.User -match '^[A-Za-z_][A-Za-z0-9_.-]{0,63}$') { $user = [string]$cfg.User }
    $n = 0
    if ([int]::TryParse([string]$cfg.SshPort,[ref]$n) -and $n -ge 1 -and $n -le 65535) { $port = $n }
    if ($cfg.IdentityFile -is [string] -and $cfg.IdentityFile) { $key = [Environment]::ExpandEnvironmentVariables($cfg.IdentityFile) }
}
$ssh = (Get-Command ssh.exe -CommandType Application -ErrorAction Stop).Source
if ($key -and !(Test-Path -LiteralPath $key -PathType Leaf)) { throw "Identity file not found: $key" }
# Only the hosts edit is elevated. Never override an existing conflicting mapping.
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
        [IO.File]::AppendAllText($path,"`r`n127.0.0.1`t$domain`t# BlueCloude local website`r`n",[Text.Encoding]::ASCII)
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
$argsSSH = @('-N','-p',[string]$port,'-o','ExitOnForwardFailure=yes','-o','ServerAliveInterval=20','-o','ServerAliveCountMax=3','-o','StrictHostKeyChecking=ask','-o','ForwardAgent=no','-L','127.0.0.1:8080:127.0.0.1:8080','-L','127.0.0.1:8444:127.0.0.1:8444')
if ($key) { $argsSSH += @('-i',$key,'-o','IdentitiesOnly=yes') }
$argsSSH += "$user@$server"
Write-Host "HTTP:  http://${domain}:8080/" -ForegroundColor Green
Write-Host "HTTPS: https://${domain}:8444/" -ForegroundColor Green
Write-Host 'Keep this SSH window open. The existing panel SSH window can stay open.'
Write-Host 'HTTPS uses a local self-signed certificate. Verify it before trusting it.'
Write-Host 'Press Ctrl+C to close only this website tunnel.'
& $ssh @argsSSH
if ($LASTEXITCODE -ne 0) { throw "SSH exited with code $LASTEXITCODE" }
