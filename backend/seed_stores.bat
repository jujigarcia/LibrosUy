@echo off
REM Tareas semanales de LibrosUy (tarea "LibrosUy Nuevas Librerias" del Programador de tareas de Windows):
REM  1. Busca librerias nuevas en OpenStreetMap (quedan ocultas hasta revisarlas).
REM  2. Actualiza los descuentos con tarjeta de cada libreria (scrape_discounts.py).
cd /d "%~dp0"
if not exist logs mkdir logs
set PYTHONIOENCODING=utf-8
echo === %date% %time% ===>> "logs\nuevas_librerias.log"
"%~dp0venv\Scripts\python.exe" seed_stores.py >> "logs\nuevas_librerias.log" 2>&1
echo === %date% %time% ===>> "logs\descuentos.log"
"%~dp0venv\Scripts\python.exe" scrape_discounts.py >> "logs\descuentos.log" 2>&1
