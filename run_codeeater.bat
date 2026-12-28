@echo off
cd /d %~dp0
echo ===== %date% %time% (codeeater apply) ===== >> codeeater_log.txt
python codeeater.py --apply >> codeeater_log.txt 2>&1
set APPLY_RC=%errorlevel%
python ai_backtest.py --v-only >> codeeater_log.txt 2>&1
git add data >> codeeater_log.txt 2>&1
git commit -m "codeeater weekly" >> codeeater_log.txt 2>&1
git fetch origin main >> codeeater_log.txt 2>&1
git rebase --autostash -X theirs origin/main >> codeeater_log.txt 2>&1
git push >> codeeater_log.txt 2>&1
rem 마지막 git 결과가 아니라 '적용' 의 결과를 이 작업의 결과로 남겨요 (예전엔 git push 가 할 일 없음으로 1 을 내서 실패처럼 보였어요)
exit /b %APPLY_RC%
