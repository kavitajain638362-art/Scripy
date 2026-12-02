"""Portable release checks. Add --browser to exercise installed Chromium/Edge."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--browser',action='store_true')
args=parser.parse_args()
commands=[[sys.executable,'-m','unittest','discover','-s','tests','-p','test_*.py'],['node','--check','web/app.js']]
commands.extend([['node','--check','web/boot.js'],['node','tests/check_frontend.mjs']])
commands.append(['node','--check','web/admin.js'])
commands.append(['node','--check','web/accounts.js'])
commands.append(['node','tests/check_accounts_frontend.mjs'])
if args.browser:commands.append([sys.executable,'tests/check_browser.py'])
for command in commands:subprocess.run(command,cwd=ROOT,check=True)
json.loads((ROOT/'web/vercel.json').read_text(encoding='utf-8'))
json.loads((ROOT/'deploy/seccomp_profile.json').read_text(encoding='utf-8-sig'))
for name in ['index.html','app.js','accounts.js','boot.js','admin.html','admin.js','admin.css','privacy.html','config.js','styles.css','assets/spider-background.jpg','assets/scripy-wordmark.png','assets/fonts/PressStart2P-Regular.ttf','assets/fonts/Audiowide-Regular.ttf']:
    if not (ROOT/'web'/name).is_file():raise RuntimeError('Missing web asset: '+name)
print('Release checks passed.')
