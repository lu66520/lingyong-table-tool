@echo off
rem Rebuild LingYongTable.exe (single file, windowed) with the slim spec.
rem Usage:
rem   - Activate a virtualenv with "pip install -r requirements-build.txt", then run build.bat
rem   - Or set PYTHON to a specific interpreter path: set PYTHON=C:\Python312\python.exe
setlocal
set "ROOT=%~dp0"
set "PY=python"
if defined PYTHON set "PY=%PYTHON%"

"%PY%" -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
  echo [ERROR] PyInstaller not found for "%PY%".
  echo         Run: "%PY%" -m pip install -r requirements-build.txt
  exit /b 1
)

cd /d "%ROOT%"
"%PY%" -m PyInstaller --noconfirm --clean --distpath "%ROOT%build\dist" --workpath "%ROOT%build\work" "%ROOT%LingYongTable.spec"
if errorlevel 1 (
  echo [FAILED] PyInstaller build failed.
  exit /b 1
)
copy /y "%ROOT%build\dist\LingYongTable.exe" "%ROOT%LingYongTable.exe" >nul
echo [OK] Built: %ROOT%LingYongTable.exe
endlocal
