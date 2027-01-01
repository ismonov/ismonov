#!/usr/bin/env python3
"""Render a looping pixel-art GIF using public GitHub profile and weather data."""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont

GITHUB = "https://api.github.com"
GEOCODER = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"

LANG_COLORS = {
    "Python": "#e7b758", "JavaScript": "#f3d45e", "TypeScript": "#5b91d4",
    "Rust": "#d97e66", "Go": "#54b9cb", "Java": "#d79b56",
    "C": "#85a0bc", "C++": "#e281a5", "HTML": "#ec855e", "CSS": "#937fcb",
    "Shell": "#8bc478", "Swift": "#ed8056", "PHP": "#9c99d0",
    "Ruby": "#e26a78", "Jupyter Notebook": "#dfa463", "Dockerfile": "#6a9ced",
    "Kotlin": "#a687ff", "Markdown": "#8ea7b3", "SQL": "#5ab7a8",
}

@dataclass(frozen=True)
class Studio:
    city: str
    local_time: datetime | None
    sunrise: datetime | None
    sunset: datetime | None
    weather: str
    temperature: float | None
    daylight: bool
    observed_at: datetime | None
    languages: tuple[str, ...] = ()
    activity: tuple[str, ...] = ()
    demo: bool = False
    repo_count: int | None = None
    followers: int | None = None

def get_json(url: str, params: dict | None = None, *, github: bool = False):
    if params:
        url += "?" + urlencode(params)
    headers = {"User-Agent": "ismonov-pixel-studio/1.0", "Accept": "application/json"}
    if github:
        headers.update({"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
        if os.environ.get("GITHUB_TOKEN"):
            headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    for attempt in range(2):
        try:
            with urlopen(Request(url, headers=headers), timeout=20) as response:
                return json.load(response)
        except HTTPError as exc:
            if attempt or exc.code not in {429, 500, 502, 503, 504}:
                raise
        except (URLError, TimeoutError):
            if attempt:
                raise
        time.sleep(2)
    raise RuntimeError("Request failed")

def norm(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c)).strip()

def geocode(location: str) -> dict | None:
    # Open-Meteo accepts a city followed by an admin1 or country qualifier.
    # For city, region, country, additionally enforce the last country.
    pieces = [p.strip() for p in location.split(",") if p.strip()]
    if not pieces:
        return None
    name = ", ".join(pieces[:2])
    params = {"name": name, "count": 20, "language": "en", "format": "json"}
    country = pieces[-1] if len(pieces) >= 3 else None
    if country:
        aliases = {"usa":"US","united states":"US","united states of america":"US",
                   "uk":"GB","united kingdom":"GB","uae":"AE","south korea":"KR"}
        code = aliases.get(norm(country), country.upper() if len(country) == 2 else None)
        if code:
            params["countryCode"] = code
    results = get_json(GEOCODER, params).get("results", [])
    if country and "countryCode" not in params:
        results = [r for r in results if norm(r.get("country","")) == norm(country)]
    # Require a city-name match rather than showing weather for a random fuzzy result.
    exact = [r for r in results if norm(r.get("name", "")) == norm(pieces[0])]
    if exact:
        results = exact
    else:
        # Translated names may differ slightly; only accept a unique qualified result.
        results = results if len(results) == 1 and len(pieces) > 1 else []
    if not results:
        return None
    # City-only input is inherently ambiguous; select the most populous exact match.
    return max(results, key=lambda r: r.get("population") or 0)

def weather_kind(code: int) -> str:
    if code in (0, 1): return "Clear"
    if code == 2: return "Partly cloudy"
    if code == 3: return "Overcast"
    if code in (45, 48): return "Fog"
    if code in (51, 53, 55, 56, 57): return "Drizzle"
    if code in (61, 63, 65, 66, 67, 80, 81, 82): return "Rain"
    if code in (71, 73, 75, 77, 85, 86): return "Snow"
    if code in (95, 96, 97, 99): return "Thunderstorm"
    return "Unknown"

def public_activity(username: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    user = quote(username, safe="")
    languages: tuple[str, ...] = ()
    activity: tuple[str, ...] = ()
    try:
        repos = get_json(f"{GITHUB}/users/{user}/repos",
                         {"per_page": 100, "sort": "updated", "type": "owner"}, github=True)
        languages = tuple(dict.fromkeys(r["language"] for r in repos
                                        if r.get("language") and not r.get("fork")))[:9]
    except Exception as exc:
        print(f"Optional language lookup failed: {type(exc).__name__}", file=sys.stderr)
    try:
        events = get_json(f"{GITHUB}/users/{user}/events/public", {"per_page": 30}, github=True)
        labels = {"PushEvent": "PUSH", "PullRequestEvent": "PR", "CreateEvent": "NEW",
                  "ReleaseEvent": "RELEASE", "IssuesEvent": "ISSUE", "WatchEvent": "STAR",
                  "ForkEvent": "FORK", "IssueCommentEvent": "COMMENT"}
        items = []
        for e in events:
            repo = (e.get("repo") or {}).get("name", "").split("/")[-1]
            if e.get("public", True) and e.get("type") in labels and repo and repo != username:
                items.append(f"{labels[e['type']]} {repo}")
        activity = tuple(dict.fromkeys(items))[:5]
    except Exception as exc:
        print(f"Optional activity lookup failed: {type(exc).__name__}", file=sys.stderr)
    return languages, activity

def fetch_studio(username: str, override: str = "") -> Studio:
    profile = get_json(f"{GITHUB}/users/{quote(username, safe='')}", github=True)
    languages, activity = public_activity(username)
    location = override.strip() or (profile.get("location") or "").strip()
    if not location:
        return Studio("Set GitHub profile location", None, None, None, "Unavailable", None, False, None, languages, activity, False, profile.get("public_repos"), profile.get("followers"))
    place = geocode(location)
    if not place:
        return Studio("Location not recognized", None, None, None, "Unavailable", None, False, None, languages, activity, False, profile.get("public_repos"), profile.get("followers"))
    data = get_json(FORECAST, {
        "latitude": place["latitude"], "longitude": place["longitude"],
        "current": "temperature_2m,weather_code,is_day",
        "daily": "sunrise,sunset", "timezone": "auto", "forecast_days": 1,
        "timeformat": "unixtime", "temperature_unit": "celsius",
    })
    tz = ZoneInfo(data["timezone"])
    now = datetime.now(tz).replace(second=0, microsecond=0)
    cur, daily = data["current"], data["daily"]
    d = lambda stamp: datetime.fromtimestamp(stamp, tz) if stamp is not None else None
    sunrise, sunset = d(daily["sunrise"][0]), d(daily["sunset"][0])
    # A sample from the prior date can occur around midnight. is_day is the
    # weather provider's independent day/night flag, useful in polar regions.
    day = bool(cur["is_day"])
    if sunrise and sunset and sunrise.date() == now.date() == sunset.date():
        day = sunrise <= now < sunset
    city = place["name"]
    region = place.get("admin1")
    if place.get("country_code") == "US" and region and norm(region) != norm(city):
        city += ", " + region
    elif place.get("country"):
        city += ", " + place["country"]
    return Studio(city, now, sunrise, sunset, weather_kind(int(cur["weather_code"])),
                  float(cur["temperature_2m"]), day, d(cur["time"]), languages, activity, False, profile.get("public_repos"), profile.get("followers"))

def period(s: Studio) -> str:
    if not s.local_time: return "Night"
    if s.sunrise and abs(s.local_time - s.sunrise) <= timedelta(minutes=40): return "Dawn"
    if s.sunset and abs(s.local_time - s.sunset) <= timedelta(minutes=40): return "Sunset"
    return "Day" if s.daylight else "Night"

# Artwork is drawn at native pixel resolution, then enlarged with nearest-neighbor.
W,H=480,240
FRAMES=40
DURATION=125
_FONT={}

def mix(a,b,t):
    aa=tuple(int(a[i:i+2],16) for i in (1,3,5))
    bb=tuple(int(b[i:i+2],16) for i in (1,3,5))
    return "#"+"".join(f"{round(x+(y-x)*t):02x}" for x,y in zip(aa,bb))

def font(size):
    if size not in _FONT:
        try: _FONT[size]=ImageFont.truetype("DejaVuSansMono.ttf",size)
        except OSError: _FONT[size]=ImageFont.load_default(size=size)
    return _FONT[size]

def txt(d,x,y,text,size=8,color="#d8e2ed",maxw=None):
    text=str(text)
    f=font(size)
    if maxw:
        while len(text)>1 and d.textlength(text,font=f)>maxw:
            text=text[:-2]+"…" if not text.endswith("…") else text[:-2]+"…"
    d.text((x,y),text,font=f,fill=color,stroke_width=0)

def scene(s: Studio, frame: int, n: int=FRAMES):
    """Frame number drives real movement, separate from weather snapshot time."""
    phase=period(s)
    t=frame/n
    theta=2*math.pi*t
    wet=s.weather in ("Rain","Drizzle","Thunderstorm")
    cloudy=s.weather in ("Partly cloudy","Overcast","Rain","Drizzle","Thunderstorm","Snow","Fog")
    dim=s.weather in ("Overcast","Rain","Drizzle","Thunderstorm","Snow","Fog","Unavailable","Unknown")
    lamp=phase!="Day" or dim
    sky,horizon,wall,floor,accent,light={
        "Day":("#75b5db","#b9dbe6","#3b5268","#3d4658","#80d0bf","#ffe6aa"),
        "Dawn":("#64649d","#eab1a5","#403e55","#332f45","#e0b2ca","#ffd293"),
        "Sunset":("#665184","#efa078","#47374c","#493348","#ecaa97","#ffc789"),
        "Night":("#111b38","#293c58","#242e49","#1e2840","#a4baf6","#ffdb9b"),
    }[phase]
    if dim:
        sky=mix(sky,"#46566a",.65); horizon=mix(horizon,"#8a9aab",.5)
        wall=mix(wall,"#1b263a",.3); floor=mix(floor,"#182238",.35)
    if s.weather=="Thunderstorm": sky,horizon="#233044","#57647c"
    im=Image.new("RGB",(W,H),"#10182a"); d=ImageDraw.Draw(im)
    def r(x,y,w,h,c): d.rectangle((int(x),int(y),int(x+w-1),int(y+h-1)),fill=c)
    def poly(points,c): d.polygon(points,fill=c)
    # Scene frame and floorboards.
    r(5,5,470,181,wall); r(5,5,470,4,"#19233a")
    for j in range(38): r(5,148+j,470,1,mix(floor,"#121b2b",j/58))
    r(5,143,470,5,mix(wall,"#11182a",.6))
    for y in (157,170,184): r(5,y,470,1,"#1a2539")
    for x in range(-68,530,46): poly([(x,148),(x+1,148),(x+30,185),(x+28,185)],"#1d293d")
    for x in range(15,471,17):
        for y in (17,56,104,133): r(x,y,1,1,mix(wall,"#acb7cc",.15))
    # Window: draw sky, real condition layers, and city into separate canvas.
    r(19,16,190,121,"#151d30"); r(23,20,182,113,mix(wall,"#a6b3c2",.34))
    r(27,24,174,105,"#101a2d")
    win=Image.new("RGB",(170,99)); wd=ImageDraw.Draw(win)
    def wr(x,y,w,h,c): wd.rectangle((int(x),int(y),int(x+w-1),int(y+h-1)),fill=c)
    for y in range(99): wr(0,y,170,1,mix(sky,horizon,y/98))
    rng=random.Random(81)
    if phase=="Night" or (phase in ("Dawn","Sunset") and not s.daylight):
        for i in range(36):
            x,y=rng.randrange(2,168),rng.randrange(1,60)
            glow=.35+.30*(1+math.sin(theta*2+i))/2
            wr(x,y,1+(i%7==0),1,mix(sky,"#f8eed8",glow))
        if not dim:
            wd.polygon([(130,11),(137,11),(137,13),(141,13),(141,17),(143,17),(143,23),(141,23),(141,26),(137,26),(137,28),(130,28),(130,26),(126,26),(126,23),(124,23),(124,16),(126,16),(126,13),(130,13)],fill="#fff0bd")
            wd.ellipse((132,6,150,22),fill=sky)
    elif not dim:
        p=.5
        if s.local_time and s.sunrise and s.sunset and s.sunset>s.sunrise:
            p=max(0,min(1,(s.local_time-s.sunrise)/(s.sunset-s.sunrise)))
        x=int(10+149*p); y=int(65-48*math.sin(math.pi*p))
        wd.polygon([(x-5,y-8),(x+5,y-8),(x+5,y-6),(x+8,y-6),(x+8,y-3),(x+10,y-3),(x+10,y+5),(x+7,y+5),(x+7,y+8),(x-7,y+8),(x-7,y+5),(x-10,y+5),(x-10,y-3),(x-8,y-3),(x-8,y-6),(x-5,y-6)],fill="#fff0a3" if phase=="Day" else "#ffd294")
    if cloudy:
        for i,(x,y) in enumerate([(9,20),(67,8),(120,34)] if dim else [(18,15),(114,29)]):
            x=int(x+5*math.sin(theta+i*1.5))
            c=mix(horizon,"#e5e9ed",.16) if phase!="Night" else mix(horizon,"#a4afc2",.24)
            wd.polygon([(x,y+7),(x+6,y+7),(x+6,y+3),(x+14,y+3),(x+14,y),(x+26,y),(x+26,y+3),(x+34,y+3),(x+34,y+7),(x+43,y+7),(x+43,y+12),(x,y+12)],fill=c)
    # Layered landscape and skyline.
    wd.polygon([(0,75),(22,52),(36,64),(60,35),(89,65),(111,45),(132,65),(157,50),(170,58),(170,99),(0,99)],fill=mix(horizon,"#425771",.56))
    wd.polygon([(0,85),(20,68),(40,87),(73,60),(100,82),(126,72),(170,80),(170,99),(0,99)],fill=mix(horizon,"#293a51",.72))
    rng=random.Random(2718)
    for x in range(-4,173,11):
        bw=rng.randrange(8,13); bh=rng.randrange(13,36); y=99-bh
        c=mix(horizon,"#1d2b40",.75); wr(x,y,bw,bh,c)
        if rng.random()>.45: wr(x+2,y-3,bw-4,3,c)
        for j in range(x+2,x+bw-1,4):
            for k in range(y+4,99,5):
                if rng.random()>.35:
                    lit=lamp and rng.random()>.32
                    wr(j,k,2,2,"#e3b279" if lit else mix(horizon,c,.4))
    if wet:
        rng=random.Random(902)
        for i in range(43 if s.weather!="Drizzle" else 22):
            seedx=rng.randrange(170); seedy=rng.randrange(113)
            speed=2 if i%3==0 else 3
            # Wrap fixed-distance per cycle so the GIF loops without a jump.
            y=(seedy+int(t*113*speed))%113-8
            x=(seedx-int(t*28*speed))%170
            wd.line((x,y,x-4,y+8),fill=mix(horizon,"#b8d8ec",.65),width=1)
    if s.weather=="Snow":
        rng=random.Random(916)
        for i in range(38):
            x=int((rng.randrange(170)+4*math.sin(theta+i))%170)
            y=(rng.randrange(103)+int(t*103))%103-3
            wr(x,y,2 if i%3 else 1,2 if i%3 else 1,"#f3f6fc")
    if s.weather=="Fog":
        for i,y in enumerate((56,68,82)):
            wr(0,y+int(2*math.sin(theta+i)),170,5,mix(horizon,"#d3dee3",.33))
    if s.weather=="Thunderstorm" and frame in (25,26):
        wd.polygon([(122,8),(132,8),(125,20),(134,20),(116,43),(122,24),(113,24)],fill="#fff1bd")
    im.paste(win,(29,27))
    r(110,25,5,104,"#26354b"); r(29,77,170,4,"#26354b")
    r(19,130,190,7,"#172135"); r(19,130,190,2,mix(wall,"#b6b8c6",.32))
    # Window clock on a little ledge: local time, not JavaScript.
    r(33,115,38,10,"#18253b"); r(34,116,36,8,"#253b50")
    txt(d,37,116,s.local_time.strftime("%H:%M") if s.local_time else "--:--",7,"#d7eddc")
    # Sunbeams: a real change in the room, not just the window color.
    if not lamp:
        poly([(209,27),(257,56),(390,186),(197,186),(153,137),(209,137)],mix(floor,light,.18))
        poly([(209,27),(247,52),(332,143),(308,143),(209,81)],mix(wall,light,.15))
        # Redraw baseboard to preserve the room's structure.
        r(211,143,264,3,mix(wall,"#151b2e",.45))
    # Rug, shelf, books, wall artwork and hanging plant.
    r(40,160,124,22,"#222f45"); r(42,162,120,18,"#46546b")
    for x in range(45,159,9): r(x,164,2,14,"#596982")
    r(230,16,141,28,"#19263a"); r(228,42,145,4,"#111b2e"); r(228,40,145,2,"#ad8978")
    for i,lang in enumerate(s.languages[:9]):
        x=235+i*14; h=16+(i*7)%9; c=LANG_COLORS.get(lang,["#7eb2a6","#ae91cb","#d3ab76"][i%3])
        r(x,40-h,10,h,c); r(x+1,41-h,1,h-2,mix(c,"#ffffff",.32)); r(x+3,35-h+5,5,2,mix(c,"#15263b",.55))
    if not s.languages: txt(d,237,28,"LANGUAGE SHELF",6,"#8192aa")
    r(390,17,52,39,"#172135"); r(393,20,46,33,"#34425b")
    poly([(397,48),(408,31),(418,43),(425,27),(438,48)],"#7c9cae"); r(399,25,7,7,"#e0ba83")
    r(449,15,18,4,"#a98474"); r(456,19,2,31,"#5e8c77")
    for x,y in [(451,26),(457,32),(452,39),(457,46)]: r(x,y,5,3,"#8db194")
    # Floor plant and pot.
    r(181,153,18,19,"#a67a69"); r(179,151,22,4,"#cc9b82"); r(189,135,2,17,"#5d8e77")
    for p in [[(190,142),(181,142),(181,137),(175,137),(175,133),(183,133),(183,136),(190,136)],
              [(190,137),(198,137),(198,131),(205,131),(205,126),(198,126),(198,130),(190,130)],
              [(190,147),(182,147),(182,144),(176,144),(176,140),(184,140),(184,143),(190,143)]]:
        poly(p,"#80ab88")
    # Warm lamp pool, rendered before furniture so it doesn't wash out the details.
    if lamp:
        # Soft glow with modest opacity, deliberately static per snapshot.
        glow=Image.new("RGBA",(W,H)); gd=ImageDraw.Draw(glow)
        for radius,alpha in [(66,9),(53,13),(40,17),(27,20)]:
            gd.ellipse((409-radius,112-radius,409+radius,112+radius),fill=tuple(int(light[i:i+2],16) for i in (1,3,5))+(alpha,))
        im=Image.alpha_composite(im.convert("RGBA"),glow).convert("RGB"); d=ImageDraw.Draw(im)
    # Desk and chair.
    r(225,140,235,8,"#141e30"); r(225,137,235,3,"#b3917a")
    for x in (233,449): r(x,148,5,34,"#172236"); r(x-1,181,8,3,"#111b2d")
    # Monitor / terminal. Scroll public event rows, no private activity.
    r(246,64,120,73,"#121a2a"); r(249,67,114,67,"#495974")
    r(252,70,108,61,"#101d2f"); r(252,70,108,9,"#26374e")
    for i,c in enumerate(("#e29c91","#e8c783","#80bea9")): r(256+i*5,73,3,3,c)
    txt(d,274,72,"PUBLIC ACTIVITY",6,"#aebed0")
    entries=s.activity[:5] or (("Waiting for live GitHub data",) if s.demo else ("No recent public activity",))
    # Text scrolls in a small clipped screen, shifting one row per animation loop.
    term=Image.new("RGB",(104,36),"#101d2f"); td=ImageDraw.Draw(term)
    shift=int(t*8*len(entries)) if len(entries)>3 else 0
    scroll_entries=entries+entries if len(entries)>3 else entries
    for i,item in enumerate(scroll_entries):
        txt(td,2,2+i*8-shift,"> "+item,6,accent if i==0 else "#9cacc2",100)
    im.paste(term,(254,81))
    if frame%10<6:
        r(257,121,4,4,accent)
    r(302,134,8,6,"#293951"); r(289,139,34,2,"#101929")
    # Pixel keyboard with cycling backlight.
    poly([(263,145),(333,145),(340,151),(257,151)],"#132237")
    for i in range(16): r(261+i*4,146,3,1,mix(accent,"#506786",.35+.15*math.sin(theta+i)))
    r(280,149,25,1,"#82a6c3"); r(345,145,8,5,"#26374c"); r(345,145,8,1,accent)
    # Task lamp, mug and animated steam.
    r(397,134,24,3,"#172130"); r(406,96,4,38,"#ac9079")
    poly([(398,80),(418,80),(425,96),(390,96)],"#e3c187" if lamp else "#957e6d")
    r(390,95,35,2,light if lamp else "#635e62")
    r(373,127,12,10,"#d2a6a2"); r(385,129,4,6,"#d2a6a2"); r(386,130,2,4,"#423846"); r(374,127,10,2,"#6e514d")
    for i in range(2):
        yy=124-int((t*12+i*6)%12); xx=378+int(2*math.sin(theta+i))
        d.line((xx,yy,xx,yy-3,xx+2,yy-3,xx+2,yy-5),fill=mix(wall,"#e8e0dd",.48),width=1)
    # PC tower and office chair.
    r(419,150,25,31,"#111b2d"); r(422,153,19,26,"#2a3952")
    r(425,156,11,2,accent); r(425,162,12,12,"#15223a")
    ring=mix(accent,"#253d58",.3+.25*math.sin(theta))
    r(428,164,6,8,ring); r(427,165,8,6,ring); r(430,167,2,2,"#142136")
    r(314,159,46,14,"#151d2e"); r(319,153,36,14,"#5a6d86")
    r(322,154,29,10,"#485c76"); r(317,169,40,4,"#2e3d55")
    r(324,173,4,9,"#122032"); r(348,173,4,9,"#122032")
    # Original orange tabby cat on the rug. Tail, eyes and sleeping motion animate.
    r(76,174,72,4,"#293248"); r(80,168,65,7,"#a07e79")
    r(83,167,60,3,"#c49d89")
    dark="#9a5943"; fur="#dd965b" if lamp else "#e7a366"; pale="#f8dab7"; shade="#be714a"
    tail_y=152+int(5*math.sin(theta))
    d.line([(93,166),(82,166),(75,161),(69,tail_y),(65,tail_y-2)],fill=dark,width=6)
    d.line([(93,165),(83,165),(76,160),(70,tail_y),(65,tail_y-2)],fill=fur,width=4)
    r(68,tail_y-1,3,4,shade)
    sleeping=(phase=="Night")
    bob=1 if (frame//5)%2 else 0
    # Body and visible paws.
    poly([(87,159+bob),(92,153+bob),(108,153+bob),(116,158+bob),(119,168),(111,173),(91,173),(85,170)],dark)
    poly([(88,159+bob),(93,155+bob),(108,155+bob),(114,159+bob),(116,167),(108,171),(92,171),(88,168)],fur)
    r(94,158+bob,4,6,shade); r(102,157+bob,3,5,shade); r(109,160+bob,3,5,shade)
    r(98,168,16,4,pale); r(114,169,6,3,pale)
    # Head silhouette and ears.
    hy=151+ (2 if sleeping else bob)
    poly([(107,hy),(107,hy-8),(111,hy-6),(115,hy-2),(122,hy-2),(127,hy-7),(130,hy-8),(130,hy),(133,hy+2),(133,hy+10),(129,hy+13),(111,hy+13),(105,hy+8),(105,hy+2)],dark)
    poly([(109,hy),(109,hy-5),(114,hy-1),(123,hy-1),(128,hy-5),(128,hy),(131,hy+3),(131,hy+9),(128,hy+11),(112,hy+11),(107,hy+8),(107,hy+3)],fur)
    r(110,hy-3,2,3,"#d89a97"); r(126,hy-3,2,3,"#d89a97")
    r(117,hy,2,4,shade); r(121,hy,2,3,shade)
    r(112,hy+6,15,5,pale); r(113,hy+5,5,2,pale); r(122,hy+5,5,2,pale)
    blink=sleeping or frame in (7,8,9,28)
    for x in (112,125):
        if blink: r(x,hy+5,3,1,"#392e35")
        else: r(x,hy+3,2,3,"#304944"); r(x+1,hy+3,1,1,"#d9e9bd")
    r(119,hy+7,2,1,"#b96b73"); r(120,hy+8,1,2,"#5e4346")
    r(107,hy+7,5,1,"#e4c3a6"); r(128,hy+7,5,1,"#e4c3a6")
    if sleeping:
        for i in range(2):
            yy=139-int((t*20+i*10)%20)
            txt(d,134+i*5,yy,"z" if i else "Z",7 if i else 8,"#d7b9a8")
    # Bottom status panel: room data and public account counts.
    r(5,189,470,46,"#19263a"); r(5,189,470,1,accent)
    txt(d,13,195,"PIXEL STUDIO",9,accent)
    txt(d,13,208,s.city,8,"#f4f5f8",151)
    txt(d,13,221,"DEMO • NOT LIVE" if s.demo else "PUBLIC GITHUB PROFILE",7,"#8ba1ba",152)
    r(172,195,1,33,"#35465e")
    txt(d,180,195,"LOCAL TIME",7,"#9eafc5")
    txt(d,180,206,s.local_time.strftime("%H:%M") if s.local_time else "--:--",12,"#f0f3fa")
    txt(d,180,222,s.local_time.strftime("%b %d · %Z") if s.local_time else "Set location",7,"#a9b9cd",78)
    r(260,195,1,33,"#35465e")
    txt(d,268,195,"WEATHER",7,"#9eafc5")
    txt(d,268,206,s.weather,9,"#f1f4f9",111)
    txt(d,268,222, f"{s.temperature:.0f}°C / {s.temperature*9/5+32:.0f}°F" if s.temperature is not None else "Unavailable",7,"#afc0d3",110)
    r(383,195,1,33,"#35465e")
    txt(d,391,196,"REPOS",7,"#9eafc5")
    txt(d,430,195,"—" if s.repo_count is None else str(s.repo_count),9,accent,37)
    txt(d,391,209,"FOLLOWERS",6,"#9eafc5")
    txt(d,430,208,"—" if s.followers is None else str(s.followers),9,"#e2e9f4",37)
    txt(d,391,224,s.observed_at.strftime("AS OF %H:%M") if s.observed_at else "NOT LIVE",6,"#7c92a9",79)
    return im

def demo(name):
    tz=ZoneInfo("America/Los_Angeles")
    cases={"day":(13,0,"Clear",23,True),"rain":(12,30,"Rain",14,True),
           "sunset":(17,5,"Partly cloudy",18,False),"night":(22,15,"Clear",12,False),
           "snow":(10,0,"Snow",-2,True),"storm":(19,15,"Thunderstorm",12,False),
           "fog":(8,15,"Fog",12,True),"dawn":(6,42,"Clear",12,True)}
    h,m,wx,temp,is_day=cases[name]
    now=datetime(2026,12,15,h,m,tzinfo=tz)
    return Studio("Example city",now,now.replace(hour=6,minute=45),now.replace(hour=17,minute=0),
                  wx,temp,is_day,now,("Python","Rust","TypeScript","JavaScript","Shell","CSS","HTML"),
                  ("PUSH example-project","PR demo-app","NEW sample-repo","PUSH test-repo"),True,None,None)

def initial():
    return Studio("Awaiting first refresh",None,None,None,"Not live",None,False,None,
                  ("Python","Rust","TypeScript","JavaScript","Shell","CSS","HTML"),(),True,None,None)

def write_gif(s, output: Path):
    frames=[scene(s,i) for i in range(FRAMES)]
    # Global palette for consistent colors and efficient differential frame compression.
    sample=Image.new("RGB",(W,H*3))
    for i,idx in enumerate((0,FRAMES//3,2*FRAMES//3)): sample.paste(frames[idx],(0,H*i))
    palette=sample.quantize(colors=180,method=Image.Quantize.MEDIANCUT,dither=Image.Dither.NONE)
    pics=[f.resize((W*2,H*2),Image.Resampling.NEAREST).quantize(palette=palette,dither=Image.Dither.NONE) for f in frames]
    output.parent.mkdir(parents=True,exist_ok=True)
    temp=output.with_name(output.name+".tmp")
    pics[0].save(temp,format="GIF",save_all=True,append_images=pics[1:],duration=DURATION,
                 loop=0,disposal=1,optimize=True)
    with Image.open(temp) as im:
        assert im.format=="GIF" and im.n_frames>=30 and im.info.get("loop")==0
    temp.replace(output)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username",default=os.getenv("GITHUB_REPOSITORY_OWNER","ismonov"))
    parser.add_argument("--city",default=os.getenv("STUDIO_CITY",""))
    parser.add_argument("--output",type=Path,default=Path("pixel-studio.gif"))
    parser.add_argument("--demo",choices=["day","rain","sunset","night","snow","storm","fog","dawn"])
    parser.add_argument("--initial",action="store_true")
    args=parser.parse_args()
    try:
        s=initial() if args.initial else demo(args.demo) if args.demo else fetch_studio(args.username,args.city)
        write_gif(s,args.output)
        print(f"Saved {args.output} ({args.output.stat().st_size:,} bytes)")
        return 0
    except Exception as exc:
        print(f"Refresh failed; previous GIF retained: {type(exc).__name__}: {exc}",file=sys.stderr)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
