# Install the 8 Dec 2026 failover fixes on a router that the 5 Dec kit set up, and check them (Windows PowerShell).
#   powershell -ExecutionPolicy Bypass -File .\apply-router-fixes.ps1 192.168.1.1
# Run once, after the first IntentQoS Start has installed the router. Asks for the router password
# (router_password in the kit settings file) a few times. Needs the OpenSSH client (built into Windows 10/11).
param([string]$Router = "192.168.1.1")
$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12   # GitHub needs TLS 1.2
$ProgressPreference = "SilentlyContinue"
$url = "https://raw.githubusercontent.com/Aryan221224/intentqos/main/intentqos/failover.py"
$tmp = Join-Path $env:TEMP "intentqos-failover.py"
Write-Host "1/4 downloading the fixed failover watcher"
Invoke-WebRequest -UseBasicParsing $url -OutFile $tmp
if (-not (Select-String -Path $tmp -Pattern "_clean_stale" -Quiet)) { throw "the download is not the fixed version" }
Write-Host "2/4 copying it to the router at $Router"
# cmd's type passes the bytes unchanged (a PowerShell pipe would re-encode the file)
cmd /c "type `"$tmp`" | ssh root@$Router `"cat > /usr/lib/intentqos/intentqos/failover.py`""
if ($LASTEXITCODE -ne 0) { throw "copy failed" }
Write-Host "3/4 restarting IntentQoS on the router"
ssh "root@$Router" "/etc/init.d/intentqos restart"
Write-Host "4/4 checking"
ssh "root@$Router" "grep -q _clean_stale /usr/lib/intentqos/intentqos/failover.py && echo '  fix installed' || echo '  FIX NOT INSTALLED'; sleep 5; pgrep -f intentqos.daemon >/dev/null && echo '  engine running' || echo '  ENGINE NOT RUNNING: logread -e intentqos'"
Remove-Item $tmp
