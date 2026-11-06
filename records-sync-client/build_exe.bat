@echo off
REM Build eHCMSRecordsSync.exe on a Windows machine with Python 3.11 or 3.12 installed.
REM Output: dist\eHCMSRecordsSync.exe  (single file, no Python needed on hospital PCs)

python -m venv .venv || goto :error
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements-dev.txt || goto :error

pyinstaller --onefile --console --name eHCMSRecordsSync --clean recsync_main.py || goto :error

echo.
echo Built: dist\eHCMSRecordsSync.exe
goto :eof

:error
echo Build failed.
exit /b 1
