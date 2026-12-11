@echo off
setlocal
cd /d "%~dp0"
where git >nul 2>nul || (echo Git for Windows is required.& pause & exit /b 1)
for /f "delims=" %%G in ('git --exec-path') do set "GIT_EXEC=%%G"
for %%G in ("%GIT_EXEC%\..\..\..\bin\bash.exe") do set "BASH=%%~fG"
if not exist "%BASH%" set "BASH=%ProgramFiles%\Git\bin\bash.exe"
if not exist "%BASH%" (echo Git Bash not found. Run bash tools/prepare-home-release.sh in Git Bash.& pause & exit /b 1)
"%BASH%" --noprofile --norc tools/prepare-home-release.sh
set "RC=%ERRORLEVEL%"
echo RELEASE PREPARATION EXIT CODE: %RC%
pause
exit /b %RC%
