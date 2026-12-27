@echo off
setlocal
cd /d "%~dp0"
where uv >nul 2>nul
if errorlevel 1 (
    echo Install uv first or follow the Python instructions in README.md.
    pause
    exit /b 1
)
uv run --no-project --python 3.12 --with-requirements requirements.lock python -B studio.py --demo
if errorlevel 1 (
    pause
    exit /b 1
)
