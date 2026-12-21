@echo off
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw muisrecorder.py) || (start "" pythonw muisrecorder.py)
