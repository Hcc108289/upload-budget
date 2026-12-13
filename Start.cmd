@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "MODE=--setup"
if /i "%~1"=="--check" set "MODE=--check"
if /i "%~1"=="--no-open" set "MODE=--no-open"
if not exist "start.py" goto missing
if exist "..\runtime\python\python.exe" (
  "..\runtime\python\python.exe" -X utf8 -B start.py --shared --ready >nul 2>&1
  if not errorlevel 1 goto sharedok
)
if exist ".upload-env\Scripts\python.exe" (
  ".upload-env\Scripts\python.exe" -X utf8 -B -c "import sys; sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
  if not errorlevel 1 goto envok
)
where py.exe >nul 2>&1
if not errorlevel 1 (
  py -3 -X utf8 -B -c "import sys; sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
  if not errorlevel 1 goto pyok
)
where python.exe >nul 2>&1
if not errorlevel 1 (
  python -X utf8 -B -c "import sys; sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
  if not errorlevel 1 goto pythonok
)
echo Python 3.11+ required. Use the official Windows installer:
echo https://www.python.org/downloads/windows/
echo Enable the Python launcher and pip, then reopen Start.cmd.
set "RC=2"
goto done
:missing
echo Extract the entire ZIP to a writable folder first.
set "RC=2"
goto done
:sharedok
"..\runtime\python\python.exe" -X utf8 -B start.py --shared %MODE%
goto result
:envok
".upload-env\Scripts\python.exe" -X utf8 -B start.py %MODE%
goto result
:pyok
py -3 -X utf8 -B start.py %MODE%
goto result
:pythonok
python -X utf8 -B start.py %MODE%
:result
set "RC=%ERRORLEVEL%"
:done
popd
if /i "%~1"=="--check" goto report
if "%RC%"=="0" exit /b 0
:report
if not defined UPLOAD_NO_PAUSE pause
exit /b %RC%
