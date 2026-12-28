@echo off
cd /d %~dp0
echo ===== update all =====

git check-ignore -q .env
if errorlevel 1 (
  echo [STOP] .env is not listed in .gitignore. Fix that first. Nothing was pushed.
  pause
  exit /b 1
)

echo [1/5] main.py - refresh data
python main.py
if errorlevel 1 goto fail

echo [2/5] backtest.py - recalculate backtest
python backtest.py
if errorlevel 1 goto fail

echo [3/5] advisor.py - weekly setting check
python advisor.py --weekly
if errorlevel 1 goto fail

echo [4/5] gap_year.py - yearly gap table for dashboard
python gap_year.py
if errorlevel 1 echo [warn] gap_year.py failed - continuing

echo [5/5] upload to GitHub
git add .
git commit -m "update all"
if exist .git\rebase-merge git rebase --abort
git fetch origin main
git rebase --autostash -X theirs origin/main
git push
if errorlevel 1 (
  git fetch origin main
  git rebase --autostash -X theirs origin/main
  git push
)

echo.
echo Done. The dashboard updates in 1-2 minutes.
pause
exit /b 0

:fail
echo.
echo [ERROR] A step failed. Nothing was pushed. Check the messages above.
pause
exit /b 1
