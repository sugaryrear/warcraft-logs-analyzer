import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import hpal_extractor as h

class Tests(unittest.TestCase):
    def test_urls(self):
        url='https://fresh.warcraftlogs.com/reports/RwbGzjMhNmp3tXAn?fight=48&type=healing&source=19'
        self.assertEqual(h.parse_url(url),('fresh.warcraftlogs.com','RwbGzjMhNmp3tXAn',48,19))
        self.assertEqual(h.parse_url(url.split('?')[0]+'#fight=48&source=19')[2:],(48,19))
        with self.assertRaises(ValueError): h.parse_url('https://fresh.warcraftlogs.com.evil.com/reports/abc')
    def test_pagination(self):
        c=h.Client('fake','fake'); f={'id':48,'startTime':1000,'endTime':3000}
        with patch.object(c,'report',side_effect=[{'events':{'data':[{'timestamp':1100}],'nextPageTimestamp':2000}},{'events':{'data':[{'timestamp':2000}],'nextPageTimestamp':None}}]) as mocked:
            self.assertEqual(len(c.events('fresh.warcraftlogs.com','abc',f)),2)
            self.assertEqual(mocked.call_args.args[-1]['s'],2000)
    def test_full_mock(self):
        f={'id':48,'name':'Synthetic boss','encounterID':1,'startTime':1000,'endTime':61000,'kill':True,'friendlyPlayers':[19,20]}
        gear=[{'id':0} for _ in range(19)]; gear[0]={'id':123,'gems':[{'id':32204},{'id':32195}]}; gear[12]={'id':456,'name':'Test trinket'}
        ci={'type':'combatantinfo','sourceID':19,'gear':gear}
        ev=[{'type':'cast','timestamp':3000,'sourceID':19,'targetID':20,'abilityGameID':27136,'sourceResources':{'type':0,'amount':9000,'max':10000}}, {'type':'heal','timestamp':3001,'sourceID':19,'targetID':20,'abilityGameID':27136,'amount':5000,'overheal':1000,'hitType':2}]
        class Fake:
            def report(self,host,code,fields,*args):
                if fields.startswith('playerDetails'): return {'playerDetails':{'data':{'playerDetails':{'healers':[{'id':19,'combatantInfo':ci}], 'tanks':[{'id':20}]}}}}
                return {'title':'Synthetic test','startTime':0,'endTime':61000,'fights':[f],'masterData':{'actors':[{'id':19,'name':'TestPaladin','type':'Player','subType':'Paladin'},{'id':20,'name':'TestTank','type':'Player','subType':'Warrior'}],'abilities':[{'gameID':27136,'name':'Holy Light'}]}}
            def events(self,host,code,fight,kind='All',source=None,target=None,resources=False):
                return [ci] if kind=='CombatantInfo' else ev if source==19 else []
            def item_names(self,host,ids,warnings): return h.KNOWN_GEMS
        with patch('builtins.input',return_value='1'):
            p=h.extract(Fake(),'https://fresh.warcraftlogs.com/reports/test?fight=48&source=19')
        r=p['records'][0]; self.assertEqual(r['analysis']['hps'],83.33); self.assertEqual(r['gem_categories'],{'intellect':1,'healing':1}); self.assertEqual(h.flat_row(p,r)['HL11'],1)
        with tempfile.TemporaryDirectory() as t,patch.object(h,'OUT',Path(t)):
            folder=h.export(p); self.assertTrue((folder/'UPLOAD_TO_CHATGPT.json').exists()); self.assertTrue((Path(t)/'ALL_REPORTS.csv').exists())
            h.export(p); self.assertEqual(len((Path(t)/'ALL_REPORTS.csv').read_text().splitlines()),2)
if __name__=='__main__': unittest.main()
