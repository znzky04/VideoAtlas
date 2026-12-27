@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
title VideoAtlas
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
py -3.13 -B -X utf8 "%~dp0assistant\desktop.py" view
if errorlevel 1 pause
