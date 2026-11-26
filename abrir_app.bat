@echo off
REM Abre a interface de tarjamento de rostos (dois cliques neste arquivo).
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Ambiente virtual nao encontrado. Rode antes, nesta pasta:
    echo     python -m venv .venv
    echo     .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" app_tarjamento.py
