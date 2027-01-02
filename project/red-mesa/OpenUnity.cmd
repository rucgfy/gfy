@echo off
setlocal DisableDelayedExpansion
set "Project=%~dp0UnityProject"
if not exist "%Project%\Assets\RedMesa\Scenes\Outpost.unity" (
    echo Outpost scene missing. Extract the complete project first.
    pause
    exit /b 1
)
set "Editor=%UNITY_EDITOR_PATH%"
if not "%~1"=="" set "Editor=%~f1"
if not defined Editor set "Editor=%ProgramFiles%\Unity\Hub\Editor\2022.3.62f3\Editor\Unity.exe"
if not exist "%Editor%" goto :missing
for %%F in ("%Editor%") do if /I not "%%~nxF"=="Unity.exe" goto :missing
start "" "%Editor%" -projectPath "%Project%"
exit /b 0
:missing
echo Use Unity Hub to open the UnityProject folder with 2022.3.62f3.
echo Or drag Unity.exe onto this script or set UNITY_EDITOR_PATH to its full path.
pause
exit /b 1
