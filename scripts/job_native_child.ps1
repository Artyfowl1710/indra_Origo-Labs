param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('child', 'escaped')]
    [string]$Role,
    [Parameter(Mandatory = $true)]
    [string]$Directory
)

$ErrorActionPreference = 'Stop'
$Directory = [System.IO.Path]::GetFullPath($Directory)
$process = Get-Process -Id $PID
$created = ([DateTimeOffset]$process.StartTime.ToUniversalTime()).ToUnixTimeMilliseconds() / 1000.0
$receipt = [ordered]@{ pid = $PID; created = $created }
$receiptPath = Join-Path $Directory ($Role + '.json')
$temporaryPath = $receiptPath + '.tmp'
$encoding = [System.Text.UTF8Encoding]::new($false)
[System.IO.File]::WriteAllText($temporaryPath, ($receipt | ConvertTo-Json -Compress), $encoding)
[System.IO.File]::Move($temporaryPath, $receiptPath)

if ($Role -eq 'child') {
    $python = $env:ORIGO_PROCESS_FIXTURE_PYTHON
    if (-not $python -or -not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw 'The disposable Python fixture runtime was not provided.'
    }
    $fixture = Join-Path $PSScriptRoot 'job_lifetime_fixture.py'
    $arguments = '-u "{0}" leaf "{1}"' -f $fixture, $Directory
    Start-Process -FilePath $python -ArgumentList $arguments -WindowStyle Hidden | Out-Null
}

while ($true) {
    Start-Sleep -Milliseconds 100
}
