@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d %~dp0
set R=after_close_report.txt
echo ===== after close %date% %time% ===== > %R%

git check-ignore -q .env
if errorlevel 1 (
  echo [STOP] .env is not listed in .gitignore. Nothing was done.
  exit /b 1
)
if exist .git\rebase-merge git rebase --abort

echo [1/9] check_files
echo. >> %R% & echo ### 1. check_files >> %R%
python check_files.py >> %R% 2>&1

echo [2/9] main.py (can take a while)
echo. >> %R% & echo ### 2. main.py >> %R%
python main.py >> %R% 2>&1

echo [3/9] backtest.py
echo. >> %R% & echo ### 3. backtest.py >> %R%
python backtest.py >> %R% 2>&1

echo [4/9] ai_backtest.py --v-only
echo. >> %R% & echo ### 4. ai_backtest --v-only >> %R%
python ai_backtest.py --v-only >> %R% 2>&1

echo [5/9] M check: codeknow status
echo. >> %R% & echo ### 5. codeknow status >> %R%
python codeknow.py >> %R% 2>&1

echo [6/9] M build + FT sync
echo. >> %R% & echo ### 6. codeknow --build / --ft-sync >> %R%
python codeknow.py --build >> %R% 2>&1
python codeknow.py --ft-sync >> %R% 2>&1

echo [7/9] FT history (preview only)
echo. >> %R% & echo ### 7. fix_ft_history preview >> %R%
python fix_ft_history.py >> %R% 2>&1

echo [8/9] grid status
echo. >> %R% & echo ### 8. usd_grid --status >> %R%
python usd_grid.py --status >> %R% 2>&1

echo [9/9] upload to GitHub
echo. >> %R% & echo ### 9. git >> %R%
set G=after_close_git.txt
echo git log > %G%
git rm --cached -q after_close_report.txt >> %G% 2>&1
git rm --cached -q after_close_git.txt >> %G% 2>&1
git add . >> %G% 2>&1
git reset -q -- after_close_report.txt after_close_git.txt >> %G% 2>&1
git commit -m "after close update" >> %G% 2>&1
git fetch origin main >> %G% 2>&1
git rebase --autostash -X theirs origin/main >> %G% 2>&1
git push >> %G% 2>&1
if errorlevel 1 (
  git fetch origin main >> %G% 2>&1
  git rebase --autostash -X theirs origin/main >> %G% 2>&1
  git push >> %G% 2>&1
)
git status -sb >> %G% 2>&1
git stash list >> %G% 2>&1
type %G% >> %R%

echo ===== done %date% %time% ===== >> %R%
echo.
echo Done. Send after_close_report.txt to Claude.
exit /b 0
