#!/usr/bin/env python3
"""Local watchdog; records/alerts in syslog. External monitoring is still required."""
import json,os,pathlib,subprocess,time,urllib.request
os.umask(0o077)
root=pathlib.Path.home()/'cordium-backup'/'scheduled';root.mkdir(parents=True,exist_ok=True,mode=0o700)
state=root/'health.json';previous=json.loads(state.read_text()) if state.exists() else {}
issues=[]
try:
 with urllib.request.urlopen('https://cordium.best/healthz',timeout=15) as r:
  if r.status!=200 or json.load(r).get('status')!='ok':issues.append('Public health check failed')
except Exception:issues.append('Public health endpoint unreachable')
try:
 backup=json.loads((root/'status.json').read_text())
 if not backup.get('ok') or time.time()-backup.get('last_success',0)>3*3600:issues.append('Backup failed or is older than three hours')
except Exception:issues.append('Backup status missing')
free=__import__('shutil').disk_usage(root)
if free.free<max(2*1073741824,free.total*0.05):issues.append('Disk space below reserve')
failures=previous.get('consecutive_failures',0)+1 if issues else 0
value={'checked_at':int(time.time()),'ok':not issues,'issues':issues,'consecutive_failures':failures}
temp=state.with_suffix('.tmp');temp.write_text(json.dumps(value)+'\n');temp.replace(state)
if failures==3 or failures>3 and failures%60==0:subprocess.run(['logger','-p','user.err','-t','cordium-watchdog','; '.join(issues)],check=True)
elif not issues and previous.get('consecutive_failures',0)>=3:subprocess.run(['logger','-t','cordium-watchdog','Health checks recovered'],check=True)
print(json.dumps(value))
raise SystemExit(1 if issues else 0)
