@echo off
setlocal enabledelayedexpansion

:: Output file
set OUTPUT=all_code_dump.txt

:: Reset output file
if exist "%OUTPUT%" del "%OUTPUT%"

echo =========================================>>"%OUTPUT%"
echo        FULL PROJECT CODE DUMP            >>"%OUTPUT%"
echo =========================================>>"%OUTPUT%"
echo.>>"%OUTPUT%"

:: Loop through all files
for /r %%F in (*) do (

    :: Skip the output file itself
    if /I not "%%~nxF"=="%OUTPUT%" (

        :: Skip common binary formats
        set "ext=%%~xF"
        if /I not "!ext!"==".exe" if /I not "!ext!"==".dll" if /I not "!ext!"==".png" if /I not "!ext!"==".jpg" if /I not "!ext!"==".jpeg" if /I not "!ext!"==".gif" if /I not "!ext!"==".zip" if /I not "!ext!"==".rar" if /I not "!ext!"==".7z" if /I not "!ext!"==".mp4" if /I not "!ext!"==".mp3" (

            echo =========================================>>"%OUTPUT%"
            echo FILE: %%~nxF >>"%OUTPUT%"
            echo PATH: %%~fF >>"%OUTPUT%"
            echo =========================================>>"%OUTPUT%"
            
            type "%%F" >>"%OUTPUT%" 2>nul
            
            echo.>>"%OUTPUT%"
            echo.>>"%OUTPUT%"
        )
    )
)

echo Done. Output saved to %OUTPUT%
pause