import os,tempfile,base64,re
os.environ['DATABASE']=tempfile.mktemp(suffix='.sqlite3')
os.environ['UPLOADS_PER_HOUR']='5'
from app import app,USER,PASSWORD,db
c=app.test_client()
auth={'Authorization':'Basic '+base64.b64encode((USER+':'+PASSWORD).encode()).decode()}
assert c.get('/healthz').status_code==200
assert c.get('/admin').status_code==401
r=c.post('/api/projects',json={'title':'<script>bad</script>','html':'<h1>Hello</h1><script>console.log(1)</script>'})
assert r.status_code==201,r.data
slug=r.json['id']; assert re.fullmatch('[a-z0-9]{12}',slug)
r=c.get('/'+slug); assert r.status_code==200 and 'sandbox allow-scripts' in r.headers['Content-Security-Policy']
assert 'allow-same-origin' not in r.headers['Content-Security-Policy']
assert c.delete('/api/projects/'+slug).status_code in (404,405)
assert c.post('/api/projects',data='<h1>raw</h1>',content_type='text/html').status_code==201
import io
assert c.post('/api/projects',data={'file':(io.BytesIO(b'<h1>file</h1>'),'index.html')}).status_code==201
assert c.post('/api/projects',json={'html':''}).status_code==400
assert c.post('/api/projects',json={'html':'x'*1048577}).status_code==413
assert c.post('/api/projects',json={'html':'hi'}).status_code==429
assert c.post('/admin/delete/'+slug,headers=auth).status_code==403
r=c.get('/admin',headers=auth); assert b'&lt;script&gt;bad' in r.data
csrf=re.search(r'name="csrf" value="([^"]+)',r.text)[1]
assert c.post('/admin/delete/'+slug,headers=auth,data={'csrf':csrf}).status_code==303
assert c.get('/'+slug).status_code==404
with db() as d: assert d.execute('SELECT count(*) FROM projects').fetchone()[0]==2
os.unlink(os.environ['DATABASE'])
print('PASS: JSON, raw and file uploads; exact ID length; sandbox; validation; size/rate limits; admin authentication, escaping, CSRF and deletion; SQLite persistence.')
