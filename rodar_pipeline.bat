@echo off
REM Executa o pipeline diario do Radar Legislativo e guarda o log em logs\AAAA-MM-DD.log
REM Chamado pelo Agendador de Tarefas do Windows todo dia as 06:00.
chcp 65001 > nul
cd /d "%~dp0"
if not exist logs mkdir logs
set PYTHONIOENCODING=utf-8
set HF_HOME=D:\hf_cache
for /f %%d in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd"') do set HOJE=%%d
D:\venvs\radar\Scripts\python.exe src\pipeline.py --dias 2 >> "logs\%HOJE%.log" 2>&1
