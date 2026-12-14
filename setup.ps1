# Job Hunt Assistant - one-step setup for Windows.
# Run it by double-clicking setup.bat. Safe to run again: it skips finished steps.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Fail($text) { Write-Host "`n$text" -ForegroundColor Red; exit 1 }

# 1. Python 3.10+
Step "Checking Python"
$py = $null
foreach ($spec in @("py|-3", "python")) {
    $candidate = [string[]]($spec -split "\|")
    if (Get-Command $candidate[0] -ErrorAction SilentlyContinue) {
        $cmdArgs = @($candidate | Select-Object -Skip 1)
        try {
            $ok = & $candidate[0] @cmdArgs -c "import sys; print(sys.version_info >= (3, 10))" 2>$null
            if ($LASTEXITCODE -eq 0 -and $ok -eq "True") { $py = $candidate; break }
        } catch { }
    }
}
if (-not $py) {
    Fail "Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run setup.bat again."
}
$pyArgs = @($py | Select-Object -Skip 1)
Write-Host (& $py[0] @pyArgs --version)

# 2. Virtual environment and packages
$venvPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Step "Creating a virtual environment (.venv)"
    & $py[0] @pyArgs -m venv .venv
    if ($LASTEXITCODE -ne 0) { Fail "Could not create the virtual environment." }
}
Step "Installing packages (the first time takes a minute or two)"
& $venvPy -m pip install --quiet --upgrade pip
& $venvPy -m pip install --quiet -e ".[dev]"
if ($LASTEXITCODE -ne 0) { Fail "Package installation failed. Check your internet connection and run setup.bat again." }

# 3. API key -> .env (typed here, hidden, never shown or sent anywhere else)
if (-not (Test-Path ".env")) {
    Step "Anthropic API key"
    Write-Host "Get one at https://console.anthropic.com/ (API keys)."
    $secure = Read-Host "Paste your API key and press Enter (input is hidden; just press Enter to skip)" -AsSecureString
    $key = [System.Net.NetworkCredential]::new("", $secure).Password.Trim()
    $content = Get-Content ".env.example" -Raw
    if ($key) { $content = $content.Replace("your-key-here", $key) }
    [System.IO.File]::WriteAllText((Join-Path $PSScriptRoot ".env"), $content, (New-Object System.Text.UTF8Encoding $false))
    if ($key) { Write-Host "Saved to .env (this file is never uploaded to GitHub)." }
    else { Write-Host "Skipped. Add it later by editing .env." -ForegroundColor Yellow }
}

# 4. CV
if (-not (Test-Path "data\cv.md")) {
    Step "Your CV"
    Copy-Item "data\cv.example.md" "data\cv.md"
    Write-Host "Notepad will open data\cv.md. Replace the example with your own CV (plain text is fine), save, and close Notepad to continue."
    Start-Process notepad.exe -ArgumentList "data\cv.md" -Wait
}

# 5. Quick self-test
Step "Running the tests"
& $venvPy -m pytest -q
if ($LASTEXITCODE -ne 0) { Write-Host "Some tests failed; the app may still work." -ForegroundColor Yellow }

# 6. Start
$hasKey = (Get-Content ".env" -Raw) -notmatch "your-key-here"
if ($hasKey) {
    Step "Starting the assistant"
    Write-Host "Paste a job posting link, or ask for your applications. Type 'exit' to quit."
    Write-Host "Next time, just double-click start.bat."
    & (Join-Path $PSScriptRoot ".venv\Scripts\jobhunt.exe") chat
} else {
    Step "Setup finished"
    Write-Host "Add your API key to .env, then double-click start.bat to chat." -ForegroundColor Yellow
    & (Join-Path $PSScriptRoot ".venv\Scripts\jobhunt.exe") list
}
