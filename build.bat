@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
    echo Usage: build.bat v0.9.4
    echo First install: python -m pip install -c scripts\build-constraints.txt . pyinstaller
    exit /b 2
)
python scripts\build_release.py --tag "%~1"
exit /b %errorlevel%
