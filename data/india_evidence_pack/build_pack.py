from pathlib import Path
import sys
import csv, json, zipfile, hashlib
from datetime import date

ROOT = Path(__file__).parent
DATA = ROOT / 'data'
SCRIPTS = ROOT / 'scripts'
DOCS = ROOT / 'docs'
TODAY = '2026-12-06'

SOURCES = {
    'LGD_CATALOG': 'https://data.gov.in/catalog/local-government-directory-lgd',
    'LGD_DISTRICTS': 'https://data.gov.in/resource/local-government-directory-lgd-districts',
    'LGD_OFFICIAL': 'https://lgdirectory.gov.in/',
    'LGD_MINISTRY': 'https://panchayat.gov.in/lgd/',
    'LGD_COMMUNITY_ARCHIVE': 'https://ramseraph.github.io/opendata/lgd/archives/',
    'LGD_COMMUNITY_CLIENT': 'https://github.com/bippisb/Map2LGD',
    'PORTS_WING': 'https://shipmin.gov.in/division/ports-wing',
    'PORTS_OWNERSHIP_2026': 'https://www.pib.gov.in/PressReleasePage.aspx?PRID=2286968&lang=1&reg=3',
    'PORTS_OTMP_2026': 'https://www.pib.gov.in/PressReleasePage.aspx?PRID=2227670&lang=1&reg=3',
    'EMC_2025': 'https://www.pib.gov.in/PressReleasePage.aspx?PRID=2205046&lang=2&reg=3',
    'SEMICON_2025': 'https://www.pib.gov.in/FactsheetDetails.aspx?Id=149242&lang=1&reg=6',
    'SEMICON_2026': 'https://www.pib.gov.in/PressReleasePage.aspx?PRID=2258119&lang=1&reg=1',
    'SEZ_2026': 'https://www.pib.gov.in/PressReleasePage.aspx?PRID=2252649&lang=1&reg=1',
    'IMD_API': 'https://api.imd.gov.in/public/api_reference.html',
    'IMD_PORTWARNING': 'https://api.imd.gov.in/api/v1/portwarning',
    'IMD_DISTRICTWARNING': 'https://api.imd.gov.in/api/v1/districtwarning',
    'IMD_SUBDIVWARNING': 'https://api.imd.gov.in/api/v1/subdivisionwarning',
    'IMD_BASINQPF': 'https://api.imd.gov.in/api/v1/basinqpf',
    'IMD_SEABULLETIN': 'https://api.imd.gov.in/api/v1/seabulletin',
    'IMD_COASTAL': 'https://api.imd.gov.in/api/v1/coastalbulletin',
    'IMD_DISTRAIN': 'https://api.imd.gov.in/api/v1/state_district_rainfall_forecast',
    'IMD_CYCLONE_TRACK': 'https://api.imd.gov.in/api/v1/cyclone_track',
    'IMD_CYCLONE_WIND': 'https://api.imd.gov.in/api/v1/cyclone_wind',
    'SACHET': 'https://sachet.ndma.gov.in/CapFeed',
    'SACHET_HOME': 'https://sachet.ndma.gov.in/',
    'CWC_FFS': 'https://ffs.india-water.gov.in/',
    'CWC_AFF': 'https://aff.india-water.gov.in/',
    'INCOIS_TEWS': 'https://tsunami.incois.gov.in/TEWS/',
    'INCOIS_SAMUDRA': 'https://incois.gov.in/site/SAMUDRA/index.html',
}

def write_csv(name, rows, fields=None):
    path = DATA / name
    if fields is None:
        fields = list(rows[0].keys()) if rows else []
    with path.open('w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        for row in rows:
            w.writerow(row)
    return path

# 12 operational major ports listed in PIB's 13-Feb-2026 annexure and July-2026 ownership statement.
major = [
 ('Syama Prasad Mookerjee Port Authority','West Bengal'),
 ('Paradip Port Authority','Odisha'),
 ('Visakhapatnam Port Authority','Andhra Pradesh'),
 ('Chennai Port Authority','Tamil Nadu'),
 ('Kamarajar Port Limited','Tamil Nadu'),
 ('V.O. Chidambaranar Port Authority','Tamil Nadu'),
 ('Cochin Port Authority','Kerala'),
 ('New Mangalore Port Authority','Karnataka'),
 ('Mormugao Port Authority','Goa'),
 ('Mumbai Port Authority','Maharashtra'),
 ('Jawaharlal Nehru Port Authority','Maharashtra'),
 ('Deendayal Port Authority','Gujarat'),
]
ports=[]
for i,(name,state) in enumerate(major,1):
    ports.append({
      'record_id': f'IN-PORT-MAJOR-{i:02d}', 'port_name_source_exact': name,
      'port_class': 'MAJOR_PORT', 'status_as_of_source': 'OPERATIONAL_MAJOR_PORT',
      'state_or_ut': state, 'district_name': '', 'locality_text': '',
      'location_resolution': 'STATE_ONLY_FROM_OFFICIAL_ANNEXURE',
      'latitude': '', 'longitude': '', 'cargo_status_note': 'Major port in the official operational list; terminal-level operating status is not represented.',
      'source_name': 'PIB / Ministry of Ports, Shipping and Waterways',
      'source_url': SOURCES['PORTS_OTMP_2026'], 'source_published_date': '2026-02-13',
      'retrieved_date': TODAY, 'matching_policy': 'DO_NOT_JOIN_TO_DISTRICT_WITHOUT_VERIFIED_PORT_LOCATION_RECORD',
      'notes': 'Port name and state recorded from Annexure-1. District and coordinates intentionally blank.'
    })
# 68 operational Other Than Major Ports - exact source labels preserved, no deduplication/alias merging.
otmp = {
 'Gujarat': ['Alang','Bedi','Bhavnagar','Dahej','Jafarabad','Jakhau','Magdalla','MagdallaHazira Port (AHPPL)','Magdala Adani Hazira Port','Navlakhi','Okha','Pipavav (GPPL)','Porbandar','Sikka','MandaviMundra','MandaviMundra Port &SEZ','Veraval','Salaya'],
 'Maharashtra': ['Bankot','Bhiwandi','Dahanu','Dabhol','Dharamtar (Alibag)','Jaigad','Karanja','Rajpuri / Dighi','Ratnagiri','Redi','Revdanda','Ulwa-Belapur (Panvel)','Vasai','Vijaydurg','Belapur','Yogayatan'],
 'Andhra Pradesh': ['Kakinada Anchorage Port','Kakinada Seaports Port','Rawa','Krishnapatnam','Gangavaram'],
 'Goa': ['Panaji'],
 'Karnataka': ['Karwar','Old Mangalore'],
 'Andaman and Nicobar Islands': ['Campbell Bay','Diglipur (Port Cornwalis)','SwarajDweep (Havelock)','Hut Bay','Katchal (East Bay)','Malacca Car Nicobar (East)','Mayabunder','NancowryHarbour (Camotra)','Shaheed Dweep (Neil Island)','Port Blair','Rangat (ElephinstonHarbour)'],
 'Tamil Nadu': ['Cuddalore','Ennore Minor Port','Kattupalli','Koodankulam','Thirukkadaiyur','Nagapattinam','Udangudi'],
 'Puducherry': ['Karaikal','ChemplastSanmarKaraikal','Puducherry'],
 'Odisha': ['Gopalpur','Dhamra'],
 'Kerala': ['Beypore','Kollam','Azhikkal'],
}
idx=1
for state,names in otmp.items():
  for name in names:
    ports.append({
      'record_id': f'IN-PORT-OTMP-{idx:03d}', 'port_name_source_exact': name,
      'port_class': 'OTHER_THAN_MAJOR_PORT', 'status_as_of_source': 'OPERATIONAL_OTMP_LISTED',
      'state_or_ut': state, 'district_name': '', 'locality_text': '',
      'location_resolution': 'STATE_ONLY_FROM_OFFICIAL_ANNEXURE',
      'latitude': '', 'longitude': '', 'cargo_status_note': 'Included in the official list of 68 operational Other Than Major Ports; source does not provide a port-by-port cargo-handling classification here.',
      'source_name': 'PIB / Ministry of Ports, Shipping and Waterways',
      'source_url': SOURCES['PORTS_OTMP_2026'], 'source_published_date': '2026-02-13',
      'retrieved_date': TODAY, 'matching_policy': 'DO_NOT_JOIN_TO_DISTRICT_WITHOUT_VERIFIED_PORT_LOCATION_RECORD',
      'notes': 'Original spelling/capitalisation preserved. Potentially similar port labels are not automatically merged.'
    })
    idx += 1
# Notified major ports, explicitly kept separate from 12 operational major ports.
for j,(name,state) in enumerate([('Vadhavan Port','Maharashtra'),('Galathea Bay Port','Andaman and Nicobar Islands')],1):
  ports.append({
    'record_id': f'IN-PORT-NOTIFIED-{j:02d}', 'port_name_source_exact': name,
    'port_class': 'NOTIFIED_MAJOR_PORT', 'status_as_of_source': 'NOTIFIED_NOT_IN_12_OPERATIONAL_PORT_LIST',
    'state_or_ut': state, 'district_name': '', 'locality_text': '', 'location_resolution': 'STATE_ONLY_FROM_OFFICIAL_RELEASE',
    'latitude': '', 'longitude': '', 'cargo_status_note': 'Notified as Major Port in the source; do not treat as operational based on this record.',
    'source_name': 'PIB / Ministry of Ports, Shipping and Waterways',
    'source_url': SOURCES['PORTS_OTMP_2026'], 'source_published_date': '2026-02-13',
    'retrieved_date': TODAY, 'matching_policy': 'NOT_OPERATIONAL_EVIDENCE; NO_DISRUPTION_PROPAGATION',
    'notes': 'Release distinguishes these notified ports from the 12 operational major ports.'
  })
# Andhra Pradesh ports explicitly stated as under construction.
for j,(name,district) in enumerate([
 ('Mulapeta Port (formerly Bhavanapadu Port)','Srikakulam'),
 ('Machilipatnam Port','Krishna'),
 ('Ramayapatnam Port','SPSR Nellore'),
 ('Kakinada SEZ Port','Kakinada (district name as stated in source)')],1):
  ports.append({
    'record_id': f'IN-PORT-CONSTRUCTION-{j:02d}', 'port_name_source_exact': name,
    'port_class': 'PORT_UNDER_CONSTRUCTION', 'status_as_of_source': 'UNDER_CONSTRUCTION_AS_REPORTED',
    'state_or_ut': 'Andhra Pradesh', 'district_name': district, 'locality_text': '',
    'location_resolution': 'DISTRICT_TEXT_FROM_STATE_GOVERNMENT_INPUT_QUOTED_BY_PIB',
    'latitude': '', 'longitude': '', 'cargo_status_note': 'Under construction; not an operational port record.',
    'source_name': 'PIB / Ministry of Ports, Shipping and Waterways citing Government of Andhra Pradesh',
    'source_url': SOURCES['PORTS_OTMP_2026'], 'source_published_date': '2026-02-13',
    'retrieved_date': TODAY, 'matching_policy': 'NO_OPERATIONAL_EXPOSURE_UNTIL_STATUS_CONFIRMED',
    'notes': 'SPSR Nellore and Kakinada are preserved as written in the PIB release; verify against current LGD district names before joining.'
  })
write_csv('india_ports.csv',ports)

# EMC 2.0 approved project records; source wording retained to avoid unsafe district inference.
emc_data = [
 ('EMC-AP-KOPPARTHY','EMC','Andhra Pradesh','EMC - YSR, Kopparthy Kadapa, YSR District','YSR District','540.00','748.76','18-03-2021'),
 ('EMC-HR-SOHNA','EMC','Haryana','EMC - IMT Sohna, Nuh District','Nuh District','500.00','662.08','30-09-2021'),
 ('EMC-MH-RANJANGAON','EMC','Maharashtra','EMC - Ranjangaon Ph.III, Pune','', '297.11','492.85','31-10-2022'),
 ('EMC-KA-DHARWAD','EMC','Karnataka','EMC - Kotur-Belur, Industrial Area, Dharwad District','Dharwad District','224.50','179.14','23-03-2023'),
 ('EMC-UK-KASHIPUR','EMC','Uttarakhand','EMC - Kashipur Integrated Industrial Estate Kashipur, Udham Singh Nagar District','Udham Singh Nagar District','133.82','136.35','28-04-2023'),
 ('CFC-TS-RAIDURG','CFC','Telangana','CFC - Hyderabad, Knowledge City, Raidurg Village, Serilingampally Mandal, Ranga Reddy District','Ranga Reddy District','1.00','104.63','04-01-2024'),
 ('EMC-TS-MAHABUBNAGAR','EMC','Telangana','EMC - Mahbubnagar, Divtipally Village, Mahabubnagar District','Mahabubnagar District','377.65','569.66','29-08-2024'),
 ('EMC-TN-PILLAIPAKKAM','EMC','Tamil Nadu','EMC - Pillaipakkam (Village), Sriperumbudur Taluk (Taluk), Kancheepuram (District)','Kancheepuram District','379.30','424.55','13-11-2024'),
 ('EMC-KA-MYSURU','EMC','Karnataka','EMC - Mysuru, Kochanahalli village, Mysuru','', '235.55','221.54','14-11-2024'),
 ('EMC-TN-MANALLUR','EMC','Tamil Nadu','EMC - Manallur, Tiruvallur District','Tiruvallur District','474.30','587.47','30-01-2025'),
 ('EMC-UP-GAUTAMBUDHNAGAR','EMC','Uttar Pradesh','EMC - Gautam Buddha Nagar, Sector-10, Yamuna Expressway, Gautam Buddha Nagar','Gautam Buddha Nagar','206.40','417.00',''),
 ('CFC-CG-NAYARAIPUR','CFC','Chhattisgarh','CFC - Naya Raipur Village -Tuta, Sector 22, Naya Raipur','', '3.23','108.43',''),
 ('EMC-GJ-DHOLERA','EMC','Gujarat','EMC - Dholera, TP 2A, Activation Area, Dholera SIR','', '1026.82','574.03',''),
]
emc=[]
for pid,typ,state,loc,dist,area,cost,approval in emc_data:
  emc.append({
   'project_id':pid,'project_type':typ,'project_name_source_exact':loc.split(',')[0],
   'state_or_ut':state,'source_location_text':loc,'district_name_source_explicit':dist,
   'district_resolution_status':'SOURCE_EXPLICIT_DISTRICT_TEXT_PENDING_LGD_CODE_MATCH' if dist else 'NOT_EXPLICIT_IN_SOURCE_DO_NOT_INFER',
   'area_acres':area,'project_cost_inr_crore':cost,'approval_date':approval,
   'scheme':'Modified Electronics Manufacturing Clusters (EMC 2.0)','approval_status':'APPROVED_PROJECT',
   'operational_status':'NOT_PROVIDED_PER_PROJECT_IN_SOURCE; VERIFY_BEFORE_CLAIMING_OPERATIONAL',
   'source_name':'PIB / Ministry of Electronics and Information Technology',
   'source_url':SOURCES['EMC_2025'],'source_published_date':'2025-12-17','retrieved_date':TODAY,
   'evidence_type':'OFFICIAL_GOVERNMENT_PROJECT_APPROVAL_RECORD',
   'notes':'PIB reports 11 EMC and 2 CFC projects; 9 units had started production across the programme, but this source does not identify which nine by project. Do not set individual project operational status.'
  })
write_csv('india_emc_2_0_projects.csv',emc)

# 12 approved ISM projects, combining the PIB's 2025 project table with the two additional May-2026 approvals.
semi = [
 ('ISM-01','Micron Technology','Sanand','Gujarat','ATMP','Assembly, testing, marking and packaging','Phased ramp-up; capacity not specified in this linked PIB table','22516','Approved project; operating stage must be rechecked',SOURCES['SEMICON_2025'],'2025-08-15'),
 ('ISM-02','Tata Electronics / Tata Semiconductor Manufacturing with PSMC','Dholera','Gujarat','Semiconductor Fab','Silicon semiconductor fabrication','50,000 wafers/month','~91000','Approved project; operating stage must be rechecked',SOURCES['SEMICON_2025'],'2025-08-15'),
 ('ISM-03','CG Power and Industrial (CG Semi)','Sanand','Gujarat','OSAT','Semiconductor assembly and test','15 million chips/day (as stated in PIB factsheet)','~7600','Approved project; operating stage must be rechecked',SOURCES['SEMICON_2025'],'2025-08-15'),
 ('ISM-04','Tata Semiconductor Assembly and Test (TSAT)','Morigaon','Assam','OSAT','Semiconductor assembly and test','48 million chips/day (as stated in PIB factsheet)','27000','Approved project; operating stage must be rechecked',SOURCES['SEMICON_2025'],'2025-08-15'),
 ('ISM-05','Kaynes Semicon','Sanand','Gujarat','OSAT','Semiconductor assembly and test','6.33 million chips/day (as stated in PIB factsheet)','3307','Approved project; operating stage must be rechecked',SOURCES['SEMICON_2025'],'2025-08-15'),
 ('ISM-06','HCL-Foxconn JV','Jewar','Uttar Pradesh','Semiconductor manufacturing','Display/semiconductor project as described by approval context','20,000 wafers/month; 36 million units/year (as stated in PIB factsheet)','3700','Approved project; operating stage must be rechecked',SOURCES['SEMICON_2025'],'2025-08-15'),
 ('ISM-07','SicSem Private Limited','Bhubaneswar','Odisha','Compound semiconductor / ATMP','Compound semiconductor manufacturing and packaging','60,000 wafers/year; ATMP 96 million units/year','2066','Approved project; operating stage must be rechecked',SOURCES['SEMICON_2025'],'2025-08-15'),
 ('ISM-08','3D Glass Solutions Inc.','Bhubaneswar','Odisha','Glass panels / ATMP','Advanced glass panels and semiconductor packaging','70,000 glass panels/year; ATMP 50 million units/year','1943','Approved project; operating stage must be rechecked',SOURCES['SEMICON_2025'],'2025-08-15'),
 ('ISM-09','CDIL (Continental Device)','Mohali','Punjab','Semiconductor manufacturing','Semiconductor devices','158 million units/year','117','Approved project; operating stage must be rechecked',SOURCES['SEMICON_2025'],'2025-08-15'),
 ('ISM-10','ASIP (Advanced System in Package Technologies)','Not specified in source','Andhra Pradesh','OSAT / advanced packaging','Advanced system-in-package technologies','96 million units/year','468','Approved project; operating stage must be rechecked',SOURCES['SEMICON_2025'],'2025-08-15'),
 ('ISM-11','Crystal Matrix Limited','Dholera','Gujarat','Compound semiconductor fabrication and ATMP','GaN; Mini/Micro-LED display modules and foundry services','72,000 sq m Mini/Micro-LED panels/year; 24,000 sets RGB GaN epitaxy wafers/year','', 'Approved by Union Cabinet on 2026-05-05; execution status not asserted',SOURCES['SEMICON_2026'],'2026-05-05'),
 ('ISM-12','Suchi Semicon Private Limited','Surat','Gujarat','OSAT','Discrete semiconductor assembly and test','1,033.20 million chips/year','', 'Approved by Union Cabinet on 2026-05-05; execution status not asserted',SOURCES['SEMICON_2026'],'2026-05-05'),
]
semi_rows=[]
for pid,company,city,state,ptype,tech,capacity,investment,status,url,pub in semi:
  semi_rows.append({
   'project_id':pid,'company_or_jv_source_exact':company,'city_or_location_source_text':city,
   'state_or_ut':state,'district_name':'','district_resolution_status':'NOT_PROVIDED_IN_THIS_SOURCE; DO_NOT_INFER_FROM_CITY',
   'project_type':ptype,'technology_or_scope':tech,'capacity_source_text':capacity,
   'investment_inr_crore_source_text':investment,'approval_or_status_note':status,
   'operational_status':'NOT_VERIFIED_PER_FACILITY_IN_THIS_DATASET',
   'supply_chain_role':'ELECTRONICS_OR_SEMICONDUCTOR_MANUFACTURING_ECOSYSTEM_NODE_NOT_VERIFIED_SUPPLIER_TO_ANY_BRAND',
   'source_name':'PIB / Government of India','source_url':url,'source_published_date':pub,
   'retrieved_date':TODAY,'evidence_type':'OFFICIAL_GOVERNMENT_APPROVAL_OR_FACTSHEET',
   'matching_policy':'NO_SUPPLIER_OR_COMPONENT_EDGE_WITHOUT_SEPARATE_COMPANY_OR_CUSTOMER_EVIDENCE',
   'notes':'Capacity and investment copied as reported in the cited government source. They may be proposed/approved capacities, not realised output. Check newer project/company disclosures before operational claims.'
  })
write_csv('india_semiconductor_projects_ism.csv',semi_rows)

# 5 electronics/semiconductor SEZ notifications from PIB 16-Apr-2026.
sez_specs=[
 ('SEZ-01','Micron Semiconductor Technology India Pvt. Ltd','2025-06-23','37.64','13000','20786','Assembly, Testing, Marking and Packaging Unit'),
 ('SEZ-02','Hubballi Durable Goods Cluster Private Limited','2025-06-23','11.549','100','4360','Electronics components manufacturing and services'),
 ('SEZ-03','CG Semi Pvt. Ltd.','2025-09-23','11.541','2150','1911','Outsourced Semiconductor Assembly and Testing for semiconductor chips'),
 ('SEZ-04','Kaynes Semicon Pvt. Ltd.','2025-09-26','18.44','681','2020','Outsourced Semiconductor Assembly and Testing (OSAT) Unit'),
 ('SEZ-05','Tata Semiconductor Manufacturing Private Limited','2026-04-09','66.166','91000','21000','AI-enabled semiconductor fabrication facility'),
]
sez=[]
for rid,name,dt,area,inv,jobs,typ in sez_specs:
  sez.append({'approval_id':rid,'entity_name_source_exact':name,'notification_date':dt,
    'land_area_hectares':area,'proposed_investment_inr_crore':inv,'proposed_employment_source_value':jobs,
    'operation_type_source_exact':typ,'state_or_ut':'','district_name':'','facility_location':'',
    'location_resolution_status':'LOCATION_NOT_IN_SEZ_ANNEXURE; SEE ISM_PROJECTS_ONLY_WHERE_EXPLICITLY_CROSS_REFERENCED',
    'approval_status':'SEZ_NOTIFIED_OR_APPROVED_AS_REPORTED_BY_PIB','operational_status':'NOT_ESTABLISHED_BY_SEZ_NOTIFICATION',
    'source_name':'PIB / Ministry of Commerce and Industry','source_url':SOURCES['SEZ_2026'],
    'source_published_date':'2026-04-16','retrieved_date':TODAY,
    'notes':'SEZ notification is a land/zone approval record, not proof that the facility is operational or shipping product.'})
write_csv('india_electronics_sez_approvals.csv',sez)

# Explicit district-name candidates only, from the EMC 2.0 source text. No LGD code or fuzzy normalization here.
district_seeds=[]
for row in emc:
  if row['district_name_source_explicit']:
    district_seeds.append({
      'seed_id':f"DIST-SEED-{len(district_seeds)+1:02d}",
      'district_name_source_exact':row['district_name_source_explicit'],
      'state_or_ut':row['state_or_ut'],'supporting_project_id':row['project_id'],
      'supporting_locality_text':row['source_location_text'],
      'lgd_district_code':'','canonical_lgd_district_name':'',
      'resolution_status':'SOURCE_EXPLICIT_DISTRICT_NAME_PENDING_EXACT_LGD_MATCH',
      'source_url':row['source_url'],'source_published_date':row['source_published_date'],
      'notes':'Do not use as canonical district entity until matched to current LGD code/name. Source spelling retained.'
    })
write_csv('district_name_seeds_from_emc.csv',district_seeds)

# State / UT labels exactly as shown in NDMA SACHET feed selector. No LGD codes implied.
regions = [
 ('Andaman & Nicobar Islands','UT'),('Andhra Pradesh','STATE'),('Arunachal Pradesh','STATE'),('Assam','STATE'),('Bihar','STATE'),('Chandigarh','UT'),('Chhattisgarh','STATE'),('Dadra & Nagar Haveli and Daman & Diu','UT'),('Delhi','UT'),('Goa','STATE'),('Gujarat','STATE'),('Haryana','STATE'),('Himachal Pradesh','STATE'),('Jammu & Kashmir','UT'),('Jharkhand','STATE'),('Karnataka','STATE'),('Kerala','STATE'),('Ladakh','UT'),('Lakshadweep','UT'),('Madhya Pradesh','STATE'),('Maharashtra','STATE'),('Manipur','STATE'),('Meghalaya','STATE'),('Mizoram','STATE'),('Nagaland','STATE'),('Odisha','STATE'),('Puducherry','UT'),('Punjab','STATE'),('Rajasthan','STATE'),('Sikkim','STATE'),('Tamil Nadu','STATE'),('Telangana','STATE'),('Tripura','STATE'),('Uttarakhand','STATE'),('Uttar Pradesh','STATE'),('West Bengal','STATE')]
region_rows=[]
for i,(name,typ) in enumerate(regions,1):
 region_rows.append({'region_id':f'SACHET-REGION-{i:02d}','region_name_sachet_exact':name,'region_type':typ,
   'lgd_code':'','code_status':'NO_LGD_CODE_IN_THIS_FILE','feed_portal_url':SOURCES['SACHET'],
   'source_name':'NDMA SACHET National Disaster Alert Portal','source_published_date':'LIVE_PORTAL','retrieved_date':TODAY,
   'notes':'Region label taken from the SACHET state/UT RSS subscription list; match to LGD only by a reviewed crosswalk.'})
write_csv('sachet_state_ut_feed_regions.csv',region_rows)

# Official disruption-source catalogue. URLs are direct where documented; auth and ingestion caveats are stated.
alerts = [
 ('ALERT-IMD-01','IMD','District-wise Warnings','https://api.imd.gov.in/api/v1/districtwarning','DISTRICT','Weather hazard warnings by district; fields include issue date, district, Day_1..Day_5 warning codes and colour codes.','IMD API documentation; API account/auth policy must be checked before automated ingestion.'),
 ('ALERT-IMD-02','IMD','Subdivision-wise Warnings','https://api.imd.gov.in/api/v1/subdivisionwarning','METEOROLOGICAL_SUBDIVISION','Warnings at meteorological subdivision level; do not equate subdivisions with administrative districts.','IMD API documentation; spatial join requires an explicit subdivision-to-district crosswalk.'),
 ('ALERT-IMD-03','IMD','Port Warning','https://api.imd.gov.in/api/v1/portwarning','PORT_ID_AND_PORT_NAME','Marine/port warning records include port ID, port name, issuing office, issue date and warning.','Use IMD port mapping IDs; do not match by approximate string alone.'),
 ('ALERT-IMD-04','IMD','Sea Area Bulletin','https://api.imd.gov.in/api/v1/seabulletin','SEA_AREA_AND_VALIDITY_WINDOW','Marine bulletin with layer/sea area, issue/validity and sea/wind/weather details.','Sea area is not an administrative district; requires coastal exposure model.'),
 ('ALERT-IMD-05','IMD','Coastal Bulletin','https://api.imd.gov.in/api/v1/coastalbulletin','COASTAL_SEGMENT','Coastal forecast bulletin with coastal segment, valid-from, wind, sea condition and port signal fields.','Do not treat coast-segment label as a port closure.'),
 ('ALERT-IMD-06','IMD','River Basin Quantitative Precipitation Forecast','https://api.imd.gov.in/api/v1/basinqpf','RIVER_BASIN_AND_SUBBASIN','IMD river-basin QPF includes basin/sub-basin and Day 1–5 precipitation forecast fields.','Requires basin-to-district/supplier-site spatial overlay; not direct district evidence.'),
 ('ALERT-IMD-07','IMD','State-District Rainfall Forecast (5 Days)','https://api.imd.gov.in/api/v1/state_district_rainfall_forecast','DISTRICT','Five-day rainfall distribution forecast with district and state labels.','Forecast evidence, not a confirmed disruption; record valid period and source timestamp.'),
 ('ALERT-IMD-08','IMD','Cyclone Track','https://api.imd.gov.in/api/v1/cyclone_track','GEOGRAPHIC_TRACK','Observed and forecast cyclone track positions/coordinates.','Requires time-aware geospatial intersection; never infer impact from state name alone.'),
 ('ALERT-IMD-09','IMD','Cyclone Wind Warning','https://api.imd.gov.in/api/v1/cyclone_wind','GEOSPATIAL_WARNING_POLYGONS','Cyclone wind warning polygons and coordinates.','Use polygon/time validity intersection with verified site geometry.'),
 ('ALERT-IMD-10','IMD','NHAI Highway Nowcast and 5-day Highway Warning (API index)','https://api.imd.gov.in/public/api_reference.html','HIGHWAY_SEGMENT','IMD API reference lists dedicated NHAI Highway Nowcast Warning and Highway Warning - 5 Days services.','Specific endpoint paths were not copied into this pack; inspect the live IMD reference before implementing.'),
 ('ALERT-NDMA-01','NDMA','SACHET CAP RSS feeds','https://sachet.ndma.gov.in/CapFeed','STATE_UT_AND_GEO_TARGETED_CAP','Public portal provides all-India and state/UT RSS feeds; NDMA describes CAP-based geo-targeted, multi-hazard alerts.','Subscribe to individual state/UT feed links on portal; preserve CAP identifier, sender, sent/effective/expires, area and message.'),
 ('ALERT-CWC-01','CWC','Flood Forecasting System','https://ffs.india-water.gov.in/','RIVER_STATION_AND_RESERVOIR','CWC station-specific flood forecasts; source material reports network of 340 stations (140 inflow + 200 level forecast in Nov 2024).','Station/river proximity overlay needed; confirm current station catalogue and update frequency.'),
 ('ALERT-CWC-02','CWC','Advisory Flood Forecast portal','https://aff.india-water.gov.in/','RIVER_BASIN_AND_STATION','CWC 7-day advisory flood forecast portal covering 20 major river basins; report describes 200 water-level and 138 reservoir inflow forecast stations.','Record forecast horizon and observation/issue timestamps; do not represent forecast as actual flood.'),
 ('ALERT-INCOIS-01','INCOIS','Indian Tsunami Early Warning System','https://tsunami.incois.gov.in/TEWS/','COASTAL_ZONE_AND_THREAT_MAP','Official tsunami and storm-surge updates and coastal threat map.','Coastal polygon/location data required; alerts are safety-critical and need original bulletin provenance.'),
 ('ALERT-INCOIS-02','INCOIS','SAMUDRA marine services','https://incois.gov.in/site/SAMUDRA/index.html','MARINE_GRID_AND_COASTAL_ZONE','Marine service app exposes high-wave, swell-surge, current, tsunami alerts and ocean-state forecasts.','Use as marine evidence; verify whether machine-readable feed/API is available before automated scraping.'),
]
alert_rows=[]
for aid,agency,name,url,gran,desc,caveat in alerts:
 alert_rows.append({'source_id':aid,'agency':agency,'source_name':name,'endpoint_or_portal_url':url,
   'spatial_granularity':gran,'available_evidence_summary':desc,'access_or_matching_caveat':caveat,
   'evidence_class':'OFFICIAL_OBSERVATION_OR_FORECAST_SOURCE','live_data_included_in_this_pack':'NO_CATALOG_ONLY',
   'retrieved_date':TODAY,'source_reference_page':SOURCES['IMD_API'] if agency=='IMD' else (SOURCES['SACHET_HOME'] if agency=='NDMA' else (SOURCES['CWC_FFS'] if agency=='CWC' else SOURCES['INCOIS_TEWS']))})
write_csv('official_disruption_sources.csv',alert_rows)

# Source ledger with scope/limitations.
source_rows = [
 {'source_id':'SRC-01','publisher':'Ministry of Panchayati Raj / OGD India','title':'Local Government Directory (LGD) catalog and District resource','published_or_updated':'Catalog updated 2026-11-17 (as shown by OGD search result)','url':SOURCES['LGD_CATALOG'],'used_for':'Authoritative administrative hierarchy and LGD codes; district data is maintained monthly.','limitations':'This pack does not embed the full current all-India district register because the OGD/LGD downloadable resource is served dynamically; use scripts/fetch_lgd_districts.py and inspect source output.'},
 {'source_id':'SRC-02','publisher':'Ministry of Ports, Shipping and Waterways','title':'Ports Wing — Major and non-major ports','published_or_updated':'Live ministry page, crawled 2026','url':SOURCES['PORTS_WING'],'used_for':'Context: 14 notified major ports, 12 operational; 200 non-major ports, of which around 65 handle cargo per ministry page.','limitations':'Do not treat all 200 non-major port limits as cargo terminals.'},
 {'source_id':'SRC-13','publisher':'Community-maintained LGD data mirror / Map2LGD client','title':'LGD snapshot archive and community service-route reference','published_or_updated':'Archive listing observed 2026-12-06; district archive snapshot shown as 2026-11-10','url':SOURCES['LGD_COMMUNITY_ARCHIVE'],'used_for':'Convenience link to community-repacked LGD-derived snapshots; endpoint route hints for manual inspection.','limitations':'NOT an official government publisher or source of truth. Do not ingest without checking archive provenance/date and validating all codes/names against the official LGD portal. The route helper in this pack is a best-effort, untested client—not a verified LGD API contract.'},
 {'source_id':'SRC-03','publisher':'PIB / Ministry of Ports, Shipping and Waterways','title':'Development of Ports in Andhra Pradesh','published_or_updated':'2026-02-13','url':SOURCES['PORTS_OTMP_2026'],'used_for':'12 operational major ports, 68 operational OTMPs, two notified new major ports and four AP ports under construction.','limitations':'Annexure gives state for most ports, not district/coordinates; district left blank unless explicitly named for AP under-construction projects.'},
 {'source_id':'SRC-04','publisher':'PIB / Ministry of Ports, Shipping and Waterways','title':'Ownership of Ports in the Country','published_or_updated':'2026-07-21','url':SOURCES['PORTS_OWNERSHIP_2026'],'used_for':'Cross-check of the 12 major port authority names and government ownership status.','limitations':'Not a port coordinates or district registry.'},
 {'source_id':'SRC-05','publisher':'PIB / Ministry of Electronics and IT','title':'Modified Electronics Manufacturing Clusters (EMC 2.0)','published_or_updated':'2025-12-17','url':SOURCES['EMC_2025'],'used_for':'13 approved EMC/CFC project locations, project area and project cost.','limitations':'Aggregate statement says 9 units had started production across the scheme, but does not name those nine; per-project operational status left unasserted.'},
 {'source_id':'SRC-06','publisher':'PIB / Government of India','title':'Powering the Future: The Semiconductor and AI Revolution — approved plants','published_or_updated':'2025-08-15','url':SOURCES['SEMICON_2025'],'used_for':'Ten listed semiconductor/ecosystem projects with company/location/capacity/investment as published.','limitations':'Capacities and investments are as reported in source; often proposed/approved capacity, not current realised output.'},
 {'source_id':'SRC-07','publisher':'PIB / Ministry of Electronics and IT','title':'Cabinet approves two more semiconductor manufacturing units','published_or_updated':'2026-05-05','url':SOURCES['SEMICON_2026'],'used_for':'Crystal Matrix Limited in Dholera and Suchi Semicon in Surat; establishes total of 12 approved ISM projects.','limitations':'These are approvals; does not prove commissioning or commercial production.'},
 {'source_id':'SRC-08','publisher':'PIB / Ministry of Commerce and Industry','title':'Government Notifies India’s First Chip Fabrication Plant at SEZ Dholera','published_or_updated':'2026-04-16','url':SOURCES['SEZ_2026'],'used_for':'Five sector-specific SEZ notifications/approvals and associated project type, land, investment and employment values.','limitations':'SEZ notification is not proof of operational status; location fields not included in the annexure for every entity.'},
 {'source_id':'SRC-09','publisher':'India Meteorological Department','title':'Public API reference','published_or_updated':'Live API docs; accessed 2026-12-06','url':SOURCES['IMD_API'],'used_for':'Documented official APIs for district warnings, port warnings, marine bulletins, river basin QPF, rainfall forecasts and cyclones.','limitations':'Some APIs may require an account/token; confirm current access policy and schema before building production ingestion.'},
 {'source_id':'SRC-10','publisher':'NDMA','title':'SACHET National Disaster Alert Portal and CAP RSS','published_or_updated':'Portal displays last-updated 2026-10-15','url':SOURCES['SACHET_HOME'],'used_for':'Multi-hazard, geo-targeted alert system and state/UT RSS subscriptions.','limitations':'This pack catalogs feed entry points only; the live CAP items are not snapshotted.'},
 {'source_id':'SRC-11','publisher':'Central Water Commission','title':'CWC flood forecasting and advisory forecast services','published_or_updated':'CWC appraisal report 2024; portal live','url':SOURCES['CWC_FFS'],'used_for':'Station-specific flood forecasts and seven-day advisory flood forecasts.','limitations':'Current station list and live feed integration still need verification.'},
 {'source_id':'SRC-12','publisher':'INCOIS / Ministry of Earth Sciences','title':'Indian Tsunami Early Warning System and SAMUDRA marine services','published_or_updated':'Live portals; accessed 2026-12-06','url':SOURCES['INCOIS_TEWS'],'used_for':'Tsunami, storm-surge and marine hazard evidence sources.','limitations':'Portal listing is not equivalent to an approved machine-readable API; validate feed/API access before automated use.'},
]
write_csv('source_catalog.csv',source_rows)

# General normalized location rows for manual review / later import mapping.
locs=[]
for r in emc:
 locs.append({'entity_id':r['project_id'],'entity_name':r['project_name_source_exact'],'entity_type':'ELECTRONICS_MANUFACTURING_CLUSTER' if r['project_type']=='EMC' else 'COMMON_FACILITY_CENTRE',
  'state_or_ut':r['state_or_ut'],'district_name':r['district_name_source_explicit'],'locality_text':r['source_location_text'],
  'source_url':r['source_url'],'source_name':r['source_name'],'evidence_status':'OFFICIAL_APPROVAL_RECORD',
  'location_precision':'DISTRICT_TEXT_EXPLICIT' if r['district_name_source_explicit'] else 'LOCALITY_OR_STATE_ONLY',
  'latitude':'','longitude':'','do_not_infer_operating_status':'true','notes':r['notes']})
for r in semi_rows:
 locs.append({'entity_id':r['project_id'],'entity_name':r['company_or_jv_source_exact'],'entity_type':'SEMICONDUCTOR_OR_ELECTRONICS_PROJECT',
  'state_or_ut':r['state_or_ut'],'district_name':'','locality_text':r['city_or_location_source_text'],
  'source_url':r['source_url'],'source_name':r['source_name'],'evidence_status':'OFFICIAL_APPROVAL_OR_FACTSHEET',
  'location_precision':'CITY_OR_STATE_ONLY_DISTRICT_NOT_PROVIDED','latitude':'','longitude':'',
  'do_not_infer_operating_status':'true','notes':r['notes']})
for r in ports:
 locs.append({'entity_id':r['record_id'],'entity_name':r['port_name_source_exact'],'entity_type':r['port_class'],
  'state_or_ut':r['state_or_ut'],'district_name':r['district_name'],'locality_text':r['locality_text'],
  'source_url':r['source_url'],'source_name':r['source_name'],'evidence_status':r['status_as_of_source'],
  'location_precision':r['location_resolution'],'latitude':r['latitude'],'longitude':r['longitude'],
  'do_not_infer_operating_status':'true' if r['port_class']!='OTHER_THAN_MAJOR_PORT' and r['port_class']!='MAJOR_PORT' else 'false',
  'notes':r['notes']})
write_csv('infrastructure_location_registry.csv',locs)

# Script: best-effort LGD downloader based on route patterns observed in a community client.
script = r'''#!/usr/bin/env python3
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
'''
(SCRIPTS/'fetch_lgd_districts.py').write_text(script,encoding='utf-8')

validate = r'''#!/usr/bin/env python3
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
'''
(SCRIPTS/'validate_pack.py').write_text(validate,encoding='utf-8')

readme = f'''# SupplyBeacon — India Supply-Chain Evidence Pack

**Snapshot date:** {TODAY}  
**Purpose:** a source-attributed starter directory for India electronics-manufacturing geography, ports/logistics, semiconductor projects and official disruption evidence sources.

This is a curated research pack, not a claim that every supplier, port, district boundary or live alert in India has been exhaustively collected. It deliberately separates confirmed government records from unresolved geography and live-feed catalog entries.

## What's included

| File | Records | What it contains |
|---|---:|---|
| `data/india_ports.csv` | {len(ports)} | 12 operational major ports, 68 operational OTMPs, 2 notified major ports not in the 12-port operational list, and 4 Andhra Pradesh ports reported under construction |
| `data/india_emc_2_0_projects.csv` | {len(emc)} | 11 approved Electronics Manufacturing Clusters and 2 Common Facility Centres |
| `data/india_semiconductor_projects_ism.csv` | {len(semi_rows)} | 12 approved India Semiconductor Mission projects (10 from the 2025 government factsheet + 2 from May 2026 PIB update) |
| `data/india_electronics_sez_approvals.csv` | {len(sez)} | 5 semiconductor/electronics SEZ approval/notification records from the April 2026 PIB release |
| `data/district_name_seeds_from_emc.csv` | {len(district_seeds)} | District strings explicitly present in EMC project descriptions; not canonical LGD entities yet |
| `data/sachet_state_ut_feed_regions.csv` | {len(region_rows)} | State/UT labels listed on NDMA SACHET RSS page; no LGD codes implied |
| `data/official_disruption_sources.csv` | {len(alert_rows)} | Official IMD, NDMA, CWC and INCOIS warning/forecast source catalogue (not live alert observations) |
| `data/infrastructure_location_registry.csv` | {len(locs)} | Combined review-friendly node registry for cluster, semiconductor and port records |
| `data/source_catalog.csv` | {len(source_rows)} | Provenance, source scope and limitations |

## Critical data-quality rules

1. **No fabricated coordinates.** Latitude and longitude are blank because the cited government annexures do not supply coordinates for each port/site. Do not geocode and then call the result verified without recording the geocoder and review process.
2. **No guessed districts.** Ports are state-only unless the source explicitly identifies a district. Most semiconductor projects are city/state only in the cited source. District fields remain blank rather than being inferred from a familiar city name.
3. **Approved is not operational.** EMC and semiconductor projects are approvals/announcements. The source does not identify project-by-project operational readiness for every record. Do not create active supplier-site edges based only on project approval.
4. **A facility is not automatically a supplier.** These records identify industrial ecosystem nodes. They do not prove that a named company supplies a particular component, brand or BOM line.
5. **Port classes are distinct.** The 68 OTMPs are taken from the government list of operational Other Than Major Ports. The two notified major ports and four ports under construction are kept separate from operational ports.
6. **Do not fuzzy-join locations.** Match only after an exact LGD district code/name crosswalk and preserve unresolved strings.
7. **Forecast is not actual disruption.** IMD/CWC/INCOIS forecasts and warnings must keep issue time, valid-from, valid-to, source, severity and evidence class. State-wide warning should not be propagated to districts or supplier sites without a supported spatial link.

## Current district directory (important)

The official Local Government Directory (LGD) is the canonical source for state/district codes and is refreshed regularly. OGD India lists the LGD district resource and monthly update cadence; its catalog displayed an update date of 17-Nov-2026 when checked. The dynamic CSV/ZIP download is not bundled as a frozen copy here. To fetch the current official hierarchy on your Windows machine:

```powershell
py -3.13 -m pip install requests
py -3.13 scripts/fetch_lgd_districts.py --out data/lgd_current
```

**Important:** the downloader is experimental and has not been executed against the live LGD service in this curation run. Its `stateList` and `districtList?stateCode=...` route patterns were observed in a community-maintained client, not verified here as a stable public API contract. It saves raw JSON first and only writes normalized CSV if its field checks succeed. Review the raw responses and compare the result with the official portal before importing. A failure is possible if the route, access policy or schema has changed.

Official portal: {SOURCES['LGD_OFFICIAL']}  
Official Ministry LGD page: {SOURCES['LGD_MINISTRY']}  
OGD catalog: {SOURCES['LGD_CATALOG']}  
OGD districts resource: {SOURCES['LGD_DISTRICTS']}

**Community mirror convenience link (not authoritative):** {SOURCES['LGD_COMMUNITY_ARCHIVE']}  
The archive listing showed a `districts.10Nov2026.csv.7z` snapshot when checked on 2026-12-06. That is a third-party mirror/repackaging, not a direct government download. It can help bootstrap a file, but verify its contents and codes against the current official LGD data before using it in SupplyBeacon. Community client route reference: {SOURCES['LGD_COMMUNITY_CLIENT']}.

## Recommended placement in SupplyBeacon

Keep this pack outside the active application graph at first, e.g.:

```text
data/india_evidence_pack/
  india_ports.csv
  india_emc_2_0_projects.csv
  india_semiconductor_projects_ism.csv
  india_electronics_sez_approvals.csv
  district_name_seeds_from_emc.csv
  sachet_state_ut_feed_regions.csv
  official_disruption_sources.csv
  infrastructure_location_registry.csv
  source_catalog.csv
```

Then ask Copilot Agent to inspect the existing geography template/parser and map these CSVs into the actual project schema. **Do not blindly replace** `data/geography_template.csv` or the current geography file.

## Suggested ingestion order

1. Fetch LGD states/districts and build an exact `state_code + district_code` crosswalk.
2. Review `district_name_seeds_from_emc.csv` and resolve each explicit string to one current LGD district code. Leave ambiguous rows unresolved.
3. Ingest the 13 EMC/CFC records as `CLUSTER_PROJECT` evidence nodes, retaining approval date and non-operational status caveat.
4. Ingest 12 semiconductor projects as `MANUFACTURING_PROJECT` or `FACILITY_PROJECT` nodes, not supplier nodes. Resolve city/district only from a supporting site-specific source.
5. Ingest ports as `PORT` nodes. For state-only port rows, do not create district `LOCATED_IN` links until an official port authority record or another authoritative site address establishes the district.
6. Add live alert connectors only after checking API access/authentication. Create a separate `ALERT_SOURCE` registry and preserve native alert identifiers and validity periods.
7. Enable disruption-to-BOM propagation only for source-backed, time-valid and geographically resolved paths.

## Alert-source notes

- **IMD:** the public reference documents district warnings, subdivisions, port warnings, marine bulletins, river-basin QPF, state/district rainfall forecasts and cyclone tracks/wind-warning endpoints. The IMD API Management portal indicates an account-based API access process; confirm access terms and current schema before production ingestion.
- **NDMA SACHET:** portal offers all-India and state/UT CAP RSS subscriptions; the portal describes geo-targeted multi-hazard alerts and includes alerts from IMD, CWC, INCOIS, DGRE, FSI and state/UT authorities. The pack stores only source pointers, not a live alert snapshot.
- **CWC:** station/river flood forecasts and advisory flood forecast portal; build river-station/site spatial relationships separately.
- **INCOIS:** tsunami, storm-surge and marine hazard information; the web portals are source references, not proof of an openly documented production API.

## Source dates and links

See `data/source_catalog.csv` for per-source dates, URLs and limitations. Main primary records:

- Ports: PIB release of 13-Feb-2026, plus Ministry ownership statement of 21-Jul-2026.
- EMC 2.0: PIB release dated 17-Dec-2025.
- Semiconductor projects: PIB factsheet dated 15-Aug-2025 and PIB approval update dated 05-May-2026.
- SEZ notifications: PIB release dated 16-Apr-2026.
- LGD: OGD India catalog and Ministry of Panchayati Raj's LGD portal. The community snapshot archive is only a convenience mirror and must be verified against LGD.

## Validation

Run:

```powershell
py -3.13 scripts/validate_pack.py
```

Expected static row counts: 86 ports, 13 EMC/CFC projects, 12 semiconductor projects, 5 SEZ approvals and 36 SACHET region labels.
'''
(ROOT/'README.md').write_text(readme,encoding='utf-8')

prompt = '''You are working inside my SupplyBeacon repository. I am providing a curated India Supply-Chain Evidence Pack in `data/india_evidence_pack/`.

Before editing, inspect the existing `src/regional_intelligence/geography.py`, geography CSV template, current geography file, LGD/state models, regional API response schema, and all relevant tests. Preserve all existing work and do not overwrite existing geography data.

Goal: safely integrate this source-attributed pack into SupplyBeacon's existing India Regional Intelligence layer.

Rules:
1. Map the pack to the actual existing parser schema; do not assume the column names match. If needed, add a dedicated import/normalisation layer and keep the raw source CSVs immutable.
2. Use LGD as canonical administrative identity. If `data/india_evidence_pack/data/lgd_current/india_lgd_districts_current.csv` is present, use exact state/district code matches. Do not fuzzy-match, infer or invent LGD codes. Unresolved records must remain unresolved with a reason.
3. Ports: 12 operational major + 68 operational OTMP records; keep the 2 notified major ports and 4 under-construction AP ports separate. Do not join state-only ports to districts or supplier sites. Do not use a port name as proof of a port-to-logistics-location relationship.
4. EMC/CFC: ingest as approved cluster/CFC project evidence. Keep approval status distinct from operational status. Do not claim every project is operational; source says 9 units had started production across the programme but does not identify the nine.
5. Semiconductor: ingest 12 ISM records as approved manufacturing project/facility candidates, not verified suppliers. A company/facility must not be linked to a brand, component or BOM line unless independent, source-attributed evidence supports the relationship.
6. SEZ approvals are regulatory/land approval evidence, not operational evidence. Avoid duplicate facility nodes; link approvals to a project only when identity is exact and add an explicit `APPROVAL_FOR` relation with provenance.
7. Alerts: this pack catalogs official sources; it does not contain live alert records. Do not convert source catalogue rows into disruption events. Preserve native alert IDs, issuer, issue timestamp, valid-from/valid-to, severity, geography and original URL when implementing adapters.
8. Forecasts and warnings are not confirmed actual disruptions. Exact district warning may be joined to the matching LGD district only after canonical name/code mapping. Subdivision, basin, coastal segment, port ID and polygon alerts require their own matching logic. Do not propagate state-only warnings to districts or suppliers.
9. Keep provenance on every imported node/edge: source name, URL, source publication date, retrieval date, source record ID, evidence class, location precision, verification status and caveats.
10. Respect workspace boundaries and current security limitations. Never expose customer BOM data or mix customer workspaces.

Implementation:
- Add import validation and dry-run report first.
- Add tests for exact LGD match, ambiguous duplicate district name, missing LGD code, state-only port, under-construction port, approved-but-not-operational facility, unverified supplier relationship, and forecast-vs-actual distinction.
- Keep unresolved candidates visible in the UI, but prevent risk propagation from them.
- Add a clear provenance/evidence panel in the India Regional Risk page.
- Do not add fabricated lat/long values; no coordinates are provided for most records.
- Run the full backend tests, frontend tests, production build and `git diff --check`.
- Report exactly what is implemented, what remains unresolved, tests run, and do not deploy unless explicitly asked.
'''
(DOCS/'COPILOT_INGESTION_PROMPT.txt').write_text(prompt,encoding='utf-8')

# Manifest + checksums for provenance and integrity.
manifest={
 'pack_name':'SupplyBeacon India Supply-Chain Evidence Pack',
 'snapshot_date':TODAY,
 'scope':'Official Indian administrative geography pointers, ports, EMC 2.0 projects, semiconductor project approvals, SEZ approvals and official disruption-source catalogue.',
 'is_live_alert_snapshot':False,
 'contains_full_all_india_district_master':False,
 'reason_district_master_not_embedded':'Official LGD/OGD dynamic resource is referenced; script fetches current official state/district data on the user machine and preserves raw JSON.',
 'record_counts':{'ports':len(ports),'emc_2_0_projects':len(emc),'semiconductor_ism_projects':len(semi_rows),'sez_approvals':len(sez),'emc_district_seed_names':len(district_seeds),'sachet_state_ut_regions':len(region_rows),'official_disruption_sources':len(alert_rows),'combined_infrastructure_locations':len(locs),'source_catalog':len(source_rows)},
 'source_urls':SOURCES,
 'data_quality_policy':['No fabricated coordinates','No guessed district matches','Approval does not imply operational status','Facility does not imply supplier relationship','Live alerts are not bundled; only source endpoints are catalogued']
}
(ROOT/'manifest.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False),encoding='utf-8')

# Run internal validation and build file inventory/checksums.
import subprocess
subprocess.run([sys.executable, str(SCRIPTS/'validate_pack.py')], check=True)
files=[]
for p in sorted(ROOT.rglob('*')):
 if p.is_file() and p.name not in ('checksums.sha256',):
  digest=hashlib.sha256(p.read_bytes()).hexdigest()
  files.append(f'{digest}  {p.relative_to(ROOT).as_posix()}')
(ROOT/'checksums.sha256').write_text('\n'.join(files)+'\n',encoding='utf-8')

zip_path=ROOT.parent/'SupplyBeacon_India_Evidence_Pack_2026-12-06.zip'
with zipfile.ZipFile(zip_path,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
 for p in sorted(ROOT.rglob('*')):
  if p.is_file(): z.write(p,p.relative_to(ROOT.parent))
print('ZIP',zip_path,zip_path.stat().st_size)
print('COUNTS',manifest['record_counts'])
