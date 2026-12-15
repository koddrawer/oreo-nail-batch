@echo off
cd /d "%~dp0"
echo === Tao file OreoNailBatch.exe ===
python --version >nul 2>&1 || (echo Chua cai Python. Cai tu https://www.python.org/downloads/ va tick "Add python.exe to PATH", roi chay lai file nay. & pause & exit /b 1)
python -m pip install -U google-genai pillow pyinstaller || (echo Loi khi cai thu vien. & pause & exit /b 1)
python -m PyInstaller --noconfirm --onefile --windowed --name OreoNailBatch --collect-submodules google.genai oreo_nail_batch.py || (echo Loi khi dong goi. & pause & exit /b 1)
copy /y dist\OreoNailBatch.exe . >nul
rmdir /s /q build dist >nul 2>&1
del /q OreoNailBatch.spec >nul 2>&1
echo.
echo XONG: file OreoNailBatch.exe nam ngay trong thu muc nay. Bam dup de mo.
pause
