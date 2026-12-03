@echo off
rem Builds BOTH installers: dist\HomsScanner-Setup-x64.exe and dist\HomsScanner-Setup-x86.exe
call "%~dp0build_windows.bat" all %*
