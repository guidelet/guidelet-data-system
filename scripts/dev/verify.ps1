$ErrorActionPreference = "Stop"

function Invoke-VerifyStep {
    param(
        [Parameter(Mandatory = $true)]
        [int]$Number,

        [Parameter(Mandatory = $true)]
        [string]$Name,

        [Parameter(Mandatory = $true)]
        [string[]]$CommandArguments
    )

    Write-Host ("[{0}/4] {1}" -f $Number, $Name)

    $previousErrorPreference = $ErrorActionPreference

    try {
        # Capture native stderr without treating it as a terminating error.
        $ErrorActionPreference = "Continue"

        $stepOutput = @(
            & docker exec -i guidelet-app-1 @CommandArguments 2>&1
        )

        # Native commands update the global LASTEXITCODE.
        # Do not create a local variable with that name.
        $stepExitCode = $global:LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousErrorPreference
    }

    if ($null -eq $stepExitCode) {
        $stepExitCode = 1
    }

    if ($stepExitCode -ne 0) {
        $stepOutput | ForEach-Object {
            Write-Host ([string]$_)
        }

        Write-Host ("VERIFY FAIL: {0}; exit={1}" -f $Name, $stepExitCode)
        exit $stepExitCode
    }

    $stepOutput | Select-Object -Last 8 | ForEach-Object {
        Write-Host ([string]$_)
    }

    Write-Host ("PASS: {0}; exit=0" -f $Name)
}

Invoke-VerifyStep -Number 1 -Name "Ruff" -CommandArguments @(
    "ruff", "check", "."
)

Invoke-VerifyStep -Number 2 -Name "Alembic upgrade" -CommandArguments @(
    "flask", "db", "upgrade"
)

Invoke-VerifyStep -Number 3 -Name "Model and migration match" -CommandArguments @(
    "flask", "db", "check"
)

Invoke-VerifyStep -Number 4 -Name "Pytest" -CommandArguments @(
    "python", "-m", "pytest", "-q", "--tb=short", "tests/"
)

Write-Host "VERIFY PASS: ruff, upgrade, db check, pytest; exit=0"
exit 0