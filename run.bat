@echo off
setlocal
cd /d "%~dp0"

if not exist "sample_data\products.csv" (
    echo Generating demo catalogue ...
    python scripts\make_sample_data.py
)

python -m streamlit run app.py
endlocal
