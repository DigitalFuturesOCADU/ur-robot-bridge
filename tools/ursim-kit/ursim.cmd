@echo off
rem Runs ursim.ps1, the URSim kit for Windows. Type: ursim up
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ursim.ps1" %*
