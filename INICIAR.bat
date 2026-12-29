@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Ferramenta de Ligacoes - nao feche esta janela

REM Ambiente proprio (.venv) com Python 3.12 ou 3.13 - versoes mais novas nao funcionam com o Whisper
if exist ".venv\Scripts\python.exe" goto instalar
call :achar_python
if defined PYOK goto criar

echo Python 3.12 nao encontrado. Instalando automaticamente (so para este usuario)...
where winget >nul 2>nul || goto sem_winget
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
call :achar_python
if defined PYOK goto criar

:sem_winget
echo.
echo Nao consegui instalar o Python sozinho.
echo Versoes instaladas neste PC:
py -0 2>nul || echo   ^(nenhuma^)
echo.
echo Instale o Python 3.12: https://www.python.org/downloads/release/python-31210/
echo ^(Windows installer 64-bit, marque "Add python.exe to PATH"^) e rode este arquivo de novo.
pause
exit /b

:criar
echo Criando ambiente (.venv) com %PYOK%...
%PYOK% -m venv .venv
if not exist ".venv\Scripts\python.exe" ( echo Falha ao criar o ambiente. & pause & exit /b )

:instalar
echo Verificando dependencias (na primeira vez demora alguns minutos)...
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 ( echo Erro ao instalar dependencias. Mande um print desta janela. & pause & exit /b )

set HF_HUB_DISABLE_SYMLINKS_WARNING=1
".venv\Scripts\python.exe" -m app.main
pause
exit /b

:achar_python
set PYOK=
for %%V in (3.12 3.13) do (
  if not defined PYOK ( py -%%V -c "print()" >nul 2>nul && set "PYOK=py -%%V" )
)
for %%D in ("%LOCALAPPDATA%\Programs\Python\Python312" "%LOCALAPPDATA%\Programs\Python\Python313" "%ProgramFiles%\Python312" "%ProgramFiles%\Python313" "C:\Python312" "C:\Python313") do (
  if not defined PYOK if exist "%%~D\python.exe" set PYOK="%%~D\python.exe"
)
exit /b
