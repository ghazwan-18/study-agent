@echo off
cd /d "%~dp0"
set PY=py
where py >nul 2>nul || set PY=python
%PY% -m pip install -r requirements.txt || goto fail
%PY% -m streamlit run app.py
goto end
:fail
echo.
echo Install Python from python.org first, and check your internet connection.
:end
pause
