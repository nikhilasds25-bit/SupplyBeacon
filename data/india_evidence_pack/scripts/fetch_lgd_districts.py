#!/usr/bin/env python3
"""Best-effort LGD directory downloader; route contract is NOT verified here.

The URL patterns below (stateList and districtList?stateCode=...) were observed
in a community-maintained client, not confirmed in this curation run as a stable
public LGD API contract. Treat this script as an experimental convenience only.
The official LGD portal/OGD resource remains authoritative. It saves raw JSON
for inspection and writes normalized CSV only if expected codes and names can
be identified. It does not invent missing codes. This script has NOT been run
against the live portal in this session.

Usage:
  py -3.13 -m pip install requests
  py -3.13 scripts/fetch_lgd_districts.py --out data/lgd_current
"""
from __future__ import annotations
import argparse, csv, json, sys, time
from datetime import datetime, timezone
from pathlib import Path
import requests

BASE = 'https://lgdirectory.gov.in/webservices/lgdws/'
HEADERS = {'User-Agent': 'SupplyBeaconEvidenceCurator/1.0 (LGD directory sync; manual user-initiated run)'}
FIELD_ALIASES = {
 'state_code': {'statecode','state_code'},
 'state_name': {'statenameenglish','statename','state_name','statenameeng'},
 'district_code': {'districtcode','district_code'},
 'district_name': {'districtnameenglish','districtname','district_name','districtnameeng'},
}

def norm(k: object) -> str:
 return ''.join(ch.lower() for ch in str(k) if ch.isalnum() or ch == '_')

def fetch_json(session: requests.Session, url: str):
 r = session.get(url, headers=HEADERS, timeout=45)
 r.raise_for_status()
 try: return r.json()
 except ValueError as e: raise RuntimeError(f'Expected JSON from {url}; got content-type={r.headers.get("content-type")}: {r.text[:300]}') from e

def records_from(obj):
 if isinstance(obj, list):
  if all(isinstance(x, dict) for x in obj): return obj
  for x in obj:
   found = records_from(x)
   if found: return found
 elif isinstance(obj, dict):
  # Prefer known collection wrappers; fall back to first nested list of dictionaries.
  for key in ('data','result','results','records','rows','stateList','districtList','response'):
   if key in obj:
    found = records_from(obj[key])
    if found: return found
  for value in obj.values():
   if isinstance(value, (list,dict)):
    found = records_from(value)
    if found: return found
 return []

def get_field(row, logical):
 aliases = FIELD_ALIASES[logical]
 for key, value in row.items():
  if norm(key) in aliases and value not in (None, ''): return str(value).strip()
 return ''

def main():
 ap=argparse.ArgumentParser()
 ap.add_argument('--out', default='data/lgd_current')
 ap.add_argument('--sleep', type=float, default=0.15, help='Pause between district requests (seconds)')
 args=ap.parse_args(); out=Path(args.out); out.mkdir(parents=True, exist_ok=True)
 session=requests.Session()
 states_payload=fetch_json(session, BASE+'stateList')
 (out/'lgd_states_raw.json').write_text(json.dumps(states_payload,ensure_ascii=False,indent=2),encoding='utf-8')
 states=records_from(states_payload)
 state_rows=[]
 for row in states:
  code=get_field(row,'state_code'); name=get_field(row,'state_name')
  if code and name: state_rows.append({'state_code':code,'state_name':name})
 if not state_rows:
  raise RuntimeError('Could not parse stateList. Raw JSON saved to lgd_states_raw.json. Inspect response keys and update FIELD_ALIASES.')
 districts_raw=[]; district_rows=[]
 for state in state_rows:
  payload=fetch_json(session, BASE+f"districtList?stateCode={state['state_code']}")
  districts_raw.append({'requested_state':state,'payload':payload})
  rows=records_from(payload)
  for row in rows:
   code=get_field(row,'district_code'); name=get_field(row,'district_name')
   row_state_code=get_field(row,'state_code') or state['state_code']
   row_state_name=get_field(row,'state_name') or state['state_name']
   if code and name:
    district_rows.append({'state_code':row_state_code,'state_name':row_state_name,'district_code':code,'district_name':name,
      'source_url':BASE+f"districtList?stateCode={state['state_code']}",
      'retrieved_at_utc':datetime.now(timezone.utc).isoformat()})
  time.sleep(max(0,args.sleep))
 (out/'lgd_districts_raw.json').write_text(json.dumps(districts_raw,ensure_ascii=False,indent=2),encoding='utf-8')
 if not district_rows:
  raise RuntimeError('No district rows parsed. Raw JSON saved to lgd_districts_raw.json. Inspect response keys and update FIELD_ALIASES.')
 # de-duplicate only exact same code, preserving conflicting names for manual review.
 unique={}
 for row in district_rows:
  unique[(row['state_code'],row['district_code'])]=row
 final=sorted(unique.values(),key=lambda x:(x['state_name'],x['district_name'],x['district_code']))
 with (out/'india_lgd_districts_current.csv').open('w',newline='',encoding='utf-8-sig') as f:
  w=csv.DictWriter(f,fieldnames=list(final[0])); w.writeheader(); w.writerows(final)
 with (out/'india_lgd_states_current.csv').open('w',newline='',encoding='utf-8-sig') as f:
  w=csv.DictWriter(f,fieldnames=['state_code','state_name']); w.writeheader(); w.writerows(state_rows)
 print(f'Wrote {len(state_rows)} states/UT records and {len(final)} district records to {out.resolve()}')
 print('Review any LGD name changes before joining to project-site/port records.')

if __name__=='__main__':
 try: main()
 except Exception as exc:
  print(f'ERROR: {exc}',file=sys.stderr); sys.exit(1)
