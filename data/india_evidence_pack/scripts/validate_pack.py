#!/usr/bin/env python3
"""Basic structural validation for the static SupplyBeacon India evidence pack."""
from pathlib import Path
import csv, sys
ROOT=Path(__file__).resolve().parents[1]
checks={'india_ports.csv':86,'india_emc_2_0_projects.csv':13,'india_semiconductor_projects_ism.csv':12,
        'india_electronics_sez_approvals.csv':5,'sachet_state_ut_feed_regions.csv':36}
failed=False
for name, expected in checks.items():
 p=ROOT/'data'/name
 with p.open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
 ok=len(rows)==expected
 print(('OK  ' if ok else 'FAIL')+f' {name}: {len(rows)} rows (expected {expected})')
 failed |= not ok
# No coordinates are allowed to be silently fabricated in this pack.
with (ROOT/'data'/'india_ports.csv').open(encoding='utf-8-sig',newline='') as f:
 for row in csv.DictReader(f):
  if row['latitude'] or row['longitude']:
   print('FAIL unexpected port coordinates:',row['record_id']); failed=True
sys.exit(1 if failed else 0)
