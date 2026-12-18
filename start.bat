@echo off
rem Game Tracker launcher. Usage:
rem   start.bat                     run everything on this PC and open the dashboard
rem   start.bat agent --server URL --token TOKEN    report to a home server instead
rem With uv installed (https://docs.astral.sh/uv/) it runs through uv, which also fetches a Python that fits.
rem Without uv it sets up a venv with your own Python 3.11 to 3.14.
setlocal
cd /d "%~dp0"
where uv >nul 2>nul && goto uv

rem The venv lives in a short path: Python can't load compiled modules from very long paths.
set "VENV=%LOCALAPPDATA%\GameTracker\venv"
rem A venv from before Game Tracker needed Python 3.11 is made again.
if exist "%VENV%\Scripts\python.exe" "%VENV%\Scripts\python.exe" -c "import sys; sys.exit(not (3, 11) <= sys.version_info[:2] < (3, 15))" || rmdir /s /q "%VENV%"
if exist "%VENV%\Scripts\python.exe" goto install
echo Setting up Python environment in %VENV% ...
for %%V in (3.13 3.12 3.14 3.11) do py -%%V -c "" >nul 2>nul && (py -%%V -m venv "%VENV%" && goto install)
python -c "import sys; sys.exit(not (3, 11) <= sys.version_info[:2] < (3, 15))" >nul 2>nul && python -m venv "%VENV%" && goto install
echo Game Tracker needs Python 3.11 to 3.14, or uv, which fetches a Python itself. To install uv:
echo   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
pause
exit /b 1

:install
"%VENV%\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt || (pause & exit /b 1)
"%VENV%\Scripts\python.exe" -m gametracker %*
exit /b

:uv
rem uv keeps its environment in a short path too, and installs what pyproject.toml lists.
set "UV_PROJECT_ENVIRONMENT=%LOCALAPPDATA%\GameTracker\uv-env"
uv sync --no-dev --quiet || (pause & exit /b 1)
uv run --no-sync gametracker %*
