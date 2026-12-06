const {test} = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const ts = require('typescript')

function regionalResponse({warnings = [], imdStatus = 'AVAILABLE'} = {}) {
  const region = {
    region_id: 'LGD:DISTRICT:1',
    region_type: 'DISTRICT',
    name: 'Chennai',
    parent_region_id: 'IN:LGD:33',
    aliases: [],
    source_name: 'Local Government Directory',
    source_url: 'https://lgdirectory.gov.in/',
    source_record_id: '1',
    source_updated_at: null,
    verification_status: 'OFFICIAL_SOURCE',
    latitude: null,
    longitude: null,
  }
  const path = {
    path_id: 'alert:line',
    nodes: ['alert', 'region', 'site', 'supplier', 'component', 'line', 'product'],
    relationships: [{
      from: 'alert',
      to: 'region',
      relationship: 'OFFICIAL_WARNING_COVERS_DISTRICT',
      provenance: 'OFFICIAL_IMD_CAP_AREA',
      traversal_direction: 'FORWARD',
      graph_edge_source: null,
      graph_edge_target: null,
      source_reference: 'https://cap-sources.s3.amazonaws.com/in-imd-en/alert.xml',
    }],
    region,
    state: 'Tamil Nadu',
    supplier_site: {id: 'site', name: 'Chennai'},
    supplier: {id: 'supplier', name: 'Chennai Supplier'},
    component: {id: 'component', name: 'Power IC'},
    bom_line: {id: 'line', name: 'BOM-1 Rev-A line 2'},
    finished_product: {id: 'product', name: 'Controller'},
    bom_source_reference: 'customer-bom.csv',
  }
  const warning = {
    evidence_id: 'alert',
    record_id: 'alert',
    evidence_type: 'OFFICIAL_WARNING',
    cap_status: 'Actual',
    message_type: 'Alert',
    scope: 'Public',
    headline: 'Heavy rain warning',
    severity: 'HIGH',
    event_status: 'ACTIVE',
    published_at: '2026-12-05T11:00:00Z',
    valid_from: '2026-12-05T12:00:00Z',
    valid_to: '2026-12-05T14:00:00Z',
    source_name: 'India Meteorological Department',
    source_url: 'https://cap-sources.s3.amazonaws.com/in-imd-en/alert.xml',
    areas: [{area_desc: 'Chennai'}],
    alert_category: 'Met',
    retrieved_at: '2026-12-05T12:00:00Z',
    source_feed_freshness: 'FRESH',
    lifecycle_status: 'ACTIVE',
    source_payload_sha256: 'abc123',
    geography_matches: [{
      original_source_geography: {area_desc: 'Chennai'},
      matched_lgd_district_code: '1',
      matched_state_lgd_code: '33',
      matching_method: 'EXACT_LGD_DISTRICT_CODE',
      resolution_confidence: 'HIGH',
      resolution_status: 'RESOLVED',
      reason: null,
    }],
    provenance: ['OFFICIAL_IMD_CAP'],
    exposure: {
      status: 'POTENTIAL_BOM_EXPOSURE',
      event_status: 'ACTIVE',
      matched_regions: [region],
      matched_bom_line_count: 1,
      affected_component_count: 1,
      affected_product_count: 1,
      affected_components: [{id: 'component', name: 'Power IC'}],
      affected_products: [{id: 'product', name: 'Controller'}],
      paths: [path],
      uncertainty: ['Site location is customer-provided.'],
    },
  }
  const groups = {
    current_observations: [],
    forecasts: [],
    official_warnings: warnings.length ? warnings : [warning],
    news_reports: [],
    operational_event_candidates: [],
    confirmed_disruptions: [],
  }
  return {
    workspace_id: 'demo',
    generated_at: '2026-12-05T12:00:00Z',
    evidence_groups: groups,
    evidence_count: groups.official_warnings.length,
    summary: {
      current_observation_count: 0,
      forecast_count: 0,
      official_warning_count: groups.official_warnings.length,
      news_report_count: 0,
      operational_event_candidate_count: 0,
      confirmed_disruption_count: 0,
      potential_bom_path_count: 1,
      affected_customer_component_count: 1,
      affected_finished_product_count: 1,
      unresolved_location_count: 0,
    },
    sources: {
      imd_cap: {
        provider: 'IMD_CAP_RSS',
        source_name: 'India Meteorological Department',
        source_url: 'https://cap-sources.s3.amazonaws.com/in-imd-en/rss.xml',
        documentation_url: 'https://mausam.imd.gov.in/Forecast/marquee_data/API_doc.pdf',
        source_page: 'https://mausam.imd.gov.in/',
        status: imdStatus,
        freshness: imdStatus === 'STALE' ? 'STALE' : 'FRESH',
        fetched_at: '2026-12-05T12:00:00Z',
        last_build_at: '2026-09-27T07:56:07Z',
        warning_count: groups.official_warnings.length,
        archive_status: 'AVAILABLE',
        archived_alert_count: 2,
        archived_payload_count: 3,
        warnings: [],
        errors: [],
        truncated: false,
      },
      forecast_reference: {status: 'AVAILABLE'},
      geography: {
        state_count: 28,
        union_territory_count: 8,
        district_count: 1,
        industrial_cluster_count: 0,
        port_count: 0,
      },
    },
    geography: {
      regions: [region],
      states: [{
        ...region,
        region_id: 'IN:LGD:33',
        region_type: 'STATE',
        name: 'Tamil Nadu',
        parent_region_id: null,
      }],
      districts: [region],
      industrial_clusters: [],
      ports: [],
      logistics_locations: [],
    },
    unresolved_locations: [],
    unresolved_locations_truncated: false,
    graph: {},
    matching_contract: {},
    limitations: ['State warnings do not expand to all suppliers.'],
  }
}

function evidencePackResponse() {
  const alertSource = {
    record_id: 'ALERT-IMD-01',
    record_type: 'OFFICIAL_ALERT_SOURCE_CATALOG_ENTRY',
    name: 'District-wise Warnings',
    risk_propagation_enabled: false,
    is_live_alert: false,
    provenance: {
      source_name: 'India Meteorological Department',
      source_url: 'https://api.imd.gov.in/api/v1/districtwarning',
      source_published_date: null,
      retrieval_date: '2026-12-06',
      evidence_class: 'OFFICIAL_ALERT_SOURCE_CATALOG',
      location_precision: 'district',
      verification_status: 'OFFICIAL_SOURCE_CATALOG_ONLY_NO_ALERT_RECORD',
      caveats: [],
    },
  }
  return {
    pack_name: 'SupplyBeacon India Supply-Chain Evidence Pack',
    snapshot_date: '2026-12-06',
    mode: 'READ_ONLY_DRY_RUN',
    validation: {
      status: 'VALID_WITH_UNRESOLVED_RECORDS',
      errors: [],
      warnings: ['Two source district-name variants remain unresolved.'],
      files: [],
      raw_sources_immutable: true,
      active_geography_files_modified: false,
    },
    lgd_district_master: {
      available: true,
      record_count: 790,
      canonical_identity: 'EXACT_STATE_CODE_AND_DISTRICT_CODE',
    },
    district_registry: {
      status: 'AVAILABLE',
      verified_district_count: 790,
      state_count_with_districts: 36,
      state_count: 36,
      resolved_candidate_count: 7,
      unresolved_candidate_count: 2,
      source_name: 'Ministry of Panchayati Raj — Local Government Directory (LGD)',
      source_url: 'https://lgdirectory.gov.in/globalviewdistrictforcitizen.do',
      source_updated_at: '2026-12-06T12:00:00+05:30',
      retrieved_at: '2026-12-06T14:08:42.295+05:30',
      source_file_name: 'india_lgd_districts_source.csv',
      source_file_sha256: '042fd48a53adc9b8ad062a4af21d34bea2e3b1314218319381967ab03adbc0b1',
      source_workbook_name: 'LGD - Local Government Directory, Government of IndiaUX4G Accessibility Tool.xlsx',
      source_workbook_sha256: '214ff0ac1da3409ad769acbdd7f3a1b1de5be7512e8154cc580f8341a5c5e771',
      freshness: 'FRESH',
      age_days: 0,
      registry_path: 'data/india_geography/lgd/normalized/india_lgd_districts_current.csv',
      validation_errors: [],
      candidate_mapping_errors: [],
      candidate_resolutions: [],
      limitations: ['Two candidate names require source-backed manual review.'],
    },
    summary: {
      operational_major_ports: 12,
      operational_otmp_ports: 68,
      notified_major_ports: 2,
      under_construction_ports: 4,
      emc_cfc_approved_candidates: 13,
      semiconductor_approved_candidates: 12,
      sez_approval_records: 5,
      district_name_candidates: 9,
      verified_district_count: 790,
      resolved_district_candidates: 7,
      alert_source_catalog_entries: 15,
      live_alert_records_in_pack: 0,
    },
    ports_by_status: {},
    emc_cfc_projects: [],
    semiconductor_projects: [],
    sez_approvals: [],
    approval_for_relations: [],
    district_name_candidates: [
      {
        record_id: 'DIST-SEED-01',
        record_type: 'OFFICIAL_PROJECT_LOCATION_TEXT_CANDIDATE',
        district_name_source_exact: 'YSR District',
        state_or_ut_source_exact: 'Andhra Pradesh',
        resolution: {
          status: 'UNRESOLVED_NAME_VARIANT_REQUIRES_REVIEW',
          region_id: null,
          canonical_name: null,
          state_lgd_code: '28',
          lgd_district_code: null,
          reason: 'No exact State/UT and district-name match.',
        },
        risk_propagation_enabled: false,
        provenance: {
          source_name: 'PIB',
          source_url: 'https://www.pib.gov.in/PressReleasePage.aspx?id=1',
          verification_status: 'UNRESOLVED_NAME_VARIANT_REQUIRES_REVIEW',
          caveats: [],
        },
      },
      {
        record_id: 'DIST-SEED-02',
        record_type: 'OFFICIAL_PROJECT_LOCATION_TEXT_CANDIDATE',
        district_name_source_exact: 'Nuh District',
        state_or_ut_source_exact: 'Haryana',
        resolution: {
          status: 'RESOLVED_EXACT_NAME_AND_STATE_CODE',
          region_id: 'IN:LGD:DISTRICT:6:604',
          canonical_name: 'Nuh',
          state_lgd_code: '6',
          lgd_district_code: '604',
          reason: 'Unique exact district name within exact State LGD code.',
        },
        risk_propagation_enabled: false,
        provenance: {
          source_name: 'PIB',
          source_url: 'https://www.pib.gov.in/PressReleasePage.aspx?id=2',
          verification_status: 'RESOLVED_EXACT_NAME_AND_STATE_CODE',
          caveats: [],
        },
      },
    ],
    sachet_scope_candidates: [],
    official_alert_sources: [alertSource],
    source_catalog: [],
    risk_propagation: {
      enabled: false,
      reason: 'No verified supplier/BOM or disruption relationships.',
    },
  }
}

function harness(initialData) {
  const states = []
  const effects = []
  const requests = []
  let cursor = 0
  let effectsRun = false
  const node = (type, props) => ({type, props: props || {}})
  const jsxRuntime = {jsx: node, jsxs: node, Fragment: 'fragment'}
  const icons = new Proxy({}, {get: () => () => null})
  const exports = {}
  const source = fs.readFileSync(require.resolve('../src/components/regional/IndiaRegionalRiskPage.tsx'), 'utf8')
  const compiled = ts.transpileModule(source, {
    compilerOptions: {module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX},
  }).outputText
  vm.runInNewContext(compiled, {
    exports,
    require(name) {
      if (name === 'react') return {
        useState(initial) {
          const index = cursor++
          if (!(index in states)) states[index] = typeof initial === 'function' ? initial() : initial
          return [states[index], next => {
            states[index] = typeof next === 'function' ? next(states[index]) : next
          }]
        },
        useMemo: callback => callback(),
        useEffect(effect) {
          if (!effectsRun) effects.push(effect)
        },
      }
      if (name === 'lucide-react') return icons
      if (name === 'react/jsx-runtime') return jsxRuntime
      if (name === '../../services/supplyBeaconApi') return {
        getIndiaRegionalIntelligence: async (workspace, filters) => {
          requests.push({workspace, filters})
          return initialData
        },
        getIndiaEvidencePack: async () => evidencePackResponse(),
      }
      throw new Error(`Unexpected import: ${name}`)
    },
    localStorage: {getItem: () => 'demo', setItem: () => {}},
    Intl,
    Date,
    console,
  })

  function renderTree(element) {
    if (element === null || element === undefined || typeof element === 'boolean') return null
    if (Array.isArray(element)) return element.map(renderTree)
    if (typeof element !== 'object') return {text: String(element)}
    if (typeof element.type === 'function') return renderTree(element.type(element.props))
    const children = renderTree(element.props?.children)
    return {tag: element.type, props: element.props || {}, children}
  }
  function render() {
    cursor = 0
    return renderTree(exports.default())
  }
  function runEffects() {
    effectsRun = true
    for (const effect of effects) effect()
  }
  return {render, runEffects, requests}
}

function text(tree) {
  if (!tree) return ''
  if (Array.isArray(tree)) return tree.map(text).join(' ')
  return `${tree.text || ''} ${text(tree.children)}`
}

function find(tree, predicate) {
  if (!tree) return null
  if (Array.isArray(tree)) {
    for (const item of tree) {
      const match = find(item, predicate)
      if (match) return match
    }
    return null
  }
  if (predicate(tree)) return tree
  return find(tree.children, predicate)
}

const settle = () => new Promise(resolve => setImmediate(resolve))

test('regional page retains stale IMD warnings but hides current BOM exposure', async () => {
  const app = harness(regionalResponse({imdStatus: 'STALE'}))
  app.render()
  app.runEffects()
  await settle()
  const output = text(app.render())

  assert.match(output, /IMD feed is stale/)
  assert.match(output, /Heavy rain warning/)
  assert.match(output, /source feed is stale or unavailable/)
  assert.doesNotMatch(output, /Chennai Supplier/)
  assert.doesNotMatch(output, /BOM-1 Rev-A line 2/)
  assert.match(output, /Potential geographic exposure only/)
  assert.match(output, /no disruption is confirmed by this warning/i)
  assert.match(output, /Evidence archive\s+AVAILABLE/)
  assert.match(output, /2\s+alert messages/)
  assert.match(output, /LGD district 1/)
  assert.match(output, /EXACT_LGD_DISTRICT_CODE\s+·\s+HIGH/)
  assert.match(output, /Archived source SHA-256:\s+abc123/)
  assert.match(output, /Potential BOM paths\s+0/)
  assert.equal(app.requests.length, 1)
})

test('regional page renders sourced BOM paths only for a fresh feed', async () => {
  const app = harness(regionalResponse({imdStatus: 'AVAILABLE'}))
  app.render()
  app.runEffects()
  await settle()
  const output = text(app.render())

  assert.match(output, /Evidence-backed BOM paths/)
  assert.match(output, /Chennai Supplier/)
  assert.match(output, /Power IC/)
  assert.match(output, /BOM-1 Rev-A line 2/)
})

test('stale empty IMD response is not presented as a warning-free current state', async () => {
  const empty = regionalResponse({imdStatus: 'STALE'})
  empty.evidence_groups.official_warnings = []
  empty.summary.official_warning_count = 0
  const app = harness(empty)
  app.render()
  app.runEffects()
  await settle()
  const output = text(app.render())

  assert.match(output, /No alerts were returned by the configured feed/)
  assert.match(output, /not evidence that there are no current warnings/)
})

test('applying geographic evidence filters calls the real regional API with selected values', async () => {
  const app = harness(regionalResponse())
  app.render()
  app.runEffects()
  await settle()
  let tree = app.render()
  const selects = []
  const visit = current => {
    if (!current) return
    if (Array.isArray(current)) return current.forEach(visit)
    if (current.tag === 'select') selects.push(current)
    visit(current.children)
  }
  visit(tree)
  selects[0].props.onChange({target: {value: 'Tamil Nadu'}})
  selects[3].props.onChange({target: {value: 'OFFICIAL_WARNING'}})
  tree = app.render()
  const form = find(tree, item => item.tag === 'form')
  form.props.onSubmit({preventDefault() {}})
  await settle()

  assert.equal(app.requests.length, 2)
  assert.equal(app.requests[1].workspace, 'demo')
  assert.equal(app.requests[1].filters.state, 'Tamil Nadu')
  assert.equal(app.requests[1].filters.evidence_type, 'OFFICIAL_WARNING')
})

test('regional page shows pack provenance separately from live warning records', async () => {
  const app = harness(regionalResponse())
  app.render()
  app.runEffects()
  await settle()
  const output = text(app.render())

  assert.match(output, /India evidence pack/)
  assert.match(output, /790\s+verified districts/)
  assert.match(output, /7\s+of\s+9\s+candidates resolved/)
  assert.match(output, /Workbook:\s+LGD - Local Government Directory/)
  assert.match(output, /SHA-256 214ff0ac1da3409ad769acbdd7f3a1b1de5be7512e8154cc580f8341a5c5e771/)
  assert.match(output, /YSR District, Andhra Pradesh/)
  assert.match(output, /district code unresolved/)
  assert.match(output, /State\s+6\s+·\s+District\s+604/)
  assert.match(output, /Official disruption-source catalogue/)
  assert.match(output, /source endpoints, not current warning records/)
  assert.match(output, /OFFICIAL_SOURCE_CATALOG_ONLY_NO_ALERT_RECORD/)
  assert.match(output, /Not eligible for risk propagation/)
})
