"""Compile local season estimates from cached competition analyses. Python 3.10+."""
from collections import defaultdict
from pathlib import Path
from statistics import mean, median, pstdev
import json
import math
import re
from fetch_2526 import ROOT, BASE, OLYMPICS, olympic_result, races, report
from birthdays_2526 import attach_birthdays
from stability_2526 import attach_stability, check_endurance

CUPS = ("SWRL", "SIBU", "JIBU")
MIN_FINISHES = 3
ALIASES = {
    ("BOTN Johan-Olav","NOR"):"BOTN Johan-Olav Smoerdal",
    ("ANDERSON Lucy","USA"):"ANDERSON Luci",
    ("DMYTRENKO Valeriya","UKR"):"DMYTRENKO Valeriia",
    ("KERANEN Noora","FIN"):"KERANEN Noora Kaisa",
    ("CANDAU--ARMAND Namou","FRA"):"CANDAU-ARMAND Namou",
}
# Olympic reports use NOC codes and sometimes a longer form of the athlete's name.
OLYMPIC_IDENTITIES = {
    ("SLETTEMARK Sondre","DEN"):("SLETTEMARK Sondre","GRL"),
    ("SLETTEMARK Ukaleq Astri","DEN"):("SLETTEMARK Ukaleq Astri","GRL"),
    ("BUENEMANN de BESCHE Anne","DEN"):("DE BESCHE Anne","DEN"),
    ("SABULE Annija Keita","LAT"):("SABULE Annija","LAT"),
    ("ANDERSON Lucinda","USA"):("ANDERSON Luci","USA"),
}
HEADER = re.compile(r"^=?(\d+) (\d+) (.+) ([A-Z]{3}) (\d+) ([\d:.]+) [\d:+.]+ =?(\d+)$")
def lines(path):
    data = report(path).read_text(encoding="utf-8")
    return [" ".join(s.split()) for s in data.splitlines() if s.strip()]

def tenths(t):
    parts = t.split(":")
    total = 0
    for v in parts:
        total = total*60 + round(10*float(v))
    return total

def mat_time(value, range_time):
    """Tenths. Flag very short bouts with an unusually long residual."""
    if value is None or range_time is None or value > range_time:
        return None
    if value < 100 or (value < 180 and range_time-value >= 350):
        return None
    return value

def check_olympic_results(path, rows):
    """Compare the original C77 identities and all shooting bouts against C73."""
    event=path.split("/")[2][2:]
    results=[]
    for line in lines(olympic_result(path)):
        match=re.fullmatch(r"=?(\d+) (\d+) (.+) ([A-Z]{3}) (.+)",line)
        if not match:
            continue
        place,bib,name,nat,tail=match.groups()
        # Individual has a ski time and pursuit a start delay before the misses.
        fields=tail.split()[int(event in ("IN","PU")):]
        n=2 if event=="SP" else 4
        misses=list(map(int,fields[:n]))
        assert sum(misses)==int(fields[n]),(path,line)
        results.append((int(place),int(bib),name,nat,misses))
    assert len(results)==len(rows),(path,len(results),len(rows))
    for result,row in zip(results,rows,strict=True):
        assert result==tuple(row[k] for k in ("place","bib","name","nat","misses")),(path,result)

def read_race(path):
    ls = lines(path)
    event = path.split("/")[2][2:4]
    stance = {"SP":"PS","SI":"PSPS","IN":"PSPS","PU":"PPSS","MS":"PPSS","M6":"PPSS"}[event]
    n = len(stance)
    def times(line, count):
        fields = line.replace("+"," +").split()[2:]
        assert len(fields)==(count+1)*3,(path,line)
        return [tenths(v) for v in fields[::3]]
    rows=[]
    for idx, line in enumerate(ls):
        if not re.match(r"^=?\d+ \d+ ",line):
            continue
        match = HEADER.fullmatch(line)
        assert match, (path,line)
        place,bib,name,nat,miss,result,rk = match.groups()
        assert place==rk
        block=ls[idx+1:idx+8]
        def find(label):
            return next(v for v in block if v.startswith(label))
        shots=find("Shooting ").split()[1:]
        misses=[int(shots[j*4]) for j in range(n)]
        # In one report the final mat time is absent but the miss count is present.
        assert len(shots) in (4*n-2,4*n+4), (path,line,shots)
        total = shots[-1] if len(shots)==4*n-2 else shots[n*4]
        assert all(0<=v<=5 for v in misses) and sum(misses)==int(miss)==int(total),(path,line,shots)
        ranges=times(find("Range Time"),n)
        course=times(find("Course Time"),n+1)
        flags=[]
        if min(course)<=0 or min(ranges)<200:
            flags.append("invalid_split")
        if abs(sum(course[:-1])-course[-1])>1 or abs(sum(ranges[:-1])-ranges[-1])>1:
            flags.append("sum")
        if event=="SP" and abs(course[-1]+ranges[-1]+tenths(find("Penalty Time").split()[-1])-tenths(result))>1:
            flags.append("sprint_total")
        # The first range in these junior mass starts has inconsistent splits by wave.
        skip_first = event=="M6" and path.startswith("J") and not path.startswith("JIBU/CP01")
        mat=[tenths(shots[4*k+1]) if len(shots)>4*k+2 else None for k in range(n)]
        clean=[]
        for k,t in enumerate(ranges[:-1]):
            if k==0 and skip_first:
                clean.append(None)
            elif t<200 or (mat[k] is not None and mat[k]>t):
                clean.append(None)
            else:
                clean.append(t)
        if min(course)<=0 or "sum" in flags:
            clean=[None]*n
        row=dict(name=name,nat=nat,place=int(place),bib=int(bib),event=event,flags=flags,misses=misses,
                 course=course[-1] if not flags else None, ranges=clean,stance=stance,shots=n*5//2,
                 shooting=[mat_time(v,t) for v,t in zip(mat,clean)])
        for key,pos in [("ph","P"),("sh","S")]:
            row[key]=row["shots"]-sum(m for m,p in zip(misses,stance) if p==pos)
        rows.append(row)
    olympic=path.startswith(OLYMPICS+"/")
    if olympic:
        check_olympic_results(path,rows)
    for row in rows:
        key=row["name"],row["nat"]
        name,nat=OLYMPIC_IDENTITIES.get(key,key) if olympic else key
        row["name"],row["nat"]=ALIASES.get((name,nat),name),nat
    assert rows and len(set((x['name'],x['nat']) for x in rows))==len(rows),path
    assert len(set(x['bib'] for x in rows))==len(rows),path
    assert all(x['place']==i or (i>1 and x['place']==rows[i-2]['place']) for i,x in enumerate(rows,1)),path
    return rows

def load():
    data={}
    for cup in CUPS:
        for sex in "MW":
            data[cup,sex]={path:read_race(path) for path in races(cup,sex)}
    return data

def standings(cup,sex):
    ls=lines(f"{cup}/{cup[0]}{sex}TS")
    out={}
    for i,l in enumerate(ls):
        m=re.match(r"^=?(\d+) (.+?) ([A-Z]{3}) (\d+) (.*)$",l.replace("U23 "," ").replace("  "," "))
        if not m or "/" not in m[5]:
            continue
        name = {"DUPONT BALLET BAZ Lou-Ann":"DUPONT BALLET BAZ Lou-Anne",
                "KHVOCHSHENOK ANASTASSIY":"KHVOCHSHENOK Anastassiya"}.get(m[2],m[2])
        tail=m[5]
        if re.match(r"^\d+/\d+",ls[i+1]):
            tail+=" "+ls[i+1]
        out[name,m[3]]=[int(t.split("/")[0]) for t in tail.split() if t[0].isdigit()]
    return out

STATS = ("speed","endurance","prone","standing")

# Separate from the original, field-relative Z model. Scales are gaps for a
# ten-point loss, in seconds per km (ski) or per visit (range).
DEFAULTS = {
    "weights": {"speed":25, "endurance":25, "pronePct":20, "standingPct":20,
                "prone":5, "standing":5},
    "scale": {k:5 for k in STATS},
    "power": {k:1 for k in STATS},
}

def gap_score(gap, scale, power):
    if gap is None:
        return None
    if gap <= 0:
        return 100
    points = 100 - 10 * (gap / scale) ** power
    return max(1, min(99, math.floor(points + 0.5)))

def from_gaps(profile, settings=DEFAULTS):
    weights = settings["weights"]
    scores = {k: None for k in weights}
    if profile["eligible"]:
        for k in STATS:
            scores[k] = gap_score(profile["gaps"][k], settings["scale"][k],
                                  settings["power"][k])
        for target,source in profile.get("copiedFrom",{}).items():
            scores[target] = scores[source]
        for k,hits in (("pronePct","ph"), ("standingPct","sh")):
            scores[k] = (200 * profile[hits] + profile["shots"]) // (2 * profile["shots"])
    active = [k for k,w in weights.items() if w > 0]
    scores["overall"] = None
    if active and all(scores[k] is not None for k in active):
        total = sum(weights[k] for k in active)
        points = sum(weights[k]*scores[k] for k in active)
        scores["overall"] = ((200*points+total)//(2*total))/100
    return scores

LEVEL_DEFAULTS = dict(method="race", minStarts=1, minPeers=5)

def intervals(source, entry):
    """Yield (metric, split number, raw gap). Split zero is the ski course."""
    _,course,*ranges = entry
    if source["ski"] and course is not None:
        yield source["ski"],0,(course-source["bestCourseTenths"])/(10*source["km"])
    refs = source["bestShootingTenths"] if "bestShootingTenths" in source else source["bestRangeTenths"]
    for j,(t,ref,pos) in enumerate(zip(ranges,refs,source["stance"]),1):
        if t is not None:
            yield ("prone" if pos=="P" else "standing"),j,(t-ref)/10

def add_adjustments(out):
    """Materialise the default per-visit calibration for offline JSON users."""
    out["levelDefaults"] = LEVEL_DEFAULTS
    sources = out["sources"]
    for src in sources:
        src["level"] = [None]*(1+len(src["stance"]))
    for sex in "MW":
        upper = {}
        for cup in (*CUPS,"ALL"):
            rows = [p for p in out["profiles"] if p["sex"]==sex and p["view"]==cup]
            diffs = defaultdict(list)
            pool = defaultdict(list)
            for p in rows:
                ref = upper.get((p["name"],p["nat"]))
                if cup=="ALL" or not ref or min(p["n"],ref["n"])<LEVEL_DEFAULTS["minStarts"]:
                    continue
                for k,value in ref["adjustedGaps"].items():
                    if value is not None and p["gaps"][k] is not None:
                        pool[k].append(value-p["gaps"][k])
                for entry in p["splits"]:
                    i = entry[0]
                    for k,j,d in intervals(sources[i],entry):
                        value = ref["adjustedGaps"][k]
                        if value is not None:
                            diffs[i,j].append(value-d)
            for p in rows:
                shifts = defaultdict(list)
                for entry in p["splits"]:
                    i = entry[0]
                    src = sources[i]
                    for k,j,_ in intervals(src,entry):
                        if src["level"][j] is None:
                            local = diffs[i,j]
                            if cup=="SWRL":
                                kind,values = "base",[0]
                            elif len(local)>=LEVEL_DEFAULTS["minPeers"]:
                                kind,values = "race",local
                            else:
                                kind,values = "fallback",pool[k]
                            src["level"][j] = dict(kind=kind if values else "missing",
                                shift=median(values) if values else None,
                                peers=len(local), used=0 if kind=="base" else len(values))
                        shifts[k].append(src["level"][j]["shift"])
                adjusted = {}
                for k,gap in p["gaps"].items():
                    values = shifts[k]
                    adjusted[k] = None if gap is None or None in values else gap+mean(values)
                p["adjustedGaps"] = adjusted
                p["fromAdjusted"] = from_gaps(dict(p,gaps=adjusted))
            upper = {(p["name"],p["nat"]):p for p in rows}

def add_gaps(out, groups, timing="shooting"):
    # Retain the measured tenths so the UI can show every race behind a mean.
    assert timing in ("range","shooting")
    out["timing"] = timing
    field = "ranges" if timing=="range" else "shooting"
    reference = "bestRangeTenths" if timing=="range" else "bestShootingTenths"
    starts = defaultdict(list)
    for index,source in enumerate(out["sources"]):
        cup,sex,path = source["cup"],source["sex"],source["path"]
        rows = groups[cup,sex][path]
        km = float(re.search(r"(\d+(?:\.\d+)?)km", source["event"])[1])
        event = rows[0]["event"]
        ski = {"SP":"speed","IN":"endurance","SI":"endurance"}.get(event)
        best = min(x["course"] for x in rows if x["course"] is not None)
        refs = [min((v for v in values if v is not None),default=None)
                for values in zip(*(x[field] for x in rows))]
        source.update(km=km, ski=ski, stance=rows[0]["stance"],
                      bestCourseTenths=best)
        source[reference] = refs
        source["omittedBouts"] = sum(x[field].count(None) for x in rows)
        for row in rows:
            key = (sex,row["name"],row["nat"])
            starts[key].append([index,row["course"],*row[field]])

    for x in out["profiles"]:
        samples = {k:[] for k in STATS}
        x["splits"] = []
        for entry in starts[x["sex"],x["name"],x["nat"]]:
            src = out["sources"][entry[0]]
            if x["view"] not in ("ALL",src["cup"]):
                continue
            x["splits"].append(entry)
            for k,_,gap in intervals(src,entry):
                samples[k].append(gap)
        assert len(x["splits"]) == x["n"]
        x["gapCounts"] = {k:len(v) for k,v in samples.items()}
        assert all(len(v)==x["metrics"][k]["n"] for k,v in samples.items()
                   if timing=="range" or k in ("speed","endurance"))
        x["gaps"] = {k:mean(v) if v else None for k,v in samples.items()}
        x["fromGaps"] = from_gaps(x)

def measurements(rr):
    records=defaultdict(list)
    for path,rows in rr.items():
        course=median(r['course'] for r in rows if r['course'])
        ref=[]
        for k in range(len(rows[0]["ranges"])):
            good=[r['ranges'][k] for r in rows if r['ranges'][k]]
            ref.append(median(good) if good else None)
        for row in rows:
            samples={stat:[] for stat in STATS}
            if row['course'] and row['event'] in ('SP','IN','SI'):
                metric='speed' if row['event']=='SP' else 'endurance'
                samples[metric].append(100*(row['course']/course-1))
            for k,value in enumerate(row['ranges']):
                if value:
                    metric='prone' if row['stance'][k]=='P' else 'standing'
                    samples[metric].append(100*(value/ref[k]-1))
            records[row['name'],row['nat']].append(dict(path=path,**row,**samples))
    return records

def anchor(data, sex):
    # Equate the levels by the median gap of athletes present in adjacent cups.
    offsets={cup:{} for cup in CUPS}
    audit=[]
    for stat in STATS:
        offsets['SWRL'][stat]=0
        for hi,lo in (("SWRL","SIBU"),("SIBU","JIBU")):
            a,b=data[hi,sex],data[lo,sex]
            gaps=[]
            for person in sorted(a.keys() & b.keys()):
                x,y=([v for row in group[person] for v in row[stat]] for group in (a,b))
                if x and y:
                    gaps.append(mean(x)-mean(y))
            diff=median(gaps)
            offsets[lo][stat]=offsets[hi][stat]+diff
            audit.append(dict(sex=sex,higher=hi,lower=lo,metric=stat,n=len(gaps),offset=round(diff,5)))
    return offsets,audit

def summarize(data,sex,view,offsets):
    cups=CUPS if view=="ALL" else (view,)
    people=sorted(set().union(*(data[c,sex] for c in cups)))
    results=[]
    for name,nat in people:
        groups={c:data[c,sex].get((name,nat),[]) for c in cups}
        counts={c:len(v) for c,v in groups.items() if v}
        rows=[r for v in groups.values() for r in v]
        eligible=len(rows)>=MIN_FINISHES
        shots=sum(r['shots'] for r in rows)
        ph=sum(r['ph'] for r in rows)
        sh=sum(r['sh'] for r in rows)
        entry=dict(name=name,nat=nat,sex=sex,view=view,counts=counts,eligible=eligible,
                   n=len(rows),shots=shots,ph=ph,sh=sh,pronePct=100*ph/shots,
                   standingPct=100*sh/shots,metrics={})
        for stat in STATS:
            values=[v+(offsets[c][stat] if view=='ALL' else 0)
                    for c,items in groups.items() for row in items for v in row[stat]]
            entry['metrics'][stat]=dict(n=len(values),delta=mean(values) if values else None,score=None)
        results.append(entry)
    params=[]
    for stat in STATS:
        vals=[x['metrics'][stat]['delta'] for x in results if x['eligible'] and x['metrics'][stat]['n']]
        best,sd=(min(vals),pstdev(vals)) if vals else (None,None)
        params.append(dict(view=view,sex=sex,metric=stat,n=len(vals),best=best,sd=sd))
        for x in results:
            m=x['metrics'][stat]
            if x['eligible'] and m['n']:
                loss=math.floor(10*(m['delta']-best)/sd+0.5) if sd else 0
                m['score']=max(1,100-loss)
    for x in results:
        # A copied skill must not enter the reference population or become
        # a synthetic measurement. Only copy the final integer rating.
        x["copiedFrom"] = {}
        if x["eligible"]:
            for target,source in (("endurance","speed"),("speed","endurance")):
                dst,src = x["metrics"][target],x["metrics"][source]
                if not dst["n"] and src["n"] and src["score"] is not None:
                    dst["score"] = src["score"]
                    x["copiedFrom"][target] = source
        a,b,c,d=[x['metrics'][key]['score'] for key in STATS]
        x['overall']=None if None in (a,b,c,d) else round(
            .25*(a+b)+.20*(x['pronePct']+x['standingPct'])+.05*(c+d),2)
    return results,params

def review_bouts(samples):
    """Flag long visits, never alter samples. Durations are in tenths."""
    flags=[]
    for index,(race,bout,pos,mat,whole,misses) in enumerate(samples):
        others=[v[3] for j,v in enumerate(samples) if j!=index and v[2]==pos]
        typical=median(others) if others else None
        reasons=[]
        if mat>=900:
            reasons.append("long")
        if len(others)>=4 and mat>=2*typical and mat-typical>=400:
            reasons.append("personal")
        if whole-mat>=600:
            reasons.append("outside")
        if reasons:
            # A slow mat affects the whole visit. A delay outside the mat
            # affects only Range Time, including the original Z model.
            excluded=["range"]
            if "long" in reasons or "personal" in reasons:
                excluded.append("shooting")
            flags.append(dict(race=race,bout=bout,position=pos,shootingTenths=mat,
                              rangeTenths=whole,misses=misses,medianTenths=typical,
                              others=len(others),reasons=reasons,excludedFrom=excluded))
    return flags

def exclude_bouts(sources,groups):
    # Freeze the full-season comparison set before masking any interval.
    # Only the in-memory race rows are changed. Keep the raw pair in reviews.
    samples=defaultdict(list)
    visits={}
    for i,src in enumerate(sources):
        for row in groups[src["cup"],src["sex"]][src["path"]]:
            key=src["sex"],row["nat"],row["name"]
            visits[key,i]=row
            for j,v in enumerate(row["shooting"]):
                if v is not None:
                    samples[key].append((i,j+1,row["stance"][j],v,row["ranges"][j],row["misses"][j]))
    flags={key:review_bouts(values) for key,values in samples.items()}
    for key,items in flags.items():
        for f in items:
            row=visits[key,f["race"]]
            j=f["bout"]-1
            row["ranges"][j]=None
            if "shooting" in f["excludedFrom"]:
                row["shooting"][j]=None
    return flags

def calculate(races_by_group):
    data={}
    sources=[]
    checks=[]
    for (cup,sex),rr in races_by_group.items():
        data[cup,sex]=athletes=measurements(rr)
        std=standings(cup,sex)
        expected={('SWRL','M'):105,('SWRL','W'):102,('SIBU','M'):147,
                  ('SIBU','W'):140,('JIBU','M'):125,('JIBU','W'):115}
        assert len(std)==expected[cup,sex],(cup,sex,len(std))
        for key,places in std.items():
            # Olympic finishes contribute to skills but not to World Cup standings.
            ranked=[x['place'] for x in athletes[key] if not x['path'].startswith(OLYMPICS+"/")]
            assert sorted(places)==sorted(ranked),(cup,sex,key,places)
        checks.append(dict(cup=cup,sex=sex,verified=len(std),races=len(rr),
                           finishes=sum(map(len,rr.values())),people=len(athletes)))
        for path,rows in rr.items():
            text=lines(path)
            olympic=path.startswith(OLYMPICS+"/")
            sources.append(dict(cup=cup,sex=sex,path=path,olympic=olympic,
                venue=text[0].removesuffix(" Biathlon") if olympic else text[1],
                event=text[2] if olympic else text[3],
                date=text[4] if olympic else text[4].split(chr(92))[1].strip(),url=BASE+path+'.pdf',
                sha256=report(path).with_suffix('.sha256').read_text(),finishers=len(rows),
                omittedCourse=sum(not x['course'] for x in rows if x['event'] in ('SP','IN','SI')),
                omittedRange=sum(x['ranges'].count(None) for x in rows)))
            if olympic:
                result=olympic_result(path)
                sources[-1].update(resultUrl=BASE+result+".pdf",
                    resultSha256=report(result).with_suffix(".sha256").read_text())
    out=dict(version="2526.12",season="2025/26",minFinishes=MIN_FINISHES,
             profiles=[],checks=checks,defaults=DEFAULTS,
             calibration=[],parameters=[],sources=sources)
    for sex in "MW":
        offsets,audit=anchor(data,sex)
        out['calibration']+=audit
        for view in ['ALL',*CUPS]:
            profiles,params=summarize(data,sex,view,offsets)
            out['profiles']+=profiles
            out['parameters']+=params
    # The two raw models have distinct references, counts and cup offsets.
    comparison = dict(sources=[s.copy() for s in sources],
                      profiles=[p.copy() for p in out["profiles"]])
    for model,timing in ((out,"shooting"),(comparison,"range")):
        add_gaps(model,races_by_group,timing)
        add_adjustments(model)
    out["rangeComparison"] = comparison
    return out

def compile_season():
    groups=load()
    # Reproduce the comparison from the same reports, without reading an
    # older JSON file or introducing a dependency on the previous run.
    before=calculate(groups)
    flags=exclude_bouts(before["sources"],groups)
    out=calculate(groups)
    assert [s["path"] for s in before["sources"]]==[s["path"] for s in out["sources"]]
    for model,previous in ((out,before),(out["rangeComparison"],before["rangeComparison"])):
        for p,old in zip(model["profiles"],previous["profiles"],strict=True):
            key=p["sex"],p["nat"],p["name"]
            assert (*key,p["view"])==(old["sex"],old["nat"],old["name"],old["view"])
            p["reviews"]=[f for f in flags.get(key,[])
                          if p["view"] in ("ALL",out["sources"][f["race"]]["cup"])]
            p["beforeExclusions"]=old["fromAdjusted"]
    attach_birthdays(out, groups)
    attach_stability(out, groups, intervals)
    out["enduranceTrials"]=check_endurance(out)
    return out

if __name__=="__main__":
    from review_2526 import report as review_report
    out=compile_season()
    (ROOT/"review.html").write_text(review_report(out),encoding="utf-8")
    (ROOT/"ratings.json").write_text(json.dumps(out,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf-8')
    template=Path(__file__).with_name("ratings_view.html").read_text(encoding="utf-8")
    template=template.replace("__LEVEL_JS__",Path(__file__).with_name("levels.js").read_text(encoding="utf-8"))
    compact=json.dumps(out,ensure_ascii=False,allow_nan=False,separators=(",",":")).replace("<","\\u003c")
    (ROOT/"ratings.html").write_text(template.replace("__DATA__",compact),encoding="utf-8")
    for check in out['checks']:
        print(check)
    for sex in 'MW':
        for cup in ['ALL',*CUPS]:
            profiles=[x for x in out['profiles'] if x['view']==cup and x['sex']==sex]
            top=sorted((x for x in profiles if x['overall']), key=lambda x:-x['overall'])
            print(sex,cup,len(profiles),sum(x['eligible'] for x in profiles),len(top),
                  [(x['name'],x['overall']) for x in top[:5]])
