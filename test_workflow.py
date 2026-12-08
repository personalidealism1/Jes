import unittest, tempfile, os, subprocess, sys, time, urllib.request, urllib.error, json, socket
from pathlib import Path
class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(); s=socket.socket();s.bind(('127.0.0.1',0));cls.port=s.getsockname()[1];s.close();cls.base=f'http://127.0.0.1:{cls.port}';cls.p=subprocess.Popen([sys.executable,'app.py'],cwd=Path(__file__).parent,env={**os.environ,'JES_DATA_DIR':cls.tmp.name,'JES_ENGINEER_PASSWORD':'sample-test-password','JES_MODE':'demo','PORT':str(cls.port),'JES_HOST':'127.0.0.1'},stdout=subprocess.DEVNULL);cls.token=''
        for _ in range(50):
            try:urllib.request.urlopen(cls.base,timeout=.5).close();break
            except Exception:time.sleep(.1)
    @classmethod
    def tearDownClass(cls):cls.p.terminate();cls.p.wait();cls.tmp.cleanup()
    def request(self,path,b=None,expected=200,raw=False):
        r=urllib.request.Request(self.base+path,data=json.dumps(b).encode() if b is not None else None,headers={'Content-Type':'application/json','Authorization':'Bearer '+self.token});
        try:
            with urllib.request.urlopen(r) as f:code=f.status;v=f.read()
        except urllib.error.HTTPError as e:code=e.code;v=e.read()
        self.assertEqual(code,expected,v);return v if raw else json.loads(v)
    def test_workflow(self):
        self.request('/api/records',expected=401);self.token=self.request('/api/login',{'password':'sample-test-password'})['token'];schema=self.request('/api/config')['schema'];d={k:'Sample value' for k,_,_ in schema['fields']};d.update(date='2026-01-01',next='2027-01-01',mobile='+919000000000',checks={str(i):t if t in ('yes','no') else '100' if t=='number' else 'Sample value' for i,(_,t) in enumerate(schema['items'])});d['checks']['15']='75';self.assertEqual(self.request('/api/check',{'data':d}),{'missing':[],'failed':[]});d['checks']['18']='yes';self.assertEqual(self.request('/api/check',{'data':d})['failed'],[19]);self.request('/api/issue',{'data':d,'confirmed':True,'attested':True},400);f=self.request('/api/fail',{'data':d,'confirmed':True});self.assertEqual(f['state'],'failed');d['checks']['18']='no';d['checks']['15']='150';self.assertTrue(self.request('/api/check',{'data':d})['missing']);d['checks']['15']='75';draft=self.request('/api/save',{'data':d});rid=draft['id'];self.request('/api/issue',{'id':rid,'data':d,'confirmed':True},400);r=self.request('/api/issue',{'id':rid,'data':d,'confirmed':True,'attested':True});self.assertEqual(r['state'],'issued');self.assertIn('DEMO',r['certificate']);self.assertIn(b'<svg',self.request('/qr/'+r['public_token'],raw=True));v=self.request('/verify/'+r['public_token'],raw=True);self.assertIn(b'DEMONSTRATION',v);self.assertNotIn(b'+919000000000',v);self.request('/api/save',{'id':rid,'data':d},400);self.request('/api/sms',{'id':rid},400);r=self.request('/api/revoke',{'id':rid,'reason':'Test revocation'});self.assertEqual(r['state'],'revoked');self.assertIn(b'REVOKED',self.request('/verify/'+r['public_token'],raw=True));self.assertGreaterEqual(len(self.request('/api/audit')),4)
if __name__=='__main__':unittest.main()
