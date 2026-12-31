"""Collect only the identity and birth date needed for the local season."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import json
import re
import threading
import time
import requests

from fetch_2526 import ROOT, CALENDAR, races

CACHE = ROOT / "athletes"
SITE = "https://www.biathlonworld.com/"
local = threading.local()
stop = threading.Event()


def page(url):
    if not hasattr(local, "session"):
        local.session = requests.Session()
    if stop.is_set():
        raise ValueError("requests paused")
    time.sleep(.5)
    response = local.session.get(url, timeout=18)
    if response.status_code == 429:
        stop.set()
    response.raise_for_status()
    match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', response.text, re.S)
    if not match:
        raise ValueError("missing public page data")
    return json.loads(match[1])["props"]["pageProps"]


def result_id(path):
    return "BT2526" + path.rsplit("/", 1)[0].replace("/", "")


def fetch_race(path):
    code = result_id(path)
    target = CACHE / (code + ".json")
    if not target.exists():
        result = page(SITE + "results/" + code)["resultsInitialState"]
        if result["RaceId"] != code or not result["IsResult"]:
            raise ValueError(code)
        fields = ("Bib", "Rank", "IBUId", "Name", "Nat", "FamilyName", "GivenName")
        data = [{k:r[k] for k in fields} for r in result["Results"] if r["Rank"]]
        if not data:
            raise ValueError(code)
        target.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    return json.loads(target.read_text(encoding="utf8"))


def profile_url(row):
    slug = re.sub("[^a-z0-9]+", "-", (row["FamilyName"]+" "+row["GivenName"]).lower()).strip("-")
    return SITE + "athlete/" + slug + "/" + row["IBUId"]


def race_date(text):
    day, month, year = text.split()[-3:]
    months = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
    return date(int(year), months.index(month)+1, int(day))


def age_at(birthday, reference):
    if birthday > reference:
        raise ValueError("birth after season start")
    return reference.year - birthday.year - ((reference.month, reference.day) <
                                             (birthday.month, birthday.day))


def attach_birthdays(season, groups):
    # Join by the race, bib and official place. Names and Olympic NOC codes
    # may differ between the profile and the printed competition analysis.
    reference = min(race_date(s["date"]) for s in season["sources"])
    season["ageAsOf"] = reference.isoformat()
    ids = {}
    owners = {}
    for (_, sex), races_by_path in groups.items():
        for path, rows in races_by_path.items():
            file = CACHE / (result_id(path) + ".json")
            if not file.exists():
                continue
            people = {r["bib"]:r for r in rows}
            for record in json.loads(file.read_text(encoding="utf8")):
                row = people[int(record["Bib"])]
                if int(str(record["Rank"]).lstrip("=")) != row["place"]:
                    raise ValueError(f"place mismatch in {path}")
                key = sex, row["nat"], row["name"]
                uid = record["IBUId"]
                if not re.fullmatch(r"BT[A-Z0-9]+", uid):
                    raise ValueError("invalid IBU ID")
                if ids.setdefault(key, uid) != uid or owners.setdefault(uid, key) != key:
                    raise ValueError(f"conflicting athlete identity in {path}")
    bios = {}
    for uid, key in owners.items():
        file = CACHE / (uid + ".json")
        if not file.exists():
            continue
        bio = json.loads(file.read_text(encoding="utf8"))
        if bio["ibuId"] != uid or bio["sex"] != key[0] or not bio["bioUrl"].startswith(SITE+"athlete/"):
            raise ValueError(f"profile mismatch in {file.name}")
        birthday = date.fromisoformat(bio["birthDate"])
        bios[uid] = dict(birthDate=birthday.isoformat(), age=age_at(birthday, reference),
                         bioUrl=bio["bioUrl"])
    for model in (season, season["rangeComparison"]):
        for p in model["profiles"]:
            uid = ids.get((p["sex"], p["nat"], p["name"]))
            p.update(ibuId=uid, birthDate=None, age=None, bioUrl=None)
            p.update(bios.get(uid, {}))


def fetch_bio(row):
    uid = row["IBUId"]
    if not re.fullmatch(r"BT[A-Z0-9]+", uid):
        raise ValueError(uid)
    target = CACHE / (uid + ".json")
    if target.exists():
        return
    url = profile_url(row)
    bio = page(url)["initialBio"]
    if not bio or bio["IBUId"] != uid or not bio.get("Birthdate"):
        raise ValueError(uid)
    birthday = date.fromisoformat(bio["Birthdate"][:10])
    if birthday.year != bio["BirthYear"] or not 1900 < birthday.year < 2025:
        raise ValueError(uid)
    target.write_text(json.dumps(dict(ibuId=uid, birthDate=birthday.isoformat(),
                                     bioUrl=url, sex=bio["GenderId"])), encoding="utf8")


def collect():
    CACHE.mkdir(exist_ok=True, parents=True)
    # Use the smallest subset of results that covers every local athlete.
    from ratings_2526 import read_race
    candidates = {}
    for cup in CALENDAR:
        for sex in "MW":
            for path in races(cup, sex):
                candidates[path] = {(sex, r["name"], r["nat"]) for r in read_race(path)}
    todo = []
    covered = set()
    while candidates:
        path = max(candidates, key=lambda p:len(candidates[p]-covered))
        if not candidates[path]-covered:
            break
        covered.update(candidates.pop(path))
        todo.append(path)
    people = {}
    with ThreadPoolExecutor(4) as pool:
        tasks = [pool.submit(fetch_race, p) for p in todo]
        for path, task in zip(todo, tasks):
            try:
                for r in task.result():
                    people.setdefault(r["IBUId"], r)
            except (requests.RequestException, ValueError, KeyError) as e:
                print(path, e, flush=True)
        print(len(todo), "races,",len(people),"unique athletes",flush=True)
        tasks = [pool.submit(fetch_bio, person) for person in people.values()]
        for i, task in enumerate(tasks, 1):
            try:
                task.result()
            except (requests.RequestException, ValueError, KeyError) as e:
                if not stop.is_set():
                    print(e, flush=True)
            if i % 100 == 0:
                print(i, "profiles checked", flush=True)
    if stop.is_set():
        print("Request limit reached, collection paused.")
    print("Birth profiles cached:", sum((CACHE/(uid+".json")).exists() for uid in people))


if __name__ == "__main__":
    collect()
