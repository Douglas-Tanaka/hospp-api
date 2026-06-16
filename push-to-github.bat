@echo off
cd /d "%~dp0"

echo === Inicializando Git ===
git init
git add .
git commit -m "feat: hospp-api unificada (hospp + zoho endpoints)"

echo.
echo === Conectando ao GitHub ===
git remote remove origin 2>nul
git remote add origin https://github.com/Douglas-Tanaka/hospp-api.git
git branch -M main
git push -u origin main

echo.
echo === PRONTO! ===
echo Repositorio: https://github.com/Douglas-Tanaka/hospp-api
pause
