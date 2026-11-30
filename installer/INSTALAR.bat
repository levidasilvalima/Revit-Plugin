@echo off
set DEST=%APPDATA%\Autodesk\Revit\Addins\2026
if not exist "%DEST%" mkdir "%DEST%"
xcopy /E /I /Y "%~dp0MoveisLeves" "%DEST%\MoveisLeves" >nul
copy /Y "%~dp0MoveisLeves.addin" "%DEST%\" >nul
echo Plugin Moveis Leves instalado em %DEST%
echo Feche e abra o Revit 2026. Vai aparecer a aba "Moveis Leves".
pause
