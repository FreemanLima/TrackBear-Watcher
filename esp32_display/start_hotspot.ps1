# Starts Windows 11 Mobile Hotspot without needing to open the Settings app.
# Safe to run at login via Task Scheduler with:
#   powershell.exe -WindowStyle Hidden -ExecutionPolicy Bypass -File "C:\Users\User\Documents\Projects\WriteTracking\esp32_display\start_hotspot.ps1"

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

[Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime] | Out-Null
[Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null

# Wait briefly at login until an active internet connection profile exists
$profile = $null
for ($i = 0; $i -lt 15; $i++) {
    $profile = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
    if ($null -ne $profile) { break }
    Start-Sleep -Seconds 2
}

if ($null -eq $profile) {
    Write-Output "No active internet connection profile found; exiting."
    exit 1
}

# Ensure Wi-Fi radio is ON first
$null = Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus])
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
foreach ($radio in $radios) {
    if ($radio.Kind -eq 'WiFi' -and $radio.State -ne 'On') {
        $null = Await ($radio.SetStateAsync('On')) ([Windows.Devices.Radios.RadioAccessStatus])
        Start-Sleep -Seconds 3
    }
}

$mgr = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($profile)
Write-Output "Using profile: $($profile.ProfileName) | Initial state: $($mgr.TetheringOperationalState)"

if ($mgr.TetheringOperationalState -eq 'On') {
    Write-Output "Mobile Hotspot is already On."
    exit 0
}

if ($mgr.TetheringOperationalState -eq 'InTransition') {
    Write-Output "Waiting for hotspot transition to settle..."
    for ($i = 0; $i -lt 10; $i++) {
        Start-Sleep -Seconds 2
        if ($mgr.TetheringOperationalState -ne 'InTransition') { break }
    }
}

if ($mgr.TetheringOperationalState -ne 'On') {
    $result = Await ($mgr.StartTetheringAsync()) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])
    Write-Output "Start result: $($result.Status) $($result.AdditionalErrorMessage)"
} else {
    Write-Output "Mobile Hotspot is now On."
}
