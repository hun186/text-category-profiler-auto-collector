@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"

set "TEST_MODE=0"
set "SETUP_ONLY=0"
set "GUI_MODE=0"
if /I "%~1"=="--gui" set "GUI_MODE=1"
if /I "%~1"=="--setup-only" set "SETUP_ONLY=1"
if /I "%~2"=="test" set "TEST_MODE=1"
if /I "%~2"=="--test-mode" set "TEST_MODE=1"

set "INPUT_ZIP="
set "BASE_DIR=%~dp0"
if "%SETUP_ONLY%"=="0" if "%GUI_MODE%"=="0" if not "%~1"=="" (
    set "INPUT_ZIP=%~f1"
    set "BASE_DIR=%~dp1"
)

if defined INPUT_ZIP if not exist "%INPUT_ZIP%" (
    echo [ERROR] Input ZIP not found:
    echo %INPUT_ZIP%
    call :maybe_pause
    exit /b 2
)

rem Keep diagnostics outside the repository and preserve existing environments.
set "SETUP_LOG=%TEMP%\article_scraper_setup_%RANDOM%_%RANDOM%.log"
> "%SETUP_LOG%" echo Article scraper: Python environment setup
if errorlevel 1 (
    echo [ERROR] Cannot create a diagnostic log in TEMP: "%TEMP%"
    call :maybe_pause
    exit /b 2
)

set "FAILURE_STAGE=Python 3.10+ discovery"
set "PY_LAUNCHER="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY_LAUNCHER=py -3"
if not defined PY_LAUNCHER (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
    if not errorlevel 1 set "PY_LAUNCHER=python"
)
if not defined PY_LAUNCHER goto :python_not_found

echo [INFO] Python launcher: %PY_LAUNCHER%
%PY_LAUNCHER% -c "import sys; print('Python version:',sys.version); print('Python executable:',sys.executable)" >> "%SETUP_LOG%" 2>&1
if errorlevel 1 goto :error

set "FAILURE_STAGE=Creating .venv"
if not exist ".venv\Scripts\python.exe" (
    if exist ".venv\" (
        set "FAILURE_STAGE=Existing incomplete .venv"
        >> "%SETUP_LOG%" echo An existing .venv directory lacks Scripts\python.exe. It was not deleted or overwritten.
        goto :error
    )
    echo [1/3] Creating local Python environment...
    %PY_LAUNCHER% -m venv .venv >> "%SETUP_LOG%" 2>&1
    if errorlevel 1 goto :error
) else (
    echo [1/3] Reusing existing local Python environment...
)

set "PYTHON_EXE=%CD%\.venv\Scripts\python.exe"
set "FAILURE_STAGE=Validating .venv Python"
"%PYTHON_EXE%" -c "import sys; print('venv executable:',sys.executable)" >> "%SETUP_LOG%" 2>&1
if errorlevel 1 goto :error

set "FAILURE_STAGE=Checking .venv pip"
"%PYTHON_EXE%" -m pip --version >> "%SETUP_LOG%" 2>&1
if errorlevel 1 goto :error

for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "STAMP=%%i"

if "%TEST_MODE%"=="1" (
    set "OUTPUT_PREFIX=Article_Text_Package_TEST"
    set "MODE_NAME=TEST"
) else (
    set "OUTPUT_PREFIX=Article_Text_Package"
    set "MODE_NAME=FULL"
)

set "OUTPUT_DIR=%BASE_DIR%%OUTPUT_PREFIX%_%STAMP%"
set "OUTPUT_ZIP=%BASE_DIR%%OUTPUT_PREFIX%_%STAMP%.zip"
set "LOG_DIR=%BASE_DIR%Article_Scrape_Log_%MODE_NAME%_%STAMP%"

echo [2/3] Installing required packages...
set "FAILURE_STAGE=Installing required packages (requirements-core.txt)"
"%PYTHON_EXE%" -m pip --disable-pip-version-check install -r requirements-core.txt >> "%SETUP_LOG%" 2>&1
if errorlevel 1 goto :error
"%PYTHON_EXE%" -m pip --disable-pip-version-check install -r requirements-optional.txt >> "%SETUP_LOG%" 2>&1
if errorlevel 1 echo [WARN] Optional packages failed to install. Built-in extraction will still be used.

if "%SETUP_ONLY%"=="1" goto :run_gui
"%PYTHON_EXE%" adae_launcher_gui.py
set "RC=%ERRORLEVEL%"
call :maybe_pause
exit /b %RC%

:setup_success
if "%GUI_MODE%"=="1" goto :run_gui

echo.
echo [3/3] Starting article extraction...
echo Completed article TXT files are saved immediately during the ARTICLE stage.
if "%TEST_MODE%"=="1" echo Mode: TEST - 10 results per search index, 20 articles per category.
if "%TEST_MODE%"=="0" echo Mode: FULL - no program-side result or category limit.
echo Output: %OUTPUT_DIR%
echo.

if defined INPUT_ZIP goto :run_with_input
if "%TEST_MODE%"=="1" goto :run_default_test

goto :run_default_full

:run_with_input
if "%TEST_MODE%"=="1" (
    "%PYTHON_EXE%" scrape_articles.py --input-zip "%INPUT_ZIP%" --output-dir "%OUTPUT_DIR%" --output-zip "%OUTPUT_ZIP%" --log-dir "%LOG_DIR%" --workers 6 --per-domain-delay 1.2 --dedupe-scope category --clean-output --test-mode
) else (
    "%PYTHON_EXE%" scrape_articles.py --input-zip "%INPUT_ZIP%" --output-dir "%OUTPUT_DIR%" --output-zip "%OUTPUT_ZIP%" --log-dir "%LOG_DIR%" --workers 6 --per-domain-delay 1.2 --dedupe-scope category --clean-output
)
goto :finished

:run_default_test
"%PYTHON_EXE%" scrape_articles.py --output-dir "%OUTPUT_DIR%" --output-zip "%OUTPUT_ZIP%" --log-dir "%LOG_DIR%" --workers 6 --per-domain-delay 1.2 --dedupe-scope category --clean-output --test-mode
goto :finished

:run_default_full
"%PYTHON_EXE%" scrape_articles.py --output-dir "%OUTPUT_DIR%" --output-zip "%OUTPUT_ZIP%" --log-dir "%LOG_DIR%" --workers 6 --per-domain-delay 1.2 --dedupe-scope category --clean-output

:finished
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
    echo Completed successfully.
) else (
    echo Completed with errors. Check the CSV files in:
    echo %LOG_DIR%
)
echo Output folder: %OUTPUT_DIR%
echo Output ZIP:    %OUTPUT_ZIP%
echo Setup diagnostics: "%SETUP_LOG%"
call :maybe_pause
exit /b %RC%

:setup_success
echo.
echo [OK] Python environment is ready. No article fetching was started.
echo Setup diagnostics: "%SETUP_LOG%"
call :maybe_pause
exit /b 0

:python_not_found
>> "%SETUP_LOG%" echo Python 3.10+ launcher check failed.
>> "%SETUP_LOG%" echo PATH candidate locations:
where py >> "%SETUP_LOG%" 2>&1
where python >> "%SETUP_LOG%" 2>&1
where conda >> "%SETUP_LOG%" 2>&1
echo.
echo [ERROR] No working Python 3.10+ was found in this CMD environment.
where python 2>nul | findstr /I /C:"\Microsoft\WindowsApps\python.exe" >nul
if not errorlevel 1 echo [HINT] WindowsApps\python.exe is usually just a Windows App Execution Alias, not a working Python.
echo [HINT] If Python is installed via Anaconda or Miniconda, open Anaconda Prompt and activate the correct environment.
echo [HINT] Otherwise install Python 3.12 from https://www.python.org/downloads/windows/
echo [HINT] Enable Add Python to PATH if offered, then close and reopen CMD.
goto :error

:error
echo.
echo [ERROR] Failed at stage: %FAILURE_STAGE%
echo Setup diagnostics: "%SETUP_LOG%"
if exist "%SETUP_LOG%" type "%SETUP_LOG%"
echo.
echo [HINT] Python 3.10+ is required. Check disk space, directory permissions, and Windows path length.
echo [HINT] If .venv is incomplete or broken, close running jobs and rename .venv to .venv_backup before retrying.
echo [HINT] If installation fails, check internet/proxy settings and the pip errors above.
call :maybe_pause
exit /b 1

:maybe_pause
if not "%ARTICLE_SCRAPER_NO_PAUSE%"=="1" pause
exit /b 0
