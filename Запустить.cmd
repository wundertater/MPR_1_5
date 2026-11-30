@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -3 -c "import sys; sys.exit(sys.version_info[:2] < (3, 7))" >nul 2>&1
if errorlevel 1 goto use_python
py -3 -B -X utf8 main.py %*
goto done
:use_python
python -c "import sys; sys.exit(sys.version_info[:2] < (3, 7))" >nul 2>&1
if errorlevel 1 goto missing_python
python -B -X utf8 main.py %*
:done
set "run_code=%errorlevel%"
pause
exit /b %run_code%
:missing_python
echo Для запуска установите Python 3.7 или новее с python.org и включите Add python.exe to PATH.
pause
exit /b 1
