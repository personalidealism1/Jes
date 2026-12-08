import os, json, sqlite3, secrets, hashlib, hmac, re, io, math, html, urllib.request, urllib.parse, base64
from pathlib import Path
from datetime import date, datetime, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import qrcode
from qrcode.image.svg import SvgPathImage
ROOT=Path(__file__).resolve().parent
SCHEMA=json.loads((ROOT/'schema.json').read_text())
DATA=Path(os.getenv('JES_DATA_DIR',str(ROOT/'data'))); DATA.mkdir(exist_ok=True,parents=True)
DB=DATA/'jes.sqlite3'; DEMO=os.getenv('JES_MODE','demo')!='production'
ORIGIN=os.getenv('JES_PUBLIC_URL','').rstrip('/')
HOST=os.getenv('JES_HOST','127.0.0.1'); PORT=int(os.getenv('PORT','8080'))
PASSWORD=os.getenv('JES_ENGINEER_PASSWORD',''); ENGINEER=os.getenv('JES_ENGINEER_NAME','').strip()
if not PASSWORD:
    if not DEMO: raise SystemExit('Set JES_ENGINEER_PASSWORD before production use.')
    p=DATA/'demo-key.txt'
    if not p.exists(): p.write_text(secrets.token_urlsafe(18)); p.chmod(0o600)
    PASSWORD=p.read_text().strip()
if not DEMO and (len(PASSWORD)<16 or not ENGINEER or not ORIGIN.startswith('https://')): raise SystemExit('Production requires strong password, engineer name and HTTPS public URL.')
SESSIONS={}
def now(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def conn():
    c=sqlite3.connect(DB,timeout=10); c.row_factory=sqlite3.Row; return c
def init():
    with conn() as c:
        c.executescript('''PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY, state TEXT NOT NULL, payload TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL, certificate TEXT UNIQUE, public_token TEXT UNIQUE, digest TEXT, reviewer TEXT, mode TEXT, parent TEXT, reason TEXT);
        CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT, event TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL, detail TEXT);
        CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT NOT NULL, status TEXT NOT NULL, at TEXT NOT NULL, provider_id TEXT);''')
def audit(c,id,event,actor,detail=''): c.execute('INSERT INTO audit(record_id,event,actor,at,detail) VALUES(?,?,?,?,?)',(id,event,actor,now(),detail))
def normalize(d):
    if not isinstance(d,dict): raise ValueError('Invalid form')
    checks=d.get('checks',{}); checks=checks if isinstance(checks,dict) else {}
    clean=lambda x:str(x).strip()[:2000] if isinstance(x,(str,int,float)) else ''
    return {**{f[0]:clean(d.get(f[0],'')) for f in SCHEMA['fields']},'checks':{str(i):clean(checks.get(str(i),'')) for i in range(28)}}
def validate(d):
    missing=[]; failed=[]
    for key,label,_ in SCHEMA['fields']:
        if not d[key]:missing.append(label)
    for i,(label,kind) in enumerate(SCHEMA['items']):
        v=d['checks'][str(i)]
        if not v: missing.append(f'{i+1}. {label}');continue
        if kind in ('yes','no'):
            if v not in ('yes','no'):missing.append(f'{i+1}. Select Yes or No')
            elif v!=kind:failed.append(i+1)
        elif kind=='number':
            try:
                if not math.isfinite(float(v)) or float(v)<=0: raise ValueError()
            except ValueError:missing.append(f'{i+1}. Enter a positive numeric value')
    try:
        if float(d['checks']['15'])>float(d['checks']['14']):missing.append('SWL exceeds actual capacity')
    except ValueError:pass
    if not re.fullmatch(r'\+[1-9]\d{9,14}',re.sub(r'\s','',d['mobile'])):missing.append('Owner mobile must include country code, e.g. +91…')
    try:
        dt=date.fromisoformat(d['date']); nxt=date.fromisoformat(d['next'])
        if dt>date.today():missing.append('Inspection date cannot be in the future')
        if nxt<=dt:missing.append('Next examination must follow inspection')
    except ValueError:missing.append('Valid inspection and next examination dates')
    return {'missing':missing,'failed':failed}
def unpack(row):
    r=dict(row);r['data']=json.loads(r.pop('payload'));return r
def record(c,id):return c.execute('SELECT * FROM records WHERE id=?',(id,)).fetchone()
def safe_json(d):return json.dumps(d,sort_keys=True,ensure_ascii=False,separators=(',',':'))
def issue(c,id,d,actor,confirmed,passed):
    v=validate(d)
    if not confirmed or v['missing']:raise ValueError('Complete and confirm all required entries first.')
    if passed and v['failed']:raise ValueError('Safety failures prevent satisfactory certificate issuance.')
    if passed and not DEMO and d['engineer']!=ENGINEER:raise ValueError('Engineer name must match authenticated authorized engineer.')
    old=record(c,id)
    if old and old['state']!='draft':raise ValueError('Record is locked; create a revision instead.')
    state='issued' if passed else 'failed'; token=secrets.token_urlsafe(24) if passed else None
    cert=('JES-'+('DEMO-' if DEMO else '')+d['date'][:4]+'-'+secrets.token_hex(6).upper()) if passed else None
    timestamp=now(); payload=safe_json(d); digest=hashlib.sha256(payload.encode()).hexdigest()
    c.execute('''INSERT INTO records(id,state,payload,created,updated,certificate,public_token,digest,reviewer,mode) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state,payload=excluded.payload,updated=excluded.updated,certificate=excluded.certificate,public_token=excluded.public_token,digest=excluded.digest,reviewer=excluded.reviewer,mode=excluded.mode''',(id,state,payload,old['created'] if old else timestamp,timestamp,cert,token,digest,actor,'demo' if DEMO else 'production'))
    audit(c,id,state,actor,safe_json(v));return unpack(record(c,id))
def sms_enabled():
    return bool(not DEMO and ORIGIN and all(os.getenv(k) for k in ('TWILIO_ACCOUNT_SID','TWILIO_AUTH_TOKEN','TWILIO_FROM')))
def submit_sms(c,r,actor):
    if not sms_enabled() or r['mode']!='production' or r['state']!='issued':raise ValueError('SMS requires a production-issued certificate, public URL and gateway.')
    sid,auth,source=[os.getenv(k,'') for k in ('TWILIO_ACCOUNT_SID','TWILIO_AUTH_TOKEN','TWILIO_FROM')]
    d=json.loads(r['payload']); body=urllib.parse.urlencode({'To':re.sub(r'\s','',d['mobile']),'From':source,'Body':'JES certificate '+r['certificate']+': '+ORIGIN+'/verify/'+r['public_token']}).encode()
    rq=urllib.request.Request('https://api.twilio.com/2010-04-01/Accounts/'+sid+'/Messages.json',data=body,headers={'Authorization':'Basic '+base64.b64encode((sid+':'+auth).encode()).decode()})
    # Log the intent before the external call. Provider acceptance is not delivery.
    c.execute('INSERT INTO notifications(record_id,status,at) VALUES(?,?,?)',(r['id'],'submitting',now()));audit(c,r['id'],'sms_attempt',actor);c.commit()
    try:
        with urllib.request.urlopen(rq,timeout=15) as response: result=json.load(response)
        status=result.get('status','accepted');pid=result.get('sid','');c.execute('INSERT INTO notifications(record_id,status,at,provider_id) VALUES(?,?,?,?)',(r['id'],status,now(),pid));audit(c,r['id'],'sms_submitted',actor,status);c.commit();return {'status':status,'provider_id':pid}
    except Exception:
        c.execute('INSERT INTO notifications(record_id,status,at) VALUES(?,?,?)',(r['id'],'submission_uncertain',now()));audit(c,r['id'],'sms_submission_uncertain',actor);c.commit();return {'status':'submission_uncertain','error':'Check gateway logs before retrying.'}
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def send(self,status,content,ctype='application/json',headers=None):
        if not isinstance(content,bytes):content=content.encode()
        self.send_response(status);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(content)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('X-Frame-Options','DENY')
        for k,v in (headers or {}).items():self.send_header(k,v)
        self.end_headers();self.wfile.write(content)
    def out(self,d,status=200):self.send(status,json.dumps(d,ensure_ascii=False))
    def body(self):
        n=int(self.headers.get('Content-Length',0));
        if n>250000 or n<1:raise ValueError('Invalid request size')
        return json.loads(self.rfile.read(n))
    def actor(self):
        key=self.headers.get('Authorization','').removeprefix('Bearer '); s=SESSIONS.get(key)
        if s and s[1]>datetime.now(timezone.utc).timestamp():return s[0]
        return None
    def public_url(self,token):return (ORIGIN or f'http://{HOST}:{PORT}')+'/verify/'+token
    def do_GET(self):self.route('GET')
    def do_POST(self):self.route('POST')
    def route(self,method):
        p=urllib.parse.urlsplit(self.path).path
        try:
            if method=='GET' and p in ('/','/app.js','/style.css'):
                f={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8')}[p];return self.send(200,(ROOT/'static'/f[0]).read_bytes(),f[1])
            if p=='/api/login' and method=='POST':
                b=self.body()
                if not hmac.compare_digest(str(b.get('password','')).encode(),PASSWORD.encode()):return self.out({'error':'Invalid password'},401)
                token=secrets.token_urlsafe(32); SESSIONS[token]=(ENGINEER or 'Demo engineer',datetime.now(timezone.utc).timestamp()+8*3600);return self.out({'token':token,'demo':DEMO,'engineer':ENGINEER})
            if method=='GET' and (p.startswith('/verify/') or p.startswith('/qr/')):
                token=p.split('/')[-1]
                with conn() as c:r=c.execute('SELECT * FROM records WHERE public_token=?',(token,)).fetchone()
                if not r:return self.send(404,'Record not found','text/plain')
                if p.startswith('/qr/'):
                    img=qrcode.make(self.public_url(token),image_factory=SvgPathImage,box_size=8,border=4); buf=io.BytesIO();img.save(buf);return self.send(200,buf.getvalue(),'image/svg+xml')
                d=json.loads(r['payload']); integrity=hmac.compare_digest(hashlib.sha256(r['payload'].encode()).hexdigest(),r['digest']); status='REVOKED' if r['state']=='revoked' else ('DEMONSTRATION — NOT A VALID CERTIFICATE' if r['mode']=='demo' else 'ISSUED RECORD' if integrity else 'INTEGRITY ERROR')
                E=html.escape; txt=f'<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1"><title>JES verification</title><link rel="stylesheet" href="/style.css"><main><section class="card"><p class="eyebrow">JAYWIN ENGINEERING SERVICES</p><h1>{E(status)}</h1><p>Certificate: {E(r["certificate"])}</p><p>Machinery: Rope suspended platform</p><p>Inspection date: {E(d["date"])}</p><p>Next examination: {E(d["next"])}</p><p>Record integrity: {"matches stored digest" if integrity else "mismatch"}</p><p>Next examination date passed: {"Yes" if date.fromisoformat(d["next"])<date.today() else "No"}</p><small>Record lookup does not establish current machinery safety. Compare with the signed original. Owner contact details are not published.</small></section></main>'
                return self.send(200,txt,'text/html; charset=utf-8')
            actor=self.actor()
            if not actor:return self.out({'error':'Login required'},401)
            if p=='/api/logout' and method=='POST':SESSIONS.pop(self.headers.get('Authorization','').removeprefix('Bearer '),None);return self.out({'ok':True})
            if p=='/api/config':return self.out({'demo':DEMO,'engineer':ENGINEER,'schema':SCHEMA,'public':bool(ORIGIN),'public_url':ORIGIN,'sms':sms_enabled()})
            if p=='/api/records' and method=='GET':
                with conn() as c:return self.out([unpack(r) for r in c.execute('SELECT * FROM records ORDER BY updated DESC')])
            if p=='/api/audit' and method=='GET':
                with conn() as c:return self.out([dict(r) for r in c.execute('SELECT * FROM audit ORDER BY seq DESC LIMIT 500')])
            if method!='POST':return self.out({'error':'Not found'},404)
            b=self.body();id=b.get('id') or secrets.token_hex(16)
            if not isinstance(id,str) or not re.fullmatch('[a-f0-9]{32}',id):raise ValueError('Invalid record ID')
            if p=='/api/check':return self.out(validate(normalize(b.get('data'))))
            with conn() as c:
                c.execute('BEGIN IMMEDIATE');old=record(c,id)
                if p=='/api/save':
                    d=normalize(b.get('data'))
                    if old and old['state']!='draft':raise ValueError('Record is locked.')
                    parent=b.get('parent') if not old else old['parent'];parent=parent if isinstance(parent,str) and record(c,parent) else None
                    ts=now();c.execute('INSERT INTO records(id,state,payload,created,updated,parent) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated=excluded.updated',(id,'draft',safe_json(d),ts,ts,parent));audit(c,id,'draft_saved',actor);c.commit();return self.out(unpack(record(c,id)))
                if p in ('/api/issue','/api/fail'):
                    if p=='/api/issue' and not b.get('attested'):raise ValueError('Engineer attestation required.')
                    d=normalize(b.get('data')); result=issue(c,id,d,actor,b.get('confirmed') is True,p=='/api/issue');c.commit()
                    if p=='/api/issue' and b.get('notify') is True and sms_enabled():result['sms_result']=submit_sms(c,record(c,id),actor)
                    return self.out(result)
                if p=='/api/revoke':
                    if not old or old['state']!='issued':raise ValueError('Only issued records can be revoked.')
                    reason=str(b.get('reason','')).strip()[:500]
                    if not reason:raise ValueError('Revocation reason required.')
                    c.execute('UPDATE records SET state=?,reason=?,updated=? WHERE id=?',('revoked',reason,now(),id));audit(c,id,'revoked',actor,reason);c.commit();return self.out(unpack(record(c,id)))
                if p=='/api/sms':
                    if not old:raise ValueError('Record not found.')
                    result=submit_sms(c,old,actor);return self.out(result,502 if 'error' in result else 200)
            return self.out({'error':'Not found'},404)
        except (ValueError,KeyError,TypeError,json.JSONDecodeError) as e:return self.out({'error':str(e)},400)
        except Exception as e: print(type(e).__name__,str(e));return self.out({'error':'Server error'},500)
if __name__=='__main__':
    init();print(f'JES Inspect360: http://{HOST}:{PORT} | Mode: {"DEMO" if DEMO else "PRODUCTION"}',flush=True)
    if DEMO:print('Demo access password: '+PASSWORD,flush=True)
    ThreadingHTTPServer((HOST,PORT),Handler).serve_forever()
