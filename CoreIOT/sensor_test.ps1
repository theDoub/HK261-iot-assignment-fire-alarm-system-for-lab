param([string]$BaseUrl = 'https://app.coreiot.io', [switch]$Manual)
$ErrorActionPreference = 'Stop'
$secureToken = Read-Host 'Enter Fire_Sensor_Test access token' -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureToken)
try { $sensorToken = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr).Trim() }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
if ([string]::IsNullOrWhiteSpace($sensorToken)) { throw 'Token cannot be empty' }
function Send-FireData {
    param([double]$Temperature, [double]$Smoke)
    $body = @{ temperature = $Temperature; smoke = $Smoke } | ConvertTo-Json -Compress
    try {
        Invoke-RestMethod -Method Post -Uri "$($BaseUrl.TrimEnd('/'))/api/v1/$sensorToken/telemetry" -ContentType 'application/json' -Body $body -ErrorAction Stop | Out-Null
    } catch { throw 'Telemetry send failed. Check sensor token, connectivity and CoreIOT endpoint.' }
    Write-Host "Sent: Temperature=$Temperature, Smoke=$Smoke"
}
function Confirm-Step([string]$Expected) {
    if ($Manual) { [void](Read-Host "Verify $Expected on dashboard, then press Enter") }
    else { Start-Sleep -Seconds 5 }
}
try {
    Write-Host 'TEST 1: NORMAL' -ForegroundColor Green
    Send-FireData 28 100
    Confirm-Step 'NORMAL / OFF / OFF; previous alarm cleared'
    Write-Host 'TEST 2: FIRST WARNING' -ForegroundColor Yellow
    Send-FireData 45 150
    Confirm-Step 'WARNING / OFF / OFF'
    Write-Host 'TEST 3: SECOND WARNING' -ForegroundColor Yellow
    Send-FireData 46 200
    Confirm-Step 'WARNING / OFF / OFF'
    Write-Host 'TEST 4: FIRE ALARM' -ForegroundColor Red
    Send-FireData 47 500
    if ($Manual) { Confirm-Step 'FIRE_ALARM / ON / ON; active Critical alarm' } else { Start-Sleep -Seconds 10 }
    Write-Host 'TEST 5: REMOTE BUZZER CONTROL' -ForegroundColor Cyan
    [void](Read-Host 'Click Mute Buzzer, verify FIRE_ALARM / OFF / ON, then press Enter')
    Write-Host 'TEST 6: AUTOMATIC RECOVERY' -ForegroundColor Green
    Send-FireData 28 100
    Confirm-Step 'NORMAL / OFF / OFF; alarm cleared'
    Write-Host 'TEST SEQUENCE COMPLETED - verify dashboard and RPC logs before marking PASS' -ForegroundColor Cyan
} finally { Remove-Variable sensorToken -ErrorAction SilentlyContinue }
