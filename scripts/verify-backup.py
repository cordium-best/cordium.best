import hashlib,json,os,sqlite3,subprocess,tarfile,pathlib,shutil,uuid
root=pathlib.Path(__file__).resolve().parents[1]
folder=pathlib.Path.home()/'cordium-backup'/'scheduled'
archive=folder/json.loads((folder/'status.json').read_text())['archive']
with archive.open('rb') as data:
 if hashlib.file_digest(data,'sha256').hexdigest()!=archive.with_suffix(archive.suffix+'.sha256').read_text().split()[0]:raise RuntimeError('Archive checksum mismatch')
with tarfile.open(archive,'r:gz') as tar:
 manifest=json.load(tar.extractfile('manifest.json'))
 with tar.extractfile('cordium.sqlite3') as source:
  check='''import sys,hashlib,json,os,sqlite3
path=os.environ['DATABASE'];h=hashlib.sha256()
with open(path,'wb') as f:
 while chunk:=sys.stdin.buffer.read(1024*1024):f.write(chunk);h.update(chunk)
assert h.hexdigest()==os.environ['SNAPSHOT_SHA256']
from app import app,db
c=app.test_client()
with db() as d:
 assert d.execute('PRAGMA quick_check').fetchall()[0][0]=='ok'
 rows=d.execute('SELECT id,html FROM projects').fetchall()
 assert len(rows)==int(os.environ['SNAPSHOT_PROJECTS'])
 for row in rows:
  r=c.get('/'+row['id']);assert r.status_code==200 and r.get_data(as_text=True)==row['html']
  assert 'sandbox allow-scripts allow-forms' in r.headers['Content-Security-Policy']
print('PASS: isolated restore, archive digest, SQLite integrity, project content, and sandbox headers for',len(rows),'projects')
'''
  volume='cordium-restore-check-'+uuid.uuid4().hex[:12]
  subprocess.run(['docker','volume','create','--label','cordium.purpose=restore-verification',volume],stdout=subprocess.DEVNULL,check=True)
  command=['docker','compose','run','--rm','-T','-v',volume+':/restore','-e','DATABASE=/restore/restored.sqlite3','-e','ADMIN_USERNAME=restore-test','-e','ADMIN_PASSWORD=restore-test-only','-e','SECRET_KEY=isolated-restore-test-key-at-least-thirty-two-bytes','-e','SNAPSHOT_SHA256='+manifest['database_sha256'],'-e','SNAPSHOT_PROJECTS='+str(manifest['projects']),'app','python','-c',check]
  try:
   subprocess.run(['docker','compose','run','--rm','-T','--user','0','--cap-add','CHOWN','-v',volume+':/restore','app','python','-c',"import os;os.chmod('/restore',0o700);os.chown('/restore',10001,10001)"],cwd=root,check=True)
   process=subprocess.Popen(command,cwd=root,stdin=subprocess.PIPE)
   try:
    shutil.copyfileobj(source,process.stdin,1024*1024)
    process.stdin.close()
    if process.wait(timeout=1800):raise RuntimeError('Restore verification failed')
   except BaseException:
    process.kill();process.wait();raise
  finally:subprocess.run(['docker','volume','rm',volume],stdout=subprocess.DEVNULL,check=True)
