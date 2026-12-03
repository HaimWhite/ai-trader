@echo off
cd /d %~dp0
echo ===== %date% %time% (ai backtest, leftover time) ===== >> ai_backtest_log.txt
python ai_backtest.py --leftover >> ai_backtest_log.txt 2>&1
git add data >> ai_backtest_log.txt 2>&1
git commit -m "ai backtest" >> ai_backtest_log.txt 2>&1
git push >> ai_backtest_log.txt 2>&1
