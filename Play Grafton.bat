@echo off
REM Launch the Grafton Farmhouse walkthrough (needs Python installed)
cd /d "%~dp0"
start "" http://localhost:8642
python -m http.server 8642
pause
