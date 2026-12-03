@echo off
rem ============================================================================
rem  Builds the HomsScanner installer for 32-bit (x86) and/or 64-bit (x64) Windows.
rem
rem    build_windows.bat              64-bit  -> dist\HomsScanner-Setup-x64.exe
rem    build_windows.bat x86          32-bit  -> dist\HomsScanner-Setup-x86.exe
rem                                   (the 32-bit build runs on 32-bit AND 64-bit Windows)
rem    build_windows.bat x86 3.8      32-bit built with Python 3.8  (needed for Windows 7 32-bit)
rem    build_windows.bat all          both of the above
rem
rem  IMPORTANT: a PyInstaller .exe has the SAME bitness as the Python that builds it.
rem  So the 32-bit build needs a 32-bit Python (python.org "Windows installer (32-bit)").
rem  Run this on a Windows PC with Python 3.10+ (employees do NOT need Python, only this build PC).
rem ============================================================================
setlocal EnableExtensions
cd /d "%~dp0"

set "ARCH=%~1"
set "PYVER=%~2"
if "%ARCH%"=="" set "ARCH=x64"

if /i "%ARCH%"=="all" (
    set "HOMS_NOPAUSE=1"
    call "%~f0" x64 || goto :fail
    call "%~f0" x86 %PYVER% || goto :fail
    echo.
    echo DONE: dist\HomsScanner-Setup-x64.exe  and  dist\HomsScanner-Setup-x86.exe
    set "HOMS_NOPAUSE="
    pause
    exit /b 0
)

set "BITS="
if /i "%ARCH%"=="x86" set "BITS=32"
if /i "%ARCH%"=="x64" set "BITS=64"
if not defined BITS (
    echo Unknown architecture "%ARCH%". Use: x64, x86 or all.
    goto :fail
)
if "%BITS%"=="32" (set "ARCH=x86") else (set "ARCH=x64")

rem ---- pick a Python with the right bitness -------------------------------------
set "PY="
if defined PYVER (set "PYSEL=-%PYVER%-%BITS%") else (set "PYSEL=-3-%BITS%")
where py >nul 2>nul
if not errorlevel 1 (
    py %PYSEL% -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PY=py %PYSEL%"
)
if not defined PY (
    python -c "import struct,sys; sys.exit(0 if struct.calcsize('P')*8==%BITS% else 1)" >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY (
    echo.
    echo [ERROR] No %BITS%-bit Python found on this PC.
    echo         Install the "Windows installer (%BITS%-bit)" from python.org ^(you can keep the other one too^),
    echo         then run this file again.
    goto :fail
)
echo Building %ARCH% ^(%BITS%-bit^) with: %PY%

rem ---- virtual environment (one per architecture) ----------------------------------
set "VENV=.venv-build-%ARCH%"
if not exist "%VENV%\Scripts\python.exe" (
    %PY% -m venv "%VENV%" || goto :fail
)
set "VPY=%VENV%\Scripts\python.exe"
"%VPY%" -c "import struct,sys; sys.exit(0 if struct.calcsize('P')*8==%BITS% else 1)" || (
    echo [ERROR] The folder %VENV% was created with a different Python bitness. Delete it and run again.
    goto :fail
)
"%VPY%" -m pip install -q -r requirements.txt -r requirements-twain.txt -r requirements-build.txt || goto :fail

rem ---- build the .exe ---------------------------------------------------------------
"%VPY%" packaging\make_icon.py || goto :fail
"%VPY%" -m PyInstaller --noconfirm --clean --distpath "dist\%ARCH%" --workpath "build\%ARCH%" packaging\HomsScanner.spec || goto :fail
"%VPY%" packaging\check_arch.py "dist\%ARCH%\HomsScanner\HomsScanner.exe" %ARCH% || goto :fail

rem ---- build the installer (needs Inno Setup 6.3 or newer) ---------------------------
where iscc >nul 2>nul
if errorlevel 1 (
    if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" (set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe") else if exist "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe" (set "ISCC=%LocalAppData%\Programs\Inno Setup 6\ISCC.exe")
) else (
    set "ISCC=iscc"
)
if defined ISCC (
    "%ISCC%" /DArch=%ARCH% packaging\HomsScanner.iss || goto :fail
    echo.
    echo DONE: dist\HomsScanner-Setup-%ARCH%.exe  ^(give this single file to the employees^)
) else (
    echo.
    echo Built dist\%ARCH%\HomsScanner\HomsScanner.exe. Install Inno Setup 6 ^(jrsoftware.org^) and run again to get the Setup file.
)
if not defined HOMS_NOPAUSE pause
exit /b 0

:fail
echo.
echo Build failed. Read the messages above.
if not defined HOMS_NOPAUSE pause
exit /b 1
