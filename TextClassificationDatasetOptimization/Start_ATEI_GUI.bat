@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "SMOKE="
if /i "%~1"=="--smoke-test" set "SMOKE=--smoke-test"
set "PYTHONDONTWRITEBYTECODE=1"
py -3.11 -c "import tkinter; import sys; assert sys.version_info >= (3,11)" >nul 2>&1
if not errorlevel 1 goto launch_py
python -c "import tkinter; import sys; assert sys.version_info >= (3,11)" >nul 2>&1
if not errorlevel 1 goto launch_python
echo ERROR: Python 3.11 or newer with Tkinter is required.
set "RESULT=1"
goto finish
:launch_py
py -3.11 -m taxonomy_review.task_gui %SMOKE%
set "RESULT=%ERRORLEVEL%"
goto finish
:launch_python
python -m taxonomy_review.task_gui %SMOKE%
set "RESULT=%ERRORLEVEL%"
:finish
if not "%RESULT%"=="0" if not defined SMOKE pause
popd
exit /b %RESULT%
