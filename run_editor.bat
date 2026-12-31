@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=%USERPROFILE%\.venvs\skinforge-share\Scripts\python.exe"
if exist "%PY%" goto ready
python -c "import sys; sys.exit(sys.version_info < (3, 10))" 2>nul
if errorlevel 1 (
  echo 파이썬 3.10 이상이 필요해요. python.org 에서 설치할 때 "Add python.exe to PATH"를 켜 주세요.
  pause
  exit /b 1
)
python -m venv "%USERPROFILE%\.venvs\skinforge-share"
:ready
"%PY%" -c "import anthropic, fastapi, uvicorn, multipart, numpy, PIL, dotenv" 2>nul || "%PY%" -m pip install --prefer-binary -r requirements-editor.txt
"%PY%" -m editor %*
pause
