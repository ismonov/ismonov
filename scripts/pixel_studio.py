#!/usr/bin/env python3
"""Generate an original, standalone animated SVG from public GitHub + weather data.

No dependencies outside Python's standard library. No JavaScript or remote SVG assets.
"""
from __future__ import annotations

import argparse
import html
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
        return Studio("Set GitHub profile location", None, None, None, "Unavailable", None, False, None, languages, activity)
    place = geocode(location)
    if not place:
        return Studio("Location not recognized", None, None, None, "Unavailable", None, False, None, languages, activity)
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
                  float(cur["temperature_2m"]), day, d(cur["time"]), languages, activity)

def period(s: Studio) -> str:
    if not s.local_time: return "Night"
    if s.sunrise and abs(s.local_time - s.sunrise) <= timedelta(minutes=40): return "Dawn"
    if s.sunset and abs(s.local_time - s.sunset) <= timedelta(minutes=40): return "Sunset"
    return "Day" if s.daylight else "Night"

def mix(a: str, b: str, amount: float) -> str:
    return "#" + "".join(f"{round(int(a[i:i+2],16)*(1-amount)+int(b[i:i+2],16)*amount):02x}" for i in (1,3,5))

def esc(value: object) -> str:
    # Strip control characters disallowed in XML before escaping. No untrusted markup.
    return html.escape("".join(c for c in str(value) if ord(c) >= 32 and ord(c) not in (0xFFFE,0xFFFF)), quote=True)

def short(value: str, n: int) -> str:
    return value if len(value) <= n else value[:n-1] + "…"

def render(s: Studio) -> str:
    phase = period(s)
    wet = s.weather in ("Rain", "Drizzle", "Thunderstorm")
    cloud = s.weather in ("Partly cloudy", "Overcast", "Rain", "Drizzle", "Thunderstorm", "Snow", "Fog")
    dim = s.weather in ("Overcast", "Rain", "Drizzle", "Thunderstorm", "Snow", "Fog", "Unavailable", "Unknown")
    lamp = phase != "Day" or dim
    sky, horizon, wall, floor, accent, light = {
        "Day":    ("#79b9df","#c1dfec","#344c63","#354052","#71c8b4","#e8d7a1"),
        "Dawn":   ("#625aa1","#f2b097","#35394e","#302e45","#d5a9be","#f8ce8c"),
        "Sunset": ("#62508c","#f4a077","#47364c","#352c43","#ec9c94","#ffc27a"),
        "Night":  ("#131e3b","#273853","#202943","#1b2137","#90a6f2","#ffe0a0"),
    }[phase]
    if dim:
        sky, horizon = mix(sky,"#49586b",0.65), mix(horizon,"#8591a5",0.55)
        wall, floor = mix(wall,"#1b263a",0.33), mix(floor,"#1a2539",0.28)
    if s.weather == "Thunderstorm":
        sky, horizon = "#233044", "#57637b"
    rng = random.Random(2718)
    out: list[str] = []
    def add(value): out.append(value)
    def rect(x,y,w,h,color,extra=""):
        add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{color}" {extra}/>')
    def path(d,color,extra=""):
        add(f'<path d="{d}" fill="{color}" {extra}/>')
    def label(x,y,value,size=7,color="#dce5ef",extra=""):
        add(f'<text x="{x}" y="{y}" font-family="monospace" font-size="{size}" fill="{color}" {extra}>{esc(value)}</text>')
    title = f"Pixel Studio — {s.city}; {s.weather}; {phase}"
    add('<svg xmlns="http://www.w3.org/2000/svg" width="960" height="450" viewBox="0 0 480 225" role="img" aria-labelledby="title desc">')
    add(f'<title id="title">{esc(title)}</title><desc id="desc">An original pixel-art developer studio. The window and interior reflect the selected city and local time. A desk monitor shows recent public repository activity and books represent primary languages of public repositories.</desc>')
    add(f'''<defs>
      <linearGradient id="sky" x2="0" y2="1"><stop stop-color="{sky}"/><stop offset="1" stop-color="{horizon}"/></linearGradient>
      <linearGradient id="floor" x2="0" y2="1"><stop stop-color="{floor}"/><stop offset="1" stop-color="#151b2c"/></linearGradient>
      <radialGradient id="lamplight"><stop stop-color="{light}" stop-opacity=".38"/><stop offset="1" stop-color="{light}" stop-opacity="0"/></radialGradient>
      <radialGradient id="screenlight"><stop stop-color="{accent}" stop-opacity=".19"/><stop offset="1" stop-color="{accent}" stop-opacity="0"/></radialGradient>
      <clipPath id="window"><rect x="34" y="29" width="162" height="92"/></clipPath>
      <clipPath id="monitor"><rect x="258" y="75" width="100" height="54"/></clipPath>
    </defs>''')
    rect(0,0,480,225,"#11192a")
    rect(8,8,464,174,wall)
    rect(8,8,464,5,"#171f33")
    rect(8,145,464,37,"url(#floor)")
    rect(8,141,464,5,mix(wall,"#11192a",0.50))
    # Wide floorboards and wall texture.
    for x in range(-65,530,49): path(f"M{x} 146 h1 l25 36 h-2Z","#111b2e",'opacity=".38"')
    for y in (153,165,180): rect(8,y,464,1,"#101a2b",'opacity=".42"')
    for x in range(17,470,16):
        for y in (18,54,90,130): rect(x,y,1,1,"#b5bed3",'opacity=".08"')
    # Window outer frame, deep sill, original city skyline.
    rect(24,19,182,112,"#151c2f")
    rect(28,22,174,105,mix(wall,"#b0b6c6",0.2))
    rect(32,26,166,99,"#101929")
    add('<g clip-path="url(#window)">')
    rect(34,29,162,92,"url(#sky)")
    # Sun or moon. Actual daylight progress drives solar height when available.
    if phase == "Night" or (phase in ("Dawn","Sunset") and not s.daylight):
        for _ in range(27):
            x,y = rng.randrange(36,195),rng.randrange(31,87)
            rect(x,y,1 if rng.random()<.8 else 2,1,"#e5e6e2",f'opacity="{.3+rng.random()*.5:.2f}"')
        if not dim:
            path("M162 38 h8 v2 h4 v5 h2 v8 h-3 v4 h-8 v-2 h-4 v-4 h-2 v-8 h3Z","#f3eabb")
            path("M168 36 h8 v3 h4 v14 h-6 v-4 h-5 v-6 h-1Z",sky)
    elif not dim:
        p = .5
        if s.local_time and s.sunrise and s.sunset and s.sunset > s.sunrise:
            p = max(0,min(1,(s.local_time-s.sunrise)/(s.sunset-s.sunrise)))
        x=43+int(140*p); y=93-int(49*math.sin(math.pi*p))
        path(f"M{x-5} {y-9} h10 v2 h5 v5 h2 v8 h-2 v4 h-5 v2 h-10 v-2 h-5 v-4 h-2 v-8 h2 v-5 h5Z",
             "#fff0a8" if phase=="Day" else "#ffd08d")
    if cloud:
        for i,(cx,cy) in enumerate([(39,48),(98,36),(149,64)] if dim else [(53,43),(148,55)]):
            add(f'<g opacity="{.58 if dim else .67}"><animateTransform attributeName="transform" type="translate" values="-4 0;5 0;-4 0" dur="{16+i*4}s" repeatCount="indefinite"/>')
            color=mix(horizon,"#e5e9ed",.22) if phase!="Night" else mix(horizon,"#b2c0d1",.23)
            path(f"M{cx} {cy+8} h8 v-4 h8 v-4 h15 v3 h7 v5 h9 v7 h-47Z",color)
            add("</g>")
    # Distant mountains and buildings.
    path("M34 96 L58 76 69 83 94 60 120 87 143 67 168 88 196 78 V121 H34Z",mix(horizon,"#394c65",.62))
    path("M34 104 L60 87 85 104 113 79 143 100 196 91 V121 H34Z",mix(horizon,"#24364e",.73))
    for x in range(35,198,13):
        bh=rng.randrange(13,33); bw=rng.randrange(9,14); by=121-bh
        col=mix(horizon,"#1c2a42",.74)
        rect(x,by,bw,bh,col)
        if rng.random()>.5: rect(x+2,by-3,bw-4,3,col)
        for wx in range(x+2,x+bw-1,4):
            for wy in range(by+5,119,5):
                if rng.random()>.35: rect(wx,wy,2,2,("#eab978" if lamp and rng.random()>.35 else mix(horizon,col,.35)),'opacity=".85"')
    if s.weather=="Snow":
        for i in range(32):
            x=rng.randrange(35,196); y=rng.randrange(30,121); duration=5+rng.random()*6
            add(f'<g><rect x="{x}" y="{y}" width="2" height="2" fill="#f2f5ff" opacity=".9"/><animateTransform attributeName="transform" type="translate" from="-5 -100" to="7 100" dur="{duration:.2f}s" begin="-{rng.random()*duration:.2f}s" repeatCount="indefinite"/></g>')
    if wet:
        for i in range(37 if s.weather!="Drizzle" else 21):
            x=rng.randrange(34,201); y=rng.randrange(30,121); dur=.8+rng.random()*.75
            add(f'<g><path d="M{x} {y} l-4 9" stroke="#b3d8f0" stroke-width="1" opacity=".65" fill="none"/><animateTransform attributeName="transform" type="translate" from="30 -115" to="-32 105" dur="{dur:.2f}s" begin="-{rng.random()*dur:.2f}s" repeatCount="indefinite"/></g>')
    if s.weather=="Fog":
        for y in (77,89,102):
            rect(34,y,162,6,"#cbd8e0",'opacity=".23"')
    if s.weather=="Thunderstorm":
        # Infrequent, gentle distant lightning; no rapid strobe.
        add('<path d="M144 35 h9 l-8 14 h10 l-17 20 5-16 h-9Z" fill="#fff1bb" opacity=".08"><animate attributeName="opacity" values=".08;.08;.65;.08;.08" keyTimes="0;.78;.82;.87;1" dur="16s" repeatCount="indefinite"/></path>')
    add('</g>')
    rect(111,27,5,99,"#26334b")
    rect(34,78,162,4,"#26334b")
    rect(23,125,184,5,"#121b2d")
    rect(23,125,184,2,mix(wall,"#b8bed0",.22))
    # Late afternoon / sun casts a light patch across wall and floor.
    if not lamp:
        path("M201 30 L242 48 369 146 405 182 180 182 88 130 199 130Z","#e6dcac",'opacity=".09"')
        path("M200 30 L241 53 288 145 270 145 198 83Z","#fff2c2",'opacity=".12"')
    # Wall shelf: books represent primary repository languages.
    rect(231,19,135,28,"#182238")
    rect(230,45,140,4,"#11192b")
    rect(230,43,140,2,"#a8847c")
    langs=s.languages[:9]
    for i,lang in enumerate(langs):
        x=237+i*13; h=16+(i*7)%9; col=LANG_COLORS.get(lang,["#77aca2","#ad8bc5","#d7ac7a"][i%3])
        add(f'<g><title>{esc(lang)}</title>')
        rect(x,43-h,9,h,col)
        rect(x+1,44-h,1,h-2,"#fff",'opacity=".24"')
        rect(x+2,39-h+5,5,2,"#172239",'opacity=".55"')
        add("</g>")
    if not langs:
        label(238,35,"NO PUBLIC LANGUAGES",5.5,"#8190a6")
    # Wall decor and hanging vine.
    rect(390,21,50,37,"#172035")
    rect(393,24,44,31,"#2a3450")
    path("M398 48 L409 35 418 45 424 32 435 48Z","#7f9baa")
    rect(400,28,7,7,"#e3ba7b")
    rect(438,17,18,4,"#a38475")
    path("M446 21 v21 h-3 v9 h-2 v-10 h2 V21Z","#627e78")
    for x,y in [(444,29),(448,34),(441,39),(445,47)]: rect(x,y,4,3,"#7b9c83")
    # Desk, monitor glow and corner lamp.
    rect(226,137,228,7,"#151d30")
    rect(226,135,228,3,"#a18477")
    rect(233,144,5,33,"#172136"); rect(442,144,5,33,"#172136")
    rect(232,176,8,3,"#10182a"); rect(441,176,8,3,"#10182a")
    if lamp:
        add('<ellipse cx="407" cy="121" rx="64" ry="71" fill="url(#lamplight)"/>')
    add('<ellipse cx="308" cy="112" rx="80" ry="63" fill="url(#screenlight)"/>')
    # Monitor and terminal.
    rect(252,69,112,67,"#101828")
    rect(255,72,106,61,"#3e4b61")
    rect(258,75,100,54,"#101d30")
    rect(258,75,100,8,"#26364e")
    for i,c in enumerate(("#e18d87","#e3b970","#7ab8a0")): rect(262+i*5,78,3,2,c)
    label(280,81,"PUBLIC ACTIVITY",4.7,"#a4b4c9")
    add('<g clip-path="url(#monitor)">')
    entries=s.activity if s.activity else ("No recent public activity",)
    for i,item in enumerate(entries[:5]):
        label(262,89+i*7,short("> "+item,25),5.3,accent if i==0 else "#99acbf")
    if len(entries)>1:
        # Blinking terminal cursor; screen content is actual fetched public event labels.
        y=89+min(len(entries),5)*7
        add(f'<rect x="263" y="{min(y-5,125)}" width="4" height="4" fill="{accent}"><animate attributeName="opacity" values="1;1;0;0;1" dur="1.7s" repeatCount="indefinite"/></rect>')
    add('</g>')
    rect(304,133,8,5,"#26344b"); rect(293,138,30,2,"#101827")
    # Keyboard mouse and desk lamp.
    path("M265 142 h70 l5 5 h-80Z","#15243a")
    for i in range(15): rect(264+i*4,142,3,1,"#82a8c3")
    rect(285,145,22,1,"#82a8c3")
    rect(345,140,8,5,"#24344b")
    rect(345,140,8,1,accent)
    rect(392,132,24,3,"#171e2e"); rect(401,96,4,37,"#a38673")
    path("M393 82 h18 l8 16 h-34Z","#9b846e" if not lamp else "#dcb680")
    rect(385,96,34,2,light if lamp else "#635e60")
    # Ceramic coffee mug and plant beside the window.
    rect(368,125,12,10,"#d2a6a2"); rect(380,127,4,5,"#d2a6a2"); rect(381,128,2,3,"#292b3d")
    rect(369,125,10,2,"#6b4b4b")
    add('<path d="M373 122 v-4 h3 v-4" stroke="#d5d7de" stroke-width="1" fill="none" opacity=".5"><animateTransform attributeName="transform" type="translate" values="0 2;0 -3;0 2" dur="4s" repeatCount="indefinite"/></path>')
    rect(184,149,19,16,"#aa7668"); rect(182,146,23,4,"#c0907c")
    rect(192,130,2,16,"#557f70")
    for d in ("M193 139 h-8 v-5 h-7 v-4 h9 v4 h6Z","M193 135 h8 v-6 h7 v-4 h-9 v5 h-6Z","M193 144 h-9 v-3 h-8 v-4 h9 v3 h8Z"):
        path(d,"#83aa85")
    # Window-side reading chair and rectangular rug.
    rect(45,150,104,23,"#3e465d")
    rect(47,152,100,19,"#364056")
    for x in range(49,146,9): rect(x,154,2,15,"#536079",'opacity=".5"')
    rect(317,157,45,16,"#141d30"); rect(322,151,35,15,"#53607c")
    rect(325,151,29,12,"#424d68"); rect(320,170,40,4,"#2c394e")
    rect(326,174,4,6,"#121b2d"); rect(350,174,4,6,"#121b2d")
    # Footer: status is always legible, with data time and condition.
    rect(8,185,464,32,"#192338")
    rect(8,185,464,1,accent)
    label(16,196,"PIXEL STUDIO",7,accent,'font-weight="bold"')
    label(16,208,short(s.city,31),7,"#ecedf5",'font-weight="bold"')
    rect(166,191,1,21,"#34445c")
    label(175,196,"LOCAL TIME",5.5,"#91a3bb")
    local=s.local_time.strftime("%H:%M") if s.local_time else "--:--"
    label(175,209,local,11,"#f3f5f9",'font-weight="bold"')
    label(217,208,s.local_time.strftime("%b %d") if s.local_time else "",6.5,"#a8b7ca")
    rect(254,191,1,21,"#34445c")
    label(263,196,"CONDITIONS",5.5,"#91a3bb")
    label(263,208,short(s.weather,14),7.7,"#f3f5f9",'font-weight="bold"')
    temp=f"{s.temperature:.0f}°C / {s.temperature*9/5+32:.0f}°F" if s.temperature is not None else "No weather data"
    label(332,208,temp,6.5,"#a8b7ca")
    rect(390,191,1,21,"#34445c")
    label(399,196,"SAMPLE" if not s.demo else "DEMO",5.5,"#91a3bb")
    label(399,208,s.observed_at.strftime("%H:%M %Z") if s.observed_at else "Not set",6.8,"#dde4ef")
    add("</svg>")
    return "\n".join(out)+"\n"

def demo(name: str) -> Studio:
    tz=ZoneInfo("America/Los_Angeles")
    phases={"sunny":(13,0,"Clear",23,True), "rain":(12,30,"Rain",14,True),
            "sunset":(17,5,"Partly cloudy",18,False), "night":(22,15,"Clear",12,False),
            "snow":(10,0,"Snow",-2,True), "storm":(19,15,"Thunderstorm",12,False),
            "fog":(8,15,"Fog",12,True), "dawn":(6,42,"Clear",12,True)}
    hour,minute,w,temp,day=phases[name]
    at=datetime(2026,12,15,hour,minute,tzinfo=tz)
    return Studio("Example city", at, at.replace(hour=6,minute=45), at.replace(hour=17,minute=0),
                  w,temp,day,at,("Python","Rust","TypeScript","JavaScript","Shell","CSS","HTML"),
                  ("PUSH example-project","PR demo-app","NEW sample-repo"),True)

def main() -> int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username",default=os.getenv("GITHUB_REPOSITORY_OWNER","ismonov"))
    parser.add_argument("--city",default=os.getenv("STUDIO_CITY",""),help="Override GitHub profile location with a city, e.g. Los Angeles, California")
    parser.add_argument("--output",type=Path,default=Path("pixel-room.svg"))
    parser.add_argument("--demo",choices=["sunny","rain","sunset","night","snow","storm","fog","dawn"])
    args=parser.parse_args()
    try:
        s=demo(args.demo) if args.demo else fetch_studio(args.username,args.city)
        svg=render(s)
        import xml.etree.ElementTree as ET
        ET.fromstring(svg)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(svg,encoding="utf-8")
        print("Wrote",args.output)
        return 0
    except Exception as exc:
        # Fail rather than silently replacing the previous successful live image.
        print(f"Studio refresh failed: {type(exc).__name__}: {exc}",file=sys.stderr)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
