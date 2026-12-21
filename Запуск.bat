@echo off
chcp 65001 >nul
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "%~dp0Запуск.pyw"
) else (
    python "%~dp0app.py"
)
