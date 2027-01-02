param(
    [switch]$NoRestore,
    [switch]$SmokeTest
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot

try {
    Write-Host "==> Building wimgv (Release, warnings as errors)..." -ForegroundColor Cyan
    $buildArgs = @("build", "src\Viewer\Viewer.csproj", "-c", "Release", "-p:TreatWarningsAsErrors=true")
    if ($NoRestore) { $buildArgs += "--no-restore" }
    & dotnet @buildArgs
    if ($LASTEXITCODE -ne 0) { throw "wimgv Release build failed." }

    Write-Host "==> Running automated QA suite..." -ForegroundColor Cyan
    $qaArgs = @("run", "--project", "tests\wimgv.QA\wimgv.QA.csproj", "-c", "Release")
    if ($NoRestore) { $qaArgs += "--no-restore" }
    & dotnet @qaArgs
    if ($LASTEXITCODE -ne 0) { throw "wimgv QA suite failed." }

    if ($SmokeTest) {
        Write-Host "==> Running UI startup smoke test..." -ForegroundColor Cyan
        $exe = Join-Path $repoRoot "src\Viewer\bin\Release\net9.0-windows\Viewer.exe"
        $p = Start-Process -FilePath $exe -PassThru
        $ready = $false
        for ($i = 0; $i -lt 20; $i++) {
            Start-Sleep -Milliseconds 250
            $p.Refresh()
            if ($p.HasExited) { break }
            if ($p.Responding -and $p.MainWindowHandle -ne 0) {
                $ready = $true
                break
            }
        }
        if (!$ready) {
            if (!$p.HasExited) { Stop-Process -Id $p.Id -Force }
            throw "UI smoke test failed (Exited=$($p.HasExited), Responding=$($p.Responding), HWND=$($p.MainWindowHandle))."
        }
        $hwnd = $p.MainWindowHandle
        $null = $p.CloseMainWindow()
        Start-Sleep -Milliseconds 500
        if (!$p.HasExited) { Stop-Process -Id $p.Id -Force }
        Write-Host "[PASS] UI smoke test (HWND=$hwnd, Responding=True)" -ForegroundColor Green
    }

    Write-Host "==> All QA gates passed." -ForegroundColor Green
}
finally {
    Pop-Location
}
