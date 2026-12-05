@echo off
rem Wanderers volunteer tool for Windows: tools\wanderers.cmd <command> [args], from cmd.exe or PowerShell.
rem The same commands as tools/wanderers.sh. It runs tools\wanderers_helper.py with WANDERERS_PYTHON if set, else the
rem Python setup saved in .wanderers\python, else the py launcher (py -3), else python. Nothing else.
rem In cmd.exe, quote a note that holds & | < or >. (tools\wanderers.ps1 does the same where PowerShell scripts may run.)
setlocal
set "HERE=%~dp0"
rem A fixed word for the desk's setup counts (DESK_BACKEND.md, "Client details").
set "WANDERERS_SHELL=cmd"
set "PY=%WANDERERS_PYTHON%"
if "%PY%"=="" if exist "%HERE%..\.wanderers\python" set /p PY=<"%HERE%..\.wanderers\python"
if not "%PY%"=="" goto run
where py >nul 2>nul
if errorlevel 1 goto plain
py -3 -I "%HERE%wanderers_helper.py" %*
exit /b %ERRORLEVEL%
:plain
set "PY=python"
:run
"%PY%" -I "%HERE%wanderers_helper.py" %*
exit /b %ERRORLEVEL%
