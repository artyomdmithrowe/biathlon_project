"""Experimental repeatability measures, separate from the overall rating."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from math import floor, sqrt
from statistics import mean
from birthdays_2526 import race_date

METRICS = ("ski", "accuracy", "tempo")
PRIOR_DF = 4
MIN_SAMPLES = 3
MIN_SKI_RACES = 2
TWO_RACE_FACTOR = 4
PAIR_WEIGHT = .5
PAIRS = (("speed","endurance"), ("pronePct","standingPct"), ("prone","standing"))
STABILITY_DEFAULTS = {
    "speed": dict(base=70, factor=10, c=3),
    "endurance": dict(base=70, factor=10, c=1.5),
    "pronePct": dict(base=80, factor=40, c=25),
    "standingPct": dict(base=80, factor=40, c=25),
    "prone": dict(base=80, factor=5, c=5),
    "standing": dict(base=80, factor=5, c=5),
}


def bounded(value):
    return max(1, min(100, floor(value + .5 + 1e-10)))


def stability_scores(key, value, n, eligible, config):
    """n counts races or five-shot bouts. Accuracy weights use individual shots."""
    accuracy = key.endswith("Pct")
    size = n*5 if accuracy else n
    ski = key in PAIRS[0]
    result = dict(size=size, absolute=None, weight=None, smoothed=None,
                  source=None, pairedFrom=None, effectiveC=None)
    if not eligible or value is None or n < (MIN_SKI_RACES if ski else MIN_SAMPLES):
        return result
    factor = config["factor"]
    absolute = bounded(80-factor*(value-1) if accuracy else 100-factor*value)
    c = config["c"] * (TWO_RACE_FACTOR if ski and n == 2 else 1)
    weight = size/(size+c)
    base = config["base"]
    result.update(absolute=absolute, weight=weight, source="measured", effectiveC=c,
                  smoothed=bounded(base+(absolute-base)*weight))
    return result


def complete_pair(metrics, pair, defaults=STABILITY_DEFAULTS):
    """Estimate only the smoothed value, never borrowing another estimate."""
    left, right = pair
    for target, other in ((left, right), (right, left)):
        dst, src = metrics[target], metrics[other]
        if dst["source"] == "measured":
            continue
        base = defaults[target]["base"]
        if src["source"] == "measured":
            score = base + (src["smoothed"]-base)*PAIR_WEIGHT
            dst.update(smoothed=bounded(score), source="paired", pairedFrom=other)
        else:
            dst.update(smoothed=base, source="base", pairedFrom=None)


def stability_metric(key, observations, eligible):
    metric = spread([observations], accuracy=key.endswith("Pct"))
    summary = dict(metric["parts"][0], value=metric["value"], expectedSd=metric["expectedSd"])
    summary.update(stability_scores(key, summary["value"], summary["n"], eligible,
                                    STABILITY_DEFAULTS[key]))
    return summary


def spread(groups, accuracy=False):
    """Pool within-group variances without treating group differences as noise."""
    residual = expected = 0.0
    df = 0
    parts = []
    for values in groups:
        n = len(values)
        center = mean(values) if n else None
        ss = sum((v-center)**2 for v in values)
        parts.append(dict(n=n, mean=center, sd=sqrt(ss/(n-1)) if n>1 else None))
        if n < 2:
            continue
        residual += ss
        df += n-1
        if accuracy:
            # Random allocation of the observed misses among 5*n shots.
            # Conditional expected sample variance of n five-shot bouts.
            prob = center/5
            expected += (n-1)*5*prob*(1-prob)*(5*n)/(5*n-1)
    sd = sqrt(residual/df) if df else None
    baseline = sqrt(expected/df) if accuracy and df else None
    value = sd if not accuracy else (sd/baseline if baseline else None)
    return dict(n=sum(part["n"] for part in parts), df=df, parts=parts, sd=sd,
                expectedSd=baseline, value=value, score=None)


def rate(metric, ordered):
    # Lower spread means higher stability. Equal measurements share the midrank.
    if metric["df"] < 2 or metric["value"] is None or len(ordered) < 2:
        return None
    value = metric["value"]
    rank = (bisect_left(ordered, value) + bisect_right(ordered, value) - 1) / 2
    raw = 100 - 99*rank/(len(ordered)-1)
    weight = metric["df"]/(metric["df"] + PRIOR_DF)
    return floor(50 + weight*(raw-50) + .5)


def attach_stability(season, groups, intervals):
    # Retain all shooting outcomes even if a bout's timing was discarded.
    misses = {}
    for i, src in enumerate(season["sources"]):
        for row in groups[src["cup"],src["sex"]][src["path"]]:
            misses[i,row["nat"],row["name"]] = row["misses"]
    season["stabilitySettings"] = dict(priorDf=PRIOR_DF, minDf=2, mode="smoothed",
                                       minSamples=MIN_SAMPLES, adjustedSki=True,
                                       minSkiRaces=MIN_SKI_RACES, twoRaceFactor=TWO_RACE_FACTOR,
                                       pairWeight=PAIR_WEIGHT, pairs=[list(pair) for pair in PAIRS],
                                       metrics=STABILITY_DEFAULTS, level=season["levelDefaults"])
    for model in (season, season["rangeComparison"]):
        cohorts = defaultdict(list)
        for p in model["profiles"]:
            values = defaultdict(list)
            shots = defaultdict(list)
            raw = defaultdict(list)
            for entry in p["splits"]:
                i = entry[0]
                src = model["sources"][i]
                for pos, count in zip(src["stance"], misses[i,p["nat"],p["name"]], strict=True):
                    shots[pos].append(count)
                for key, j, gap in intervals(src, entry):
                    # Use elapsed bout time, not the gap to that race's fastest shooter.
                    raw[key].append(entry[j+1]/10 if j else gap)
                    shift = src["level"][j]["shift"]
                    if shift is not None:
                        values[key].append(gap+shift)
            separate = {}
            for key in ("speed", "endurance"):
                separate[key] = stability_metric(key, values[key], p["eligible"])
                separate[key]["raw"] = stability_metric(key, raw[key], p["eligible"])
            for key, pos in (("prone","P"), ("standing","S")):
                separate[key+"Pct"] = stability_metric(key+"Pct", shots[pos], p["eligible"])
                separate[key] = stability_metric(key, raw[key], p["eligible"])
            if p["eligible"]:
                for pair in PAIRS:
                    complete_pair(separate, pair)
                complete_pair({k:separate[k]["raw"] for k in PAIRS[0]}, PAIRS[0])
            p["stabilitySkills"] = separate
            p["stability"] = dict(
                ski=spread([values["speed"], values["endurance"]]),
                accuracy=spread([shots["P"], shots["S"]], accuracy=True),
                tempo=spread([values["prone"], values["standing"]]))
            if p["eligible"]:
                for key, metric in p["stability"].items():
                    cohorts[p["view"],p["sex"],key].append(metric)
        for metrics in cohorts.values():
            ordered = sorted(m["value"] for m in metrics
                             if m["df"] >= 2 and m["value"] is not None)
            for metric in metrics:
                metric["score"] = rate(metric, ordered)
                metric["peers"] = len(ordered)


def check_endurance(season):
    """One-step forecasts in each cup, before any full-season adjustment."""
    sources = season["sources"]
    dates = [race_date(s["date"]) for s in sources]
    trials = []
    for profile in season["profiles"]:
        if profile["view"] == "ALL":
            continue
        sprints, individuals = [], []
        entries = sorted(profile["splits"], key=lambda e: dates[e[0]])
        for count, (i, course, *_) in enumerate(entries):
            src = sources[i]
            if not src["ski"] or course is None:
                continue
            gap = (course-src["bestCourseTenths"])/(10*src["km"])
            if src["ski"] == "speed":
                sprints.append(gap)
                continue
            if count >= season["minFinishes"] and sprints and individuals:
                sprint = mean(sprints)
                blend = (sum(individuals)+sprint)/(len(individuals)+1)
                trials.append(dict(cup=profile["view"], sex=profile["sex"], race=i,
                                   n=len(individuals), individual=abs(mean(individuals)-gap),
                                   sprint=abs(sprint-gap), blend=abs(blend-gap)))
            individuals.append(gap)
    return trials
