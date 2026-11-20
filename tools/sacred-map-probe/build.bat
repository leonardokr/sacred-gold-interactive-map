@echo off
setlocal
if exist "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars32.bat" (
    call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars32.bat"
) else if exist "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars32.bat" (
    call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars32.bat"
) else (
    echo Visual Studio 2022 x86 compiler not found.
    exit /b 1
)

cd /d "%~dp0"
if not exist "bin" mkdir "bin"
cl.exe /nologo /LD /O2 /W4 /GS- /Fe:bin\sacred-map-probe.dll map_probe.c /link /SUBSYSTEM:WINDOWS,5.01
exit /b %errorlevel%
