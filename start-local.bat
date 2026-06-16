@echo off
cd /d "%~dp0"

echo === Instalando dependencias Python ===
pip install -r requirements.txt

echo.
echo === Iniciando HOSPP API na porta 8000 ===
echo Endpoints hospp:  http://localhost:8000/api/{tab}
echo Endpoints zoho:   http://localhost:8000/api/zoho/{tab}
echo Docs interativas: http://localhost:8000/docs
echo.
echo Configure HOSPP_DB_PATH antes de iniciar:
echo   set HOSPP_DB_PATH=C:\caminho\para\hospp.db
echo.

if "%HOSPP_DB_PATH%"=="" (
    echo AVISO: HOSPP_DB_PATH nao definido! Usando ../hospp.db como padrao.
)

uvicorn api.main:app --reload --port 8000
pause
