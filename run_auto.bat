@echo off
cd /d %~dp0
echo ===== %date% %time% ===== >> run_log.txt
python main.py >> run_log.txt 2>&1
git add data >> run_log.txt 2>&1
git commit -m "auto update" >> run_log.txt 2>&1
if exist .git\rebase-merge git rebase --abort >> run_log.txt 2>&1
git fetch origin main >> run_log.txt 2>&1
git rebase --autostash -X theirs origin/main >> run_log.txt 2>&1
git push >> run_log.txt 2>&1
if errorlevel 1 (
  git fetch origin main >> run_log.txt 2>&1
  git rebase --autostash -X theirs origin/main >> run_log.txt 2>&1
  git push >> run_log.txt 2>&1
)
