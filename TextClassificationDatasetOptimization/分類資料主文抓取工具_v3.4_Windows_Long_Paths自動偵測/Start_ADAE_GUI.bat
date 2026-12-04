@echo off
setlocal
call "%~dp0run_scraper.bat" --gui
exit /b %ERRORLEVEL%
