#!/usr/bin/env python3
"""Personal public profile for ismonov. Standard library only. Run from any directory."""
from __future__ import annotations
import html, json, math, os, random, re, sys, time, unicodedata
from collections import Counter
from datetime import datetime, timedelta, date, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.error import HTTPError
from zoneinfo import ZoneInfo
from xml.etree import ElementTree as ET

USER = "ismonov"
API = "https://api.github.com"
OUT = Path(__file__).resolve().parent
COLORS = {"HTML":"#ff996b","CSS":"#c3a1ff","Python":"#70bcff","JavaScript":"#ffe082",
          "Rust":"#e38767","Shell":"#91d8a5","TypeScript":"#6b9bea","Procfile":"#c6a8d9"}
BASE, PANEL, LINE, CREAM, MUTED, MINT, GOLD = "#10181f","#17232d","#2c3e48","#faf3df","#afc3c9","#72ebbe","#ffbe79"
def clean(s):
    return ' '.join(''.join(c for c in str(s) if c.isprintable() or c in '\t\n').split())
def e(s): return html.escape(clean(s),quote=True)
def brief(s,n): return s if len(s)<=n else s[:n-1].rstrip()+'…'
def norm(v): return ''.join(c for c in unicodedata.normalize('NFKD',v.casefold()) if not unicodedata.combining(c)).strip()

def get(url, query=None, raw=False):
    if query: url+='?'+urlencode(query)
    headers={'User-Agent':'ismonov-profile-studio/4.0','Accept-Language':'en'}
    if url.startswith(API+'/'):
        headers['Accept']='application/vnd.github+json'
        if os.getenv('GITHUB_TOKEN'): headers['Authorization']='Bearer '+os.environ['GITHUB_TOKEN']
    for retry in range(3):
        try:
            with urlopen(Request(url, headers=headers),timeout=18) as f:
                data=f.read(4_000_000)
            return data if raw else json.loads(data)
        except (OSError,ValueError) as exc:
            if retry==2 or (isinstance(exc,HTTPError) and exc.code<500 and exc.code!=429): raise
            time.sleep(2**retry)

def optional(label,func):
    try: return func()
    except Exception as err:
        print('::warning::'+label+' unavailable ('+type(err).__name__+')',file=sys.stderr)
        return None

def resolve(location):
    parts=[v.strip() for v in location.split(',') if v.strip()]
    if not parts: return None
    q=dict(name=', '.join(parts[:2]),count=30,language='en',format='json')
    if len(parts)>2:
        country={'usa':'US','united states':'US','uk':'GB','united kingdom':'GB'}.get(norm(parts[-1]),parts[-1])
        if len(country)==2: q['countryCode']=country.upper()
    def valid(p):
        if norm(p['name'])!=norm(parts[0]): return False
        if len(parts)>2 and 'countryCode' not in q and norm(parts[-1])!=norm(p.get('country','')): return False
        return True
    def lookup():
        return [p for p in get('https://geocoding-api.open-meteo.com/v1/search',q).get('results',[]) if valid(p)]
    rows=lookup()
    if not rows and len(parts)>1:
        q['name']=parts[0]
        rows=[p for p in lookup() if norm(parts[1]) in {norm(p.get(k,'')) for k in ['country','country_code','admin1']}]
    return max(rows,key=lambda p:p.get('population',0),default=None)

def kind(k):
    if k in (0,1): return 'Clear'
    if k==2: return 'Partly cloudy'
    if k==3: return 'Overcast'
    if k in (45,48): return 'Fog'
    if k in (51,53,55,56,57): return 'Drizzle'
    if k in (61,63,65,66,67,80,81,82): return 'Rain'
    if k in (71,73,75,77,85,86): return 'Snow'
    if k in (95,96,97,99): return 'Thunderstorm'
    return 'Unknown'

def phase_at(t,rise,setting,is_day):
    if rise and abs((t-rise).total_seconds())<2400: return 'Dawn'
    if setting and abs((t-setting).total_seconds())<2400: return 'Sunset'
    if rise and setting and rise.date()==t.date()==setting.date(): is_day=rise<=t<setting
    return 'Day' if is_day else 'Night'

def conditions(location):
    p=resolve(location)
    if not p:
        if location: raise ValueError("Could not resolve the location. Use City, Region or City, Country.")
        return dict(city="Location unset",phase="Night",kind="Unavailable",temp=None,now=None,sample=None,sun=.5)
    result=get('https://api.open-meteo.com/v1/forecast',dict(latitude=p['latitude'],longitude=p['longitude'],
        current='temperature_2m,weather_code,is_day',daily='sunrise,sunset',timezone='auto',
        forecast_days=1,timeformat='unixtime',temperature_unit='celsius'))
    tz=ZoneInfo(result['timezone'])
    now=datetime.now(tz).replace(microsecond=0)
    cur=result['current']
    dt=lambda x:datetime.fromtimestamp(x,tz) if x else None
    rise,setting=[dt(result['daily'][k][0]) for k in ('sunrise','sunset')]
    phase=phase_at(now,rise,setting,cur['is_day'])
    sun=max(.0,min(1,(now-rise)/(setting-rise))) if rise and setting and setting>rise else .5
    return dict(latitude=p['latitude'],longitude=p['longitude'],tz=tz.key,rise=rise,setting=setting,city=p['name']+', '+p.get('country_code',''),phase=phase,kind=kind(cur['weather_code']),
                temp=cur['temperature_2m'],now=now,sample=dt(cur['time']),sun=sun)

def calendar_counts(markup):
    # Public contribution grid, with individual day counts linked by tooltip ID.
    items={}
    for tag in re.findall(r'<td\b[^>]+>',markup,re.I):
        attrs=dict(re.findall(r'([\w-]+)="([^"]*)"',tag))
        if 'data-date' in attrs and 'id' in attrs: items[attrs['id']]=date.fromisoformat(attrs['data-date'])
    counts={}
    for key,txt in re.findall(r'<tool-tip\b[^>]*?\bfor="([^"]+)"[^>]*>\s*([^<]+)',markup,re.I):
        if key not in items: continue
        n=re.match(r'(No|[0-9,]+) contributions?\b',txt.strip(),re.I)
        if n: counts[items[key]]=0 if n[1].lower()=='no' else int(n[1].replace(',',''))
    if len(counts)<360: raise ValueError('Public calendar incomplete')
    return counts

def calendar_data(end):
    # The public calendar does not require credentials. Fall back to GitHub GraphQL on Actions.
    start=end-timedelta(days=364)
    def from_html():
        grid=calendar_counts(get(f'https://github.com/users/{USER}/contributions',raw=True).decode())
        if start not in grid or end not in grid: raise ValueError('Missing dates')
        return grid
    values=optional('Public HTML calendar',from_html)
    if values is not None: return values
    if not os.getenv('GITHUB_TOKEN'): raise ValueError('No calendar available')
    query='''query($user:String!,$start:DateTime!,$end:DateTime!){user(login:$user){
      contributionsCollection(from:$start,to:$end){contributionCalendar{weeks{
      contributionDays{date contributionCount}}}}}}'''
    data=json.dumps({'query':query,'variables':dict(user=USER,start=start.isoformat()+'T00:00:00Z',end=end.isoformat()+'T23:59:59Z')}).encode()
    req=Request(API+'/graphql',data=data,headers={'Content-Type':'application/json','User-Agent':'ismonov-studio',
        'Authorization':'Bearer '+os.environ['GITHUB_TOKEN']})
    with urlopen(req,timeout=20) as f:
        weeks=json.load(f)['data']['user']['contributionsCollection']['contributionCalendar']['weeks']
    grid={date.fromisoformat(d['date']):d['contributionCount'] for w in weeks for d in w['contributionDays']}
    if start not in grid or end not in grid: raise ValueError('Missing GraphQL dates')
    return grid

def activity_stats(grid,end):
    if grid is None: return None,None,None
    vals=[grid[end-timedelta(days=n)] for n in reversed(range(365))]
    best=active=0
    for n in vals:
        active=(active+1) if n else 0
        best=max(best,active)
    return sum(vals),active,best

def collect(cfg):
    user=get(API+'/users/'+USER)
    location=(os.getenv('STUDIO_CITY','').strip() or cfg['city'].strip() or user.get('location') or '').strip()
    wx=optional('Local weather',lambda:conditions(location))
    if wx is None:
        # Weather outages must not stop bio, project and GitHub updates.
        prev=json.loads((OUT/'state.json').read_text(encoding='utf-8'))
        tz=ZoneInfo(prev['tz'])
        dt=lambda x:datetime.fromtimestamp(x,tz) if x else None
        now=datetime.now(tz).replace(microsecond=0)
        rise,setting=dt(prev['sunrise']),dt(prev['sunset'])
        if rise and setting:
            rise=rise.replace(year=now.year,month=now.month,day=now.day)
            setting=setting.replace(year=now.year,month=now.month,day=now.day)
        phase=phase_at(now,rise,setting,7<=now.hour<18)
        sun=max(0,min(1,(now-rise)/(setting-rise))) if rise and setting and setting>rise else .5
        wx=dict(latitude=prev['lat'],longitude=prev['lon'],tz=tz.key,rise=rise,setting=setting,city=prev['city'],
                phase=phase,kind=prev['wx'],temp=prev['temp'],now=now,sample=dt(prev['sample']),sun=sun)
    end=(wx['now'] or datetime.now(timezone.utc)).date()
    since=(end-timedelta(days=364)).isoformat()
    repos=[]
    for page in range(1,11):
        rows=get(API+'/users/'+USER+'/repos',dict(per_page=100,sort='updated',type='owner',page=page))
        repos.extend(r for r in rows if not r['private'] and r['owner']['login']==USER)
        if len(rows)<100: break
    own=[r for r in repos if not r['fork']]
    languages=Counter(r['language'] for r in own if r.get('language'))
    # Public commit and pull-request searches refer to the trailing 365 days.
    commits=optional('Commit search',lambda:get(API+'/search/commits',dict(q=f'author:{USER} author-date:>={since} is:public',sort='author-date',order='desc',per_page=30)))
    prs=optional('Pull request search',lambda:get(API+'/search/issues',dict(q=f'author:{USER} type:pr is:public created:>={since}',per_page=1)))
    for search in (commits,prs):
        if search and search.get('incomplete_results'):
            search['total_count']=None
    log=[]
    for c in (commits or {}).get('items',[]):
        if c['repository'].get('private'): continue
        repo=c['repository']['name']
        subject=clean(c['commit']['message'].partition('\n')[0])
        line=(brief(repo,16),brief(subject,32))
        if line not in log: log.append(line)
    grid=optional('Contribution calendar',lambda:calendar_data(end))
    total,current,best=activity_stats(grid,end)
    return dict(wx=wx,sign=re.sub('[^A-Z0-9.-]','',norm(cfg['name'].split()[0]).upper())[:18] or USER.upper(),repos={r['name']:r for r in repos},languages=languages,
                count=user['public_repos'],followers=user['followers'],stars=sum(r['stargazers_count'] for r in repos),
                commits=(commits or {}).get('total_count'),prs=(prs or {}).get('total_count'),log=log[:5]+[v for v in log[5:] if v[0]!=USER][:3],
                grid=grid,total=total,current=current,best=best,end=end)

# A small hand-drawn grid alphabet used for the lightbox and section titles.
GLYPHS = dict(zip('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789>.-/',[
 '0e11111f111111','1e11111e11111e','0f10101010100f','1e11111111111e','1f10101e10101f','1f10101e101010',
 '0f10101711110f','1111111f111111','1f04040404041f','0702020212120c','11121418141211','1010101010101f',
 '111b1515111111','11191513111111','0e11111111110e','1e11111e101010','0e11111115120d','1e11111e141211',
 '0f10100e01011e','1f040404040404','1111111111110e','11111111110a04','11111115151b11','11110a040a1111',
 '11110a04040404','1f01020408101f','0e11131519110e','040c040404040e','0e11010204081f','1e01010e01011e',
 '02060a121f0202','1f10101e01011e','0e10101e11110e','1f010204080808','0e11110e11110e','0e11110f01010e',
 '10080402040810','00000000000606','0000001f000000','01010204081010']))
def letters(x,y,title,k,col):
    d=[]
    for i,c in enumerate(title.upper()):
        if c not in GLYPHS: continue
        for j,b in enumerate(bytes.fromhex(GLYPHS[c])):
            for bit in range(5):
                if b&(16>>bit): d.append(f'M{i*6+bit} {j}h1v1h-1Z')
    return f'<path fill="{col}" transform="translate({x} {y}) scale({k})" d="{"".join(d)}"/>'
def rect(x,y,w,h,c,extra=''):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{c}" {extra}/>'
def path(d,c,extra=''):return f'<path d="{d}" fill="{c}" {extra}/>'
def txt(x,y,t,size=18,color=CREAM,bold=500,anchor='start',mono=False,extra=''):
    font="ui-monospace, Menlo, Consolas, 'Liberation Mono', monospace" if mono else "-apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif"
    return f'<text x="{x}" y="{y}" font-family="{font}" font-size="{size}" font-weight="{bold}" text-anchor="{anchor}" fill="{color}" {extra}>{e(t)}</text>'
def dot(x,y,r,c,extra=''):return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{c}" {extra}/>'
def gradient(id_,colors,radial=False):
    tag='radialGradient' if radial else 'linearGradient'
    attrs='' if radial else ' x1="0%" x2="0%" y1="0%" y2="100%"'
    s=f'<{tag} id="{id_}"{attrs}>'
    for i,col in enumerate(colors):
        if type(col) is tuple: col,a=col
        else:a=1
        s+=f'<stop offset="{i/(len(colors)-1):.3f}" stop-color="{col}" stop-opacity="{a}"/>'
    return s+f'</{tag}>'
def anim(x,y,duration,delay=0,mode='alternate'):
    # transform inside an untransformed group; separate transforms for clock hands.
    return f'<g style="--x:{x}px;--y:{y}px;animation:slide {duration}s linear {delay}s infinite {mode}">'
def svg(w,h,title,body):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img">
<title>{e(title)}</title>
<style>
@keyframes slide{{from{{transform:translate(0,0)}}to{{transform:translate(var(--x),var(--y))}}}}
@keyframes glint{{0%,100%{{opacity:.28}}50%{{opacity:1}}}}
@keyframes blink{{0%,42%,46%,89%,93%,100%{{opacity:1}}43%,45%,90%,92%{{opacity:0}}}}
@keyframes thump{{0%,100%{{transform:translateY(0)}}50%{{transform:translateY(-1px)}}}}
@keyframes wag{{0%,100%{{transform:rotate(-9deg)}}50%{{transform:rotate(18deg)}}}}
@keyframes tick{{from{{transform:rotate(0deg)}}to{{transform:rotate(360deg)}}}}
@keyframes vapor{{0%{{transform:translate(0,0);opacity:0}}25%{{opacity:.8}}65%{{opacity:.5}}100%{{transform:translate(4px,-12px);opacity:0}}}}
@keyframes distant{{0%,77%,88%,100%{{opacity:.04}}82%{{opacity:.64}}}}
@media(prefers-reduced-motion:reduce){{*{{animation:none!important}}}}
</style>
{body}
</svg>'''
def mix(a,b,t):
    return '#' + ''.join(f'{round((1-t)*int(a[i:i+2],16)+t*int(b[i:i+2],16)):02x}' for i in (1,3,5))
def palette(wx):
    phase=wx['phase']; kind=wx['kind']
    sky,mid,low,wall,wood,light={
      'Night':('#12193b','#33487e','#c27f8d','#24283d','#7b4d42','#ffc16b'),
      'Dawn':('#4c5091','#e8979e','#ffdc9d','#423750','#a16650','#ffcf8b'),
      'Sunset':('#493575','#e47073','#ffd489','#483147','#a55b3f','#ffac69'),
      'Day':('#4597ce','#80d1e4','#f9e8bd','#526a77','#b57954','#fff4ca')}[phase]
    if kind in ('Rain','Drizzle','Snow','Thunderstorm','Fog','Overcast'):
        f=.22 if kind=='Overcast' else .58
        sky,mid,low,wall=[mix(a,b,f) for a,b in zip((sky,mid,low,wall),('#27334a','#586e82','#9bafbd','#1c2d43'))]
    return sky,mid,low,wall,wood,light

def outside(wx,colors):
    # View through the 196 x 134 pane. The skyline is an illustration.
    sky,mid,low,wall,wood,light=colors
    night=wx['phase']=='Night'; kind=wx['kind']
    wet=kind in ('Rain','Drizzle','Thunderstorm'); snow=kind=='Snow'
    cloudy=kind not in ('Clear','Unknown','Unavailable')
    dark=night or wx['phase']=='Sunset' or wet
    rng=random.Random(137)
    g=['<g transform="translate(18 22)" clip-path="url(#pane)">',rect(0,0,196,134,'url(#sky)')]
    add=g.append
    add('<g id="sky-effects">')
    if night:
        for i in range(49 if kind in ('Clear','Partly cloudy') else 14):
            x,y=rng.randint(2,195),rng.randint(1,70)
            add(rect(x,y,1 if i%10 else 2,1,'#fff6d2',f'style="animation:glint {2+i%5}s {-i%4-4}s infinite"'))
        if kind in ('Clear','Partly cloudy'):
            add(dot(127,27,34,'url(#moonGlow)'))
            add(path('M123 15h9v2h4v3h3v12h-3v4h-4v2h-10v-2h-4v-4h-3V21h3v-4h5z','#fff3c6'))
            add(path('M131 13h9v4h4v12h-4v2h-10v-2h-4V19h2v-4h3z',mix(sky,mid,.32)))
    elif kind in ('Clear','Partly cloudy'):
        x=int(21+wx['sun']*150); y=65-round(43*math.sin(wx['sun']*math.pi))
        add(dot(x,y,46,'url(#sunGlow)'))
        add(path(f'M{x-7} {y-13}h14v3h4v4h3v13h-3v4h-4v3h-14v-3h-4v-4h-3v-13h3v-4h4z','#fff1af'))
    if kind in ('Overcast','Drizzle','Rain','Snow','Thunderstorm'):
        for i in range(3):
            add(anim(12,0,20+i*3,-i*7))
            add(path(f'M-18 {6+i*15}h32v-4h22v2h27v-4h25v5h39v-5h22v1h60v8h-54v4h-26v-5h-48v4H49v-3h-67z',mix(sky,mid,.42+i*.11),'opacity=".75"')+'</g>')
    if cloudy or not night:
        for i,(x,y) in enumerate([(-12,25),(42,9),(115,44),(168,20),(-28,53)][:5 if cloudy else 2]):
            c=mix(mid,low,.21) if night else mix(low,'#ffffff',.25)
            add(anim(16+3*i,0,16+i*3,-i*5))
            add(path(f'M{x} {y}h16v-3h6v-4h13v3h10v4h6v3h14v4H{x}Z',c,'opacity=".58"'))
            add(rect(x+12,y+10,34,1,c,'opacity=".5"')+'</g>')
    add('</g>')
    for n in range(2):
        yy=77+n*10
        pts=[(x,yy+rng.randint(-3,3)+round(6*math.sin(x*.065+n*2))) for x in range(-3,205,4)]
        add(path('M-3 135V'+str(pts[0][1])+''.join(f'H{x}V{y}' for x,y in pts)+'V135Z',mix(low,sky,.49+n*.2)))
    # Two city layers with rooftop antennas and warm windows.
    for layer in (0,1):
        x=-5
        while x<196:
            w=rng.randint(8,19); y=rng.randint(68,95) if not layer else rng.randint(89,113)
            if 108<=x<=121 and not layer:y=54
            front=mix(sky,'#0e192f',.23+.42*layer)
            side=mix(front,mid,.38)
            add(rect(x,y,w,138-y,front)); add(rect(x,y,3,138-y,side));add(rect(x,y,w,1,mix(side,low,.28)))
            if rng.random()>.25:
                add(rect(x+3,y-4,w-5,4,front))
                if rng.random()>.4:
                    add(rect(x+5,y-11,1,8,front));add(rect(x+5,y-12,1,1,'#ff9482','style="animation:glint 3s infinite"'))
            for wy in range(y+4,131,5):
                for wx_ in range(x+4,x+w-1,4):
                    if rng.random()<.53:continue
                    lamp=rng.choice(['#ffbd78','#ffda8f','#ff9982','#8ab6df']) if dark else mid
                    add(rect(wx_,wy,2,2,lamp,'opacity=".85"'))
            x+=w+1
    # Distant train with lit windows along a raised track.
    add(rect(0,119,196,3,'#151c30'));add(rect(0,122,196,1,'#797392'))
    add(anim(274,0,19,-10,'normal'))
    for x in (-73,-49,-25):
        add(rect(x,113,23,6,'#6c7590'));add(rect(x,117,23,2,'#343854'))
        for n in range(5):add(rect(x+2+n*4,114,2,2,'#ffdf98'))
    add('</g>')
    # Foreground silhouettes and reflections.
    for x in (8,40,169,183):
        h=rng.randint(14,32)
        add(path(f'M{x} 134v-{h}h2v{h}Z','#101d30'))
        add(path(f'M{x-2} {134-h}h-10v4h-3v-5h3v-3h8v-3h-4v-3h6v2h4v4h6v-4h5v-2h4v4h-4v3h7v3h2v4h-3v-2h-7v4h-4v-4h-4v-2h-3v5h-3Z','#152035'))
    add('<g id="weather-effects">')
    if kind=='Fog':
        for j in range(5):add(anim(14,0,8+j,-j)+rect(-15,56+j*16,225,13,low,'opacity=".34"')+'</g>')
    if kind=='Thunderstorm':add(path('M120 7h10l-11 21h12L99 62l11-26H99Z','#fff6d2','style="animation:distant 12s infinite"'))
    if wet or snow:
        for i in range(70 if kind in ('Rain','Thunderstorm') else 48):
            x,y=rng.randrange(-5,214),rng.randrange(0,134)
            if i%4==0:
                if snow:add(rect(x,y,1.5,1.5,'#fafafa','opacity=".7"'))
                else:add(path(f'M{x} {y}l-1 4','none','stroke="#c4dded" stroke-width=".8" opacity=".44"'))
            secs=(6+i%6) if snow else (1+i%5*.17)
            add(anim(-13 if snow else -39,160,secs,-round(rng.random()*secs,2),'normal'))
            if snow:add(rect(x,-12,2 if i%3 else 1,2,'#f5fffd','opacity=".95"'))
            else:add(path(f'M{x} -12l-2 9','none','stroke="#afdcf3" stroke-width=".85" opacity=".75"'))
            add('</g>')
    add('</g>')
    add(path('M0 0H26L0 62ZM50 0H61L3 134H0V122Z','#c6ecff','opacity=".07"'))
    add('</g>')
    return ''.join(g)

def cat(sleep):
    # Tabby resting on the deep window seat. Body and tail move independently.
    p=['<g transform="translate(81 124)">',rect(3,28,77,4,'#412934')]
    a=p.append
    a('<g style="transform-origin:20px 23px;animation:wag 3.5s ease-in-out infinite">')
    a(path('M25 21H10v-3H6v-5H2V6h-5v10h3v6h5v4h8v2h13Z','#98533b'))
    a(path('M24 21H11v-3H7v-5H3V6h-5v9h3v5h5v4h7v2h12Z','#f5a34e'))
    a(rect(-2,6,5,5,'#ffe2b0')+rect(6,18,5,3,'#b55a37')+rect(13,21,3,5,'#bb5c37')+'</g>')
    a('<g style="animation:thump 2.8s ease-in-out infinite">')
    a(path('M14 22h2v-6h4v-4h6V9h22v2h9v4h6v5h4v7h-5v3H17v-3h-3Z','#a75839'))
    a(path('M15 21h2v-5h4v-3h6v-3h21v2h8v4h6v4h3v6h-5v2H18v-2h-3Z','#f1a051'))
    a(path('M18 20v-4h4v-3h5v-3h21v2H28v3h-5v3h-3v2Z','#ffd38a'))
    for x in (29,36,43):a(path(f'M{x} 11h4v4h-1v3h-2v-3h-1Z','#c16b38'))
    a(path('M31 25h12v-3h15v-4h9v10H31Z','#ffe1ac'))
    yy=3 if sleep else 0
    a(f'<g transform="translate(0 {yy})">')
    a(path('M48 4v-6h4v2h3v3h12V0h3v-3h4v10h2v12h-3v3h-5v2H54v-2h-5v-4h-3V7h2Z','#ae5836'))
    a(path('M49 5v-6h3v3h3v2h13V2h3v-3h2v8h2v11h-3v3h-6v2H55v-2h-5v-4h-3V8h2Z','#ffb55e'))
    a(path('M50 2v5h5ZM72 2v5h-5Z','#dc8170'))
    a(path('M51 16h4v-2h12v2h5v4h-6v3H55v-2h-4Z','#ffeac1'))
    a(path('M59 4h4v5h-1v2h-2V9h-1ZM54 4h3v4h-2ZM65 4h3l-1 4h-2Z','#c16a38'))
    for x in (53,66):
        a(rect(x,14,4,1,'#3a2931'))
        if not sleep:
            a('<g style="animation:blink 5.8s infinite">'+rect(x,11,4,4,'#352535')+rect(x,11,2,1,'#fff8e6')+'</g>')
    a(path('M59 16h4v1h-1v1h-2v-1h-1Z','#a25a58'))
    a(path('M61 18v2h-3m3 0h3M44 16h7m-8 3h8m20-3h8m-8 3h9','none','stroke="#f9d4a3" stroke-width=".8"'))
    a('</g></g>')
    for x in (49,64):a(path(f'M{x} 27h3v-1h6v1h2v3H{x}Z','#ffe7b7'))
    if sleep:
        for n in (0,1):
            a(f'<g style="animation:vapor 3.6s {-n*1.8}s infinite">'+letters(67+n*6,-7-n*4,'Z',1 if not n else 1.4,'#fff1ca')+'</g>')
    a('</g>')
    return ''.join(p)

def room(d):
    wx=d['wx']; now=wx['now']; phase=wx['phase']; dark=phase=='Night'
    lights=phase!='Day' or wx['kind'] in ('Overcast','Drizzle','Thunderstorm','Rain','Snow','Fog')
    colors=palette(wx)
    sky,mid,low,wall,wood,light=colors
    ink='#141622'; edge=mix(wood,'#ffdc90',.39)
    g=['<defs>',gradient('sky',[sky,mid,low]), gradient('walls',[mix(wall,ink,.28),wall,mix(wall,ink,.35)]),
       gradient('sunGlow',[(light,.68),(light,0)],True),gradient('moonGlow',[('#d7e1ff',.33),('#99bff7',0)],True),
       gradient('lamp',[(light,.50),(light,0)],True),gradient('neon',[(MINT,.20),(MINT,0)],True),
       gradient('floor',[mix(wood,ink,.31),mix(wood,ink,.72)]),
       '<clipPath id="pane"><rect width="196" height="134"/></clipPath><clipPath id="terminal"><rect x="272" y="83" width="116" height="46"/></clipPath></defs>',
       '<g transform="scale(2)" shape-rendering="crispEdges">',rect(0,0,480,230,'url(#walls)')]
    a=g.append
    for x in range(0,480,17):a(rect(x,0,1,198,ink,'opacity=".16"'))
    a(rect(0,193,480,37,'url(#floor)'));a(rect(0,189,480,4,ink))
    for j in [196,204,215,227]:
        a(rect(0,j,480,1,ink,'opacity=".55"'))
        for x in range(j%91,480,91):a(rect(x,j-7,1,7,ink,'opacity=".32"'))
    a(rect(10,14,212,151,ink));a(rect(13,17,206,146,wood));a(rect(15,19,202,141,'#3f2c32'))
    a(outside(wx,colors))
    for x in [76,157]:
        a(rect(x,21,4,137,'#251f2e'));a(rect(x,21,1,137,'#72555b'))
    a(rect(18,60,196,4,'#272130'));a(rect(18,60,196,1,'#765761'))
    a(rect(11,14,210,5,'#63413b'))
    for y in (18,22,26): a(rect(14,y,204,2,mix(wood,ink,.12)))
    a(rect(211,19,1,37,edge));a(rect(210,56,3,5,edge))
    # The image cannot read a device clock. Step forward from the saved local time.
    if now:
        a(rect(25,34,43,16,ink));a(rect(26,35,41,14,'#122633'))
        a('<clipPath id="digits"><rect x="26" y="35" width="41" height="14"/></clipPath>')
        a('<g id="clock-digits" clip-path="url(#digits)">')
        a(txt(46.5,46,':',10,MINT,700,'middle',True,'style="animation:glint 2s infinite"'))
        # Each strip begins at the saved digit, including under reduced motion.
        for x,start,steps,interval,elapsed in [(37,now.hour,24,3600,now.minute*60+now.second),
                (52.5,now.minute//10,6,600,(now.minute%10)*60+now.second),(59,now.minute%10,10,60,now.second)]:
            a(f'<g style="--x:0px;--y:{-15*steps}px;animation:slide {steps*interval}s steps({steps},end) -{elapsed}s infinite">')
            for i in range(steps+1):
                digit=(start+i)%steps
                a(txt(x,46+15*i,f'{digit:02d}' if steps==24 else digit,10,MINT,700,'middle',True))
            a('</g>')
        a('</g>')
        a(txt(46.5,46,'',10,MINT,700,'middle',True,'id="display-time"'))
    a(rect(10,156,212,8,'#442d32'));a(rect(8,155,215,4,wood));a(rect(9,155,213,1,edge))
    # Cushioned reading nook, a cat bed and a stack of books.
    a(rect(17,164,197,25,'#312535'))
    for i in range(3):
        x=20+i*64
        a(rect(x,165,61,22,'#4a3942'));a(rect(x+1,165,59,2,'#775559'))
        a(rect(x+26,172,10,2,'#b9875f'))
    a(rect(80,151,84,4,'#994c46'));a(rect(83,150,79,2,'#dd7a5c'))
    a('<g id="cat-night" opacity="'+('1' if dark else '0')+'">'+cat(True)+'</g>')
    a('<g id="cat-day" opacity="'+('0' if dark else '1')+'">'+cat(False)+'</g>')
    for j,c in enumerate(('#995e41','#6965a5','#458d8f')):
        x=171+j*2; y=149-5*j
        a(rect(x,y,24,5,c));a(rect(x+2,y+1,22,3,'#dcc1a6'))
    # Indoor foliage in the foreground.
    def plant(x,y,k):
        a(f'<g transform="translate({x} {y}) scale({k})">')
        a(path('M-10 0v-4h20v4H8v13H6v3H-6v-3h-2V0Z','#a35542'));a(rect(-10,-4,20,2,'#df8c60'))
        a(rect(-5,0,4,13,'#c77551'));a(rect(-1,-30,2,26,'#4d9064'))
        for j in range(6):
            scale=1 if j%2 else -1
            a(f'<g transform="translate(0 {-9-j*4}) scale({scale} 1)">')
            a(path('M0 0v-4h3v-3h5v-2h9v6h-3v3H8v2H3V0Z',['#488261','#75a25f','#497866'][j%3]))
            a(path('M1 0v-2h3v-2h5v-2h5v1H9v2H5v2H3v1Z','#9cc875')+'</g>')
        a('</g>')
    plant(37,174,1.5)
    a(path('M54 204h146l10 14H39Z','#413146'));a(path('M56 205h141l7 11H45Z','#6a4551'))
    for x in range(56,192,11):a(path(f'M{x} 210l4-3 4 3-4 3Z','#b27b64'))
    a(path('M20 158h190l123 61H107Z','#ffdc9c','id="sun-patch" opacity="'+('0' if lights else '.13')+'"'))
    # Brass clock advances from the generation time. Timestamp below gives the sample age.
    a(dot(438,32,21,ink));a(dot(438,31,19,wood));a(dot(438,31,17,'#f4e3bb'))
    for i in range(12):
        angle=2*math.pi*i/12
        a(dot(round(438+14*math.sin(angle)),round(31-14*math.cos(angle)),1 if i%3==0 else .65,'#885d4b'))
    if now:
        for angle,length,width,period,c in [(now.hour*30+now.minute/2+now.second/120,8,2,43200,ink),(now.minute*6+now.second/10,12,1.6,3600,ink),(now.second*6,13,.9,60,'#be5337')]:
            a(f'<g id="clock-{period}" transform="rotate({angle} 438 31)"><g style="transform-origin:438px 31px;animation:tick {period}s linear infinite">'+rect(438-width/2,31-length,width,length+2,c)+'</g></g>')
    a(dot(438,31,1.6,'#8f4739'))
    # Name lightbox with individual pixel letters.
    a(rect(245,16,154,34,ink));a(rect(247,18,150,29,mix(wood,ink,.4)))
    sign=d.get('sign','MUHAMMADIQBOL')
    key=min(1.75,134/max(6*len(sign)-1,1))
    a(rect(249,20,146,25,'#fae8b9'));a(letters(322-(len(sign)*6-1)*key/2,32.5-3.5*key,sign,key,'#452f34'))
    a(rect(249,44,146,1,'#d59d68'))
    # Shelving and a little trailing vine.
    for y in (97,136):
        a(rect(404,y,68,6,'#462e30'));a(rect(404,y,68,3,wood));a(rect(404,y,68,1,edge))
    for i,lang in enumerate(list(d['languages'])[:8]):
        x=407+i*7; h=15+((i*7+5)%11)
        a('<g><title>'+e(lang)+'</title>'+rect(x,97-h,6,h,COLORS.get(lang,'#5ba992'))+rect(x+1,99-h,4,1,CREAM)+rect(x+1,93,4,1,ink,'opacity=".5"')+'</g>')
    plant(460,88,.55)
    for j in range(6):
        a(rect(469,91+j*4,1,5,'#549465'));a(rect(467+(j%2)*3,93+j*4,4,3,'#64985e'))
    # Small landscape print and lens.
    a(rect(408,110,25,26,ink));a(rect(410,112,21,22,'#a67b81'))
    a(dot(425,118,3,'#ffcd8a'));a(path('M410 128l6-8 6 7 4-3 5 6v4h-21Z','#334b55'))
    a(rect(440,122,23,14,'#171927'));a(rect(442,120,9,3,'#3a404d'));a(rect(440,123,23,2,'#70747e'))
    a(dot(452,129,6,'#444457'));a(dot(452,129,4,ink));a(rect(450,127,2,2,'#75b299'))
    # Lamp and desk, with warm falloff and teal screen glow.
    a('<g id="light-pool" opacity="'+('1' if lights else '0')+'">')
    a(dot(249,119,79,'url(#lamp)'))
    a(path('M237 104h24l17 45h-59Z',light,'opacity=".19"'))
    a('</g>')
    a(rect(246,99,3,50,'#875546'));a(rect(238,146,19,3,edge))
    a(path('M238 87h19l8 17h-34Z',light if lights else '#c79263','id="lamp-shade"'));a(rect(231,104,34,3,CREAM if lights else '#935742'))
    a(rect(226,149,241,8,wood));a(rect(226,149,241,2,edge));a(rect(226,157,241,3,'#342536'))
    for x in (233,452):a(rect(x,160,7,40,'#52383a'));a(rect(x,160,2,40,wood))
    a(dot(329,115,83,'url(#neon)'))
    a(rect(325,131,11,16,'#424559'));a(rect(311,145,39,3,'#646373'))
    a(rect(263,65,134,74,ink));a(rect(265,66,130,71,'#464458'));a(rect(268,69,124,64,'#0b1722'))
    a(rect(268,69,124,11,'#203344'))
    for i,c in enumerate(('#fc927d',GOLD,MINT)):a(rect(272+i*5,73,3,3,c))
    a(txt(296,77,'~/ismonov   git log',6,'#a4b7c1',500,mono=True))
    a('<g clip-path="url(#terminal)">')
    log=d['log']
    if log:
        a(anim(0,-19*len(log),len(log)*3,-1,'normal'))
        for i,(repo,subject) in enumerate(log+log[:4]):
            a(txt(272,90+i*19,'› '+repo,6.5,MINT,600,mono=True))
            a(txt(272,98+i*19,subject,5.75,'#cedde2',500,mono=True))
        a('</g>')
    else:a(txt(274,96,'$ git log',7,MINT,mono=True))
    a('</g>'+rect(386,129,3,1,MINT,'style="animation:blink 1.4s infinite"'))
    a(path('M278 146h72l5 4h-82Z','#141c2b'))
    for x in range(278,351,4):a(rect(x,147,3,1,MINT,'opacity=".78"'))
    a(rect(365,146,8,3,'#8798a4'))
    a(rect(403,137,13,12,'#edc38f'));a(rect(415,139,5,7,'#edc38f'));a(rect(416,140,3,4,wall));a(rect(404,137,11,2,'#714537'))
    for i in range(3):a(path(f'M{405+i*3} 135v-3h2v-3h-2v-2','none',f'stroke="#fff0d3" stroke-width="1.1" style="animation:vapor 3s {-i}s infinite"'))
    # Studio chair and glowing workstation tower.
    a(rect(324,170,7,32,'#25242e'));a(rect(311,201,33,4,ink));a(rect(306,172,48,5,ink))
    a(path('M304 154h47v4h3v18h-4v5h-45v-4h-4v-20h3Z','#1c2335'))
    a(path('M308 154h38v3h4v15h-3v4h-38v-3h-4v-16h3Z','#435066'))
    a(rect(311,156,33,3,'#59637b'));a(rect(325,173,5,5,'#2e374e'))
    a(rect(407,161,35,42,ink));a(rect(410,164,29,37,'#263044'))
    for y in (174,191):
        a(dot(424,y,7,'#141d2a',f'stroke="{MINT}" stroke-width="1.25" style="animation:glint 4s infinite"'))
        a(f'<g style="transform-origin:424px {y}px;animation:tick 2s linear infinite">'+path(f'M424 {y}l-2-5h4Zm0 0l5 2-3 3Zm0 0l-5 2 1-4Z','#43827c')+'</g>')
    a('</g>')
    return ''.join(g)


def icon_file(key):
    if not re.fullmatch(r'[A-Za-z0-9_-]+',key): raise ValueError("Invalid icon name")
    filename=OUT/'icons'/(key+'.svg')
    if not filename.is_file(): raise ValueError(f'Missing icon {key}.svg')
    return filename

def configure():
    cfg=json.loads((OUT/'profile.json').read_text())
    if not re.fullmatch('#[0-9a-fA-F]{6}',cfg['accent']):raise ValueError('Use a six-digit hex accent color')
    if set(cfg['sections'])!={'about','projects','stack','activity','contact'}:raise ValueError('Keep all five section keys')
    for p in cfg['projects']:
        if not re.fullmatch('[A-Za-z0-9_.-]+',p['repo']) or p['repo'] in ['.','..']:raise ValueError('Invalid repository name')
        icon_file(p['icon'])
    for item in cfg['contacts']:
        if not re.match(r'^(https://[^/\s]+|mailto:[^\s]+)',item['url']):raise ValueError('Use HTTPS or mailto for contact links')
    return cfg

def stat(v):return '—' if v is None else str(v)
def display(d,cfg):
    wx=d['wx']; t=wx['now']; end=d['end']
    langs=d['languages']; n=sum(langs.values()); repos=d['repos']
    projects=[]
    for proj in cfg['projects']:
        meta=repos.get(proj['repo'],{})
        projects.append({**proj,'title':proj.get('title') or proj['repo'],
                         'description':proj.get('description') or meta.get('description') or '',
                         'lang':meta.get('language') or '', 'stars':meta.get('stargazers_count')})
    def stamp(t):return int(t.timestamp()) if t else None
    return dict(user=USER,city=wx['city'],tz=wx.get('tz','UTC'),wx=wx['kind'],phase=wx['phase'],
                temp=wx['temp'],sample=stamp(wx['sample']),updated=stamp(t),lat=wx.get('latitude'),lon=wx.get('longitude'),
                sunrise=stamp(wx.get('rise')),sunset=stamp(wx.get('setting')),
                stats={k:d[k] for k in ('commits','prs','stars','count','followers')},projects=projects,
                stack=[dict(name=lang,pct=round(count/n*100,1),color=COLORS.get(lang,'#77dabb')) for lang,count in langs.most_common()],
                activity=dict(total=d['total'],current=d['current'],best=d['best'],end=end.isoformat(),
                    days=[d['grid'][end-timedelta(days=i)] for i in reversed(range(365))] if d['grid'] else []))
def calendar(data):
    a=data['activity']; values=a['days']
    shades=['#253c47','#206653','#2ba77e','#61d99d','#bafaac']
    if not values:return svg(910,120,'Activity unavailable',rect(0,0,910,120,BASE)+txt(24,70,'Calendar unavailable',22,MUTED))
    end=date.fromisoformat(a['end']); first=end-timedelta(days=364)
    offset=(first.weekday()+1)%7
    g=[rect(0,0,910,156,BASE,'rx="12"')]
    lastmo=None
    for i,v in enumerate(values):
        dt=first+timedelta(days=i)
        column,row=divmod(i+offset,7)
        x=44+column*16; y=34+row*16
        if dt.month!=lastmo and (i>5 or dt.day<15) and column<51:
            g.append(txt(x,23,dt.strftime('%b'),14,MUTED,mono=True))
        lastmo=dt.month
        k=0 if v==0 else 1 if v==1 else 2 if v<=3 else 3 if v<=6 else 4
        g.append(rect(x,y,13,13,shades[k],'rx="2"'))
    for n,label in [(1,'M'),(3,'W'),(5,'F')]:g.append(txt(17,46+n*16,label,14,MUTED,mono=True))
    return svg(910,156,'Contributions in the last 365 days', ''.join(g))

START='<!-- studio:begin -->'
END='<!-- studio:end -->'
def markdown(cfg,s):
    link=f'https://github.com/{USER}'
    def section(key,body):
        opt=' open' if key in cfg['open'] else ''
        gap='' if key=='about' else '<br>\n'
        return f'<details{opt}>\n<summary><strong>{e(cfg["sections"][key].upper())}</strong></summary>\n{gap}\n{body}\n\n</details>'
    def when(timestamp):
        if not timestamp:return 'Unavailable'
        return datetime.fromtimestamp(timestamp,ZoneInfo(s['tz'])).strftime('%b %d, %H:%M %Z')
    status=e(s['city'])+' &nbsp; · &nbsp; '+e(s['wx'])
    if s['temp'] is not None: status+=f" &nbsp; · &nbsp; {s['temp']:.0f}°C / {s['temp']*1.8+32:.0f}°F"
    parts=[START,'<img src="./studio/room.svg" width="100%" alt="Animated studio with a tabby cat, local sky, clock and public commits">',
        f'<p align="center"><strong>{status}</strong> &nbsp; · &nbsp; <sub>Weather sampled {e(when(s["sample"]))}</sub></p>']
    about=f'''<img align="right" width="116" alt="{e(cfg['name'])}" src="https://avatars.githubusercontent.com/u/95686408?v=4&amp;s=384">

### {e(cfg['name'])}

**{e(cfg['role'])}** · {e(cfg['focus'])}

{e(cfg['about'])}

<br clear="right">'''
    groups={}
    stats=s['stats']
    labels={'commits':'Commits','prs':'Pull requests','stars':'Stars received','count':'Public repos','followers':'Followers'}
    headers=''.join(f'<th width="190" align="center">{label}</th>' for label in labels.values())
    values=''.join(f'<td align="center"><strong>{stat(stats[k])}</strong></td>' for k in labels)
    numbers=f'<table>\n<thead><tr>{headers}</tr></thead>\n<tbody><tr>{values}</tr></tbody>\n</table>'
    stamp='<sub>Commits and pull requests cover 365 days. Updated '+e(when(s['updated']))+'.</sub>'
    groups['about']=section('about','\n\n'.join([about,numbers,stamp]))
    entries=['<table>']
    for i,p in enumerate(s['projects']):
        if i%2==0:entries.append('<tr>')
        url=link+'/'+p['repo']
        extra=' · '.join(filter(None,[e(p['lang']),'★ '+stat(p['stars'])]))
        entries.append(f'''<td width="475" valign="top">
<a href="{url}"><img align="left" width="56" src="./studio/icons/{p['icon']}.svg" alt=""></a>
<a href="{url}"><b>{e(p['title'])}</b></a><br>
{e(p['description'])}<br>
<sub>{extra}</sub>
</td>''')
        if i%2==1 or i==len(s['projects'])-1:entries.append('</tr>')
    entries+=['</table>','',f'[All repositories]({link}?tab=repositories)']
    groups['projects']=section('projects','\n'.join(entries))
    if cfg['stack']:
        stack=' · '.join(f'<code>{e(k)}</code>' for k in cfg['stack'])
    else:
        rows=['Primary language by public, non-fork repository','', '<table>',
            '<thead><tr><th align="left" width="200">Language</th><th align="right" width="145">Share</th>'
            '<th align="left" width="605">Distribution</th></tr></thead>','<tbody>']
        for k in s['stack']:
            full=round(k['pct']*0.4)
            bar='▰'*full+'▱'*(40-full)
            rows.append(f'<tr><td><strong>{e(k["name"])}</strong></td><td align="right">{k["pct"]:.1f}%</td>'
                        f'<td><code>{bar}</code></td></tr>')
        rows.extend(['</tbody>','</table>'])
        stack='\n'.join(rows)
    groups['stack']=section('stack',stack)
    ac=s['activity']
    groups['activity']=section('activity',f'''**{stat(ac["total"])} contributions** over the last 365 days · through {ac["end"]}

[![Contribution calendar](./studio/calendar.svg)]({link}?tab=overview)

**Current streak** {stat(ac['current'])} days &nbsp; · &nbsp; **Best streak** {stat(ac['best'])} days''')
    groups['contact']=section('contact',' · '.join(f'<a href="{e(o["url"])}">{e(o["label"])}</a>' for o in cfg['contacts']))
    parts.extend(groups[k] for k in cfg['sections'])
    parts.append('<sub><a href="https://open-meteo.com/">Open-Meteo</a> · <a href="https://www.geonames.org/">GeoNames</a> · <a href="./studio/PROFILE.md">Customize this studio</a></sub>')
    parts.append(END)
    return '\n\n'.join(parts)+'\n'

def render(cfg,d,existing):
    global MINT
    MINT=cfg['accent']
    data=display(d,cfg)
    full=markdown(cfg,data)
    if existing.count(START)==1 and existing.count(END)==1 and existing.index(START)<existing.index(END):
        full=existing.split(START,1)[0]+full.rstrip()+existing.split(END,1)[1]
    elif existing:raise ValueError('Studio markers missing. No README changes were made.')
    img=svg(960,460,'Pixel studio • '+data['city']+' • '+data['wx'],room(d))
    documents={'README.md':full,'studio/room.svg':img+'\n','studio/calendar.svg':calendar(data)+'\n',
               'studio/state.json':json.dumps(data,ensure_ascii=False,indent=2)+'\n'}
    for name,value in documents.items():
        if name.endswith('.svg'):ET.fromstring(value)
    for name,value in documents.items():
        p=OUT.parent/name
        if p.is_symlink():raise ValueError('Unexpected output path')
        tmp=p.with_suffix('.studio-tmp')
        tmp.write_text(value,encoding='utf-8')
        tmp.replace(p)
    print('Studio refreshed.',data['city'],data['phase'],data['wx'])
if __name__=='__main__':
    cfg=configure()
    existing=(OUT.parent/'README.md').read_text(encoding='utf-8')
    render(cfg,collect(cfg),existing)
