"""Synthetic checks, plus optional full checks against locally cached IBU reports."""
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import ratings_2526 as model
import birthdays_2526 as bios
import stability_2526 as stable
from datetime import date


class StabilityTest(unittest.TestCase):
    def test_stability_smoothing(self):
        defaults=stable.STABILITY_DEFAULTS
        self.assertEqual([defaults[k]["base"] for k in ("speed","endurance")],[70,70])
        for k in ("pronePct","standingPct","prone","standing"):
            self.assertEqual(defaults[k]["base"],80)
        speed=stable.stability_scores("speed",.1,3,True,defaults["speed"])
        self.assertEqual((speed["absolute"],speed["weight"],speed["smoothed"]),(99,.5,85))
        self.assertEqual(stable.stability_scores("endurance",0,3,True,defaults["endurance"])["smoothed"],90)
        acc=stable.stability_scores("pronePct",1.15,10,True,defaults["pronePct"])
        self.assertEqual((acc["size"],acc["absolute"],acc["smoothed"]),(50,74,76))
        self.assertEqual(acc["weight"],2/3)
        tempo=stable.stability_scores("standing",1,10,True,defaults["standing"])
        self.assertEqual((tempo["size"],tempo["absolute"],tempo["smoothed"]),(10,95,90))
        self.assertEqual(tempo["weight"],2/3)
        for v,limit in [(100,1),(0,100)]:
            raw=stable.stability_scores("standingPct",v,3,True,dict(defaults["standingPct"],c=0))
            self.assertEqual(raw["smoothed"],limit)

    def test_two_ski_races_keep_measured_score(self):
        for k,c in (("speed",12),("endurance",6)):
            m=stable.stability_metric(k,[3,3],True)
            self.assertEqual(m["source"],"measured")
            self.assertEqual(m["weight"],2/(2+c))
            self.assertEqual(m["effectiveC"],c)
            self.assertIsNone(stable.stability_metric(k,[3],True)["absolute"])
            self.assertIsNone(stable.stability_metric(k,[3,3],False)["smoothed"])
        self.assertIsNone(stable.stability_metric("standing",[20,21],True)["smoothed"])

    def test_transfer_halves_both_signs_in_both_directions(self):
        for pair in stable.PAIRS:
            for target,other in (pair,pair[::-1]):
                base=stable.STABILITY_DEFAULTS[target]["base"]
                for offset in (-19,19):
                    m=stable.stability_metric(target,[],True)
                    values={target:m,other:dict(source="measured",smoothed=base+offset)}
                    stable.complete_pair(values,pair)
                    self.assertEqual(m["smoothed"],base+(10 if offset>0 else -9))
                    self.assertEqual((m["source"],m["pairedFrom"]),("paired",other))
                    self.assertEqual((m["size"],m["absolute"],m["weight"]),(0,None,None))
                    self.assertEqual(values[other]["smoothed"],base+offset)

    def test_no_recursive_transfer(self):
        pair=("speed","endurance")
        metrics={k:stable.stability_metric(k,[3],True) for k in pair}
        settings={"speed":{"base":60},"endurance":{"base":75}}
        stable.complete_pair(metrics,pair,settings)
        for k in pair:
            self.assertEqual(metrics[k]["source"],"base")
            self.assertEqual(metrics[k]["smoothed"],settings[k]["base"])
            self.assertIsNone(metrics[k]["pairedFrom"])

    def test_stability_minimum_and_unknown(self):
        for values in ([],[0],[0,1],[0,0,0],[5,5,5]):
            m=stable.stability_metric("pronePct",values,True)
            self.assertIsNone(m["absolute"])
            self.assertIsNone(m["smoothed"])
        self.assertIsNone(stable.stability_metric("speed",[1,1,1],False)["smoothed"])
        self.assertEqual(stable.stability_metric("speed",[1,1,1],True)["smoothed"],85)
        self.assertEqual(stable.stability_metric("pronePct",[1,1,1],True)["absolute"],100)

    def test_age_on_common_date(self):
        start=bios.race_date('TUE 2 DEC 2025')
        self.assertEqual(start,date(2025,12,2))
        self.assertEqual(bios.age_at(date(2000,12,2),start),25)
        self.assertEqual(bios.age_at(date(2000,12,3),start),24)
        self.assertEqual(bios.age_at(date(2000,2,29),start),25)
        with self.assertRaises(ValueError):
            bios.age_at(date(2026,1,1),start)

    def test_missing_profile_keeps_unknown_age(self):
        season=dict(sources=[dict(date='THU 4 DEC 2025'),dict(date='TUE 2 DEC 2025')],
                    profiles=[dict(name='A',sex='M',nat='TST')],rangeComparison=dict(profiles=[]))
        bios.attach_birthdays(season,{})
        self.assertEqual(season['ageAsOf'],'2025-12-02')
        self.assertIsNone(season['profiles'][0]['age'])

    def test_spread_separates_groups(self):
        m=stable.spread([[1,2,3],[100,101,102]])
        self.assertEqual((m['sd'],m['n'],m['df']),(1,6,4))
        self.assertEqual(stable.spread([[4,5,6],[99]])['sd'],1)
        self.assertIsNone(stable.rate(stable.spread([[1,2],[10]]),[1,2]))
        self.assertLess(stable.rate(m,[0,1,1]),stable.rate(m,[1,1,2]))
        self.assertEqual(stable.rate(m,[1,1]),50)

    def test_accuracy_relative_to_random_misses(self):
        steady=stable.spread([[1,1,1],[0,0,0]],True)
        burst=stable.spread([[0,0,3],[0,0,0]],True)
        self.assertEqual(steady['value'],0)
        self.assertEqual(burst['expectedSd'],steady['expectedSd'])
        self.assertGreater(burst['value'],1)
        self.assertIsNone(stable.spread([[0,0,0],[0,0,0]],True)['value'])

    def test_forecast_uses_only_prior_finishes(self):
        sources=[dict(date=f'{i+1} DEC 2025',km=10,bestCourseTenths=1000,ski=k)
                 for i,k in enumerate(['speed','endurance',None,'endurance','speed'])]
        p=dict(sex='M',view='SWRL',splits=[[4,9900],[1,1400],[0,1200],[3,1300],[2,None]])
        t,=stable.check_endurance(dict(sources=sources,profiles=[p],minFinishes=3))
        self.assertEqual((t['race'],t['n'],t['individual'],t['sprint'],t['blend']),(3,1,1,1,0))


class ProfileTest(unittest.TestCase):
    def test_olympic_calendar(self):
        for sex in 'MW':
            for cup in model.CUPS:
                paths=list(model.races(cup,sex))
                self.assertEqual(len(paths),len(set(paths)))
                events=[p.split('/')[2] for p in paths if p.startswith('SWRL/OG__/')]
                expected=['S'+sex+event for event in ('IN','SP','PU','MS')]
                self.assertEqual(events,expected if cup=='SWRL' else [])
        self.assertEqual(model.olympic_result('SWRL/OG__/SWMS/C77D_v1'),
                         'SWRL/OG__/SWMS/C73E_v1')

    def test_olympic_result_checks_each_bout(self):
        row=dict(place=1,bib=2,name='TEST Sample',nat='TST',misses=[1,0])
        path='SWRL/OG__/SWSP/C77B_v1'
        with patch.object(model,'lines',return_value=['1 2 TEST Sample TST 1 0 1 20:00.0 0.0']):
            model.check_olympic_results(path,[row])
            with self.assertRaises(AssertionError):
                model.check_olympic_results(path,[dict(row,misses=[0,1])])
            with self.assertRaises(AssertionError):
                model.check_olympic_results(path,[])

    def test_shooting_order(self):
        for event, expected in [('IN',(6,4)),('SI',(6,4)),('PU',(7,3)),
                                ('MS',(7,3)),('M6',(7,3))]:
            example = [
                '1 2 TEST Sample TST 10 20:00.0 0.0 1',
                'Shooting ' + ''.join(f'{m} 30.0 0.0 1 ' for m in range(1,5)) + '10 120.0 0.0 1',
                'Range Time ' + '50.0 0.0 1 '*4 + '200.0 0.0 1',
                'Course Time ' + '200.0 0.0 1 '*5 + '1000.0 0.0 1',
            ]
            with patch.object(model, 'lines', return_value=example):
                row, = model.read_race(f'SWRL/CP01/SM{event}/example')
            self.assertEqual((row['ph'],row['sh']), expected)
            self.assertEqual(row['shots'],10)
            self.assertEqual(row['shooting'],[300]*4)
            self.assertEqual(row['ranges'],[500]*4)

    def test_bout_quality(self):
        for mat,whole in [(None,490),(300,None),(501,490),(34,652),(107,507)]:
            self.assertIsNone(model.mat_time(mat,whole))
        self.assertEqual(model.mat_time(154,368),154)

    def test_threshold_and_accuracy(self):
        race = dict(speed=[1],endurance=[],prone=[2],standing=[3],shots=5,ph=5,sh=4)
        individual = dict(race,speed=[],endurance=[3],shots=10,ph=5,sh=7)
        data = {('SWRL','M'):{
            ('A','TST'):[race]*4+[individual],('B','TST'):[race]*2,('C','TST'):[race]*3}}
        (a,b,c),_ = model.summarize(data,'M','SWRL',{})
        self.assertAlmostEqual(a['pronePct'],100*25/30)
        self.assertAlmostEqual(a['standingPct'],100*23/30)
        self.assertEqual(a['metrics']['speed']['score'],100)
        self.assertTrue(a['overall'])
        self.assertFalse(b['eligible'])
        self.assertIsNone(b['metrics']['speed']['score'])
        self.assertTrue(c['eligible'])
        self.assertEqual(c['copiedFrom'],{'endurance':'speed'})
        self.assertEqual(c['metrics']['endurance']['score'],c['metrics']['speed']['score'])
        self.assertEqual(c['metrics']['endurance']['n'],0)
        self.assertIsNone(c['metrics']['endurance']['delta'])
        self.assertTrue(c['overall'])

    def test_season_threshold_combines_cups(self):
        race=dict(speed=[1],endurance=[],prone=[2],standing=[3],shots=5,ph=5,sh=4)
        data={('SWRL','W'):{('A','TST'):[race],('B','TST'):[race]*2},
              ('SIBU','W'):{('A','TST'):[race],('B','TST'):[race]},
              ('JIBU','W'):{('A','TST'):[race],('C','TST'):[race]*2}}
        offsets={cup:dict.fromkeys(model.STATS,0) for cup in model.CUPS}
        (a,b,c),_=model.summarize(data,'W','ALL',offsets)
        for profile in (a,b):
            self.assertTrue(profile['eligible'])
            self.assertEqual(profile['n'],3)
            self.assertEqual(profile['shots'],15)
            self.assertIsNotNone(profile['overall'])
        self.assertFalse(c['eligible'])
        self.assertIsNone(c['overall'])
        for cup in model.CUPS:
            profiles,_=model.summarize(data,'W',cup,{})
            self.assertFalse(any(p['eligible'] for p in profiles))

    def test_three_junior_finishes(self):
        race=dict(speed=[1],endurance=[],prone=[2],standing=[3],shots=5,ph=5,sh=4)
        data={(cup,'W'):{} for cup in model.CUPS}
        data['JIBU','W'][('A','TST')]=[race]*3
        offsets={cup:dict.fromkeys(model.STATS,0) for cup in model.CUPS}
        for view in ('JIBU','ALL'):
            (profile,),_=model.summarize(data,'W',view,offsets)
            self.assertTrue(profile['eligible'])
            self.assertIsNotNone(profile['overall'])

    def test_reverse_and_no_source(self):
        race=dict(speed=[],endurance=[2],prone=[1],standing=[1],shots=10,ph=8,sh=8)
        data={('SWRL','W'):{('A','TST'):[race]*5,
                            ('B','TST'):[dict(race,endurance=[])]*5,
                            ('C','TST'):[race]*2}}
        (a,b,c),_=model.summarize(data,'W','SWRL',{})
        self.assertEqual(a['copiedFrom'],{'speed':'endurance'})
        self.assertEqual(a['metrics']['speed']['score'],100)
        for x in [b,c]:
            self.assertEqual(x['copiedFrom'],{})
            self.assertIsNone(x['overall'])
        a['gaps']=dict(speed=None,endurance=3,prone=1,standing=1)
        scores=model.from_gaps(a)
        self.assertEqual(scores['speed'],94)
        a['gaps']['endurance']=None
        self.assertIsNone(model.from_gaps(a)['overall'])

    def test_review_excludes_self_and_other_position(self):
        samples=[(i,1,'P',t,t+200,0) for i,t in enumerate([300,300,300,700,700])]
        samples.extend([(6,2,'S',900,1100,3),(7,2,'S',220,820,1)])
        before=list(samples)
        flags=model.review_bouts(samples)
        self.assertEqual(samples,before)
        self.assertEqual([f['reasons'] for f in flags],[['personal'],['personal'],['long'],['outside']])
        self.assertEqual(flags[0]['medianTenths'],300)
        self.assertEqual(flags[0]['others'],4)
        self.assertEqual(flags[-1]['medianTenths'],900)
        self.assertEqual(flags[0]['excludedFrom'],['range','shooting'])
        self.assertEqual(flags[-1]['excludedFrom'],['range'])

    def test_exclusion_boundaries(self):
        def last(typical,mat,extra=200,n=4):
            samples=[(i,1,'S',typical,typical+200,1) for i in range(n)]
            samples.append((n,1,'S',mat,mat+extra,1))
            return [f['reasons'] for f in model.review_bouts(samples) if f['race']==n]
        self.assertEqual(last(500,899,599),[])
        self.assertEqual(last(500,900),[['long']])
        self.assertEqual(last(400,800,n=3),[])
        self.assertEqual(last(400,800),[['personal']])
        self.assertEqual(last(300,699),[])
        self.assertEqual(last(420,839),[])
        self.assertEqual(last(300,300,600),[['outside']])
        self.assertEqual(last(300,900,600),[['long','personal','outside']])

    def test_mask_only_affected_intervals(self):
        row=dict(name='A',nat='TST',stance='PS',shooting=[900,300],
                 ranges=[1100,900],misses=[1,2],ph=4,sh=3,course=1000)
        src=dict(cup='SWRL',sex='W',path='race')
        flags=model.exclude_bouts([src],{('SWRL','W'):{'race':[row]}})['W','TST','A']
        self.assertEqual(row['shooting'],[None,300])
        self.assertEqual(row['ranges'],[None,None])
        self.assertEqual([f['shootingTenths'] for f in flags],[900,300])
        self.assertEqual((row['ph'],row['sh'],row['course']),(4,3,1000))
        self.assertEqual(row['misses'],[1,2])

class GapTest(unittest.TestCase):
    def test_race_and_bout_references(self):
        # Two distances and different leaders at each visit. Missing times
        # must not supply a zero or dilute the denominator.
        def row(name,course,ranges):
            return dict(name=name,nat='TST',event='SP',course=course,
                        stance='PS',ranges=ranges)
        groups = {('SWRL','W'):{
            'a':[row('A',1075,[420,410]),row('B',1000,[400,450])],
            'b':[row('A',1300,[None,460]),row('B',1000,[380,410])]}}
        x = dict(name='A',nat='TST',sex='W',view='ALL',n=2,eligible=False,
                 metrics={k:dict(n=n) for k,n in zip(model.STATS,[2,0,1,2])})
        out = dict(profiles=[x],sources=[
            dict(cup='SWRL',sex='W',path=p,event=event)
            for p,event in [('a','7.5km SPRINT'),('b','10km SPRINT')]])
        model.add_gaps(out,groups,"range")
        self.assertEqual(x['gaps'],dict(speed=2,endurance=None,prone=2,standing=2.5))
        self.assertTrue(all(v is None for v in x['fromGaps'].values()))

    def test_shooting_can_have_a_different_leader(self):
        def athlete(name,ranges,mat):
            return dict(name=name,nat='TST',event='SP',course=10000,stance='PS',
                        ranges=ranges,shooting=mat)
        groups={('SWRL','M'):{'example':[athlete('A',[470,420],[300,None]),
                                          athlete('B',[500,410],[280,220])]}}
        for timing,prone,standing in [('range',0,1),('shooting',2,None)]:
            p=dict(name='A',nat='TST',sex='M',view='SWRL',n=1,eligible=False,
                   metrics={k:dict(n=int(k!='endurance')) for k in model.STATS})
            out=dict(profiles=[p],sources=[dict(cup='SWRL',sex='M',path='example',
                                                event='MEN 10km SPRINT')])
            model.add_gaps(out,groups,timing)
            self.assertEqual(p['gaps']['prone'],prone)
            self.assertEqual(p['gaps']['standing'],standing)
            self.assertEqual(p['gapCounts']['standing'],int(standing is not None))

    def test_curve_and_rounding(self):
        self.assertEqual([model.gap_score(t,5,1) for t in [None,0,.01,1.25,5,10,90]],
                         [None,100,99,98,90,80,1])
        self.assertEqual(model.gap_score(10,5,2),60)
        self.assertEqual(model.gap_score(5,5,.5),90)
        athlete = dict(eligible=True,ph=37,sh=35,shots=40,
                       gaps=dict(speed=5,endurance=None,prone=0,standing=2))
        ratings = model.from_gaps(athlete)
        self.assertEqual((ratings['pronePct'],ratings['standingPct']),(93,88))
        self.assertIsNone(ratings['overall'])
        settings = dict(model.DEFAULTS,weights=dict.fromkeys(model.DEFAULTS['weights'],0))
        self.assertIsNone(model.from_gaps(athlete,settings)['overall'])
        settings['weights'].update(speed=2,pronePct=1)
        self.assertEqual(model.from_gaps(athlete,settings)['overall'],91)


class LevelTest(unittest.TestCase):
    def test_two_hops_and_small_field(self):
        def profile(cup,name,gap,splits):
            return dict(view=cup,name=name,sex='M',nat='TST',eligible=False,
                        n=len(splits),gaps=dict(speed=gap),splits=splits)
        def source():
            return dict(stance='',ski='speed',km=10,bestCourseTenths=10000,bestRangeTenths=[])
        season=dict(sources=[source() for _ in range(4)],profiles=[])
        # Five common athletes. The median seasonal gap is 4, not the
        # outlier's 40. The second IBU sprint has just one common athlete.
        for name,diff in enumerate([4,3,5,4,40]):
            season['profiles'].append(profile('SWRL',name,diff,[[0,10000+100*diff]]))
            entries=[[1,10000],[2,10000]] if name==0 else [[1,10000]]
            season['profiles'].append(profile('SIBU',name,0,entries))
            season['profiles'].append(profile('JIBU',name,1,[[3,10100]]))
        target=profile('JIBU',6,2,[[3,10200]])
        combined=profile('ALL',0,1.25,[[0,10400],[1,10000],[2,10000],[3,10100]])
        season['profiles']+=[target,combined]
        model.add_adjustments(season)
        a,b,c,d=[src['level'][0] for src in season['sources']]
        self.assertEqual((a['shift'],b['shift'],c['shift'],d['shift']),(0,4,4,3))
        self.assertEqual((b['kind'],c['kind'],c['peers'],c['used']),('race','fallback',1,5))
        self.assertEqual(target['adjustedGaps']['speed'],5)
        self.assertEqual(combined['adjustedGaps']['speed'],4)
        self.assertEqual(target['gaps']['speed'],2)
        self.assertEqual(model.gap_score(-1,5,.5),100)


@unittest.skipUnless((model.ROOT/'ratings.json').is_file(),'Local season absent')
class SeasonTest(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("BIATHLON_CHROME"), "Set BIATHLON_CHROME for the browser check")
    def test_independent_rating_tabs(self):
        report=(model.ROOT/"ratings.html").read_text(encoding="utf8")
        check="""
        <script>
        try {
          const verify=(ok,reason)=>{if(!ok)throw Error(reason)};
          const setWeight=v=>{el('w-speed').value=v;update()};
          switchMode('points');
          setWeight(42);
          switchMode('stability');
          verify(settings.weights.speed===seasonData.defaults.weights.speed,'initial weights');
          const row=el('body').rows[0];
          verify(el('head').querySelector('.skiBand').colSpan===2,'ski');
          verify(el('head').querySelector('.shootBand').colSpan===4,'shooting');
          verify(row.querySelectorAll('.skillValue').length===6,'skills');
          verify(row.querySelectorAll('.stableCell').length===6,'stability');
          const initial=selection();
          verify(initial.profiles.every((p,i)=>[...attributes,'overall'].every(
            k=>p.fromAdjusted[k]===shown[i].fromAdjusted[k])),'season parity');
          setWeight(17);
          el('method').value='none';
          document.querySelector('[data-timing="range"]').click();
          const custom=selection();
          verify(custom.settings.weights.speed===17&&custom.profiles.every((p,i)=>
            p.fromAdjusted.overall===scores.get(shown[i]).overall &&
            p.displayedStability.speed===stableScore(shown[i],'speed')),'export');
          switchMode('points');
          verify(settings.weights.speed===42&&data.timing==='shooting','third tab');
          switchMode('stability');
          verify(settings.weights.speed===17&&settings.level.method==='none'&&data.timing==='range','fourth tab');
          document.title='PASS';
        }catch(e){document.title='FAIL '+e.message}
        document.body.textContent=document.title;
        </script>
        """
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            page=root/"test.html"
            page.write_text(report.replace("</html>",check+"</html>"),encoding="utf8")
            result=subprocess.run([os.environ["BIATHLON_CHROME"],"--headless","--disable-extensions",
                "--disable-background-networking","--no-first-run","--user-data-dir="+str(root/"profile"),
                "--dump-dom",page.as_uri()],capture_output=True,check=True,timeout=90)
            title=result.stdout.partition(b"<title>")[2].partition(b"</title>")[0]
            self.assertEqual(title,b"PASS")

    def test_all_profiles(self):
        season=model.compile_season()
        self.assertEqual(season,json.loads((model.ROOT/'ratings.json').read_text('utf8')))
        self.assertEqual(len(season['sources']),124)
        self.assertEqual(len({r['path'] for r in season['sources']}),124)
        olympics={i:r for i,r in enumerate(season['sources']) if r['olympic']}
        self.assertEqual(len(olympics),8)
        self.assertEqual(sum(s['finishers'] for s in olympics.values()),534)
        for src in olympics.values():
            self.assertEqual(src['cup'],'SWRL')
            self.assertIn('/SWRL/OG__/',src['resultUrl'])
            self.assertTrue(all(level is None or level['shift']==0 for level in src['level']))
        for view in ['ALL',*model.CUPS]:
            profiles=[p for p in season['profiles'] if p['view']==view]
            visits=[i for p in profiles for i,*_ in p['splits'] if i in olympics]
            self.assertEqual(len(visits),534 if view in ('ALL','SWRL') else 0)
            for p in profiles:
                self.assertEqual(len({s[0] for s in p['splits']}),p['n'])
        self.assertEqual(sum(p['n'] for p in season['profiles'] if p['view']=='ALL'),9983)
        self.assertEqual(season['timing'],'shooting')
        self.assertEqual(season['minFinishes'],3)
        self.assertEqual(season['stabilitySettings']['mode'],'smoothed')
        self.assertEqual(season['ageAsOf'],'2025-12-02')
        self.assertEqual(len(season['enduranceTrials']),1059)
        self.assertEqual(sum(t['n']==1 for t in season['enduranceTrials']),604)
        comparison=season['rangeComparison']
        self.assertEqual(comparison['timing'],'range')
        for x,y in zip(season['profiles'],comparison['profiles'],strict=True):
            for k in ('age','birthDate','ibuId','bioUrl'):
                self.assertEqual(x[k],y[k])
            if x['birthDate']:
                self.assertEqual(x['age'],bios.age_at(date.fromisoformat(x['birthDate']),
                                                     date.fromisoformat(season['ageAsOf'])))
            for k in ('ski','accuracy'):
                self.assertEqual(x['stability'][k],y['stability'][k])
            for k in ('speed','endurance','pronePct','standingPct'):
                self.assertEqual(x['stabilitySkills'][k],y['stabilitySkills'][k])
            self.assertEqual(x['eligible'],x['n']>=3)
            for key in ('name','nat','sex','view','eligible','metrics','overall','ph','sh','shots'):
                self.assertEqual(x[key],y[key])
            for key in ('speed','endurance','pronePct','standingPct'):
                self.assertEqual(x['fromAdjusted'][key],y['fromAdjusted'][key])
            for p,timing in [(x,'shooting'),(y,'range')]:
                for k,m in p['stabilitySkills'].items():
                    n=p['shots'] if k.endswith('Pct') else p['gapCounts'][k]
                    self.assertEqual(m['size'],n)
                    if k in ('speed','endurance'):
                        self.assertEqual(m['raw']['n'],n)
                    if k in ('prone','standing'):
                        pos='P' if k=='prone' else 'S'
                        samples=[v/10 for i,_,*b in p['splits']
                                 for st,v in zip(season['sources'][i]['stance'],b)
                                 if v is not None and st==pos]
                        if samples:
                            self.assertAlmostEqual(m['mean'],sum(samples)/len(samples))
                    ski=k in ('speed','endurance')
                    valid=p['eligible'] and m['n']>=(2 if ski else 3) and m['value'] is not None
                    self.assertEqual(m['smoothed'] is not None,p['eligible'])
                    self.assertEqual(m['absolute'] is not None,valid)
                    self.assertEqual(m['source']=='measured',valid)
                    cfg=stable.STABILITY_DEFAULTS[k]
                    if valid:
                        c=cfg['c']*(4 if ski and n==2 else 1)
                        self.assertAlmostEqual(m['weight'],n/(n+c))
                        self.assertTrue(min(cfg['base'],m['absolute'])<=m['smoothed']
                                        <=max(cfg['base'],m['absolute']))
                    elif p['eligible']:
                        self.assertIsNone(m['weight'])
                        if m['source']=='paired':
                            src=p['stabilitySkills'][m['pairedFrom']]
                            self.assertEqual(src['source'],'measured')
                            self.assertEqual(m['smoothed'],(cfg['base']+src['smoothed']+1)//2)
                        else:
                            self.assertEqual((m['source'],m['smoothed']),('base',cfg['base']))
                stability=p['stability']
                self.assertEqual(stability['accuracy']['n']*5,2*p['shots'])
                self.assertEqual(stability['ski']['n'],p['gapCounts']['speed']+p['gapCounts']['endurance'])
                self.assertEqual(stability['tempo']['n'],p['gapCounts']['prone']+p['gapCounts']['standing'])
                for m in stability.values():
                    if m['score'] is not None:
                        self.assertTrue(p['eligible'] and 1<=m['score']<=100 and m['df']>=2)
                for k in ('speed','endurance','pronePct','standingPct'):
                    self.assertEqual(p['beforeExclusions'][k],p['fromAdjusted'][k])
                for flag in p['reviews']:
                    record=next(item for item in p['splits'] if item[0]==flag['race'])
                    self.assertEqual(record[1+flag['bout']],None if timing in flag['excludedFrom']
                                     else flag['shootingTenths'])
                for key,pos in [('prone','P'),('standing','S')]:
                    used=[(i,j) for i,_,*values in p['splits'] for j,v in enumerate(values)
                          if v is not None and season['sources'][i]['stance'][j]==pos]
                    self.assertEqual(p['gapCounts'][key],len(used))
                    if timing=='range':
                        self.assertEqual(p['metrics'][key]['n'],len(used))
        for sex in 'MW':
            rows=[r for r in season['profiles'] if r['sex']==sex]
            for cup in ['ALL',*model.CUPS]:
                athletes=[x for x in rows if x['view']==cup]
                for stat in model.STATS:
                    scores=[x['metrics'][stat]['score'] for x in athletes
                            if x['eligible'] and x['metrics'][stat]['n']]
                    self.assertTrue(1<=min(scores)<=max(scores)==100)
            for x in rows:
                for dst,src in x['copiedFrom'].items():
                    self.assertTrue(x['eligible'])
                    self.assertIsNone(x['gaps'][dst])
                    self.assertEqual(x['gapCounts'][dst],0)
                    self.assertGreater(x['gapCounts'][src],0)
                    for field in ('fromGaps','fromAdjusted'):
                        self.assertEqual(x[field][dst],x[field][src])
                    self.assertIsNotNone(x['overall'])
                if x['view']=='SWRL':
                    self.assertEqual(x['gaps'],x['adjustedGaps'])
                    self.assertEqual(x['fromGaps'],x['fromAdjusted'])
                for k in ['pronePct','standingPct']:
                    self.assertEqual(x['fromGaps'][k],x['fromAdjusted'][k])
                for k in model.STATS:
                    self.assertEqual(x['gaps'][k] is None,x['adjustedGaps'][k] is None)
                    score=x['fromAdjusted'][k]
                    if score is not None:
                        self.assertTrue(1<=score<=100)
                        ref=x['copiedFrom'].get(k,k)
                        self.assertEqual(score==100,x['adjustedGaps'][ref]<=0)
                for key,gap in x['gaps'].items():
                    self.assertEqual(gap is None,x['gapCounts'][key]==0)
                    if gap is not None:
                        self.assertGreaterEqual(gap,0)
                        if x['eligible']:
                            score=x['fromGaps'][key]
                            self.assertTrue(1<=score<=100)
                            self.assertEqual(score==100,gap==0)
                self.assertEqual(x['overall'] is None,x['fromGaps']['overall'] is None)
                for key,hits in [('pronePct','ph'),('standingPct','sh')]:
                    self.assertTrue(0<=x[hits]<=x['shots'])
                    self.assertTrue(math.isclose(x[key],100*x[hits]/x['shots']))
                if x['view']=='ALL':
                    parts=[r for r in rows if r['name']==x['name'] and r['nat']==x['nat']
                           and r['view']!='ALL']
                    for k in ('n','ph','sh','shots'):
                        self.assertEqual(x[k],sum(r[k] for r in parts))
                    self.assertEqual(x['eligible'],sum(r['n'] for r in parts)>=3)
                    for k,gap in x['gaps'].items():
                        if gap is not None:
                            weighted=sum(p['gapCounts'][k]*(p['gaps'][k] or 0) for p in parts)
                            self.assertAlmostEqual(gap,weighted/x['gapCounts'][k])
                            adjusted=sum(p['gapCounts'][k]*(p['adjustedGaps'][k] or 0) for p in parts)
                            self.assertAlmostEqual(x['adjustedGaps'][k],adjusted/x['gapCounts'][k])


if __name__=='__main__':
    unittest.main()
