@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "QT_QPA_PLATFORM=offscreen"
if not exist test_conversation.py exit /b 1
if not exist test_chat.py exit /b 1
if not exist test_team.py exit /b 1
if not exist test_ledger_link.py exit /b 1
call :run -m unittest discover -v || exit /b 1
call :run crash_probe.py || exit /b 1
call :run gui_probe.py || exit /b 1
echo All local checks passed. Live dispatch and MSI are not covered.
exit /b 0

:run
uv run --no-project --python 3.12 --with-requirements requirements.lock python -B %*
exit /b %errorlevel%
