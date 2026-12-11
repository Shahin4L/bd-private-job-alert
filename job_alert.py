"""Private Sector Smart Job Alert BD — independent, no paid APIs."""
import argparse
import email
import hashlib
import imaplib
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qs, urlencode
from zoneinfo import ZoneInfo
import requests
from bs4 import BeautifulSoup

TZ = ZoneInfo('Asia/Dhaka')
ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT/'config.json').read_text(encoding='utf-8'))
STATE = ROOT/'data'/'sent_jobs.json'
LEGACY_STATE = ROOT/'.state'/'seen.json'
BD = re.compile(r'\b(bangladesh|dhaka|dacca|gazipur|chattogram|chittagong|narayanganj|savar|ashulia|cumilla|comilla|khulna|rajshahi|sylhet|bogura|bogra|rangpur|mymensingh|barishal|barisal|jashore|jessore|tangail|cox.s bazar|feni|kushtia|pabna|manikganj|munshiganj)\b|বাংলাদেশ|ঢাকা|গাজীপুর|চট্টগ্রাম', re.I)
LEVEL = re.compile(r'\b(manager|managerial|agm|dgm|gm|hod|head of|(?:department|operations|logistics|supply chain|warehouse|production|procurement|engineering|facility|distribution|transport|business|administration|plant|factory|project|fleet|hub|regional|area|branch) head|director|operations leader)\b|ম্যানেজার|ব্যবস্থাপক', re.I)
FIELDS = re.compile(r'logistics|supply[ -]?chain|\bscm\b|operations?|courier|express delivery|last[ -]?mile|first[ -]?mile|line[ -]?haul|production|manufactur|procurement|purchas|sourcing|electrical|electronics|\beee\b|warehouse|inventory|distribution|e[ -]?commerce|project management|project manager|facilit|administration|\badmin\b|transport|fleet|general management|general manager|freight|import|export|commercial|sortation|hub|plant|factory|maintenance|engineering|delivery|quality control|quality assurance|\bqc\b|\bqa\b|fulfill?ment|business management|branch manager|area manager|regional manager|লজিস্টিক|সাপ্লাই চেইন|অপারেশন|প্রকিউরমেন্ট|উৎপাদন', re.I)
UNRELATED = re.compile(r'\b(sales|marketing|accounting|finance|tax|legal|recruitment|talent acquisition|human resources|software|developer|cybersecurity|data science|social media|brand|clinical|medical|nursing)\b', re.I)
GOV = re.compile(r'\b(government of bangladesh|public service commission|ministry of|directorate of|government recruitment)\b|সরকারি নিয়োগ|সরকারি নিয়োগ', re.I)
TRANS = str.maketrans('০১২৩৪৫৬৭৮৯','0123456789')
SALARY_LINE = re.compile(r'(?:monthly\s+(?:salary|pay)|salary(?:\s+range)?|compensation|remuneration|বেতন(?:\s*সীমা)?)\s*[:：–—-]\s*([^\n;]{1,100})',re.I)

@dataclass
class Job:
    title: str
    company: str
    location: str
    url: str
    source: str
    description: str = ''
    salary: str = ''
    published: str = ''
    deadline: str = ''
    department: str = ''
    source_id: str = ''
    email_only: bool = False

def clean_html(value):
    return BeautifulSoup(str(value or ''),'html.parser').get_text('\n',strip=True)

def parse_date(value):
    if not value: return None
    s=str(value).strip().translate(TRANS)
    try:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}',s): return date.fromisoformat(s)
        if re.match(r'^\d{4}-\d{2}-\d{2}[T ]',s):
            d=datetime.fromisoformat(s.replace('Z','+00:00'))
            return (d.astimezone(TZ) if d.tzinfo else d.replace(tzinfo=TZ)).date()
    except ValueError: pass
    for fmt in ('%d %b %Y','%d %B %Y','%b %d, %Y','%B %d, %Y','%d-%m-%Y','%d/%m/%Y'):
        try: return datetime.strptime(s,fmt).date()
        except ValueError: pass
    return None

def deadline_from_text(text):
    m=re.search(r'(?:application deadline|apply by|closing date|আবেদনের শেষ তারিখ)\s*[:：–—-]?\s*([^\n;]{1,40})',text.translate(TRANS),re.I)
    if not m: return ''
    for pattern in (r'\d{4}-\d{2}-\d{2}',r'\d{1,2}[-/]\d{1,2}[-/]\d{4}',r'\d{1,2}\s+[A-Za-z]+\s+\d{4}',r'[A-Za-z]+\s+\d{1,2},\s*\d{4}'):
        p=re.search(pattern,m.group(1))
        if p and parse_date(p.group()): return str(parse_date(p.group()))
    return ''

def salary_status(raw,threshold=40000):
    s=str(raw or '').translate(TRANS).strip()
    if not s or re.search(r'negotiable|company policy|competitive|not (?:mentioned|disclosed)|আলোচনা সাপেক্ষ',s,re.I): return 'unknown'
    if re.search(r'\b(?:annual|annually|yearly|per year|per annum|hourly|per hour|weekly|per week|daily|per day|period unspecified)\b|বার্ষিক',s,re.I): return 'review'
    if not re.search(r'(?:BDT|Tk\.?|Taka|৳|টাকা)',s,re.I): return 'review'
    if re.search(r'\b(?:USD|EUR|GBP|INR|AED|SAR|SGD|MYR)\b|[$€£]',s,re.I): return 'review'
    vals=[]
    for n,k in re.findall(r'(\d[\d,]*(?:\.\d+)?)\s*([kK]|হাজার)?',s):
        v=float(n.replace(',',''))*(1000 if k else 1)
        if v>=1000: vals.append(v)
    if not vals: return 'review'
    if re.search(r'\b(?:up to|maximum|max)\b|সর্বোচ্চ',s,re.I): return 'exclude' if max(vals)<=threshold else 'review'
    if re.search(r'\b(?:from|minimum|at least|starting)\b|সর্বনিম্ন',s,re.I) or re.search(r'\d\s*[kK]?\s*\+',s): return 'confirmed' if min(vals)>threshold else 'review'
    if max(vals)<=threshold: return 'exclude'
    return 'confirmed' if min(vals)>threshold else 'review'

def salary_text(j):
    m=SALARY_LINE.search(j.description)
    return j.salary or (m.group(1).strip() if m else '')

def allowed_url(url):
    try:
        u=urlsplit(url)
        return u.scheme=='https' and bool(u.hostname) and not u.username and not u.password
    except ValueError: return False

def canonical(url):
    u=urlsplit(url); q=parse_qs(u.query)
    return urlunsplit((u.scheme,u.netloc.lower(),u.path.rstrip('/'),urlencode({k:q[k][0] for k in ('id','jobId','jobid','jk','gh_jid') if q.get(k)}),''))

def job_key(j): return hashlib.sha256(canonical(j.url).encode()).hexdigest()[:32]

def duplicate_key(j):
    if not j.company or j.email_only: return job_key(j)
    norm=lambda s:re.sub(r'[^\w]+','',s.casefold())
    return hashlib.sha256(('identity:'+norm(j.company)+'|'+norm(j.title)+'|'+norm(j.location)).encode()).hexdigest()[:32]


def recovery_days():
    # Bounded recovery; default strict mode remains available for tests and manual use.
    return 2 if os.getenv("JOB_RECOVERY_DAYS") == "2" else 0

def publication_in_window(published, today):
    return published is not None and today - timedelta(days=recovery_days()) <= published <= today

def match(j,today):
    if not publication_in_window(parse_date(j.published), today): return None
    if not allowed_url(j.url) or not LEVEL.search(j.title) or GOV.search(j.company+' '+j.title): return None
    if not BD.search(j.location+' '+j.title): return None
    context=j.title+' '+j.department
    field=bool(FIELDS.search(context))
    if not field and UNRELATED.search(context): return None
    if not field and not (FIELDS.search(j.description) or re.fullmatch(r'\s*(?:(?:assistant|deputy|senior)\s+)?(?:general\s+)?manager\s*',j.title,re.I)): return None
    deadline=parse_date(j.deadline or deadline_from_text(j.description))
    if deadline and deadline<today: return None
    salary=salary_text(j); status=salary_status(salary,CONFIG['salary_threshold_bdt_monthly'])
    if status=='exclude': return None
    score=35+(30 if field else 15)+(10 if re.search(r'dhaka|savar|gazipur|narayanganj|ঢাকা',j.location,re.I) else 5)+(15 if status=='confirmed' else 7)
    score+=10 if re.search(r'\bmanager\b',j.title,re.I) else 5
    if UNRELATED.search(context): score-=10
    exp=re.search(r'(\d{1,2})\s*(?:–|-|to)\s*(\d{1,2})\s*years?',j.description,re.I)
    if exp and int(exp.group(1))>CONFIG['experience_years']: score-=12
    if re.search(r'\b(?:EEE|electrical and electronic engineering|electrical engineering)\b',j.description,re.I): score+=5
    return dict(job=j,salary=salary,salary_status=status,deadline=str(deadline or ''),score=min(score,100),key=job_key(j),identity=duplicate_key(j))

SESSION=requests.Session()
SESSION.headers['User-Agent']='PersonalCareerAlert/1.0 (public job posting reader)'
def get_json(url,params=None):
    for attempt in range(2):
        try:
            r=SESSION.get(url,params=params,timeout=(8,18))
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            if attempt: raise
            time.sleep(2)
    raise RuntimeError('unavailable')

def structured_salary(v):
    if not isinstance(v,dict): return ''
    low,high=v.get('min'),v.get('max')
    if isinstance(low,(int,float)) and isinstance(high,(int,float)):
        return f"{v.get('currency') or v.get('currencyCode') or ''} {low:g}–{high:g} {v.get('interval') or v.get('period') or 'period unspecified'}"
    return ''

def lever_rows(rows,b):
    out=[]
    for x in rows:
        c=x.get('categories') or {}
        loc=' / '.join(filter(None,[c.get('location',''),*(c.get('allLocations') or [])]))
        desc=x.get('descriptionPlain') or clean_html(x.get('description'))
        desc+='\n'+'\n'.join(clean_html(v.get('content')) for v in x.get('lists',[]))
        out.append(Job(x.get('text',''),b['company'],loc,x.get('hostedUrl',''),'Lever',desc,structured_salary(x.get('salaryRange')),published=x.get('publishedAt','') or x.get('published_at',''),department=c.get('team',''),source_id=str(x.get('id',''))))
    return out

def ashby_rows(rows,b):
    out=[]
    for x in rows:
        if x.get('isListed') is False: continue
        loc=' / '.join(filter(None,[x.get('location',''),*[str(y.get('location','')) for y in x.get('secondaryLocations',[]) if isinstance(y,dict)]]))
        comp=x.get('compensation') or {}
        sal=comp.get('compensationTierSummary') or comp.get('scrapeableCompensationSalarySummary') or ''
        out.append(Job(x.get('title',''),b['company'],loc,x.get('jobUrl',''),'Ashby',x.get('descriptionPlain') or clean_html(x.get('descriptionHtml')),str(sal),x.get('publishedAt',''),department=x.get('department',''),source_id=str(x.get('id',''))))
    return out

def greenhouse_rows(rows,b):
    return [Job(x.get('title',''),b['company'],(x.get('location') or {}).get('name',''),x.get('absolute_url',''),'Greenhouse',clean_html(x.get('content')),published=x.get('first_published','') or x.get('published_at',''),department=' '.join(d.get('name','') for d in x.get('departments',[])),source_id=str(x.get('id',''))) for x in rows]

def smart_rows(b):
    base=f"https://api.smartrecruiters.com/v1/companies/{b['id']}/postings";out=[]
    for offset in range(0,300,100):
        rows=get_json(base,{'country':'bd','limit':100,'offset':offset})['content']
        for x in rows:
            loc=x.get('location') or {}
            location=', '.join(filter(None,[loc.get('city'),loc.get('region'),'Bangladesh' if str(loc.get('country','')).lower()=='bd' else loc.get('country')]))
            title=x.get('name','')
            if not LEVEL.search(title) or not BD.search(location+' '+title): continue
            detail={}
            try: detail=get_json(base+'/'+str(x['id']))
            except (requests.RequestException,ValueError,KeyError): print('WARNING: SmartRecruiters detail unavailable',flush=True)
            sections=(detail.get('jobAd') or {}).get('sections') or {}
            desc='\n'.join(clean_html(v.get('text')) for v in sections.values() if isinstance(v,dict)) or clean_html(detail.get('jobDescription',''))
            url=detail.get('postingUrl') or f"https://jobs.smartrecruiters.com/{b['id']}/{x['id']}"
            out.append(Job(title,b['company'],location,url,'SmartRecruiters',desc,published=x.get('releasedDate',''),department=(x.get('department') or {}).get('label',''),source_id=str(x['id'])))
        if len(rows)<100: break
    return out

def fetch_board(b):
    slug=b['id']; kind=b['type']
    if kind=='lever': return lever_rows(get_json(f'https://api.lever.co/v0/postings/{slug}',{'mode':'json'}),b)
    if kind=='ashby': return ashby_rows(get_json(f'https://api.ashbyhq.com/posting-api/job-board/{slug}',{'includeCompensation':'true'})['jobs'],b)
    if kind=='greenhouse': return greenhouse_rows(get_json(f'https://boards-api.greenhouse.io/v1/boards/{slug}/jobs',{'content':'true'})['jobs'],b)
    if kind=='smartrecruiters': return smart_rows(b)
    raise ValueError('unknown board type')

def mail_job_url(url):
    if not allowed_url(url): return ''
    u=urlsplit(url);host=(u.hostname or '').lower();q=parse_qs(u.query)
    if host=='linkedin.com' or host.endswith('.linkedin.com'):
        m=re.search(r'/jobs/view/(?:[^/]*-)?(\d+)/?$',u.path)
        return 'https://www.linkedin.com/jobs/view/'+m.group(1)+'/' if m else ''
    if host=='bdjobs.com' or host.endswith('.bdjobs.com'):
        if 'jobdetails' in u.path.lower() and (q.get('id') or q.get('jobId')):
            key='id' if q.get('id') else 'jobId'
            if q[key][0].isdigit(): return urlunsplit(('https',host,u.path,urlencode({key:q[key][0]}),''))
    if host=='indeed.com' or host.endswith('.indeed.com'):
        if u.path=='/viewjob' and q.get('jk') and re.fullmatch(r'[a-zA-Z0-9]+',q['jk'][0]):
            return urlunsplit(('https',host,'/viewjob',urlencode({'jk':q['jk'][0]}),''))
    return ''

def publication_from_text(text):
    # Explicit absolute publication date only; email receipt is not posting date.
    m=re.search(r'(?:published(?: on| date)?|posted(?: on| date)?|publication date|প্রকাশের তারিখ)\s*[:：–—-]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}[-/]\d{1,2}[-/]\d{4}|\d{1,2}\s+[A-Za-z]+\s+\d{4}|[A-Za-z]+\s+\d{1,2},\s*\d{4})',text.translate(TRANS),re.I)
    return str(parse_date(m.group(1)) or '') if m else ''

def parse_alert_html(html):
    out=[]
    for a in BeautifulSoup(html,'html.parser').find_all('a',href=True):
        title=a.get_text(' ',strip=True);url=mail_job_url(a['href'])
        if not url or not LEVEL.search(title) or len(title)>180: continue
        card=a.find_parent(['td','li','article']) or a.parent
        for _ in range(2):
            if BD.search(card.get_text(' ',strip=True)) or card.parent is None or len(card.parent.get_text(' ',strip=True))>500: break
            card=card.parent
        context=card.get_text('\n',strip=True);loc=BD.search(context)
        if loc:
            published=publication_from_text(context)
            if published: out.append(Job(title,'',loc.group(),url,'Job alert email',context,published=published,deadline=deadline_from_text(context),email_only=True))
    return out

def fetch_mail():
    address=os.getenv('JOB_ALERT_EMAIL','').strip();password=os.getenv('JOB_ALERT_APP_PASSWORD','').replace(' ','')
    if not address and not password: return None
    if not address or not password: raise RuntimeError('incomplete email configuration')
    label=os.getenv('JOB_ALERT_MAIL_LABEL','').strip() or 'JobAlerts'
    if not re.fullmatch(r'[A-Za-z0-9_ /-]{1,50}',label): raise RuntimeError('invalid label')
    out=[]
    with imaplib.IMAP4_SSL('imap.gmail.com',timeout=25) as box:
        box.login(address,password)
        typ,_=box.select('"'+label+'"',readonly=True)
        if typ!='OK': raise RuntimeError('mail label unavailable')
        since=(datetime.now(TZ).date()-timedelta(days=7)).strftime('%d-%b-%Y')
        typ,ids=box.search(None,'SINCE',since)
        if typ!='OK': raise RuntimeError('mail search failed')
        for mid in ids[0].split()[-60:]:
            typ,items=box.fetch(mid,'(BODY.PEEK[])')
            if typ!='OK': continue
            for item in items:
                if not isinstance(item,tuple): continue
                for part in email.message_from_bytes(item[1]).walk():
                    if part.get_content_type()=='text/html' and part.get_content_disposition()!='attachment':
                        raw=part.get_payload(decode=True) or b''
                        out.extend(parse_alert_html(raw.decode(part.get_content_charset() or 'utf-8',errors='replace')))
    return out

def load_state():
    path=STATE if STATE.exists() else LEGACY_STATE
    if not path.exists():
        if os.getenv('REQUIRE_DELIVERY_HISTORY')=='1': raise RuntimeError('Delivery history unavailable; refusing to send')
        return {}
    data=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data,dict) or not all(isinstance(k,str) and isinstance(v,dict) and parse_date(v.get('seen')) for k,v in data.items()):
        raise RuntimeError('Delivery history invalid; refusing to send')
    return data

def save_state(state):
    STATE.parent.mkdir(parents=True,exist_ok=True)
    tmp=STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps(state,sort_keys=True),encoding='utf-8')
    tmp.replace(STATE)

class DeliveryUncertain(RuntimeError): pass

def send(text):
    token=os.getenv('TELEGRAM_BOT_TOKEN','').strip();chat=os.getenv('TELEGRAM_CHAT_ID','').strip()
    if not token or not chat: raise RuntimeError('Telegram secrets missing')
    if len(text.encode('utf-16-le'))//2>4096: raise RuntimeError('Telegram report exceeds message limit')
    try:
        for i in range(2):
            r=requests.post(f'https://api.telegram.org/bot{token}/sendMessage',json={'chat_id':chat,'text':text,'disable_web_page_preview':True},timeout=(8,30))
            if r.status_code==429 and i==0:
                delay=r.json().get('parameters',{}).get('retry_after',2)
                if isinstance(delay,int) and 0<=delay<=60: time.sleep(delay+1);continue
            if r.status_code>=500: raise DeliveryUncertain('Telegram server error; delivery uncertain')
            if not r.ok: raise RuntimeError(f'Telegram HTTP {r.status_code}')
            if r.json().get('ok') is not True: raise DeliveryUncertain('Telegram acceptance uncertain')
            return
    except (requests.RequestException,ValueError,AttributeError): raise DeliveryUncertain('Telegram delivery uncertain; quarantined to prevent repeat') from None
    raise RuntimeError('Telegram rate limited')

def format_job(m,n=1):
    j=m['job'];salary=m['salary'] or 'উল্লেখ পাওয়া যায়নি'
    label={'confirmed':'৪০,০০০ টাকার বেশি','review':'যাচাই প্রয়োজন','unknown':'উল্লেখ নেই / আলোচনাসাপেক্ষ'}[m['salary_status']]
    exp=re.search(r'(?:\b\d{1,2}\s*(?:–|-|to)\s*\d{1,2}|\b\d{1,2}\s*\+?)\s*years?\b',j.description,re.I)
    edu=re.search(r'[^\n]{0,45}(?:bachelor|b\.\s*sc\.?|master|degree|diploma)[^\n]{0,95}',j.description,re.I)
    return '\n'.join([f"{n:02d}. {j.company or 'প্রতিষ্ঠান যাচাই প্রয়োজন'}",f"পদ: {j.title[:180]}",f"লোকেশন: {j.location[:150]} | মিল: {m['score']}/100",f"বেতন: {salary[:140]} ({label})",f"অভিজ্ঞতা: {exp.group() if exp else 'মূল বিজ্ঞপ্তি দেখুন'}",f"শিক্ষা: {edu.group().strip()[:140] if edu else 'মূল বিজ্ঞপ্তি দেখুন'}",f"প্রকাশ: {str(parse_date(j.published) or 'অজানা')} | শেষ: {m['deadline'] or 'উল্লেখ পাওয়া যায়নি'}",'উৎস: '+j.source, '⏳ আবেদনের সময়সীমা ২ দিনের মধ্যে' if m['deadline'] and 0<=(parse_date(m['deadline'])-datetime.now(TZ).date()).days<=2 else 'আবেদনের আগে মূল বিজ্ঞপ্তি যাচাই করুন', 'আবেদন: '+canonical(j.url)])

def run(dry=False,weekly=False,delivery_test=False):
    if delivery_test:
        send('✅ Private Sector Job Alert: Telegram delivery test successful. (No job listing)')
        print('Telegram delivery test accepted');return 0
    today=datetime.now(TZ).date();jobs=[];failures=[];successes=[]
    for board in CONFIG['boards']:
        label=board['company']
        try:
            rows=fetch_board(board);jobs.extend(rows);successes.append(label);print(f'SOURCE OK: {label}: {len(rows)}',flush=True)
        except (requests.RequestException,ValueError,KeyError,TypeError,AttributeError,RuntimeError):
            failures.append(label);print(f'SOURCE FAILED: {label}',flush=True)
    try:
        rows=fetch_mail()
        if rows is not None:
            jobs.extend(rows);successes.append('Job alert email');print(f'SOURCE OK: email: {len(rows)}',flush=True)
        else:
            print('SOURCE NOT CONFIGURED: optional job alert email',flush=True)
    except (imaplib.IMAP4.error,OSError,RuntimeError,ValueError):
        failures.append('Job alert email');print('SOURCE FAILED: email',flush=True)
    if not successes:
        if not dry: send('⚠️ Private Job Alert: all sources unavailable; new jobs cannot be verified.')
        print('ERROR: all sources unavailable',flush=True)
        return 1
    state=load_state()
    if not dry and os.getenv('REQUIRE_DELIVERY_HISTORY')=='1' and not STATE.exists():
        raise RuntimeError('Permanent delivery history missing; refusing to restore obsolete cache automatically')
    # Preserve old delivery history indefinitely, including the legacy cache.
    if not dry and not STATE.exists() and LEGACY_STATE.exists(): save_state(state)
    matches=[];keys=set()
    print(f'SOURCE SUMMARY: {len(jobs)} records; {sum(bool(parse_date(j.published)) for j in jobs)} explicitly dated; {len(failures)} unavailable sources',flush=True)
    if failures: print('::warning title=Limited private job coverage::Some sources unavailable; report is not exhaustive.',flush=True)
    for j in jobs:
        m=match(j,today)
        if m and m['key'] not in keys and m['identity'] not in keys:
            keys.update((m['key'],m['identity']));matches.append(m)
    matches.sort(key=lambda m:(m['salary_status']=='confirmed',m['score']),reverse=True)
    new=[m for m in matches if m['key'] not in state and m['identity'] not in state]
    selected=new
    stamp=datetime.now(TZ).strftime('%d-%b-%Y | %I:%M %p')
    header=f"🇧🇩 বেসরকারি চাকরি | নতুন নিয়োগ\n{stamp} (বাংলাদেশ সময়)\nনতুন: {len(selected)} | বেতন >৪০,০০০: {sum(m['salary_status']=='confirmed' for m in selected)} | বেতন যাচাই/অনুল্লিখিত: {sum(m['salary_status']!='confirmed' for m in selected)}\nউৎস সচল: {len(successes)} | সীমিত উৎস: {len(failures)}\nপ্রকাশ: আজ ও recovery mode-এ আগের সর্বোচ্চ ২ দিন | মিলের স্কোর আনুমানিক।"
    if dry:
        print(header);print(f'DRY RUN: {len(selected)} eligible report items; no Telegram or state changes');return 0
    if not selected:
        send(f'Private Job Alert | {stamp} (BD)\nNew eligible jobs: 0\nSources OK: {len(successes)}; failed: {len(failures)}\nDated records: {sum(bool(parse_date(j.published)) for j in jobs)}/{len(jobs)}\nযাচাইকৃত উৎসে নতুন যোগ্য চাকরি পাওয়া যায়নি।\nরিপোর্ট: https://github.com/Shahin4L/bd-private-job-alert/actions\n' + ('Limited coverage: ' + ', '.join(failures) if failures else 'Scan completed for checked sources.'))
        print('No eligible new jobs; scan status delivered',flush=True);return 0
    pages=[];blocks=[];items=[]
    for n,m in enumerate(selected,1):
        block=format_job(m,n)
        if blocks and len(('\n\n'.join(blocks+[block])).encode('utf-16-le'))//2>3200:
            pages.append((blocks,items));blocks=[];items=[]
        blocks.append(block);items.append(m)
    if blocks: pages.append((blocks,items))
    for i,(blocks,items) in enumerate(pages,1):
        message=f"{header}\nপর্ব {i}/{len(pages)}\n\n"+'\n\n'.join(blocks)
        if len(message.encode('utf-16-le'))//2>4096: raise RuntimeError('Telegram report exceeds message limit')
        try: send(message)
        except DeliveryUncertain:
            for m in items:
                for k in (m['key'],m['identity']): state[k]={'seen':str(today),'uncertain':True}
            save_state(state)
            print('::error title=Delivery uncertain::Fingerprints quarantined; automatic replay prevented.',flush=True)
            raise
        for m in items:
            for k in (m['key'],m['identity']):
                state[k]={'seen':str(today)}
        save_state(state);time.sleep(1.1)
    print(f'Telegram accepted: {len(selected)} fresh jobs in {len(pages)} report pages');return 0

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--dry-run',action='store_true');p.add_argument('--weekly',action='store_true');p.add_argument('--delivery-test',action='store_true')
    a=p.parse_args()
    try: return run(a.dry_run,a.weekly,a.delivery_test)
    except (RuntimeError,ValueError,OSError) as exc:
        print('ERROR: '+(str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__),file=sys.stderr);return 1
if __name__=='__main__': sys.exit(main())
