param([string]$BaseUrl = 'https://app.coreiot.io', [switch]$Manual)
$ErrorActionPreference = 'Stop'
$secureToken = Read-Host 'Enter Fire_Sensor_Test access token' -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureToken)
try { $sensorToken = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr).Trim() }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
if ([string]::IsNullOrWhiteSpace($sensorToken)) { throw 'Token cannot be empty' }
function Send-FireData {
    param([Nullable[double]]$Temperature = $null, [Nullable[double]]$Smoke = $null)
    $payload = @{}
    if ($null -ne $Temperature) { $payload.temperature = [double]$Temperature }
    if ($null -ne $Smoke) { $payload.smoke = [double]$Smoke }
    if ($payload.Count -eq 0) { throw 'At least one of Temperature or Smoke must be provided' }
    $body = $payload | ConvertTo-Json -Compress
    try {
        Invoke-RestMethod -Method Post -Uri "$($BaseUrl.TrimEnd('/'))/api/v1/$sensorToken/telemetry" -ContentType 'application/json' -Body $body -ErrorAction Stop | Out-Null
    } catch { throw 'Telemetry send failed. Check sensor token, connectivity and CoreIOT endpoint.' }
    Write-Host "Sent: $body"
}
function Confirm-Step([string]$Expected) {
    if ($Manual) { [void](Read-Host "Verify $Expected on dashboard, then press Enter") }
    else { Start-Sleep -Seconds 5 }
}
try {
    Write-Host 'TEST 1: NORMAL BASELINE (3 samples to ensure clean initial state)' -ForegroundColor Green
    for ($i = 0; $i -lt 3; $i++) { Send-FireData -Temperature 28 -Smoke 100; Start-Sleep -Seconds 1 }
    Confirm-Step 'NORMAL / OFF / OFF; no active alarm'

    Write-Host 'TEST 2: TRANSIENT SPIKE (1 abnormal -> 1 normal, must NOT trigger alarm)' -ForegroundColor Yellow
    Send-FireData -Temperature 45 -Smoke 150
    Confirm-Step 'WARNING (count=1) / OFF / OFF'
    Send-FireData -Temperature 28 -Smoke 100
    Confirm-Step 'NORMAL (count=0) / OFF / OFF; 0 alarms created'

    Write-Host 'TEST 3: PARTIAL TELEMETRY + 3-CYCLE ACTIVATION' -ForegroundColor Red
    Send-FireData -Smoke 500
    Confirm-Step 'WARNING (count=1, smoke-only fault resilience) / OFF / OFF'
    Send-FireData -Temperature 46 -Smoke 200
    Confirm-Step 'WARNING (count=2) / OFF / OFF'
    Send-FireData -Temperature 47 -Smoke 500
    if ($Manual) { Confirm-Step 'FIRE_ALARM (count=3) / ON / ON; active Critical alarm' } else { Start-Sleep -Seconds 10 }

    Write-Host 'TEST 4: REMOTE MUTE + POST-MUTE ABNORMAL RESILIENCE' -ForegroundColor Cyan
    [void](Read-Host 'Click Mute Buzzer, verify FIRE_ALARM / OFF / ON, then press Enter')
    Send-FireData -Temperature 48 -Smoke 520
    Confirm-Step 'FIRE_ALARM / OFF / ON (buzzer must stay muted; no duplicate alarm)'

    Write-Host 'TEST 4b: INVALID SMOKE SENTINEL (smoke=-1 must NOT clear the alarm)' -ForegroundColor Magenta
    Send-FireData -Smoke -1
    Confirm-Step 'FIRE_ALARM / OFF / ON (smoke=-1 alone is dropped; state untouched)'
    Send-FireData -Temperature 28 -Smoke -1
    Confirm-Step 'FIRE_ALARM / OFF / ON (invalid smoke must NOT advance recovery count)'

    Write-Host 'TEST 5: ANTI-FLAPPING & 3-CYCLE AUTOMATIC RECOVERY' -ForegroundColor Green
    Send-FireData -Temperature 28 -Smoke 100
    Confirm-Step 'FIRE_ALARM / OFF / ON (1 normal sample must NOT clear alarm yet)'
    Send-FireData -Temperature 28 -Smoke 100
    Confirm-Step 'FIRE_ALARM / OFF / ON (2nd normal sample)'
    Send-FireData -Temperature 28 -Smoke 100
    Confirm-Step 'NORMAL / OFF / OFF; alarm cleared'

    Write-Host 'TEST SEQUENCE COMPLETED - verify dashboard and RPC logs before marking PASS' -ForegroundColor Cyan
} finally { Remove-Variable sensorToken -ErrorAction SilentlyContinue }
