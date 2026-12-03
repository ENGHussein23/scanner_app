@echo off
rem 32-bit build (runs on 32-bit and 64-bit Windows). Optional argument: Python version, e.g. 3.8 for Windows 7.
call "%~dp0build_windows.bat" x86 %*
