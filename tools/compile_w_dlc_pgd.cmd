@echo off
call "C:\Program Files (x86)\Microsoft Visual Studio\2019\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 exit /b 1
cd /d "%~dp0"
cl /nologo /O2 /D_CRT_SECURE_NO_WARNINGS /Ilibkirk w_dlc_read_pgd.c libkirk\AES.c libkirk\SHA1.c libkirk\bn.c libkirk\ec.c libkirk\amctrl.c libkirk\kirk_engine.c /Fe:w_dlc_read_pgd.exe
