import { FormEvent, useEffect, useMemo, useState } from 'react'
import { AlertTriangle, ExternalLink, MapPin, RefreshCw, ShieldCheck } from 'lucide-react'
import {
  getIndiaEvidencePack,
  getIndiaRegionalIntelligence,
} from '../../services/supplyBeaconApi'
import type {
  IndiaEvidencePackRecord,
  IndiaEvidencePackResponse,
  IndiaRegionalEvidence,
  IndiaRegionalFilters,
  IndiaRegionalPath,
  IndiaRegionalResponse,
} from '../../services/supplyBeaconApi'

const evidenceTypes = [
  ['All evidence types', ''],
  ['Current observations', 'CURRENT_OBSERVATION'],
  ['Forecasts', 'FORECAST'],
  ['Official IMD warnings', 'OFFICIAL_WARNING'],
  ['News reports', 'NEWS_REPORT'],
  ['Operational candidates', 'OPERATIONAL_EVENT_CANDIDATE'],
  ['Confirmed disruptions', 'CONFIRMED_OPERATIONAL_DISRUPTION'],
] as const

const text = (value: unknown) => typeof value === 'string' || typeof value === 'number'
  ? String(value)
  : ''
const readableError = (error: unknown) => error instanceof Error
  ? error.message
  : 'India regional intelligence could not be loaded.'
const dateLabel = (value?: string | null) => {
  if (!value) return 'Not provided'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}
const statusClass = (value?: string) => (value || 'unknown').toLowerCase().replace(/[^a-z0-9-]/g, '-')

function Counter({label, value}:{label:string;value:number|undefined}) {
  return <div className="card regional-counter"><small>{label}</small><strong>{value ?? 'Unavailable'}</strong></div>
}

function SourceStatus({data}:{data:IndiaRegionalResponse}) {
  const feed = data.sources.imd_cap
  const geography = data.sources.geography
  const ingestion = feed.ingestion_health
  return (
    <section className="regional-source-grid">
      <article className={`card regional-source-card source-${statusClass(feed.status)}`}>
        <div className="regional-source-heading"><ShieldCheck/><strong>Official IMD CAP warnings</strong></div>
        <span className={`badge regional-status ${statusClass(feed.status)}`}>{feed.status} · {feed.freshness}</span>
        <small>Feed built {dateLabel(feed.last_build_at)} · fetched {dateLabel(feed.fetched_at)}</small>
        <small>
          Evidence archive {feed.archive_status || 'NOT_RECORDED'} · {feed.archived_alert_count ?? 'Unavailable'} alert messages · {feed.archived_payload_count ?? 'Unavailable'} source payloads
        </small>
        {ingestion && <>
          <small>Scheduled poll {ingestion.last_status} · attempted {dateLabel(ingestion.last_attempted_at)} · last successful {dateLabel(ingestion.last_successful_at)}</small>
          <small>Last poll: {ingestion.new_alert_count} new · {ingestion.updated_alert_count} updated · {ingestion.cancelled_alert_count} cancelled · {(ingestion.archive_size_bytes / (1024 * 1024)).toFixed(2)} MiB archived</small>
          {ingestion.last_error && <p className="regional-source-error">Last ingestion error: {ingestion.last_error}</p>}
        </>}
        {feed.archive_error && <p className="regional-source-error">{feed.archive_error}</p>}
        <a href={feed.source_url} target="_blank" rel="noreferrer">Open IMD alert feed <ExternalLink/></a>
        {feed.errors.map((error, index) => <p className="regional-source-error" key={`${index}-${error}`}>{error}</p>)}
      </article>
      <article className="card regional-source-card">
        <div className="regional-source-heading"><MapPin/><strong>Geography source coverage</strong></div>
        <div className="regional-coverage">
          <span>{text(geography.state_count)} states</span>
          <span>{text(geography.union_territory_count)} UTs</span>
          <span>{text(geography.district_count)} districts</span>
          <span>{text(geography.industrial_cluster_count)} clusters</span>
          <span>{text(geography.port_count)} ports</span>
          <span>{text(geography.logistics_location_count)} graph locations</span>
        </div>
        <small>
          LGD supplies the State/UT codes. Existing graph locations retain their recorded attribution; they are not independently geocoded.
          District, cluster, and port records require an official-source geography CSV.
        </small>
        <a href="https://lgdirectory.gov.in/" target="_blank" rel="noreferrer">Local Government Directory <ExternalLink/></a>
      </article>
    </section>
  )
}

function PathCard({path}:{path:IndiaRegionalPath}) {
  const names = [
    text(path.region.name),
    text(path.supplier_site.name),
    text(path.supplier.name),
    text(path.component.name),
    text(path.bom_line.name),
    text(path.finished_product.name),
  ]
  return (
    <details className="regional-path">
      <summary>{names.filter(Boolean).join(' → ')}</summary>
      <ol>{path.relationships.map((edge, index) => (
        <li key={`${path.path_id}-${index}`}>
          <strong>{edge.relationship}</strong>
          <span>{edge.provenance}{edge.traversal_direction === 'REVERSE' ? ' · traversed in reverse' : ''}</span>
          {edge.source_reference && <small>Evidence: {edge.source_reference}</small>}
        </li>
      ))}</ol>
      <small>Customer BOM source: {path.bom_source_reference || 'Not provided'}</small>
    </details>
  )
}

function WarningCard({warning, feedCurrent}:{warning:IndiaRegionalEvidence;feedCurrent:boolean}) {
  const warningCurrent = feedCurrent
    && (!warning.source_feed_freshness || warning.source_feed_freshness === 'FRESH')
    && (!warning.lifecycle_status || warning.lifecycle_status === 'ACTIVE')
    && (!warning.archive_status || warning.archive_status === 'AVAILABLE')
    && warning.source_payload_archived !== false
    && (!warning.archive_geography_resolution_status
      || ['AVAILABLE', 'NOT_APPLICABLE'].includes(warning.archive_geography_resolution_status))
  const exposure = warningCurrent ? warning.exposure : undefined
  const actionableCapMessage = warning.cap_status?.toLowerCase() === 'actual'
    && ['alert', 'update'].includes((warning.message_type || '').toLowerCase())
    && warning.scope?.toLowerCase() === 'public'
  const areas = warning.areas?.map(area => area.area_desc).filter(Boolean).join(', ') || warning.location || 'Unresolved area'
  return (
    <article className="card regional-evidence-card">
      <div className="regional-evidence-heading">
        <div>
          <p className="eyebrow">{actionableCapMessage
            ? 'OFFICIAL IMD WARNING'
            : `IMD CAP ${(warning.message_type || 'MESSAGE').toUpperCase()} · ${(warning.cap_status || 'DETAILS UNAVAILABLE').toUpperCase()}`}</p>
          <h3>{warning.headline || warning.title || 'IMD weather warning'}</h3>
        </div>
        <span className={`badge regional-status ${statusClass(warning.severity)}`}>{warning.severity || 'UNKNOWN'}</span>
      </div>
      <div className="regional-warning-meta">
        <span><b>Scope</b> {areas}</span>
        {warning.sender && <span><b>Issuer</b> {warning.sender}</span>}
        <span><b>Validity</b> {dateLabel(warning.valid_from || warning.event_start)} – {dateLabel(warning.valid_to || warning.event_end)}</span>
        <span><b>Published</b> {dateLabel(warning.published_at)}</span>
        {warning.source_updated_at && <span><b>Source update</b> {dateLabel(warning.source_updated_at)}</span>}
        <span><b>Status</b> {warning.event_status || 'UNKNOWN'}</span>
        {warning.alert_category && <span><b>Category</b> {warning.alert_category}</span>}
        {warning.lifecycle_status && <span><b>CAP lifecycle</b> {warning.lifecycle_status.replace(/_/g, ' ')}</span>}
        {warning.source_feed_freshness && <span><b>Feed freshness</b> {warning.source_feed_freshness}</span>}
        {warning.retrieved_at && <span><b>Retrieved</b> {dateLabel(warning.retrieved_at)}</span>}
      </div>
      {warning.description && <p className="muted">{warning.description}</p>}
      {!!warning.geography_matches?.length && (
        <div className="regional-geography-matches">
          <strong>Source geography resolution</strong>
          {warning.geography_matches.map((match, index) => (
            <small key={`${warning.record_id || warning.evidence_id}-geo-${index}`}>
              {text(match.original_source_geography.area_desc) || 'Unlabelled source area'}
              {' · '}
              {match.matched_lgd_district_code
                ? `LGD district ${match.matched_lgd_district_code}`
                : match.resolution_status.replace(/_/g, ' ')}
              {' · '}{match.matching_method} · {match.resolution_confidence}
              {match.reason ? ` · ${match.reason}` : ''}
            </small>
          ))}
        </div>
      )}
      <div className="regional-exposure-summary">
        <strong>{exposure?.affected_component_count || 0} customer components</strong>
        <span>{exposure?.affected_product_count || 0} finished products · {exposure?.matched_bom_line_count || 0} BOM lines</span>
        <span className="regional-no-confirmation">Potential geographic exposure only; no disruption is confirmed by this warning.</span>
      </div>
      {!!exposure?.paths.length && (
        <div className="regional-path-list">
          <h4>Evidence-backed BOM paths</h4>
          {exposure.paths.map(path => <PathCard key={path.path_id} path={path}/>)}
        </div>
      )}
      {!exposure?.paths.length && (
        <p className="regional-unresolved-note">
          {!feedCurrent
            ? 'The IMD source feed is stale or unavailable; retained alert evidence is not current exposure.'
            : !warningCurrent
              ? warning.lifecycle_reason || 'This alert is stale, cancelled, superseded, or not archived; it is not current exposure.'
              : exposure?.eligibility_reason || (exposure?.status === 'NOT_CURRENTLY_ELIGIBLE'
            ? 'This warning is expired or has unknown validity; it is not shown as current exposure.'
            : 'No complete district-to-BOM dependency path was established.')}
        </p>
      )}
      <div className="regional-evidence-footer">
        <span>Source: {warning.source_name || 'IMD'} · {warning.provenance?.join(', ') || 'OFFICIAL_IMD_CAP'}</span>
        {warning.source_payload_sha256 && (
          <small>Archived source SHA-256: {warning.source_payload_sha256}</small>
        )}
        {warning.source_url && <a href={warning.source_url} target="_blank" rel="noreferrer">Source reference <ExternalLink/></a>}
      </div>
    </article>
  )
}

function EvidenceList({title, rows, emptyText}:{title:string;rows:IndiaRegionalEvidence[];emptyText:string}) {
  return (
    <section className="card regional-evidence-group">
      <div className="card-title"><h3>{title}</h3><span className="badge">{rows.length}</span></div>
      {rows.length ? rows.map(row => (
        <article className="regional-simple-evidence" key={row.evidence_id}>
          <div><strong>{row.title || row.headline || 'Untitled evidence'}</strong><small>{row.location || row.area_desc || 'Location unresolved'}</small></div>
          <span className={`badge regional-status ${statusClass(row.severity)}`}>{row.severity || row.event_status || 'UNKNOWN'}</span>
          <small>{row.evidence_type.replace(/_/g, ' ')} · published {dateLabel(row.published_at)} · observed {dateLabel(row.observed_at)}</small>
          <small>Validity {dateLabel(row.event_start)} – {dateLabel(row.event_end)}</small>
          {row.source_url && <a href={row.source_url} target="_blank" rel="noreferrer">{row.source_name || 'Source'} <ExternalLink/></a>}
        </article>
      )) : <p className="muted">{emptyText}</p>}
    </section>
  )
}

function EvidencePackCard({record}:{record:IndiaEvidencePackRecord}) {
  const provenance = record.provenance
  const resolution = record.district_resolution || record.resolution
  const resolutionStatus = text(
    record.resolution_status || record.location_resolution_status || record.location_resolution,
  )
  const status = text(record.status_as_of_source || record.approval_status || record.operational_status || resolution?.status)
  const approvalStatus = text(record.approval_status)
  const operationalStatus = text(record.operational_status)
  const location = [
    text(record.district_name_source_exact),
    text(record.state_or_ut || record.state_or_ut_source_exact),
  ].filter(Boolean).join(', ')
  const referencePage = text(record.source_reference_page)
  const extraCaveats = provenance.caveats || []
  return (
    <article className="regional-pack-record">
      <div className="regional-pack-record-heading">
        <div>
          <strong>{text(record.name) || record.record_id}</strong>
          <small>{record.record_id} · {record.record_type.replace(/_/g, ' ')}</small>
        </div>
        {status && <span className={`badge regional-status ${statusClass(status)}`}>{status.replace(/_/g, ' ')}</span>}
      </div>
      {(approvalStatus || operationalStatus) && (
        <div className="regional-pack-record-statuses">
          {approvalStatus && <span><b>Approval:</b> {approvalStatus.replace(/_/g, ' ')}</span>}
          {operationalStatus && <span><b>Operational status:</b> {operationalStatus.replace(/_/g, ' ')}</span>}
        </div>
      )}
      {location && <small><b>Source location:</b> {location}</small>}
      {resolution && (
        <small className="regional-pack-resolution">
          District resolution: {resolution.status.replace(/_/g, ' ')} · {resolution.reason}
        </small>
      )}
      {record.resolution?.state_lgd_code && (
        <small className="regional-pack-resolution">
          LGD identity: State {record.resolution.state_lgd_code}
          {record.resolution.lgd_district_code
            ? ` · District ${record.resolution.lgd_district_code}`
            : ' · district code unresolved'}
        </small>
      )}
      {!resolution && resolutionStatus && (
        <small className="regional-pack-resolution">
          Location resolution: {resolutionStatus.replace(/_/g, ' ')}
          {record.resolution_reason ? ` · ${text(record.resolution_reason)}` : ''}
        </small>
      )}
      <div className="regional-pack-provenance">
        <span>Evidence: {text(provenance.evidence_class) || 'Not classified'}</span>
        <span>Verification: {text(provenance.verification_status) || 'Not provided'}</span>
        <span>Location precision: {text(provenance.location_precision) || 'Not provided'}</span>
        <span>Published: {dateLabel(provenance.source_published_date)}</span>
        <span>Retrieved: {dateLabel(provenance.retrieval_date)}</span>
        {provenance.source_name && <span>Source: {provenance.source_name}</span>}
      </div>
      {extraCaveats.map((caveat, index) => (
        <small className="regional-pack-caveat" key={`${record.record_id}-caveat-${index}`}>{caveat}</small>
      ))}
      <div className="regional-pack-footer">
        <span>{record.risk_propagation_enabled ? 'Eligible for separately validated risk matching' : 'Not eligible for risk propagation'}</span>
        {provenance.source_url && (
          <a href={provenance.source_url} target="_blank" rel="noreferrer">
            Source record <ExternalLink/>
          </a>
        )}
        {referencePage && referencePage !== provenance.source_url && (
          <a href={referencePage} target="_blank" rel="noreferrer">
            Source documentation <ExternalLink/>
          </a>
        )}
      </div>
    </article>
  )
}

function EvidencePackGroup({title, note, rows}:{title:string;note?:string;rows:IndiaEvidencePackRecord[]}) {
  return (
    <details className="regional-pack-group">
      <summary><strong>{title}</strong><span className="badge">{rows.length}</span></summary>
      {note && <p className="muted">{note}</p>}
      <div className="regional-pack-record-list">
        {rows.length
          ? rows.map(record => <EvidencePackCard key={record.record_id} record={record}/>)
          : <p className="muted">No records in this category.</p>}
      </div>
    </details>
  )
}

function EvidencePackPanel({data}:{data:IndiaEvidencePackResponse}) {
  const summaryLabels: Array<[string,string]> = [
    ['operational_major_ports', 'Operational major ports'],
    ['operational_otmp_ports', 'Operational OTMP ports'],
    ['notified_major_ports', 'Notified, not operational'],
    ['under_construction_ports', 'Under construction'],
    ['emc_cfc_approved_candidates', 'Approved EMC/CFC candidates'],
    ['semiconductor_approved_candidates', 'Approved semiconductor projects'],
    ['sez_approval_records', 'SEZ approval records'],
    ['district_name_candidates', 'District-name candidates'],
    ['verified_district_count', 'Verified LGD districts'],
    ['resolved_district_candidates', 'Resolved candidates'],
    ['alert_source_catalog_entries', 'Official alert-source entries'],
    ['live_alert_records_in_pack', 'Live alert records in pack'],
  ]
  const portGroups: Array<[string,string]> = [
    ['operational_major', 'Operational major ports'],
    ['operational_otmp', 'Operational OTMP ports'],
    ['notified_major', 'Notified major ports — separate from operational ports'],
    ['under_construction', 'Under-construction ports — not operational'],
  ]
  const unresolved = data.district_name_candidates.filter(
    record => (record.district_resolution || record.resolution)?.region_id === null,
  ).length
  const registry = data.district_registry
  return (
    <section className="regional-pack-panel">
      <div className="regional-pack-heading">
        <div>
          <p className="eyebrow">SOURCE-ATTRIBUTED REFERENCE DATA</p>
          <h2>India evidence pack</h2>
          <p className="muted">
            Snapshot {data.snapshot_date || 'date not provided'} · Read-only dry run · No customer BOM data is read or changed.
          </p>
        </div>
        <span className={`badge regional-status ${statusClass(data.validation.status)}`}>{data.validation.status.replace(/_/g, ' ')}</span>
      </div>
      <div className="regional-pack-summary">
        {summaryLabels.map(([key,label]) => (
          <span key={key}><b>{data.summary[key] ?? 0}</b>{label}</span>
        ))}
      </div>
      <div className="regional-pack-notice" role="note">
        <strong>Evidence, not operational truth</strong>
        <p>
          Project approvals and source catalogues are not live alerts or confirmed disruptions.
          Facilities are not treated as verified suppliers; no supplier, component, BOM, inventory,
          or risk-propagation relationships were created.
        </p>
      </div>
      {!data.lgd_district_master.available && (
        <div className="regional-pack-notice regional-pack-unresolved" role="status">
          <strong>District identities remain unresolved</strong>
          <p>
            No current LGD district master is bundled. {unresolved} district-name candidates are unresolved;
            state-only locations are not joined to districts or supplier sites.
          </p>
        </div>
      )}
      <div className="regional-pack-registry">
        <div className="regional-pack-registry-heading">
          <strong>Authoritative district registry</strong>
          <span className={`badge regional-status ${statusClass(registry.status)}`}>
            {registry.status.replace(/_/g, ' ')} · {registry.freshness}
          </span>
        </div>
        <div className="regional-pack-registry-stats">
          <span><b>{registry.verified_district_count}</b> verified districts</span>
          <span><b>{registry.resolved_candidate_count}</b> of {registry.resolved_candidate_count + registry.unresolved_candidate_count} candidates resolved</span>
          <span><b>{registry.state_count_with_districts}</b> / {registry.state_count} States/UTs covered</span>
          <span>Snapshot age: {registry.age_days === null ? 'Unknown' : `${registry.age_days} days`}</span>
        </div>
        <small>
          {registry.source_name} · Source updated {dateLabel(registry.source_updated_at)} · Retrieved {dateLabel(registry.retrieved_at)}
        </small>
        {registry.source_workbook_name && (
          <small>
            Workbook: {registry.source_workbook_name}
            {registry.source_workbook_sha256 && ` · SHA-256 ${registry.source_workbook_sha256}`}
          </small>
        )}
        <a href={registry.source_url} target="_blank" rel="noreferrer">Open official LGD district listing <ExternalLink/></a>
        {registry.validation_errors.map((error, index) => (
          <p className="regional-source-error" key={`registry-validation-${index}`}>{error}</p>
        ))}
        {registry.candidate_mapping_errors.map((error, index) => (
          <p className="regional-source-error" key={`candidate-mapping-${index}`}>{error}</p>
        ))}
        {registry.limitations.map((limitation, index) => (
          <p className="regional-pack-caveat" key={`registry-limitation-${index}`}>{limitation}</p>
        ))}
      </div>
      {data.validation.errors.map((error, index) => (
        <p className="regional-source-error" key={`pack-error-${index}`}>{error}</p>
      ))}
      {data.validation.warnings.map((warning, index) => (
        <p className="regional-pack-caveat" key={`pack-warning-${index}`}>{warning}</p>
      ))}
      <details className="regional-pack-validation">
        <summary>Validation and source-file checks ({data.validation.files.length})</summary>
        <div className="regional-pack-file-list">
          {data.validation.files.map(file => (
            <div key={file.path}>
              <span>{file.path}</span>
              <span>
                {file.row_count}/{file.expected_row_count} rows · {file.status}
                {file.sha256 && ` · SHA-256 ${file.sha256}`}
              </span>
            </div>
          ))}
        </div>
      </details>
      <div className="regional-pack-groups">
        {portGroups.map(([key,title]) => (
          <EvidencePackGroup
            key={key}
            title={title}
            note={key === 'operational_major' || key === 'operational_otmp'
              ? 'Status is source-attributed; port records are not linked to districts, logistics sites, or customer suppliers.'
              : 'These records remain distinct from operational ports and do not create exposure.'}
            rows={data.ports_by_status[key] || []}
          />
        ))}
        <EvidencePackGroup
          title="EMC / CFC approved projects"
          note="Approval evidence is separate from operational status; programme-level production counts do not identify individual operational projects."
          rows={data.emc_cfc_projects}
        />
        <EvidencePackGroup
          title="Semiconductor approved project candidates"
          note="These are project/facility candidates, not verified suppliers or component sources."
          rows={data.semiconductor_projects}
        />
        <EvidencePackGroup
          title="SEZ regulatory and land approvals"
          note="Approvals do not establish an operational facility. APPROVAL_FOR links are shown only for exact source-identity matches."
          rows={data.sez_approvals}
        />
        <details className="regional-pack-group">
          <summary><strong>Exact SEZ approval-to-project relationships</strong><span className="badge">{data.approval_for_relations.length}</span></summary>
          {data.approval_for_relations.length
            ? <div className="regional-pack-record-list">
              {data.approval_for_relations.map((relation, index) => (
                <article className="regional-pack-record" key={`${relation.from}-${relation.to}-${index}`}>
                  <strong>{relation.from} → {relation.to} · {relation.relationship}</strong>
                  <small>Evidence: exact source identity match · {relation.provenance.source_name || 'Source name not provided'}</small>
                  {relation.provenance.source_url && (
                    <a href={relation.provenance.source_url} target="_blank" rel="noreferrer">Approval source <ExternalLink/></a>
                  )}
                  <small>Risk propagation: disabled</small>
                </article>
              ))}
            </div>
            : <p className="muted">No exact source-identity match was found; no APPROVAL_FOR relation was created.</p>}
        </details>
        <EvidencePackGroup
          title="District-name candidates and resolution results"
          note="Resolution requires an official source reference, exact State LGD code, and a unique exact district-name match. Unmatched variants remain unresolved; no risk links are created."
          rows={data.district_name_candidates}
        />
        <EvidencePackGroup
          title="SACHET State/UT feed-scope candidates"
          note="Source catalogue scope only; entries without LGD codes do not resolve to state records or represent alerts."
          rows={data.sachet_scope_candidates}
        />
        <EvidencePackGroup
          title="Official disruption-source catalogue"
          note="The pack contains source endpoints, not current warning records. Forecasts and warnings are not confirmed disruptions."
          rows={data.official_alert_sources}
        />
        <EvidencePackGroup
          title="Pack source catalogue"
          rows={data.source_catalog}
        />
      </div>
    </section>
  )
}

export default function IndiaRegionalRiskPage() {
  const [workspaceId, setWorkspaceId] = useState(
    () => localStorage.getItem('supplybeacon-bom-workspace') || 'demo',
  )
  const [filters, setFilters] = useState<IndiaRegionalFilters>({})
  const [data, setData] = useState<IndiaRegionalResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [evidencePack, setEvidencePack] = useState<IndiaEvidencePackResponse | null>(null)
  const [packLoading, setPackLoading] = useState(false)
  const [packError, setPackError] = useState('')

  const load = async (nextFilters: IndiaRegionalFilters = filters) => {
    setLoading(true)
    setError('')
    try {
      setData(await getIndiaRegionalIntelligence(workspaceId.trim(), nextFilters))
      localStorage.setItem('supplybeacon-bom-workspace', workspaceId.trim())
    } catch (requestError) {
      setError(readableError(requestError))
    } finally {
      setLoading(false)
    }
  }

  const loadEvidencePack = async () => {
    setPackLoading(true)
    setPackError('')
    try {
      setEvidencePack(await getIndiaEvidencePack())
    } catch (requestError) {
      setPackError(readableError(requestError))
    } finally {
      setPackLoading(false)
    }
  }

  useEffect(() => {
    void load({})
    void loadEvidencePack()
  }, [])

  const groups = data?.evidence_groups
  const allEvidence = useMemo(
    () => groups ? Object.values(groups).flat() : [],
    [groups],
  )
  const hasStaleFeed = data?.sources.imd_cap.status === 'STALE'
  const feedFresh = data?.sources.imd_cap.status === 'AVAILABLE'
    && data.sources.imd_cap.freshness === 'FRESH'
  const noCurrentWarnings = !groups?.official_warnings.length
  const currentPotentialBomPathCount = feedFresh
    ? data?.summary.potential_bom_path_count
    : 0

  const submitFilters = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    void load(filters)
  }

  return (
    <div className="india-regional-page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">INDIA REGIONAL RISK INTELLIGENCE</p>
          <h1>Regional disruption → customer BOM</h1>
          <p className="muted">Official warning scope is matched to customer sites only through exact, sourced geography and BOM relationships.</p>
        </div>
        <button className="secondary" disabled={loading || packLoading} onClick={() => {
          void load()
          void loadEvidencePack()
        }}>
          <RefreshCw/> {loading || packLoading ? 'Refreshing…' : 'Refresh evidence'}
        </button>
      </div>

      <section className="card regional-workspace">
        <label>Customer BOM workspace
          <input value={workspaceId} maxLength={80} onChange={event => setWorkspaceId(event.target.value)} />
        </label>
        <small>
          Workspace IDs partition data; they are not an authorization boundary.
          {data && ` Showing response for workspace ${data.workspace_id}.`}
        </small>
      </section>

      {data && <SourceStatus data={data}/>}
      {packError && <div className="scenario-warning-card regional-error" role="alert">
        <AlertTriangle/><div><strong>{evidencePack ? 'Evidence-pack refresh failed; showing the previous report' : 'Evidence pack unavailable'}</strong><p>{packError}</p></div>
        <button className="secondary compact-btn" disabled={packLoading} onClick={() => void loadEvidencePack()}>Retry</button>
      </div>}
      {packLoading && !evidencePack && <div className="regional-skeleton" role="status"><i/><i/></div>}
      {evidencePack && <EvidencePackPanel data={evidencePack}/>}
      {error && <div className="scenario-warning-card regional-error" role="alert">
        <AlertTriangle/><div><strong>{data ? 'Refresh failed; showing the previous response' : 'Regional intelligence unavailable'}</strong><p>{error}</p></div>
        <button className="secondary compact-btn" disabled={loading} onClick={() => void load()}>Retry</button>
      </div>}
      {loading && !data && <div className="regional-skeleton" role="status"><i/><i/><i/></div>}

      {data && (
        <>
          {hasStaleFeed && (
            <div className="scenario-warning-card regional-stale" role="status">
              <AlertTriangle/><div><strong>IMD feed is stale</strong><p>The feed returned {data.sources.imd_cap.warning_count} items, but its last-build timestamp is old. This cannot establish that no current warning exists.</p></div>
            </div>
          )}
          {data.sources.imd_cap.status === 'UNKNOWN' && (
            <div className="scenario-warning-card regional-stale" role="status">
              <AlertTriangle/><div><strong>IMD feed freshness is unknown</strong><p>The source did not provide a usable feed timestamp, so a warning-free current state cannot be established.</p></div>
            </div>
          )}
          {data.sources.imd_cap.status === 'UNAVAILABLE' && (
            <div className="scenario-warning-card regional-stale" role="status">
              <AlertTriangle/><div><strong>IMD warnings are unavailable</strong><p>Other evidence categories remain separate; no warning-free status is inferred.</p></div>
            </div>
          )}
          <div className="regional-counters">
            <Counter label="Current observations" value={data.summary.current_observation_count}/>
            <Counter label="Forecast records" value={data.summary.forecast_count}/>
            <Counter label="Official IMD warnings" value={data.summary.official_warning_count}/>
            <Counter label="News reports" value={data.summary.news_report_count}/>
            <Counter label="Confirmed disruptions" value={data.summary.confirmed_disruption_count}/>
            <Counter label="Potential BOM paths" value={currentPotentialBomPathCount}/>
          </div>

          <form className="card regional-filters" onSubmit={submitFilters}>
            <label>State / UT
              <select value={filters.state || ''} onChange={event => setFilters(current => ({...current,state:event.target.value}))}>
                <option value="">All states / UTs</option>
                {data.geography.states.map(region => <option key={region.region_id} value={region.name}>{region.name}</option>)}
              </select>
            </label>
            <label>District
              <select value={filters.district || ''} onChange={event => setFilters(current => ({...current,district:event.target.value}))}>
                <option value="">All districts</option>
                {data.geography.districts.map(region => <option key={region.region_id} value={region.name}>{region.name}</option>)}
              </select>
            </label>
            <label>Severity
              <select value={filters.severity || ''} onChange={event => setFilters(current => ({...current,severity:event.target.value}))}>
                <option value="">All severities</option>
                {['CRITICAL','HIGH','SEVERE','MODERATE','MEDIUM','LOW','MINOR','UNKNOWN'].map(value => <option key={value}>{value}</option>)}
              </select>
            </label>
            <label>Evidence source
              <select value={filters.evidence_type || ''} onChange={event => setFilters(current => ({...current,evidence_type:event.target.value}))}>
                {evidenceTypes.map(([label,value]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <button className="primary compact-btn" type="submit" disabled={loading}>Apply filters</button>
          </form>

          <section className="regional-warning-list">
            <div className="card-title"><div><p className="eyebrow">OFFICIAL WEATHER WARNINGS</p><h2>IMD CAP alerts</h2></div><span className="badge">{groups?.official_warnings.length || 0}</span></div>
            {groups?.official_warnings.length
              ? groups.official_warnings.map(warning => <WarningCard key={warning.evidence_id || warning.record_id} warning={warning} feedCurrent={feedFresh}/>)
              : <div className="card regional-empty" role="status">
                <strong>{noCurrentWarnings ? 'No alerts were returned by the configured feed' : 'No warnings match these filters'}</strong>
                <p>{!feedFresh
                  ? 'The feed is stale, unavailable, or has unknown freshness; this is not evidence that there are no current warnings.'
                  : 'No alerts are currently listed by the fresh IMD feed. Forecasts, observations, news reports, and confirmed disruptions are shown separately below.'}</p>
              </div>}
          </section>

          {groups && (
            <div className="regional-other-evidence">
              <EvidenceList title="Current weather observations" rows={groups.current_observations} emptyText="No current observation records are available in the retained snapshot."/>
              <EvidenceList title="Forecasts (separate from observations)" rows={groups.forecasts} emptyText="No forecast records are available."/>
              <EvidenceList title="News reports (not independent confirmation)" rows={groups.news_reports} emptyText="No news reports are available in the retained snapshot."/>
              <EvidenceList title="Operational event candidates" rows={groups.operational_event_candidates} emptyText="No rule-eligible operational candidates are available."/>
              <EvidenceList title="Confirmed operational disruptions" rows={groups.confirmed_disruptions} emptyText="No source explicitly marks a disruption as confirmed."/>
            </div>
          )}

          {!!data.unresolved_locations.length && (
            <section className="card regional-unresolved">
              <div className="card-title"><div><p className="eyebrow">LOCATION RESOLUTION</p><h3>Unresolved warning and supplier locations</h3></div><span className="badge">{data.unresolved_locations.length}</span></div>
              <p className="muted">Unresolved locations do not create exposure paths. State warnings are not expanded to all districts or suppliers.</p>
              {data.unresolved_locations.map((item, index) => (
                <div className="regional-unresolved-row" key={`${text(item.evidence_id)}-${index}`}>
                  <strong>{text(item.location) || 'Location not supplied'}</strong>
                  <span>{text(item.location_type)} · {text(item.resolution_status)}</span>
                  <small>{text(item.reason)}</small>
                </div>
              ))}
              {data.unresolved_locations_truncated && <small>Additional unresolved locations were omitted from this response.</small>}
            </section>
          )}

          <details className="card regional-methodology">
            <summary><strong>Matching rules and limitations</strong></summary>
            <ul>{data.limitations.map(item => <li key={item}>{item}</li>)}</ul>
            <p>Displayed evidence groups: {allEvidence.length}. Data generated {dateLabel(data.generated_at)}.</p>
          </details>
        </>
      )}
    </div>
  )
}
