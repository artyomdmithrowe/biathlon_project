"""Static local report, with no dependencies on a server or the calculator."""
from html import escape


def duration(tenths):
    minutes, rest = divmod(tenths,600)
    return f"{minutes}:{rest//10:02},{rest%10}"


def number(value):
    return f"{value:.2f}".replace(".",",")


def athlete(p):
    sex = "Ж" if p["sex"]=="W" else "М"
    small = " · ниже порога" if not p["eligible"] else ""
    return f'<b>{escape(p["name"])}</b><small>{sex} · {p["nat"]}{small}</small>'


def review_table(items, sources):
    rows=[]
    for p,f in items:
        s=sources[f["race"]]
        label="ОИ" if s["olympic"] else {"JIBU":"ЮК","SIBU":"IBU","SWRL":"КМ"}[s["cup"]]
        event=escape(s["venue"])+" · "+s["path"].split("/")[2]
        link=f'<a href="{escape(s["url"])}" target="_blank" rel="noopener">{event}</a>'
        pos="Лёжа" if f["position"]=="P" else "Стоя"
        t=f["shootingTenths"]
        rt=f["rangeTenths"]
        med=f["medianTenths"]
        typical="—" if med is None else number(med/10)
        reasons=[]
        if "long" in f["reasons"]: reasons.append("На коврике ≥ 90 с")
        if "personal" in f["reasons"]:
            reasons.append(f"×{number(t/med)} от медианы · +{number((t-med)/10)} с<br>Пороги ×2 и +40 с, минимум 4 другие серии")
        if "outside" in f["reasons"]: reasons.append("Вне коврика "+duration(rt-t)+" при пороге 1:00")
        status="Оба времени" if "shooting" in f["excludedFrom"] else "Только Range Time"
        rows.append(f"""<tr><td>{athlete(p)}</td><td>{link}<small>{label} · {escape(s['date'])}</small></td>
        <td>{pos} №{f['bout']}<small>Промахов · {f['misses']}</small></td>
        <td><b>{duration(t)}</b></td><td>{typical}<small>Серий · {f['others']}</small></td>
        <td>{duration(rt)}</td><td><b>{status}</b><br>{'<br>'.join(reasons)}</td></tr>""")
    return """<div class="scroll"><table><thead><tr><th>Спортсмен</th><th>Протокол IBU</th>
    <th>Рубеж</th><th>Коврик</th><th>Медиана, с</th><th>Весь рубеж</th>
    <th>Что исключено и почему</th></tr></thead><tbody>"""+''.join(rows)+"</tbody></table></div>"


def changes(profiles, timing):
    def score(v):
        return "—" if v is None else number(v) if isinstance(v,float) else str(v)
    rows=[]
    for p in profiles:
        if p["view"]!="ALL" or not p["eligible"]:
            continue
        old,new=p["beforeExclusions"],p["fromAdjusted"]
        count=sum(timing in f["excludedFrom"] for f in p["reviews"])
        if not count and old==new:
            continue
        cells=[]
        for k in ("prone","standing","overall"):
            cells.append(f"<td>{score(old[k])} → <b>{score(new[k])}</b></td>")
        diff=abs((new["overall"] or 0)-(old["overall"] or 0))
        rows.append((-diff,f"<tr><td>{athlete(p)}</td><td>{count}</td>{''.join(cells)}</tr>"))
    return """<div class="scroll"><table><thead><tr><th>Спортсмен</th><th>Своих исключений</th>
    <th>Темп лёжа</th><th>Темп стоя</th><th>Рейтинг</th></tr></thead><tbody>"""+''.join(
        row for _,row in sorted(rows))+"</tbody></table></div>"


def report(season):
    profiles=[p for p in season["profiles"] if p["view"]=="ALL"]
    all_flags=[(p,f) for p in profiles for f in p["reviews"]]
    shots=sorted(((p,f) for p,f in all_flags if "long" in f["reasons"] or "personal" in f["reasons"]),
                 key=lambda pair:-pair[1]["shootingTenths"])
    outside=sorted(((p,f) for p,f in all_flags if "outside" in f["reasons"]),
                   key=lambda pair:pair[1]["shootingTenths"]-pair[1]["rangeTenths"])
    copied=[p for p in profiles if p["copiedFrom"]]
    transfers=[]
    for p in copied:
        target,source=next(iter(p["copiedFrom"].items()))
        direction="Скорость → выносливость" if target=="endurance" else "Выносливость → скорость"
        score=p["fromAdjusted"]
        total=number(score["overall"]) if score["overall"] is not None else "—"
        transfers.append(f"""<tr><td>{athlete(p)}</td><td>{direction}</td>
         <td>{p['gapCounts'][source]}</td><td>{score['speed']}</td><td>{score['endurance']}</td>
         <td>{total}</td></tr>""")
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Проверка характеристик · 2025/26</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#eff4f6;color:#173246;font:15px/1.5 Segoe UI,Arial,sans-serif;font-variant-numeric:tabular-nums}}
header{{background:#0d283d;color:#fff;border-top:5px solid #27c7ae;padding:22px 0}}main,header div{{width:min(1370px,94%);margin:auto}}
header small{{color:#7ae3d2;letter-spacing:2px;font-weight:650}}h1{{margin:5px 0;font-size:clamp(22px,3vw,33px)}}
h2{{margin:30px 0 6px;font-size:21px}}p{{max-width:990px;margin:7px 0 14px}}
nav{{display:flex;gap:10px;flex-wrap:wrap;margin:18px 0}}nav a{{padding:9px 14px;background:#fff;text-decoration:none;border:1px solid #c9dce1;border-radius:7px;font-weight:600}}
a{{color:#00665d}}.scroll{{overflow:auto;max-height:72vh;background:#fff;border:1px solid #d4e1e6;border-radius:10px}}
table{{border-spacing:0;width:100%;font-size:14px;white-space:nowrap;text-align:left}}
td,th{{padding:9px 13px;border-bottom:1px solid #e5edf2}}th{{position:sticky;top:0;background:#dae8ee}}
td small{{display:block;color:#536f83}}td:last-child{{white-space:normal;min-width:135px}}
tr:hover{{background:#f3fcfa}}#shots+.scroll td:nth-child(4){{background:#fff2d9;color:#81440c}}
footer{{padding:24px 0;color:#546d7b}}
</style><header><div><small>BIATHLON MANAGER · 2025/26</small><h1>Проверка характеристик</h1>
Сводные профили · От {season['minFinishes']} личных финишей суммарно в трёх кубках и на Олимпиаде</div></header>
<main><nav><a href="#shots">Длинные серии · {len(shots)}</a><a href="#outside">Вне коврика · {len(outside)}</a><a href="#changes">Рейтинги до и после</a>
<a href="#copies">Перенос балла · {len(copied)}</a><a href="ratings.html">Калькулятор ↗</a></nav>
<p><b>Исключённые времена сохранены для проверки.</b> Длинные серии исключены из обоих расчётов. Задержки только вне коврика исключены из Range Time. Среднее арифметическое считается по оставшимся отставаниям. Попадания и промахи учтены полностью. Здесь показаны и участники ниже порога отбора.
Время на коврике (Shooting Time) и весь рубеж (Range Time) указаны в минутах и секундах. Время коврика входит во время рубежа.</p>
<p>Отмечены серии от 90 секунд. Дополнительно отмечены серии, которые как минимум вдвое длиннее личной медианы
и превышают её минимум на 40 секунд при наличии хотя бы четырёх других серий.
Медиана рассчитана по остальным пригодным сериям спортсмена из того же положения за сезон. По времени нельзя установить причину задержки.</p>
<h2 id="shots">Длинные серии · {len(shots)} у {len(set((p['sex'],p['nat'],p['name']) for p,f in shots))} спортсменов</h2>
{review_table(shots,season['sources'])}
<h2 id="outside">Разница между временем рубежа и серией от 60 секунд</h2>
<p>В этих случаях время на коврике учитывается, если оно само не нарушает пороги выше.</p>
{review_table(outside,season['sources'])}
<h2 id="changes">Баллы до и после исключений</h2>
<p>Исходные настройки калькулятора, все три кубка и Олимпиада. Показаны прошедшие отбор спортсмены, у которых есть исключения или изменились баллы. Если своих исключений нет, на результат повлиял пересчёт ориентиров. Стрелка показывает изменение после одновременного применения всех правил.</p>
<h3>Shooting Time · основной вариант</h3>
{changes(profiles,"shooting")}
<details><summary>Сравнить баллы по Range Time</summary>
{changes(season["rangeComparison"]["profiles"],"range")}</details>
<h2 id="copies">Перенос лыжного балла</h2>
<p>Приведены баллы при исходных настройках калькулятора с поправкой по гонкам и Shooting Time.
Скопирован только итоговый балл. В графе стартов учтены измерения исходной дисциплины.</p>
<div class="scroll"><table><thead><tr><th>Спортсмен</th><th>Направление</th><th>Стартов</th><th>Скорость</th><th>Выносливость</th><th>Рейтинг</th></tr></thead>
<tbody>{''.join(transfers)}</tbody></table></div>
<footer>Локальный расчёт {season['version']} · {len(season['sources'])} протоколов IBU · Ссылки в таблице открывают соответствующие гонки</footer></main></html>"""
