import unittest, tempfile, threading, json, base64, io
from pathlib import Path
from urllib.request import Request, urlopen
from unittest.mock import patch
from urllib.error import HTTPError
import server as s
class Test(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();s.RECORD=Path(self.tmp.name)/'record.json';s.ROOMS.clear();s.GROUPS.clear();s.HOST_PIN='8391';s.ALLOWED_ORIGIN='https://example.github.io';s.ARCHIVE='local'
        self.http=s.ThreadingHTTPServer(('127.0.0.1',0),s.Handler);threading.Thread(target=self.http.serve_forever,daemon=True).start();self.url='http://127.0.0.1:'+str(self.http.server_port)
    def tearDown(self):self.http.shutdown();self.http.server_close();self.tmp.cleanup()
    def api(self,path,data=None):
        req=Request(self.url+path,data=json.dumps(data).encode() if data is not None else None,headers={'Content-Type':'application/json','Origin':s.ALLOWED_ORIGIN});
        with urlopen(req) as r:
            self.assertEqual(r.headers['Access-Control-Allow-Origin'],s.ALLOWED_ORIGIN);return json.load(r)
    def test_flow(self):
        self.assertEqual(self.api('/health')['service'],'animal-rescue-v52')
        with urlopen(Request(self.url+'/api/create',method='OPTIONS',headers={'Origin':s.ALLOWED_ORIGIN,'Access-Control-Request-Method':'POST'})) as r:self.assertEqual(r.status,204)
        with self.assertRaises(HTTPError):self.api('/api/create',{'group':'T01','team':'A','pin':'wrong'})
        rooms=[];players=[]
        for team in ['A','B']:
            h=self.api('/api/create',{'group':'T01','team':team,'pin':'8391','cfg':{'rounds':1}});h={k:h[k] for k in ('room','token')};rooms.append(h)
            ps=[self.api('/api/join',{'room':h['room'],'name':f'{team}{i}'})['id'] for i in range(4)];players.extend(ps)
            self.api('/api/phase',{**h,'phase':'lock'});self.api('/api/lock',{'room':h['room'],'id':ps[0],'round':0,'elapsed':12});self.api('/api/phase',{**h,'phase':'ready'});self.api('/api/phase',{**h,'phase':'game'})
            self.api('/api/input',{'room':h['room'],'id':ps[0],'dirs':['right'],'actions':[{'seq':1,'action':'act'}]}); snap=self.api('/api/host',h);self.assertEqual(snap['actions'][0]['action'],'act')
            result={**h,'result':{'raw':600,'rescued':6,'total':6,'junk':0,'max':600,'endingReached':True}}
            with patch.object(s,'archive_record',side_effect=ValueError('simulated failure')):self.assertFalse(self.api('/api/result',result)['saved'])
            self.assertTrue(self.api('/api/result',result)['saved']);self.assertTrue(self.api('/api/result',result)['saved'])
        rows=json.loads(s.RECORD.read_text());self.assertEqual(len(rows),2);self.assertEqual(rows[1]['groupGrade']['total'],10)
        b=self.api('/api/bonus',rooms[0]);self.assertEqual(len(self.api('/api/host',b)['players']),8);self.assertEqual(self.api('/api/controller',{'room':rooms[0]['room'],'id':players[0]})['room'],b['room'])
        with urlopen(self.url+'/qr?url=https%3A%2F%2Fexample.github.io') as r:self.assertEqual(r.headers['Content-Type'],'image/png')
    def test_github_mock(self):
        row={'room':'T-A-123','group':'T','result':{'raw':100}}
        s.ARCHIVE='github';s.GITHUB_REPO='user/private';s.GITHUB_TOKEN='test'
        class R(io.BytesIO):
            status=201
        with patch.object(s,'urlopen',return_value=R()) as mock:
            s.archive_record(row);req=mock.call_args.args[0];self.assertEqual(req.method,'PUT');self.assertEqual(json.loads(base64.b64decode(json.loads(req.data)['content'])),row)
        conflict=HTTPError('https://api.github.com',422,'exists',{},None)
        with patch.object(s,'urlopen',side_effect=[conflict,R(json.dumps({'content':base64.b64encode(json.dumps(row,ensure_ascii=False,indent=2).encode()).decode()}).encode())]):s.archive_record(row)
    def test_sheets_mock(self):
        s.ARCHIVE='sheets';s.SHEETS_URL='https://script.google.com/macros/s/test/exec';s.SHEETS_SECRET='test';row={'room':'R','group':'G','result':{}}
        with patch.object(s,'urlopen',return_value=io.BytesIO(b'{"ok":true}')) as mock:s.archive_record(row);self.assertEqual(json.loads(mock.call_args.args[0].data)['record'],row)
if __name__=='__main__':unittest.main()
