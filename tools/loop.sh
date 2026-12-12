#!/usr/bin/env bash
# Trenniradar: uuendab andmeid iga tunni 5. minutil ~5,5 tundi järjest,
# seejärel käivitab sama töövoo uuesti (workflow_dispatch GITHUB_TOKENiga),
# nii et ahel ei sõltu GitHubi ebatäpsest schedule'ist ega välisest teenusest.
set -u
LOOP_SECONDS="${LOOP_SECONDS:-19800}"   # 5 h 30 min
END=$(( $(date +%s) + LOOP_SECONDS ))
git config user.name "trenniradar-bot"
git config user.email "trenniradar-bot@users.noreply.github.com"
first=1

run_once() {
  git fetch -q origin main && git reset -q --hard origin/main
  if [ "$first" = 1 ]; then export TELEGRAM_TEST="${TELEGRAM_TEST_INPUT:-false}"; else export TELEGRAM_TEST=false; fi
  python fetch.py || echo "::warning::fetch.py ebaõnnestus"
  git add data/
  if git diff --cached --quiet; then echo "muutusi pole"; return; fi
  git commit -qm "Andmed $(date +'%Y-%m-%d %H:%M')"
  for i in 1 2 3; do
    git push -q origin HEAD:main && return
    git pull -q --rebase origin main || { git rebase --abort; git reset -q --hard origin/main; return; }
  done
}

while :; do
  echo "=== uuendus $(date +'%Y-%m-%d %H:%M %Z')"
  run_once
  first=0
  now=$(date +%s)
  # järgmine HH:05
  next=$(( (now / 3600) * 3600 + 300 ))
  [ "$next" -le "$now" ] && next=$(( next + 3600 ))
  if [ "$next" -ge "$END" ]; then break; fi
  sleep $(( next - now ))
done

echo "=== annan teatepulga edasi"
gh workflow run update.yml --ref main -R "$GITHUB_REPOSITORY" || echo "::error::uue ahela käivitamine ebaõnnestus; schedule taaskäivitab"
