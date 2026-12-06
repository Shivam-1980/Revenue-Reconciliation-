# Stops this project's backend (port 8000) together with its serve.py supervisor, so the next start is a NEW backend
# process and begins with an empty current workspace (reset_initial_data.py runs for every new backend).
# Only a python process running uvicorn / serve.py is stopped; anything else on port 8000 is left alone.
param([int]$Port = 8000)
$listeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
if ($listeners.Count -eq 0) { Write-Host "No backend is running on port $Port."; exit 0 }
function Is-Backend($p) { $p -and $p.Name -like 'python*' -and $p.CommandLine -match 'uvicorn|serve\.py' }
$toStop = New-Object System.Collections.Generic.List[int]
foreach ($l in $listeners) {
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($l.OwningProcess)" -ErrorAction SilentlyContinue
    if (-not (Is-Backend $p)) { Write-Host "Port $Port is used by another program (pid $($l.OwningProcess)); not stopping it."; continue }
    while (Is-Backend $p) {
        if (-not $toStop.Contains([int]$p.ProcessId)) { $toStop.Add([int]$p.ProcessId) }
        $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($p.ParentProcessId)" -ErrorAction SilentlyContinue
    }
}
# Supervisors first (they would restart the backend), then the server itself.
for ($i = $toStop.Count - 1; $i -ge 0; $i--) { Stop-Process -Id $toStop[$i] -Force -ErrorAction SilentlyContinue }
for ($t = 0; $t -lt 20; $t++) {
    if (-not (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)) { Write-Host "Previous backend stopped."; exit 0 }
    Start-Sleep -Milliseconds 500
}
Write-Host "Port $Port is still in use."
exit 0
