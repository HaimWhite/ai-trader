@echo off
cd /d %~dp0
echo AI model backtest (resumes where it stopped). Close this window to pause.
python ai_backtest.py %*
echo ===== %date% %time% ===== >> ai_backtest_log.txt
git add data >> ai_backtest_log.txt 2>&1
git commit -m "ai backtest" >> ai_backtest_log.txt 2>&1
git push >> ai_backtest_log.txt 2>&1
pause
