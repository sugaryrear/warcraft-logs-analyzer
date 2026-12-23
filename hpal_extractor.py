#!/usr/bin/env python3
"""Warcraft Logs TBC Holy Paladin extractor. Python 3.10+, standard library only."""
import base64
import csv
import datetime as dt
import getpass
import json
import os
from pathlib import Path
import re
import sys
import time
from collections import Counter, defaultdict
from urllib.parse import urlsplit, parse_qs, urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'exports'
HOSTS = {'fresh.warcraftlogs.com', 'classic.warcraftlogs.com', 'www.warcraftlogs.com', 'warcraftlogs.com', 'vanilla.warcraftlogs.com', 'sod.warcraftlogs.com'}
RANKS = {635:'HL1',639:'HL2',647:'HL3',1026:'HL4',1042:'HL5',3472:'HL6',10328:'HL7',10329:'HL8',25292:'HL9',27135:'HL10',27136:'HL11',19750:'FoL1',19939:'FoL2',19940:'FoL3',19941:'FoL4',19942:'FoL5',19943:'FoL6',27137:'FoL7'}
KNOWN_GEMS = {32204:'Brilliant Lionseye',32195:'Teardrop Crimson Spinel',32219:'Luminous Pyrestone',32216:'Royal Shadowsong Amethyst',24047:'Brilliant Dawnstone',24029:'Teardrop Living Ruby',24060:'Luminous Noble Topaz',24057:'Royal Nightseye'}
SLOTS = ['Head','Neck','Shoulder','Shirt','Chest','Waist','Legs','Feet','Wrist','Hands','Ring 1','Ring 2','Trinket 1','Trinket 2','Back','Main hand','Off hand','Relic / ranged','Tabard']

class APIError(Exception): pass

def as_id(value):
    try: return int(value)
    except (ValueError, TypeError): return None

def parse_url(text):
    text = text.strip().strip('"\'<>').replace('\\&','&').replace('&amp;','&')
    if '://' not in text: text = 'https://' + text
    u = urlsplit(text)
    if u.scheme != 'https' or u.hostname not in HOSTS or u.username or u.password or u.port not in (None,443):
        raise ValueError('Paste a valid HTTPS Warcraft Logs report URL (Fresh or Classic).')
    m = re.fullmatch(r'/reports/([A-Za-z0-9]+)/?', u.path)
    if not m: raise ValueError('Use a /reports/ URL, not a character profile.')
    q = parse_qs(u.query)
    q.update(parse_qs(u.fragment.lstrip('?')))
    return u.hostname, m.group(1), as_id(q.get('fight',[None])[0]), as_id(q.get('source',[None])[0])

def request_json(url, data, headers):
    for attempt in range(4):
        try:
            with urlopen(Request(url, data=data, headers=headers, method='POST'), timeout=90) as r:
                return json.load(r)
        except HTTPError as e:
            body = e.read().decode('utf-8','replace')[:1000]
            if e.code in (429,500,502,503,504) and attempt < 3:
                delay = e.headers.get('Retry-After','')
                try: delay = min(60,max(1,int(delay)))
                except ValueError: delay = 2**attempt
                print(f'  HTTP {e.code}; retrying in {delay}s...', flush=True); time.sleep(delay); continue
            raise APIError(f'HTTP {e.code}: {body}') from None
        except (URLError, TimeoutError) as e:
            if attempt < 3: time.sleep(2**attempt); continue
            raise APIError(f'Network error: {e}') from None
        except ValueError as e: raise APIError(f'Invalid JSON from API: {e}') from None

class Client:
    def __init__(self, cid, secret):
        self.cid, self.secret = cid, secret
        self.token = None; self.expires = 0; self.items = {}
    def auth(self):
        basic = base64.b64encode(f'{self.cid}:{self.secret}'.encode()).decode()
        result = request_json('https://www.warcraftlogs.com/oauth/token', urlencode({'grant_type':'client_credentials'}).encode(), {'Authorization':'Basic '+basic,'Content-Type':'application/x-www-form-urlencoded','Accept':'application/json'})
        if not result.get('access_token'): raise APIError('No access token returned. Check client ID and secret.')
        self.token = result['access_token']; self.expires = time.monotonic()+int(result.get('expires_in',3600))-60
    def query(self, host, query, variables=None):
        if not self.token or time.monotonic() >= self.expires: self.auth()
        payload = json.dumps({'query':query,'variables':variables or {}}).encode()
        headers = {'Authorization':'Bearer '+self.token,'Content-Type':'application/json','Accept':'application/json'}
        try: obj = request_json('https://'+host+'/api/v2/client',payload,headers)
        except APIError as e:
            if not str(e).startswith('HTTP 401'): raise
            self.auth(); headers['Authorization']='Bearer '+self.token
            obj = request_json('https://'+host+'/api/v2/client',payload,headers)
        if obj.get('errors'): raise APIError('; '.join(x.get('message',str(x)) for x in obj['errors']))
        if not isinstance(obj.get('data'),dict): raise APIError('GraphQL returned no data.')
        return obj['data']
    def report(self, host, code, fields, variables='', values=None):
        v = {'code':code, **(values or {})}
        query = 'query($code:String!'+variables+'){reportData{report(code:$code){'+fields+'}}}'
        result = self.query(host, query, v).get('reportData') or {}
        if result.get('report') is None: raise APIError('Report unavailable. It may be private, deleted, or on a different Warcraft Logs domain.')
        return result['report']
    def events(self, host, code, fight, kind='All', source=None, target=None, resources=False):
        # Follow server-provided cursor exactly; never add 1 ms (can skip events).
        start, end = fight['startTime'], fight['endTime']
        cursor = start; rows=[]
        variables = ',$f:[Int],$s:Float,$e:Float'
        args = f'fightIDs:$f,startTime:$s,endTime:$e,dataType:{kind},limit:10000,includeResources:{str(resources).lower()}'
        if source is not None: args+=f',sourceID:{int(source)}'
        if target is not None: args+=f',targetID:{int(target)}'
        while True:
            r=self.report(host,code,'events('+args+'){data nextPageTimestamp}',variables,{'f':[fight['id']],'s':cursor,'e':end}).get('events')
            if r is None: raise APIError(f'{kind} events unavailable')
            page=r.get('data')
            if not isinstance(page,list): raise APIError(f'Unexpected {kind} event data shape')
            rows.extend(page)
            nxt=r.get('nextPageTimestamp')
            if nxt is None or nxt>end: return rows
            if nxt<=cursor: raise APIError(f'{kind} pagination stopped advancing; refusing to silently export incomplete data')
            cursor=nxt
    def item_names(self, host, ids, warnings):
        todo=sorted({x for x in ids if x and (host,x) not in self.items})
        for i in range(0,len(todo),25):
            batch=todo[i:i+25]
            try:
                fields=' '.join(f'i{x}:item(id:{x}){{name}}' for x in batch)
                result=self.query(host,'{gameData{'+fields+'}}').get('gameData') or {}
                for x in batch: self.items[host,x]=(result.get(f'i{x}') or {}).get('name') or KNOWN_GEMS.get(x)
            except APIError as e:
                warnings.append('Item name lookup failed; IDs preserved: '+str(e))
                for x in batch: self.items[host,x]=KNOWN_GEMS.get(x)
        return {x:self.items.get((host,x)) or KNOWN_GEMS.get(x) for x in ids if x}

def event_id(e): return as_id(e.get('abilityGameID',e.get('abilityID')))
def item_id(e): return as_id(e.get('id',e.get('itemID'))) if isinstance(e,dict) else as_id(e)
def walk(o):
    if isinstance(o,dict):
        yield o
        for v in o.values(): yield from walk(v)
    elif isinstance(o,list):
        for v in o: yield from walk(v)

def detail_players(details, role):
    out={}
    for node in walk(details):
        if isinstance(node.get(role),list):
            for p in node[role]:
                if isinstance(p,dict) and as_id(p.get('id')) is not None: out[as_id(p['id'])]=p
    return out

def gem_category(name):
    n=(name or '').lower()
    if 'diamond' in n: return 'meta'
    if 'luminous' in n: return 'healing_intellect'
    if 'royal' in n: return 'healing_mp5'
    if 'brilliant' in n: return 'intellect'
    if 'teardrop' in n: return 'healing'
    return 'other_or_unknown'

def gear_rows(gear,names):
    rows=[]
    for index,item in enumerate(gear or []):
        if not isinstance(item,dict) or not item_id(item): continue
        iid=item_id(item)
        slot=as_id(item.get('slot',index)); slot=index if slot is None else slot
        gems=[]
        for g in item.get('gems') or []:
            gid=item_id(g)
            if not gid: continue
            name=(g.get('name') if isinstance(g,dict) else None) or names.get(gid) or KNOWN_GEMS.get(gid)
            gems.append({'id':gid,'name':name,'category':gem_category(name),'raw':g,'url':f'https://www.wowhead.com/tbc/item={gid}'})
        rows.append({'slot':slot,'slot_name':SLOTS[slot] if 0<=slot<len(SLOTS) else str(slot),'id':iid,'name':item.get('name') or names.get(iid),'gems':gems,'raw':item,'url':f'https://www.wowhead.com/tbc/item={iid}'})
    return rows

def clock(ms):
    sign='-' if ms<0 else ''; sec=abs(ms)/1000
    return f'{sign}{int(sec//60):02d}:{sec%60:06.3f}'

def label(e,abilities):
    i=event_id(e); return RANKS.get(i,abilities.get(i) or ('Spell '+str(i) if i is not None else 'Unknown'))

def summarize(outgoing, incoming, fight, actor, abilities, actors):
    counts=Counter(); healing=defaultdict(lambda:{'effective':0,'overheal':0,'events':0,'crit_events':0,'hit_types':Counter()}); targets=Counter(); timeline=[]; mana=[]
    start=fight['startTime']; duration=(fight['endTime']-start)/1000
    for direction, events in [('out',outgoing),('in',incoming)]:
        for e in events:
            # Some API responses contain events for other actors despite filters.
            # Retain only events involving the requested actor.
            if direction=='out' and e.get('sourceID')!=actor: continue
            if direction=='in' and e.get('targetID')!=actor: continue
            t=e.get('type'); aid=event_id(e); name=label(e,abilities); ts=e.get('timestamp',start)-start
            if direction=='out' and e.get('sourceID')==actor and t=='cast': counts[(aid,name)]+=1
            if direction=='out' and e.get('sourceID')==actor and t=='heal':
                h=healing[(aid,name)]; amount=e.get('amount') or 0; over=e.get('overheal') or 0
                h['effective']+=amount; h['overheal']+=over; h['events']+=1
                h['crit_events']+=int(e.get('hitType')==2); h['hit_types'][str(e.get('hitType'))]+=1
                targets[actors.get(e.get('targetID'),str(e.get('targetID')))]+=amount
            if t in ('cast','begincast','heal','applybuff','removebuff','refreshbuff','applybuffstack','removebuffstack','energize','resourcechange','applydebuff','removedebuff','refreshdebuff','death','interrupt'):
                # Self-targeted events occur in both streams. Keep only one in timeline.
                if direction=='in' and e.get('sourceID')==actor: continue
                timeline.append({'ms':ts,'time':clock(ts),'direction':direction,'type':t,'spell_id':aid,'spell':name,'source':actors.get(e.get('sourceID'),e.get('sourceID')),'target':actors.get(e.get('targetID'),e.get('targetID')),'amount':e.get('amount'),'overheal':e.get('overheal'),'hitType':e.get('hitType')})
            for role in ('source','target'):
                if e.get(role+'ID')!=actor: continue
                r=e.get(role+'Resources')
                if isinstance(r,dict) and (r.get('type')==0 or r.get('powerType')==0):
                    mana.append({'ms':ts,'time':clock(ts),'current':r.get('amount',r.get('current')),'max':r.get('max'),'raw':r})
    timeline.sort(key=lambda x:x['ms']); mana.sort(key=lambda x:x['ms'])
    healrows=[]
    for (aid,name),h in healing.items():
        total=h['effective']+h['overheal']; h=dict(h); h['hit_types']=dict(h['hit_types'])
        healrows.append({'spell_id':aid,'spell':name,**h,'overheal_pct':round(100*h['overheal']/total,2) if total else None})
    total=sum(h['effective'] for h in healrows)
    castrows=[{'spell_id':aid,'spell':name,'casts':n,'casts_per_min':round(n*60/duration,2) if duration else None} for (aid,name),n in counts.most_common()]
    return {'duration_seconds':duration,'successful_casts':castrows,'healing_by_spell':sorted(healrows,key=lambda x:-x['effective']),'healing_by_target':dict(targets.most_common()),'effective_healing':total,'hps':round(total/duration,2) if duration else None,'mana_samples':mana,'timeline':timeline}

def choose(prompt, default=None):
    val=input(prompt).strip(); return val or default

def safe_call(warnings,label,fn,default):
    try: return fn()
    except APIError as e:
        msg=f'{label}: {e}'; warnings.append(msg); print('  WARNING: '+msg); return default

def extract(client,url):
    host,code,requested_fight,requested_source=parse_url(url)
    meta=client.report(host,code,'title startTime endTime fights {id name encounterID startTime endTime kill friendlyPlayers} masterData {actors {id name type subType} abilities {gameID name}}')
    master=meta['masterData']; actors={a['id']:a['name'] for a in master['actors']}; abilities={as_id(a['gameID']):a['name'] for a in master['abilities']}
    paladins={a['id']:a for a in master['actors'] if a.get('type','').lower()=='player' and 'paladin' in (a.get('subType') or '').lower()}
    fights=meta['fights'] or []
    if not fights: raise APIError('Report contains no fights.')
    if requested_source is not None: print(f"URL player: {actors.get(requested_source,requested_source)} (ID {requested_source})")
    print('\n1. Selected fight + player\n2. All boss kills + selected player\n3. Selected fight + all healer Paladins\n4. All boss kills + all healer Paladins')
    mode=choose('Mode [1]: ','1')
    if mode not in ('1','2','3','4'): raise ValueError('Choose mode 1-4.')
    if mode in ('1','3'):
        if requested_fight is None or not any(f['id']==requested_fight for f in fights):
            for f in fights: print(f"  {f['id']:>3} {f['name']} ({clock(f['endTime']-f['startTime'])})")
            requested_fight=as_id(choose('Fight ID: '))
        chosen=[f for f in fights if f['id']==requested_fight]
    else: chosen=[f for f in fights if f.get('encounterID',0)>0 and f.get('kill') is True]
    if not chosen: raise ValueError('No matching fights.')
    if mode in ('1','2') and requested_source is None:
        for i,a in paladins.items(): print(f'  {i}: {a["name"]}')
        requested_source=as_id(choose('Player ID: '))
    if mode in ('1','2') and requested_source not in actors: raise ValueError('Player ID is missing or invalid.')
    report_warnings=[]; records=[]
    print(f'\n{meta["title"]}: {len(chosen)} fight(s) selected.')
    for f in chosen:
        print(f'\nFight {f["id"]}: {f["name"]} ({clock(f["endTime"]-f["startTime"])})',flush=True)
        warnings=[]
        details=safe_call(warnings,'Player details',lambda:client.report(host,code,'playerDetails(fightIDs:$f,includeCombatantInfo:true)',',$f:[Int]',{'f':[f['id']]}).get('playerDetails'),None)
        healers=detail_players(details,'healers'); tanks=detail_players(details,'tanks')
        infos=safe_call(warnings,'Combatant info events',lambda:client.events(host,code,f,'CombatantInfo'),None)
        participants=set(f.get('friendlyPlayers') or [])
        if mode in ('1','2'):
            candidates=[requested_source] if not participants or requested_source in participants else []
        else:
            candidates=[i for i in paladins if not participants or i in participants]
            if healers: candidates=[i for i in candidates if i in healers]
            else:
                warnings.append('Healer roles unavailable; all participating Paladins included as candidates. Verify spec from raw data.')
        if not candidates: report_warnings.append(f'Fight {f["id"]}: no selected player/healer Paladin found. '+ '; '.join(warnings)); continue
        # Tank damage supports later comparisons of healing timing and incoming spikes.
        tank_damage={}
        if tanks and choose_tank_damage:
            for tid in tanks:
                tank_damage[str(tid)]=safe_call(warnings,f'Tank damage for {actors.get(tid,tid)}',lambda tid=tid:client.events(host,code,f,'DamageTaken',target=tid,resources=True),None)
        for aid in candidates:
            print(f'  Extracting {actors.get(aid,aid)} ...',flush=True)
            w=list(warnings)
            matching=[e for e in (infos or []) if e.get('sourceID')==aid or e.get('targetID')==aid]
            pd=next((x for x in walk(details) if as_id(x.get('id'))==aid and ('combatantInfo' in x or 'gear' in x)),None)
            ci=next((e for e in matching if e.get('gear')),None)
            if ci is None and pd:
                ci=pd.get('combatantInfo') or pd
            gear=ci.get('gear') if isinstance(ci,dict) else None
            if not gear: w.append('Gear snapshot missing; do not infer gems or trinkets from this fight.')
            ids=set()
            for it in gear or []:
                if isinstance(it,dict):
                    ids.add(item_id(it)); ids.update(item_id(g) for g in it.get('gems') or [])
            names=client.item_names(host,ids,w)
            gr=gear_rows(gear,names)
            gc=Counter(g['category'] for it in gr for g in it['gems']); gn=Counter((g['name'] or f'ID {g["id"]}') for it in gr for g in it['gems'])
            outgoing=safe_call(w,'Outgoing events',lambda:client.events(host,code,f,source=aid,resources=True),None)
            incoming=safe_call(w,'Incoming events',lambda:client.events(host,code,f,target=aid,resources=True),None)
            # A separate Resources stream captures mana gains that might not be in All.
            resources=safe_call(w,'Resource events targeting player',lambda:client.events(host,code,f,'Resources',target=aid,resources=True),None)
            stats=summarize(outgoing or [],incoming or [],f,aid,abilities,actors)
            if outgoing is None: stats.update({'effective_healing':None,'hps':None,'successful_casts':None,'healing_by_spell':None,'healing_by_target':None})
            if not stats['mana_samples']: w.append('No explicit mana snapshots decoded; raw events retained. Do not treat absent mana as zero.')
            if not outgoing: w.append('No outgoing events returned; check fight/player selection.')
            if not gr: w.append('No normalized equipment rows; raw combatant info retained.')
            if mode in ('3','4') and not healers: role='unverified Paladin candidate'
            else: role='healer' if aid in healers else 'selected player (role not verified)'
            rec={'player':actors.get(aid,str(aid)),'actor_id':aid,'role':role,'fight':f,'url':f'https://{host}/reports/{code}?fight={f["id"]}&type=healing&source={aid}','gear':gr,'gem_categories':dict(gc) if gr else None,'gem_counts':dict(gn) if gr else None,'combatant_info':matching,'player_details':pd or healers.get(aid),'outgoing_events':outgoing,'incoming_events':incoming,'resource_events':resources,'tank_damage_events':tank_damage,'analysis':stats,'warnings':w}
            records.append(rec)
            print(f"    HPS: {stats['hps']} | healing casts: {sum(x['casts'] for x in stats['successful_casts'] or [] if x['spell_id'] in RANKS)} | gems: {dict(gn) if gr else 'unavailable'}")
    if not records: raise APIError('No player-fight records extracted. '+ '; '.join(report_warnings))
    packet={'schema_version':1,'exported_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'host':host,'report_code':code,'report_title':meta['title'],'report_start_time':meta['startTime'],'input_url':url,'actor_names':actors,'ability_names':abilities,'records':records,'warnings':report_warnings,'limitations':['TBC spell ranks are mapped by known IDs only. Unknown IDs retained.','Gem categories use common TBC gem name prefixes, not full stat tooltips.','Mana samples are event-based and may not include exact pull/end mana.','Effective healing/crit counts are derived from returned heal events; API website totals can differ.','Gear reflects reported snapshots, not necessarily swaps mid-fight.','Unlogged canceled casts cannot be recovered.']}
    return packet

choose_tank_damage=False

def flat_row(packet,r):
    a=r['analysis']; f=r['fight']; casts={x['spell']:x['casts'] for x in a['successful_casts'] or [] if x['spell_id'] in RANKS}; gems=r['gem_categories'] or {}; gear={g['slot']:g for g in r['gear']}
    def item(slot):
        g=gear.get(slot); return (g.get('name') or 'ID '+str(g['id'])) if g else None
    mana=[x for x in a['mana_samples'] if x.get('current') is not None]
    return {'host':packet['host'],'report_code':packet['report_code'],'fight_id':f['id'],'actor_id':r['actor_id'],'player':r['player'],'role':r['role'],'boss':f['name'],'kill':f.get('kill'),'duration_seconds':a['duration_seconds'],'hps':a['hps'],'effective_healing':a['effective_healing'],'trinket_1':item(12),'trinket_2':item(13),'libram':item(17),'gem_intellect':gems.get('intellect',0) if r['gem_categories'] is not None else None,'gem_healing':gems.get('healing',0) if r['gem_categories'] is not None else None,'gem_hybrid_intellect':gems.get('healing_intellect',0) if r['gem_categories'] is not None else None,'gem_hybrid_mp5':gems.get('healing_mp5',0) if r['gem_categories'] is not None else None,'gem_other_unknown':gems.get('other_or_unknown',0) if r['gem_categories'] is not None else None,'gem_counts':json.dumps(r['gem_counts'],ensure_ascii=False),**{rank:casts.get(rank,0) if a['successful_casts'] is not None else None for rank in RANKS.values()},'mana_first_observed':mana[0]['current'] if mana else None,'mana_last_observed':mana[-1]['current'] if mana else None,'mana_first_time':mana[0]['time'] if mana else None,'mana_last_time':mana[-1]['time'] if mana else None,'warnings':' | '.join(r['warnings']),'url':r['url']}

def write_csv(path,rows):
    if not rows: return
    keys=list(dict.fromkeys(k for r in rows for k in r))
    with path.open('w',encoding='utf-8-sig',newline='') as fp:
        w=csv.DictWriter(fp,fieldnames=keys); w.writeheader(); w.writerows(rows)

def export(packet):
    OUT.mkdir(exist_ok=True)
    stamp=dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    folder=OUT/f'{packet["report_code"]}_{stamp}'; folder.mkdir()
    raw=folder/'UPLOAD_TO_CHATGPT.json'
    raw.write_text(json.dumps(packet,ensure_ascii=False,indent=2),encoding='utf-8')
    rows=[flat_row(packet,r) for r in packet['records']]
    write_csv(folder/'comparison.csv',rows)
    master=OUT/'ALL_REPORTS.csv'; old=[]
    if master.exists():
        with master.open(encoding='utf-8-sig',newline='') as fp: old=list(csv.DictReader(fp))
    key=lambda r:tuple(str(r[k]) for k in ('host','report_code','fight_id','actor_id'))
    merged={key(r):r for r in old}; merged.update({key(r):r for r in rows}); write_csv(master,list(merged.values()))
    lines=[packet['report_title'],f"Report: {packet['report_code']}",f"Player/fight records: {len(rows)}",'']
    for r,row in zip(packet['records'],rows):
        lines.extend([f"{r['player']} | {row['boss']} | {row['duration_seconds']}s | HPS {row['hps']}",f"Trinkets: {row['trinket_1']} / {row['trinket_2']} | Libram: {row['libram']}",f"Gems: {row['gem_counts']}", 'Casts: '+', '.join(f"{x['spell']} ({x['spell_id']}): {x['casts']}" for x in r['analysis']['successful_casts'] or []), 'Warnings: '+(row['warnings'] or 'None'), ''])
        safe=re.sub(r'[^A-Za-z0-9_-]','_',r['player']); prefix=f"fight{row['fight_id']}_{row['actor_id']}_{safe}"
        write_csv(folder/(prefix+'_timeline.csv'),r['analysis']['timeline']); write_csv(folder/(prefix+'_mana.csv'),[{k:v for k,v in x.items() if k!='raw'} for x in r['analysis']['mana_samples']]); write_csv(folder/(prefix+'_healing.csv'),r['analysis']['healing_by_spell'] or [])
    (folder/'summary.txt').write_text('\n'.join(lines),encoding='utf-8')
    print(f'\nSaved {len(rows)} record(s).\nUpload this file to ChatGPT:\n{raw}\n\nCross-report comparison:\n{master}\n')
    return folder

def main():
    global choose_tank_damage
    print('='*54+'\nHOLY PALADIN LOG EXTRACTOR | TBC / Classic Fresh\n'+'='*54)
    print('API credentials: https://www.warcraftlogs.com/api/clients/\nCredentials are not saved or exported. Public reports only.\n')
    cid=os.environ.get('WCL_CLIENT_ID') or input('Client ID: ').strip()
    secret=os.environ.get('WCL_CLIENT_SECRET') or getpass.getpass('Client secret (hidden): ').strip()
    if not cid or not secret: print('Both credentials are required.'); return 1
    client=Client(cid,secret)
    try: client.auth()
    except APIError as e: print('Authentication failed:',e); return 1
    print('Authenticated. Paste report links one at a time. Enter q to quit.')
    while True:
        url=input('\nReport URL: ').strip()
        if url.lower() in ('q','quit','exit'): return 0
        if not url: continue
        choose_tank_damage=choose('Also fetch tank damage events for timing analysis? [y/N]: ','n').lower() in ('y','yes')
        try: export(extract(client,url))
        except (APIError,ValueError,OSError,KeyError,TypeError) as e: print('Extraction failed:',e,'\nTry another report or send the error to ChatGPT (no credentials).')
        except KeyboardInterrupt: print('\nExtraction canceled; returning to URL prompt.')

if __name__=='__main__':
    try: sys.exit(main())
    except (KeyboardInterrupt,EOFError): print('\nExiting.')
