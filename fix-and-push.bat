@echo off
cd /d "%~dp0"

echo === Removendo .git corrompido ===
if exist .git (
    rmdir /s /q .git
    echo .git removido.
)

echo.
echo === Inicializando repositorio ===
git init
git config user.name "Douglas Tanaka"
git config user.email "douglaskengi@gmail.com"

echo.
echo === Adicionando arquivos ===
git add .
git commit -m "feat: hospp-api unificada (hospp + zoho endpoints)"

echo.
echo === Conectando ao GitHub ===
git remote add origin https://github.com/Douglas-Tanaka/hospp-api.git
git branch -M main

echo.
echo === Enviando para o GitHub ===
git push -u origin main

echo.
echo === Concluido! ===
pause
