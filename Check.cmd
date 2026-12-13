@echo off
setlocal DisableDelayedExpansion
call "%~dp0Start.cmd" --check
exit /b %ERRORLEVEL%
