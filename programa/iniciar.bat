@echo off
cd /d "%~dp0"
rem Sin administrador por defecto: no hace falta para capturar,
rem clicar ni para la sonda de solo lectura. El programa solo
rem lo pide una vez si el juego corre elevado y Windows
rem bloquea los clics/teclas.
:preparar
set "VPY=.venv\Scripts\python.exe"
set "LOG=instalacion.log"
if exist "%VPY%" goto verificar
echo Preparando el programa por primera vez, espera...
echo. >> "%LOG%"
echo ==== %date% %time% creando entorno ==== >> "%LOG%"
set "PY=python"
python --version >nul 2>&1
if not errorlevel 1 goto crear
set "PY=py"
py --version >nul 2>&1
if not errorlevel 1 goto crear
echo No se encontro Python en esta computadora.
echo Instala Python desde python.org y vuelve a abrir iniciar.bat
echo No se encontro Python. >> "%LOG%"
pause
exit /b 1
:crear
%PY% -m venv .venv >> "%LOG%" 2>&1
if exist "%VPY%" goto verificar
echo No se pudo preparar el programa.
echo Revisa el archivo instalacion.log y mandaselo a Natalia.
pause
exit /b 1
:verificar
"%VPY%" -c "import cv2, numpy, mss, PIL, pynput, playwright" >nul 2>&1
if not errorlevel 1 goto correr
echo Instalando lo que falta, espera...
echo. >> "%LOG%"
echo ==== %date% %time% instalando dependencias ==== >> "%LOG%"
"%VPY%" -m pip install --upgrade pip >> "%LOG%" 2>&1
"%VPY%" -m pip install -r requirements.txt >> "%LOG%" 2>&1
"%VPY%" -c "import cv2, numpy, mss, PIL, pynput, playwright" >nul 2>&1
if not errorlevel 1 goto correr
echo No se pudo instalar lo que falta.
echo Revisa el archivo instalacion.log y mandaselo a Natalia.
pause
exit /b 1
:correr
"%VPY%" idleon_minijuegos.py
pause
