"""Read IBU competition analysis reports for three 2025/26 cup standings."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import subprocess
import time
import requests

ROOT = Path(__file__).resolve().parents[1] / "local-data" / "2025-26"
BASE = "https://bthreports.blob.core.windows.net/docs/2526/BT/"
PROGRAM = ["IN SP PU", "SP PU", "SP PU MS", "SP PU", "SP PU",
           "SI MS", "IN MS", "SP PU", "SP PU MS"]
TYPES = {"IN":"A", "SI":"A", "SP":"B", "SP2":"B", "PU":"D", "MS":"D", "M6":"D"}
OLYMPICS = "SWRL/OG__"
RESULT_TYPES = {"IN":"A", "SP":"B", "PU":"D", "MS":"E"}
CALENDAR = {
    "SWRL": [(f"SWRL/CP{i:02d}", x) for i,x in enumerate(PROGRAM,1)],
    "SIBU": [("SIBU/CP01","SP SP2 PU"),("SIBU/CP02","IN SP PU"),
             ("SIBU/CP03","SP M6"),("SIBU/CP04","SI SP PU"),
             ("SIBU/CP05","SP M6"),("SCEU/CH__","IN SP PU"),
             ("SIBU/CP06","SP PU"),("SIBU/CP07","SI SP PU"),("SIBU/CP08","SP M6")],
    "JIBU": [("JIBU/CP01","SP SP2 M6"),("JIBU/CP02","IN SP"),
             ("JIBU/CP03","SP SP2 M6"),("JCEU/CH__","IN SP M6"),("JWRL/CH__","IN SP M6")],
}
CALENDAR["SWRL"].insert(6, (OLYMPICS, "IN SP PU MS"))

def olympic_result(path):
    prefix, _ = path.rsplit("/",1)
    return f"{prefix}/C73{RESULT_TYPES[prefix[-2:]]}_v1"

def races(cup, sex):
    for stage, events in CALENDAR[cup]:
        for event in events.split():
            prefix = f"{stage}/{cup[0]}{sex}{event}"
            version = 0 if prefix in {"SWRL/CP05/SWSP","SIBU/CP05/SWM6","JWRL/CH__/JMSP"} else 1
            yield f"{prefix}/C77{TYPES[event]}_v{version}"

def report(path):
    return ROOT / "reports" / (path.replace("/", "_") + ".txt")

def fetch(path):
    out = report(path)
    if out.exists():
        return
    out.parent.mkdir(parents=True,exist_ok=True)
    url = BASE + path + ".pdf"
    for attempt in range(3):
        try:
            resp = requests.get(url,timeout=25)
            if resp.status_code in (403,404):
                print(path,resp.status_code,flush=True)
                return
            resp.raise_for_status()
            if not resp.content.startswith(b"%PDF"):
                raise ValueError("Expected PDF")
            output = subprocess.run(["pdftotext","-layout","-enc","UTF-8","-","-"],
                                    input=resp.content,capture_output=True,check=True)
            content = output.stdout.decode("utf-8").replace("\r","")
            if len(content)<400:
                raise ValueError("Empty report")
            out.with_suffix(".sha256").write_text(hashlib.sha256(resp.content).hexdigest(),encoding="ascii")
            out.write_text(content, encoding="utf-8")
            return
        except (requests.RequestException,ValueError,subprocess.CalledProcessError) as e:
            if attempt==2:
                print(path, e,flush=True)
            else:
                time.sleep(2**attempt)

if __name__ == "__main__":
    reports = [path for cup in CALENDAR for sex in "MW"
               for path in [*races(cup, sex),f"{cup}/{cup[0]}{sex}TS"]]
    reports += [olympic_result(p) for p in reports if p.startswith(OLYMPICS+"/")]
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(fetch,reports))
    print("Downloaded",len(list((ROOT / "reports").glob("*.txt"))),"reports")
