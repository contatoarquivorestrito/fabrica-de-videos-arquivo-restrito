@echo off
chcp 65001 >nul
title FABRICA DE VIDEOS - F0 - GRAVACAO DE VOZ (Fifine)
cd /d "%~dp0"
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set CARIMBO=%%i
set ARQUIVO=voz_usuario_%CARIMBO%.wav
echo.
echo  Gravando o microfone Fifine em: %ARQUIVO%
echo  48 kHz, 16 bits, mono, sem compressao.
echo.
echo  ===============================================
echo   GRAVANDO - leia a FOLHA_DE_LEITURA.txt
echo   Pressione Q nesta janela para encerrar.
echo  ===============================================
echo.
"D:\FABRICA_ARQUIVO_RESTRITO\02_FERRAMENTAS\FFmpeg\bin\ffmpeg.exe" -hide_banner -loglevel warning -stats -f dshow -audio_buffer_size 50 -i audio="Microfone (fifine Microphone)" -ar 48000 -ac 1 -c:a pcm_s16le -t 360 -n "%ARQUIVO%"
echo.
echo  Gravacao encerrada: %ARQUIVO%
echo  Pode fechar esta janela.
pause
