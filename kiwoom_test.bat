@echo off
chcp 65001 >nul
cd /d "%~dp0"
python kiwoom_test.py
pause
