import {useMemo, useState} from 'react'
import {Activity, CloudRain, Database, Newspaper, RefreshCw, ShieldCheck, Warehouse, X} from 'lucide-react'
import type {ForecastWarning, LiveSignal, LiveSituation as LiveSituationData} from '../../services/supplyBeaconApi'

const formatTime = (input?: string | null) => input && !Number.isNaN(Date.parse(input))
  ? new Intl.DateTimeFormat('en-IN', {dateStyle:'medium', timeStyle:'short', timeZone:'Asia/Kolkata'}).format(new Date(input))
  : 'Unavailable'
const status = (input: unknown) => input === true ? 'Fresh' : input === false ? 'Stale' : 'Unavailable'
const source = (input: string) => input.replaceAll('_', ' ')
const count = (input: number|null|undefined) => input === null || input === undefined ? 'Unavailable' : input.toLocaleString()

function SignalDetail({signal, close}: {signal: LiveSignal; close: () => void}) {
  return <div className="live-modal-backdrop" onClick={close}><div className="live-modal" role="dialog" aria-modal="true" aria-label="Signal details" onClick={event => event.stopPropagation()}><div className="live-modal-head"><div><p className="eyebrow">CURRENT SIGNAL</p><h2>{signal.title}</h2></div><button className="icon-btn" onClick={close} aria-label="Close signal details"><X/></button></div><div className="live-detail-grid"><span>Source<strong>{source(signal.source_channel)}</strong></span><span>Status<strong>{signal.event_status}</strong></span><span>Location<strong>{signal.location}</strong></span><span>Severity<strong>{signal.severity}</strong></span><span>Operational eligibility<strong>{signal.operational_eligible ? 'Eligible' : 'Not eligible'}</strong></span><span>Risk contribution<strong>{signal.risk_contribution}</strong></span></div><div className="live-reason"><small>WHY?</small><p>{signal.operational_reason}</p><small>Temporal basis</small><p>{signal.temporal_basis}</p></div><p className="muted">An ACTIVE signal is not automatically an operational disruption. Only eligible events with legitimate graph resolution can propagate risk.</p></div></div>
}

function SignalRow({signal, select}: {signal: LiveSignal; select: (signal: LiveSignal) => void}) {
  return <button className="live-signal-row" onClick={() => select(signal)}><span className="live-signal-icon"><CloudRain/></span><span><strong>{signal.title}</strong><small>{signal.location} · {source(signal.source_channel)} · {formatTime(signal.timestamp)}</small></span><span className={`live-state ${signal.event_status.toLowerCase()}`}>{signal.event_status}</span><span className={`live-eligibility ${signal.operational_eligible ? 'eligible' : 'ineligible'}`}>{signal.operational_eligible ? 'OPERATIONAL' : 'NON-OPERATIONAL'}</span></button>
}

function ForecastWarningRow({warning, expanded, toggle}: {warning:ForecastWarning;expanded:boolean;toggle:()=>void}) {
  const warningLabel = warning.warning_categories.includes('NOT_SPECIFIED')
    ? 'No high-impact warning listed'
    : warning.warning_categories.map(value => value.replaceAll('_', ' ')).join(' · ')
  const score = warning.simulated_risk_score_0_100
  const sourceTime = warning.source_updated_at || warning.published_at
  const sourceTimeLabel = warning.source_updated_at ? 'updated' : 'issued'
  return <div className="forecast-warning">
    <button className="forecast-warning-main" aria-expanded={expanded} onClick={toggle}>
      <span className="forecast-warning-place"><strong>{warning.state_or_ut}</strong><small>{warning.meteorological_area}</small></span>
      <span><strong>{warningLabel}</strong><small>{warning.forecast_category}</small></span>
      <span><strong>{warning.alert_severity.replaceAll('_', ' ')}</strong><small>{warning.event_status}</small></span>
      <span><strong>{formatTime(warning.event_start)} – {formatTime(warning.event_end)}</strong><small>{warning.source_name} · {sourceTimeLabel} {formatTime(sourceTime)}</small></span>
      <span className="forecast-warning-provenance">{score === null ? 'Forecast warning · Simulated dataset' : 'Forecast warning · Simulated risk estimate'}</span>
    </button>
    {expanded ? <div className="forecast-warning-detail">
      <p>{warning.notes}</p>
      <p><strong>Evidence:</strong> {warning.weather_signal} · {warning.weather_evidence_type} · {warning.provenance.join(' / ')}</p>
      <p><a href={warning.source_url} target="_blank" rel="noreferrer">Open source reference</a></p>
      {score !== null ? <p><strong>Simulated risk estimate:</strong> {score}/100 ({warning.risk_score_provenance}); not a measured weather value or current operational risk score.</p> : null}
      <p><strong>Potential graph exposure:</strong> {count(warning.exposure.warehouse_count)} warehouses · {count(warning.exposure.product_count)} products · {count(warning.exposure.supplier_count)} suppliers. {warning.exposure.basis}</p>
      {warning.exposure.warehouses.length ? <ul>{warning.exposure.warehouses.map(item => <li key={item.node_id}>{item.name} · {[item.city,item.state].filter(Boolean).join(', ') || 'Location unavailable'}</li>)}</ul> : null}
      {warning.exposure.products.length ? <p>Products supported by STORED_AT: {warning.exposure.products.slice(0, 5).map(item => item.name).join(', ')}{warning.exposure.products.length > 5 ? ` and ${warning.exposure.products.length - 5} more` : ''}.</p> : null}
      {warning.exposure.suppliers.length ? <p>Suppliers supported by SUPPLIES → PRODUCES → STORED_AT: {warning.exposure.suppliers.map(item => item.name).join(', ')}.</p> : null}
      <p className="muted">Forecast exposure is a potential geographic match, not a confirmed operational disruption. No AFFECTS edge or risk-score update is created from this forecast alone.</p>
    </div> : null}
  </div>
}

export default function LiveSituation({data}: {data: LiveSituationData}) {
  const [selected, setSelected] = useState<LiveSignal | null>(null)
  const [stateFilter, setStateFilter] = useState('All states / UTs')
  const [categoryFilter, setCategoryFilter] = useState('All warning categories')
  const [expandedWarning, setExpandedWarning] = useState('')
  const freshness = status(data.freshness.overall_stale === true ? false : data.freshness.overall_stale === false ? true : null)
  const warnings = data.forecast_warnings.filter(item => item.event_status === 'ACTIVE' || item.event_status === 'UPCOMING')
  const states = useMemo(() => [...new Set(warnings.map(item => item.state_or_ut))].sort(), [warnings])
  const categories = useMemo(() => [...new Set(warnings.flatMap(item => item.warning_categories))].sort(), [warnings])
  const filteredWarnings = warnings.filter(item =>
    (stateFilter === 'All states / UTs' || item.state_or_ut === stateFilter) &&
    (categoryFilter === 'All warning categories' || item.warning_categories.includes(categoryFilter)),
  )
  const activeHeavy = warnings.filter(item => item.event_status === 'ACTIVE' && item.is_heavy_rain_warning).length
  const activeSevere = warnings.filter(item => item.event_status === 'ACTIVE' && item.is_severe_weather_warning).length

  return <section className="live-situation">
    <div className="live-heading"><div><p className="eyebrow">LIVE SITUATION</p><h2>Current intelligence across the monitored network</h2><p>An ACTIVE signal is not necessarily a graph-resolved operational event.</p></div><div className="live-refresh"><span className={freshness === 'Fresh' ? 'fresh-state' : 'stale-state'}>{freshness.toUpperCase()}</span><small>Last refreshed {formatTime(data.last_refreshed)}</small><button className="secondary compact-btn" onClick={() => window.dispatchEvent(new Event('supplybeacon-refresh-current'))}><RefreshCw/> Refresh view</button></div></div>
    <div className="live-summary-grid"><div><Database/><small>CANDIDATE EVENTS</small><strong>{data.summary.candidate_events}</strong><span>Weather / news candidates</span></div><div><Activity/><small>ACTIVE SIGNALS</small><strong>{data.summary.active_signals}</strong><span>{data.summary.active_weather_signals} active weather</span></div><div><ShieldCheck/><small>OPERATIONAL EVENTS</small><strong>{data.summary.operational_events}</strong><span>{data.summary.graph_resolved_events} graph-resolved</span></div><div><Warehouse/><small>AFFECTED WAREHOUSES</small><strong>{data.summary.affected_warehouses}</strong><span>Validated graph exposure</span></div><div><CloudRain/><small>WEATHER COVERAGE</small><strong>{data.coverage.represented} / {data.coverage.required}</strong><span>{status(data.freshness.weather_fresh)} · {data.coverage.missing.length} locations missing</span></div><div><Newspaper/><small>NEWS FRESHNESS</small><strong>{status(data.freshness.news_fresh)}</strong><span>{data.summary.recent_news_signals} recent news signals</span></div></div>
    <div className="live-grid"><section className="card live-feed"><div className="card-title"><div><p className="eyebrow">ACTIVE SIGNAL FEED</p><h3>Validated evidence under monitoring</h3></div><span className="badge">{data.active_signals.length} ACTIVE</span></div>{data.active_signals.length ? data.active_signals.map(signal => <SignalRow key={String(signal.event_id)} signal={signal} select={setSelected}/>) : <p className="muted">No active signals in the current snapshot. This does not imply no future disruption.</p>}</section><section className="card why-low"><p className="eyebrow">RULE-BASED RISK · {data.summary.network_risk}</p><h3>Evidence-to-risk validation</h3><p>{data.why_risk.explanation}</p><div className="live-pipeline">{data.why_risk.pipeline.map(step => <span key={step.label}><b>{step.count ?? step.value ?? 'Unavailable'}</b><small>{step.label}</small></span>)}</div><p className="muted">Current risk is a derived score, not a disruption probability.</p></section></div>
    <div className="live-grid">
      <section className="card warehouse-weather">
        <div className="card-title"><div><p className="eyebrow">WEATHER INTELLIGENCE</p><h3>Live observations and forecast warnings</h3><p className="weather-provenance-label">SIMULATED WEATHER DEMONSTRATION — 20 NOVEMBER 2026 · forecast reference, not live observations</p></div><span className="badge">{data.weather_intelligence_summary.states_uts_covered} STATES / UTs</span></div>
        <div className="weather-grid">{data.weather.map(city => {const observation = city.observations[0]; return <div className="weather-city" key={city.city}><div><strong>{city.city.toUpperCase()}</strong><span>{observation?.condition || 'Observation unavailable'}</span></div><small>{observation ? `Live observation · ${observation.temperature_c ?? 'Unavailable'}°C · ${source(observation.provider)}` : 'No live provider observation'}</small><small>{observation?.timestamp ? `Observed ${formatTime(observation.timestamp)}` : observation?.operational_significance || 'Operational significance unavailable'}</small></div>})}</div>
        {!data.weather.length ? <p className="muted">Live weather observations unavailable.</p> : null}
        <div className="forecast-warning-summary"><span>{activeHeavy} active heavy-rain warnings</span><span>{activeSevere} active severe warnings</span><span>{data.weather_intelligence_summary.operational_disruptions_confirmed} forecast-confirmed disruptions</span></div>
        <div className="forecast-warning-filters">
          <label>State / UT<select value={stateFilter} onChange={event => setStateFilter(event.target.value)}><option>All states / UTs</option>{states.map(item => <option key={item}>{item}</option>)}</select></label>
          <label>Warning category<select value={categoryFilter} onChange={event => setCategoryFilter(event.target.value)}><option>All warning categories</option>{categories.map(item => <option key={item} value={item}>{item.replaceAll('_',' ')}</option>)}</select></label>
        </div>
        {filteredWarnings.length ? <div className="forecast-warning-list">{filteredWarnings.map(item => <ForecastWarningRow key={item.record_id} warning={item} expanded={expandedWarning === item.record_id} toggle={() => setExpandedWarning(current => current === item.record_id ? '' : item.record_id)}/>)}</div> : <p className="muted">No active or upcoming forecast records match these filters.</p>}
        <p className="weather-provenance-note">Forecast warnings and live observations are separate evidence types. Dataset provenance: {data.weather_intelligence_summary.provenance.join(' · ')}. Synthetic estimates never update operational risk scores.</p>
      </section>
      <section className="card current-news"><div className="card-title"><div><p className="eyebrow">NEWS EVIDENCE</p><h3>Candidate and filtered intelligence</h3></div><Newspaper/></div><h4>Relevant candidate events</h4>{data.news.relevant_candidates.slice(0, 3).map(signal => <SignalRow key={String(signal.event_id)} signal={signal} select={setSelected}/>)}{!data.news.relevant_candidates.length && <p className="muted">No validated relevant news candidates in this snapshot.</p>}<h4>Filtered / non-operational news</h4>{data.news.filtered_non_operational.slice(0, 3).map(signal => <button className="news-brief" key={String(signal.event_id)} onClick={() => setSelected(signal)}><strong>{signal.title}</strong><small>News report · {source(signal.source_channel)} · {signal.location} · {signal.event_class || 'FILTERED'}</small></button>)}{!data.news.filtered_non_operational.length && <p className="muted">No filtered news candidates to show.</p>}</section>
    </div>
    {selected && <SignalDetail signal={selected} close={() => setSelected(null)}/>}
  </section>
}
