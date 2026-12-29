"""Synthetic checks, plus optional full checks against locally cached IBU reports."""
import json
import math
import unittest
from unittest.mock import patch
import ratings_2526 as model


class ProfileTest(unittest.TestCase):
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
    def test_all_profiles(self):
        season=model.compile_season()
        self.assertEqual(season,json.loads((model.ROOT/'ratings.json').read_text('utf8')))
        self.assertEqual(len({r['path'] for r in season['sources']}),116)
        self.assertEqual(season['timing'],'shooting')
        self.assertEqual(season['minFinishes'],3)
        comparison=season['rangeComparison']
        self.assertEqual(comparison['timing'],'range')
        for x,y in zip(season['profiles'],comparison['profiles'],strict=True):
            self.assertEqual(x['eligible'],x['n']>=3)
            for key in ('name','nat','sex','view','eligible','metrics','overall','ph','sh','shots'):
                self.assertEqual(x[key],y[key])
            for key in ('speed','endurance','pronePct','standingPct'):
                self.assertEqual(x['fromAdjusted'][key],y['fromAdjusted'][key])
            for p,timing in [(x,'shooting'),(y,'range')]:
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
