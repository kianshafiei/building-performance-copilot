@echo off
cd /d "%~dp0"
set LOG=%~dp0build_log.txt
echo build %date% %time% > "%LOG%"
set DOTNET=dotnet
if exist "%LOCALAPPDATA%\Microsoft\dotnet\dotnet.exe" set DOTNET="%LOCALAPPDATA%\Microsoft\dotnet\dotnet.exe"
%DOTNET% build src\BpcRevit.csproj -c Release -o out >> "%LOG%" 2>&1
if not exist out\BpcRevit.dll (echo BUILD FAILED >> "%LOG%" & exit /b 1)
set ADDINS=%APPDATA%\Autodesk\Revit\Addins\2027
mkdir "%ADDINS%\BpcRevit" 2>nul
copy /y out\BpcRevit.dll "%ADDINS%\BpcRevit\" >> "%LOG%"
copy /y BpcRevit.addin "%ADDINS%\" >> "%LOG%"
echo INSTALLED >> "%LOG%"
