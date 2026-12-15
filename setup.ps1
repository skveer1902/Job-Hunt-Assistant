# Job Hunt Assistant - one-step setup for Windows.
# Run it by double-clicking setup.bat. Safe to run again: it skips finished steps.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Fail($text) { Write-Host "`n$text" -ForegroundColor Red; exit 1 }

# 1. Python 3.10+ (looks on PATH, in the py launcher, and in the usual install folders)
Step "Checking Python"

function Test-Python($exe, $extra) {
    # Returns "3.12" etc. if this Python runs, else $null.
    try {
        $v = & $exe @extra -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and $v -match '^\d+\.\d+$') { return $v }
    } catch { }
    return $null
}

function Find-Python {
    $candidates = @()
    foreach ($ver in @("3.13", "3.12", "3.11", "3.10", "3")) { $candidates += ,@("py", "-$ver") }
    foreach ($name in @("python", "python3")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source -notmatch "WindowsApps") { $candidates += ,@($cmd.Source) }
    }
    $patterns = @(
        "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe",
        "$env:ProgramFiles\Python3*\python.exe",
        "C:\Python3*\python.exe",
        "$env:USERPROFILE\anaconda3\python.exe", "$env:USERPROFILE\miniconda3\python.exe",
        "$env:LOCALAPPDATA\anaconda3\python.exe", "$env:LOCALAPPDATA\miniconda3\python.exe",
        "$env:ProgramData\anaconda3\python.exe", "$env:ProgramData\miniconda3\python.exe",
        "$env:USERPROFILE\anaconda3\envs\*\python.exe", "$env:USERPROFILE\.conda\envs\*\python.exe"
    )
    foreach ($pattern in $patterns) {
        foreach ($f in @(Get-ChildItem -Path $pattern -ErrorAction SilentlyContinue | Sort-Object FullName -Descending)) {
            $candidates += ,@($f.FullName)
        }
    }
    $script:tooOld = @()
    foreach ($c in $candidates) {
        $exe = $c[0]; $extra = @($c | Select-Object -Skip 1)
        if ($exe -eq "py" -and -not (Get-Command py -ErrorAction SilentlyContinue)) { continue }
        $v = Test-Python $exe $extra
        if (-not $v) { continue }
        if ([version]$v -ge [version]"3.10") { return ,$c }
        $script:tooOld += "$v ($exe)"
    }
    return $null
}

$py = Find-Python
if (-not $py) {
    if ($script:tooOld.Count) {
        Write-Host ("Found Python " + ($script:tooOld -join ", ") + ", but the app needs 3.10 or newer.") -ForegroundColor Yellow
    } else {
        Write-Host "Python isn't installed (or Windows can't find it)." -ForegroundColor Yellow
    }
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        $answer = Read-Host "Install Python 3.12 now? It's free and takes about a minute. [Y/n]"
        if ($answer.Trim() -eq "" -or $answer.Trim().ToLower().StartsWith("y")) {
            Write-Host "Installing Python 3.12 for your user account..."
            winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
            $py = Find-Python
        }
    }
}
if (-not $py) {
    Fail "Python 3.10 or newer is needed. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH' on the first screen), then run setup.bat again."
}
$pyArgs = @($py | Select-Object -Skip 1)
Write-Host ("Using Python " + (Test-Python $py[0] $pyArgs) + " (" + $py[0] + ")")

# 2. Virtual environment and packages
$venvPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Step "Creating a virtual environment (.venv)"
    & $py[0] @pyArgs -m venv .venv
    if ($LASTEXITCODE -ne 0) { Fail "Could not create the virtual environment." }
}
# A running copy of the app locks its files, so close it before updating.
try { & taskkill /IM jobhunt.exe /T /F 2>$null | Out-Null } catch { }
Step "Installing packages (the first time takes a minute or two)"
& $venvPy -m pip install --quiet --upgrade pip
& $venvPy -m pip install --quiet -e ".[dev]"
if ($LASTEXITCODE -ne 0) { Fail "Package installation failed. If the app is open in another window, close that window, then run setup.bat again. Otherwise check your internet connection." }

# 3. AI key -> .env (typed here, hidden, never shown or sent anywhere else)
if (-not (Test-Path ".env")) {
    Step "Choose the AI that writes your cover letters"
    Write-Host "  1) Gemini - free tier with daily limits (key: https://aistudio.google.com/apikey)"
    Write-Host "  2) Claude - pay as you go (key: https://console.anthropic.com/settings/keys)"
    Write-Host "Everything else in the app (scores, job search, email, tracking) works without any key."
    $choice = Read-Host "Type 1 or 2 and press Enter (Enter = 1)"
    $provider = if ($choice.Trim() -eq "2") { "claude" } else { "gemini" }
    $secure = Read-Host "Paste your $provider API key and press Enter (input is hidden; just press Enter to skip)" -AsSecureString
    $key = [System.Net.NetworkCredential]::new("", $secure).Password.Trim()
    $content = Get-Content ".env.example" -Raw
    $content = $content.Replace("JOBHUNT_AI_PROVIDER=gemini", "JOBHUNT_AI_PROVIDER=$provider")
    if ($provider -eq "claude") {
        $content = $content.Replace("GEMINI_API_KEY=your-key-here", "GEMINI_API_KEY=")
        if ($key) { $content = $content.Replace("ANTHROPIC_API_KEY=", "ANTHROPIC_API_KEY=$key") }
    } elseif ($key) {
        $content = $content.Replace("GEMINI_API_KEY=your-key-here", "GEMINI_API_KEY=$key")
    }
    [System.IO.File]::WriteAllText((Join-Path $PSScriptRoot ".env"), $content, (New-Object System.Text.UTF8Encoding $false))
    if ($key) { Write-Host "Saved to .env (this file is never uploaded to GitHub). You can switch AI any time in the app." }
    else { Write-Host "Skipped. Add a key later by editing .env." -ForegroundColor Yellow }
}

# 3b. Older setups: offer the free Gemini key if .env has none
if ((Test-Path ".env") -and -not ((Get-Content ".env" -Raw) -match "(?m)^GEMINI_API_KEY=.+")) {
    Step "Optional: free Gemini key"
    Write-Host "Cover letters can use Gemini's free tier. Get a key at https://aistudio.google.com/apikey"
    $secure = Read-Host "Paste your Gemini API key and press Enter (hidden; Enter to skip)" -AsSecureString
    $key = [System.Net.NetworkCredential]::new("", $secure).Password.Trim()
    if ($key) {
        $content = (Get-Content ".env" -Raw) -replace "(?m)^GEMINI_API_KEY=.*\r?\n?", ""
        $content = $content.TrimEnd() + "`r`nGEMINI_API_KEY=$key`r`nJOBHUNT_AI_PROVIDER=gemini`r`n"
        [System.IO.File]::WriteAllText((Join-Path $PSScriptRoot ".env"), $content, (New-Object System.Text.UTF8Encoding $false))
        Write-Host "Saved. Cover letters will use Gemini; you can switch in the app."
    }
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
Step "Opening Job Hunt Assistant in your browser"
Write-Host "Keep this window open while you use it. Next time, just double-click start.bat."
Write-Host "Prefer the terminal? Double-click chat.bat."
if ((Get-Content ".env" -Raw) -match "your-key-here") {
    Write-Host "Cover letters need an AI key (Gemini is free): add it to .env, then restart." -ForegroundColor Yellow
}
& (Join-Path $PSScriptRoot ".venv\Scripts\jobhunt.exe") ui
