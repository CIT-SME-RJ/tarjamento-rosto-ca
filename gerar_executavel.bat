@echo off
REM Gera a pasta dist\Tarjamento com o programa (Tarjamento.exe), que roda sem Python.
REM Para distribuir, copie a pasta dist\Tarjamento inteira (por pen drive ou rede).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Ambiente virtual nao encontrado. Rode antes, nesta pasta:
    echo     python -m venv .venv
    echo     .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)
REM A pasta dist\Tarjamento e apagada e recriada. Nao deixa apagar videos por engano.
dir /b /a-d "dist\Tarjamento\entrada" "dist\Tarjamento\saida" 2>nul | findstr . >nul && (
    echo Ha arquivos em dist\Tarjamento\entrada ou dist\Tarjamento\saida.
    echo A pasta dist\Tarjamento sera apagada e recriada. Mova esses arquivos antes.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install -q pyinstaller==6.22.3 || goto erro

REM Garante o modelo de reconhecimento facial (baixa e confere o hash, se faltar),
REM para o executavel nao precisar de internet.
".venv\Scripts\python.exe" -c "import tarjar_rostos as t; t.obter_reconhecedor()" || goto erro

".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed ^
    --name Tarjamento --specpath build ^
    --collect-data deface ^
    --collect-all imageio_ffmpeg ^
    --collect-submodules imageio.plugins ^
    --add-data "%~dp0modelos\face_recognition_sface_2021dec.onnx;modelos" ^
    --exclude-module skimage --exclude-module scipy --exclude-module matplotlib ^
    app_tarjamento.py || goto erro

mkdir "dist\Tarjamento\entrada" 2>nul
mkdir "dist\Tarjamento\saida" 2>nul
copy /y "COMO_USAR.txt" "dist\Tarjamento\" >nul
echo.
echo Pronto: dist\Tarjamento\Tarjamento.exe
pause
exit /b 0

:erro
echo.
echo Algo deu errado. Veja as mensagens acima.
pause
exit /b 1
