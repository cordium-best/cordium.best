#!/usr/bin/env python3
"""Install only cordium's jobs; retain unrelated user crontab entries."""
import pathlib,re,subprocess
root=pathlib.Path(__file__).resolve().parents[1]
if not re.fullmatch(r'/[A-Za-z0-9_./-]+',str(root)):raise SystemExit('Deployment path must contain no shell metacharacters or spaces')
previous=subprocess.run(['crontab','-l'],text=True,capture_output=True)
if previous.returncode not in (0,1):raise SystemExit(previous.stderr)
content=re.sub(r'(?ms)^# BEGIN cordium operations\n.*?^# END cordium operations\n?','',previous.stdout).rstrip()
block=f'''# BEGIN cordium operations
17 * * * * /usr/bin/python3 {root}/scripts/backup.py 2>&1 | /usr/bin/logger -t cordium-backup
* * * * * /usr/bin/python3 {root}/scripts/check-health.py >/dev/null 2>&1
43 4 * * 0 /usr/bin/python3 {root}/scripts/verify-backup.py 2>&1 | /usr/bin/logger -t cordium-restore-check
# END cordium operations
'''
subprocess.run(['crontab','-'],input=(content+'\n\n' if content else '')+block,text=True,check=True)
print('Installed hourly backups, minute health checks and weekly isolated restore verification.')
