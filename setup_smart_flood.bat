@echo off
setlocal EnableDelayedExpansion
title Smart Flood Monitoring System - One-Click Setup (Group B12)
color 0B

echo ============================================================================
echo   SMART FLOOD MONITORING SYSTEM (DEC0151 - Group B12)
echo   Automated Windows Setup Script
echo ============================================================================
echo.
echo This script will:
echo   1. Install Git, Python 3.12, and Arduino IDE via Windows Package Manager
echo   2. Add Git and Python permanently to System/User PATH
echo   3. Clone the repository directly to C:\smart-flood-monitoring (branch: main)
echo      (Avoids reserved folders like System32, Program Files, or OneDrive)
echo   4. Create a Python virtual environment (.venv) and install all libraries
echo   5. Create a one-click launcher (run_dashboard.bat) inside C:\smart-flood-monitoring
echo.
pause

:: ----------------------------------------------------------------------------
:: 1. Define clean, non-reserved project directory on C:\ drive
:: ----------------------------------------------------------------------------
set "TARGET_DIR=C:\smart-flood-monitoring"
set "REPO_URL=https://github.com/endframe-exe/smart-flood-monitoring.git"

echo.
echo [STEP 1/5] Checking Windows Package Manager (winget)...
where winget >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] winget is not available on this Windows PC.
    echo Please update "App Installer" from the Microsoft Store and re-run this file.
    pause
    exit /b 1
)

:: ----------------------------------------------------------------------------
:: 2. Install Git, Python 3.12, and Arduino IDE
:: ----------------------------------------------------------------------------
echo.
echo [STEP 2/5] Installing Git, Python 3.12, and Arduino IDE...
winget install --id Git.Git -e --source winget --accept-package-agreements --accept-source-agreements
winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements
winget install --id ArduinoSA.IDE.stable -e --source winget --accept-package-agreements --accept-source-agreements

:: ----------------------------------------------------------------------------
:: 3. Refresh PATH immediately & save permanently to User PATH
:: ----------------------------------------------------------------------------
echo.
echo [STEP 3/5] Updating and verifying PATH environment variables...

for /f "tokens=2*" %%A in ('reg query "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" /v Path 2^>nul') do set "SYS_PATH=%%B"
for /f "tokens=2*" %%A in ('reg query "HKCU\Environment" /v Path 2^>nul') do set "USR_PATH=%%B"
set "PATH=%SYS_PATH%;%USR_PATH%;C:\Program Files\Git\cmd;C:\Program Files\Git\bin;%LocalAppData%\Programs\Python\Python312;%LocalAppData%\Programs\Python\Python312\Scripts"

powershell -NoProfile -Command ^
  "$userPath = [Environment]::GetEnvironmentVariable('Path', 'User');" ^
  "$addPaths = @('C:\Program Files\Git\cmd', \"$env:LocalAppData\Programs\Python\Python312\", \"$env:LocalAppData\Programs\Python\Python312\Scripts\");" ^
  "foreach ($p in $addPaths) { if ((Test-Path $p) -and ($userPath -notlike \"*$p*\")) { $userPath = \"$userPath;$p\" } };" ^
  "[Environment]::SetEnvironmentVariable('Path', $userPath.Trim(';'), 'User')"

where git >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Git installed, but PATH needs a fresh shell. Close this window and double-click setup_smart_flood.bat once more.
    pause
    exit /b 1
)

where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python installed, but PATH needs a fresh shell. Close this window and double-click setup_smart_flood.bat once more.
    pause
    exit /b 1
)

git --version
python --version

:: ----------------------------------------------------------------------------
:: 4. Clone Repository into C:\smart-flood-monitoring on branch 'main'
:: ----------------------------------------------------------------------------
echo.
echo [STEP 4/5] Cloning repository into %TARGET_DIR% (branch: main)...

if exist "%TARGET_DIR%\.git" (
    echo Project already exists at %TARGET_DIR%. Pulling latest updates from main...
    cd /d "%TARGET_DIR%"
    git checkout main
    git pull origin main
) else (
    if exist "%TARGET_DIR%" (
        rmdir /s /q "%TARGET_DIR%"
    )
    git clone -b main "%REPO_URL%" "%TARGET_DIR%"
    if %errorlevel% neq 0 (
        echo [ERROR] Clone failed. Make sure the GitHub repository is set to Public and internet is connected.
        pause
        exit /b 1
    )
    cd /d "%TARGET_DIR%"
)

:: ----------------------------------------------------------------------------
:: 5. Create .venv, install dependencies, and create run_dashboard.bat
:: ----------------------------------------------------------------------------
echo.
echo [STEP 5/5] Creating virtual environment (.venv) and installing Python packages...
cd /d "%TARGET_DIR%"

if not exist ".venv" (
    python -m venv .venv
)

call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip

if exist "dashboard\requirements.txt" (
    pip install -r dashboard\requirements.txt
) else (
    pip install streamlit pyserial pandas
)

(
echo @echo off
echo cd /d "C:\smart-flood-monitoring"
echo call ".venv\Scripts\activate.bat"
echo streamlit run dashboard\app.py
echo pause
) > "%TARGET_DIR%\run_dashboard.bat"

echo.
echo ============================================================================
echo   SETUP COMPLETE!
echo   Project Path   : %TARGET_DIR%  (Branch: main)
echo   Run Anytime    : Double-click %TARGET_DIR%\run_dashboard.bat
echo ============================================================================
echo.
set /p LAUNCH_NOW="Launch the Smart Flood Monitoring Dashboard right now? (Y/N): "
if /i "%LAUNCH_NOW%"=="Y" (
    start "" cmd /c "%TARGET_DIR%\run_dashboard.bat"
)

pause