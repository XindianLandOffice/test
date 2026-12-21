#!/usr/bin/env python3
"""LAN server. One process hosts all A/B rooms. No external network service."""
import argparse, json, time, secrets, threading, os, socket, io, re, base64, hmac
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import quote
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
BASE=Path(__file__).resolve().parent
RECORD=BASE/'record.json'
LOCK=threading.RLock(); ARCHIVE_LOCK=threading.Lock(); ROOMS={}; GROUPS={}
ARCHIVE=os.getenv('ARCHIVE_MODE','local').lower()
GITHUB_REPO=os.getenv('GITHUB_REPO',''); GITHUB_TOKEN=os.getenv('GITHUB_TOKEN',''); GITHUB_BRANCH=os.getenv('GITHUB_BRANCH','main')
SHEETS_URL=os.getenv('SHEETS_URL',''); SHEETS_SECRET=os.getenv('SHEETS_SECRET','')
HOST_PIN=os.getenv('HOST_PIN',''); ALLOWED_ORIGIN=os.getenv('ALLOWED_ORIGIN','')

def archive_record(row):
    # One immutable JSON per team; a stable key prevents duplicate uploads on retry.
    if ARCHIVE=='local': return
    payload=json.dumps(row,ensure_ascii=False,indent=2).encode('utf-8')
    with ARCHIVE_LOCK:
        if ARCHIVE=='github':
            if not GITHUB_TOKEN or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',GITHUB_REPO):raise ValueError('GitHub 成績庫尚未設定')
            path='records/'+row['group']+'/'+row['room']+'.json'
            url='https://api.github.com/repos/'+GITHUB_REPO+'/contents/'+quote(path,safe='/')
            headers={'Authorization':'Bearer '+GITHUB_TOKEN,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2026-03-10','User-Agent':'animal-rescue-v52','Content-Type':'application/json'}
            body=json.dumps({'message':'Save rescue result '+row['room'],'content':base64.b64encode(payload).decode(),'branch':GITHUB_BRANCH}).encode()
            try:
                with urlopen(Request(url,data=body,headers=headers,method='PUT'),timeout=12) as res:
                    if res.status not in (200,201):raise ValueError('GitHub 未確認寫入')
            except HTTPError as e:
                if e.code not in (409,422):raise ValueError('GitHub API HTTP '+str(e.code)) from None
                # A prior successful PUT might have lost its response. Verify exact contents.
                with urlopen(Request(url+'?ref='+quote(GITHUB_BRANCH,safe=''),headers=headers),timeout=12) as res:
                    existing=json.load(res)
                if base64.b64decode(existing.get('content',''))!=payload:raise ValueError('成績檔已存在但內容不同')
        elif ARCHIVE=='sheets':
            if not SHEETS_URL.startswith('https://script.google.com/macros/s/') or not SHEETS_SECRET:raise ValueError('Google 試算表尚未設定')
            body=json.dumps({'secret':SHEETS_SECRET,'record':row},ensure_ascii=False).encode()
            with urlopen(Request(SHEETS_URL,data=body,headers={'Content-Type':'application/json'},method='POST'),timeout=20) as res: reply=json.load(res)
            if reply.get('ok') is not True:raise ValueError('Google 試算表未確認寫入')
        else:raise ValueError('未知的成績儲存模式')

DEFAULT={'target':12,'hide':2,'rounds':3,'duration':150,'difficulty':'hard','count':3}
STAR_RULES={'lock2':60,'lock3':85,'warehouse2':60,'warehouse3':85}
VALID_DIR={'up','down','left','right'}; VALID_ACT={'act','drop','radar'}
def token(): return secrets.token_urlsafe(16)
def error(msg): raise ValueError(msg)
def settings(raw):
    cfg=DEFAULT.copy()
    for k,lo,hi in [('target',3,60),('hide',0,10),('rounds',1,8),('duration',30,600),('count',1,4)]:
        try: cfg[k]=max(lo,min(hi,float(raw.get(k,cfg[k])))); cfg[k]=int(cfg[k]) if k in ('rounds','duration','count') else cfg[k]
        except (ValueError,TypeError): pass
    if raw.get('difficulty') in ('normal','hard','expert'): cfg['difficulty']=raw['difficulty']
    return cfg

def make_room(group,team,cfg,players=None):
    rid=f'{group}-{team}-{secrets.token_hex(6).upper()}'
    room={'id':rid,'group':group,'team':team,'token':token(),'cfg':cfg,'players':players or {},'actions':[],'phase':'lobby','locks':[],'snapshot':None,'result':None,'redirect':None}
    ROOMS[rid]=room
    return room

def getroom(data,follow=False):
    r=ROOMS.get(str(data.get('room','')))
    if not r: error('找不到房間，請重新掃描 QR code')
    if follow and r['redirect']: r=ROOMS[r['redirect']]
    return r

def host(data):
    r=getroom(data)
    if data.get('token')!=r['token']: error('主機權限錯誤')
    return r

def player(data):
    r=getroom(data,True); p=r['players'].get(str(data.get('id','')))
    if not p: error('隊員不存在，請重新加入')
    return r,p

def group_grade(results,cfg):
    attempts=[x for r in results for x in r.get('lock',[])]
    expected=len(results)*cfg['rounds']
    precision=sum(max(0,100*(1-abs(x-cfg['target'])/max(1,cfg['target']*.4))) for x in attempts)/expected if expected else 0
    raw=sum(r['raw'] for r in results); maximum=sum(r['max'] for r in results)
    rescue=min(100,raw/maximum*100) if maximum else 0
    def stars(v,has,two,three):return 0 if not has else 3 if v>=three else 2 if v>=two else 1
    a=stars(precision,bool(attempts),STAR_RULES['lock2'],STAR_RULES['lock3'])
    b=stars(rescue,raw>0,STAR_RULES['warehouse2'],STAR_RULES['warehouse3'])
    c=4 if all(r.get('endingReached') is True for r in results) else 0
    return {'lockStars':a,'warehouseStars':b,'endingPoints':c,'total':a+b+c,'lockPct':precision,'warehousePct':rescue}

def group_state(r):
    g=GROUPS[r['group']]; a=g.get('A'); b=g.get('B')
    A=ROOMS[a]['result'] if a else None; B=ROOMS[b]['result'] if b else None
    both=A is not None and B is not None
    return {'A':A,'B':B,'both':both,'grade':group_grade([A,B],r['cfg']) if both else None}

def write_record(r,result):
    try: data=json.loads(RECORD.read_text(encoding='utf-8')) if RECORD.exists() else []
    except (ValueError,OSError): error('record.json 無法讀取，請先備份並修復')
    if not isinstance(data,list): error('record.json 格式必須為陣列')
    row={'room':r['id'],'group':r['group'],'team':r['team'],'savedAt':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'result':result}
    if r['team'] in ('A','B'):
        other=GROUPS[r['group']].get('B' if r['team']=='A' else 'A')
        other_result=ROOMS[other]['result'] if other else None
        if other_result is not None: row['groupGrade']=group_grade([result,other_result],r['cfg'])
    existing=next((x for x in data if x.get('room')==r['id']),None)
    if existing is not None:return existing
    data.append(row); tmp=RECORD.with_suffix('.tmp');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');os.replace(tmp,RECORD)
    return row

def route(path,d):
    if path=='/api/create':
        if HOST_PIN and not hmac.compare_digest(str(d.get('pin','')),HOST_PIN):error('教師開房 PIN 錯誤')
        g=str(d.get('group','')).upper(); t=d.get('team')
        if not re.fullmatch(r'[A-Z0-9_-]{2,12}',g) or t not in ('A','B'): error('組別或分隊格式錯誤')
        group=GROUPS.setdefault(g,{})
        if t in group: error('此組別的分隊已存在，請使用不同組別代碼')
        cfg=settings(d.get('cfg') or {})
        # Formal teams use the same settings.
        other=group.get('B' if t=='A' else 'A')
        if other: cfg=ROOMS[other]['cfg'].copy()
        r=make_room(g,t,cfg);group[t]=r['id'];return {'room':r['id'],'token':r['token'],'cfg':cfg}
    if path=='/api/join':
        r=getroom(d,True); name=str(d.get('name','')).strip()[:10]
        if r['phase']!='lobby': error('本回合已開始，無法新加入')
        if len(r['players']) >= (8 if r['team']=='BONUS' else 4): error('房間已滿')
        if not name: error('請輸入暱稱')
        pid=token();r['players'][pid]={'id':pid,'name':name,'dirs':[],'last':0,'seq':-1};return {'id':pid,'room':r['id']}
    if path=='/api/host':
        r=host(d); now=time.monotonic(); snap=d.get('snapshot')
        if isinstance(snap,dict) and r['phase']=='game':r['snapshot']=snap
        actions=r['actions'][:];r['actions'].clear()
        return {'players':[{'id':p['id'],'name':p['name'],'dirs':p['dirs'],'inputAge':min(1000000,max(0,int((now-p['last'])*1000)))} for p in r['players'].values()], 'phase':r['phase'],'locks':r['locks'],'actions':actions,'group':group_state(r)}
    if path=='/api/phase':
        r=host(d); phase=d.get('phase'); allowed={'lobby':('lock','game'),'lock':('ready','game'),'ready':('game',)}
        if phase not in allowed.get(r['phase'],()): error('目前房間狀態無法進行此操作')
        if not r['players']: error('至少需要一位隊員')
        r['phase']=phase;r['actions'].clear();r['snapshot']=None;return {'ok':True}
    if path=='/api/controller':
        r,p=player(d);return {'room':r['id'],'cfg':r['cfg'],'phase':r['phase'],'snapshot':r['snapshot'],'locks':r['locks'],'lockPlayer':next(iter(r['players']),None)}
    if path=='/api/input':
        r,p=player(d)
        if r['phase']=='game':
            p['dirs']=[v for v in d.get('dirs',[]) if v in VALID_DIR][:4];p['last']=time.monotonic()
            for a in d.get('actions',[])[:20]:
                seq=a.get('seq',-1);act=a.get('action')
                if isinstance(seq,(int,float)) and seq>p['seq'] and act in VALID_ACT:
                    p['seq']=seq
                    if len(r['actions'])<100:r['actions'].append({'id':p['id'],'action':act})
        return {'ok':True}
    if path=='/api/lock':
        r,p=player(d)
        if r['phase']!='lock' or next(iter(r['players']))!=p['id']:error('請由第一位加入的手把挑戰')
        if d.get('round')!=len(r['locks']) or len(r['locks'])>=r['cfg']['rounds']:error('此輪已完成')
        elapsed=float(d.get('elapsed',0))
        if not 0<=elapsed<=max(95,r['cfg']['target']*3+5):error('時間格式錯誤')
        r['locks'].append(round(elapsed,3));return {'ok':True}
    if path=='/api/result':
        r=host(d)
        if r['result'] is not None:return {'ok':True,'_row':r['archiveRow']}
        if r['phase']!='game':error('未開始遊戲')
        result=d.get('result')
        if not isinstance(result,dict):error('成績格式錯誤')
        expected=8 if r['team']=='BONUS' else {'normal':5,'hard':6,'expert':8}[r['cfg']['difficulty']]
        raw=result.get('raw');rescued=result.get('rescued');junk=result.get('junk')
        if not all(isinstance(v,int) for v in (raw,rescued,junk)) or not 0<=rescued<=expected or not 0<=junk<=20 or raw!=rescued*100+junk or result.get('max')!=expected*100 or result.get('total')!=expected:error('成績驗證失敗')
        result['bonus']=r['team']=='BONUS'
        result['lock']=r['locks'][:]
        result['endingReached']=result.get('endingReached') is True and not result['bonus']
        result['scoreVersion']='stars-v1-provisional'
        result['starRules']=STAR_RULES.copy()
        result['target']=r['cfg']['target']
        result['difficulty']=r['cfg']['difficulty']
        result['rounds']=r['cfg']['rounds']
        row=write_record(r,result);r['archiveRow']=row;r['result']=result;r['phase']='done';r['snapshot']=None;return {'ok':True,'_row':row}
    if path=='/api/bonus':
        r=host(d); group=GROUPS[r['group']]
        if not group_state(r)['both']:error('兩隊皆須完成')
        if 'BONUS' in group:error('彩蛋已由另一主機解鎖')
        players={}
        for team in ('A','B'):
            old=ROOMS[group[team]]
            for pid,p in old['players'].items():players[pid]={**p,'dirs':[],'last':0,'seq':-1}
        b=make_room(r['group'],'BONUS',r['cfg'].copy(),players);group['BONUS']=b['id']
        for team in ('A','B'):ROOMS[group[team]]['redirect']=b['id']
        return {'room':b['id'],'token':b['token']}
    error('未知操作')

class Handler(BaseHTTPRequestHandler):
    def cors(self):
        origin=self.headers.get('Origin')
        if origin and (not ALLOWED_ORIGIN or origin==ALLOWED_ORIGIN):
            self.send_header('Access-Control-Allow-Origin',origin);self.send_header('Vary','Origin')
            self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers','Content-Type');self.send_header('Access-Control-Max-Age','600')
    def do_OPTIONS(self):
        if ALLOWED_ORIGIN and self.headers.get('Origin')!=ALLOWED_ORIGIN:
            self.response({'error':'Origin not allowed'},403);return
        self.send_response(204);self.cors();self.send_header('Content-Length','0');self.end_headers()
    def response(self,data,status=200,ctype='application/json; charset=utf-8'):
        if not isinstance(data,bytes):data=json.dumps(data,ensure_ascii=False).encode('utf-8')
        self.send_response(status);self.cors();self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers()
        try:self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError):pass
    def do_GET(self):
        p=urlparse(self.path)
        if p.path in ('/','/index.html'):self.response((BASE/'index.html').read_bytes(),ctype='text/html; charset=utf-8')
        elif p.path=='/qr':
            try:
                import qrcode
                url=parse_qs(p.query).get('url',[''])[0][:512];img=qrcode.make(url);out=io.BytesIO();img.save(out,format='PNG');self.response(out.getvalue(),ctype='image/png')
            except ImportError:self.response({'error':'請安裝 qrcode[pil]'},503)
        elif p.path=='/health':self.response({'ok':True,'service':'animal-rescue-v52','archive':ARCHIVE})
        else:self.response({'error':'Not found'},404)
    def do_POST(self):
        try:
            if ALLOWED_ORIGIN and self.headers.get('Origin') and self.headers.get('Origin')!=ALLOWED_ORIGIN and self.headers.get('Origin')!='https://'+self.headers.get('Host',''):
                self.response({'error':'Origin not allowed'},403);return
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=200000:raise ValueError('請求格式錯誤')
            d=json.loads(self.rfile.read(n));
            if not isinstance(d,dict):raise ValueError('請求格式錯誤')
            with LOCK:out=route(urlparse(self.path).path,d)
            # Do not hold the gameplay lock while external storage responds.
            row=out.pop('_row',None)
            if row is not None:
                try:
                    archive_record(row);out.update(saved=True,archive=ARCHIVE,groupGrade=row.get('groupGrade'))
                except Exception as e:
                    print('Archive failed:',type(e).__name__,flush=True)
                    out.update(saved=False,archive=ARCHIVE,archiveError=str(e) if isinstance(e,ValueError) and not isinstance(e,json.JSONDecodeError) else '遠端儲存服務暫時無法寫入，請檢查後端設定')
            self.response(out)
        except (ValueError,TypeError,KeyError,AttributeError) as e:self.response({'error':str(e)},400)
        except OSError as e:self.response({'error':'伺服器儲存失敗：'+str(e)},500)
    def log_message(self,*args):pass

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--port',type=int,default=int(os.getenv('PORT','8000')));args=ap.parse_args()
    ip='127.0.0.1'
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:s.connect(('192.0.2.1',80));ip=s.getsockname()[0]
    except OSError:pass
    print(f'動物街救援隊 V5.2 cloud server\n筆電與手機請開啟 http://{ip}:{args.port}/\n主機本機亦可開啟 http://127.0.0.1:{args.port}/ （QR 請用區網 IP）\nCtrl+C 停止。成績存於 {RECORD}',flush=True)
    ThreadingHTTPServer(('0.0.0.0',args.port),Handler).serve_forever()
if __name__=='__main__':main()
