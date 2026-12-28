@echo off
rem Sets up Blender for the station twin on Windows. Double-click it.
rem To choose a Blender yourself, drag its blender.exe onto this file.
setlocal EnableDelayedExpansion
set "BLENDER=%~1"
if not defined BLENDER (
  for /d %%D in ("%ProgramFiles%\Blender Foundation\Blender *") do if exist "%%D\blender.exe" set "BLENDER=%%D\blender.exe"
)
if not defined BLENDER if exist "%ProgramFiles(x86)%\Steam\steamapps\common\Blender\blender.exe" set "BLENDER=%ProgramFiles(x86)%\Steam\steamapps\common\Blender\blender.exe"
if not defined BLENDER (
  echo Blender was not found. Install Blender 5.2 LTS or newer from blender.org.
  echo If it is somewhere unusual, drag its blender.exe onto this file.
  goto :failed
)
tasklist /fi "imagename eq blender.exe" 2>nul | find /i "blender.exe" >nul
if not errorlevel 1 (
  echo Blender is open. Save your work and close it, then run this again.
  goto :failed
)
"%BLENDER%" -b --python-exit-code 1 -P "%~dp0setup_station.py"
if errorlevel 1 goto :failed
pause
exit /b 0
:failed
echo.
echo Setup did not finish.
pause
exit /b 1
