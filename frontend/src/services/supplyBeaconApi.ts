export type RiskLevel = 'Low'|'Medium'|'High'|'Critical'
export type Entity = {
  node_id?: string
  Node_ID?: string
  name?: string
  node_type?: string
  risk_level?: RiskLevel|string
  risk_score?: number|null
  connected_events?: number
  [key:string]: unknown
}
export type Event = { event_id?: string|number; title?: string; event_type?: string; event_domain?: string; source_channel?: string; location?: string; severity?: RiskLevel|string; risk_score?: number; impact_type?: string; impact_level?: string; possible_supply_chain_effect?: string; operationally_relevant?: boolean; event_class?: string; event_start?: string|null; event_end?: string|null; event_status?: 'ACTIVE'|'UPCOMING'|'EXPIRED'|'UNKNOWN'|string; temporal_confidence?: string; temporal_basis?: string; [key:string]: unknown }
export type CurrentSummary = { operational_events:number; affected_warehouses:number; risky_products:number; risky_suppliers:number; high_critical_nodes:number; graph_nodes:number; graph_edges:number; overall_risk_level:string; risk_counts?:Record<string, Record<string, number>> }
export type CurrentWeather = Record<string,unknown> & {
  cities?:Record<string,Record<string,unknown>>
  forecast_warnings:ForecastWarning[]
  weather_intelligence_summary:WeatherIntelligenceSummary
  weather_forecast_source:string
  weather_forecast_timezone:string
}
export type LiveSignal = {event_id?:string|number;title:string;event_type:string;category:string;source_channel:string;location:string;timestamp?:string;event_status:string;severity:string;event_class:string;operational_eligible:boolean;operational_reason:string;temporal_basis:string;event_start?:string|null;event_end?:string|null;graph_resolution:{resolved:boolean;warehouse_ids:string[];location_ids:string[]};risk_contribution:string}
export type WeatherRecord = {city:string;provider:string;record_kind:'OBSERVATION'|'DAILY_FORECAST'|'ALERT'|string;condition:string;temperature_c?:number|null;rainfall_mm:Record<string,number>;wind:Record<string,number>;timestamp?:string|null;forecast_date?:string|null;active_signal:boolean;operational_impact:boolean;operational_significance:string}
export type ForecastExposure = {
  status:string
  basis:string
  scope?:string
  warehouse_count:number|null
  product_count:number|null
  supplier_count:number|null
  warehouses:Array<{node_id:string;name:string;city:string;state:string;location_ids:string[];scope:string;provenance:string}>
  locations:Array<{node_id:string;name:string;city:string;state:string}>
  products:Array<{node_id:string;name:string;warehouse_ids:string[];relationship:string;provenance:string}>
  suppliers:Array<{node_id:string;name:string;relationship_path:string}>
  graph_evidence:Array<{supplier_id:string;brand_id:string;product_id:string;warehouse_id:string;relationships:Array<{source:string;target:string;relationship:string;provenance:string}>}>
  weather_location_paths:Array<{forecast_record_id:string;state_or_ut:string;location_id:string;warehouse_id:string;relationships:Array<{source:string;target:string;relationship:string;provenance:string}>}>
  product_paths:Array<{product_id:string;warehouse_id:string;relationships:Array<{source:string;target:string;relationship:string;provenance:string}>}>
  catalog_only_relationships_used:boolean
}
export type ForecastWarning = {
  record_id:string
  state_or_ut:string
  meteorological_area:string
  weather_signal:string
  forecast_category:string
  warning_category:string
  warning_categories:string[]
  alert_severity:string
  risk_level:string
  simulated_risk_score_0_100:number|null
  risk_score_provenance:string
  forecast_valid_from_ist:string
  forecast_valid_to_ist:string
  published_at:string
  observed_at:string|null
  source_updated_at:string|null
  event_start:string
  event_end:string
  event_status:'ACTIVE'|'UPCOMING'|'EXPIRED'|'UNKNOWN'|string
  temporal_basis:string
  source_name:string
  source_url:string
  weather_evidence_type:string
  measured_weather_observation:string
  record_mode:string
  notes:string
  provenance:string[]
  is_heavy_rain_warning:boolean
  is_severe_weather_warning:boolean
  operational_disruption_confirmed:boolean
  exposure:ForecastExposure
}
export type WeatherIntelligenceSummary = {
  dataset_id:string
  dataset_name:string
  dataset_date:string
  states_uts_covered:number
  record_count:number
  heavy_rain_warning_count:number
  severe_weather_warning_count:number
  event_status_counts:Record<string,number>
  warning_category_counts:Record<string,number>
  provenance:string[]
  risk_scores_are_simulated:boolean
  observations_provided:boolean
  operational_disruptions_confirmed:number
}
export type LiveSituation = {
  generated_at:string
  last_refreshed?:string
  freshness:Record<string,unknown>
  summary:{candidate_events:number;active_signals:number;active_weather_signals:number;recent_news_signals:number;operational_events:number;graph_resolved_events:number;affected_warehouses:number;network_risk:string}
  signals:LiveSignal[]
  active_signals:LiveSignal[]
  weather:Array<{city:string;available:boolean;observations:WeatherRecord[];forecasts:WeatherRecord[];alerts:WeatherRecord[]}>
  forecast_warnings:ForecastWarning[]
  weather_intelligence_summary:WeatherIntelligenceSummary
  weather_forecast_source:string
  weather_forecast_timezone:string
  coverage:{required:number;represented:number;missing:string[];locations:string[]}
  news:{relevant_candidates:LiveSignal[];filtered_non_operational:LiveSignal[]}
  why_risk:{headline:string;explanation:string;pipeline:Array<{label:string;count?:number;value?:string}>}
}
export type Snapshot = { summary:CurrentSummary; liveSituation:LiveSituation; entities:Entity[]; products:Entity[]; warehouses:Entity[]; suppliers:Entity[]; events:Event[]; metadata:Record<string,unknown>; graph_paths?: unknown[]; provenance:'DERIVED / RULE_BASED'|'DEMO FALLBACK'; error?:string; retry?:()=>void }
export type IndiaGeographyRecord = {
  region_id:string
  region_type:string
  name:string
  parent_region_id:string|null
  aliases:string[]
  source_name:string
  source_url:string|null
  source_record_id:string|null
  source_updated_at:string|null
  verification_status:string
  latitude:number|null
  longitude:number|null
  district_name_local?:string|null
  district_short_name?:string|null
  source_file_name?:string|null
  source_file_sha256?:string|null
  source_workbook_name?:string|null
  source_workbook_sha256?:string|null
}
export type IndiaRegionalPath = {
  path_id:string
  nodes:string[]
  relationships:Array<{
    from:string
    to:string
    relationship:string
    provenance:string
    traversal_direction:string
    graph_edge_source:string|null
    graph_edge_target:string|null
    source_reference:string|null
  }>
  region:IndiaGeographyRecord
  state:string|null
  supplier_site:Record<string,unknown>
  supplier:Record<string,unknown>
  component:Record<string,unknown>
  bom_line:Record<string,unknown>
  finished_product:Record<string,unknown>
  bom_source_reference:string|null
}
export type IndiaRegionalEvidence = {
  evidence_id:string
  evidence_type:string
  record_id?:string
  cap_status?:string|null
  message_type?:string|null
  scope?:string|null
  title?:string
  headline?:string
  description?:string|null
  location?:string|null
  area_desc?:string|null
  source_alert_identifier?:string|null
  sender?:string|null
  references?:Array<{sender:string|null;identifier:string;sent:string|null}>
  category?:string[]
  alert_category?:string|null
  areas?:Array<{
    area_desc:string|null
    geocodes:Array<{value_name:string|null;value:string|null}>
    polygon?:string[]
    circle?:string[]
  }>
  original_source_geography?:Array<Record<string,unknown>>
  geography_matches?:Array<{
    original_source_geography:Record<string,unknown>
    matched_lgd_district_code:string|null
    matched_state_lgd_code:string|null
    matching_method:string
    resolution_confidence:string
    resolution_status:string
    reason:string|null
  }>
  matched_lgd_district_codes?:string[]
  matching_method?:string
  resolution_confidence?:string
  source_feed_freshness?:string
  lifecycle_status?:string
  lifecycle_reason?:string|null
  retrieved_at?:string|null
  archive_status?:string
  archive_geography_resolution_status?:string
  source_payload_archived?:boolean
  source_payload_sha256?:string|null
  state?:string|null
  states?:string[]
  district?:string|null
  severity?:string
  published_at?:string|null
  observed_at?:string|null
  source_updated_at?:string|null
  event_start?:string|null
  event_end?:string|null
  valid_from?:string|null
  valid_to?:string|null
  event_status?:string
  source_name?:string
  source_url?:string|null
  provenance?:string[]
  operational_disruption_confirmed?:boolean
  exposure?:{
    status:string
    event_status:string
    eligibility_reason?:string
    matched_regions:IndiaGeographyRecord[]
    matched_bom_line_count:number
    affected_component_count:number
    affected_product_count:number
    affected_components:Array<Record<string,unknown>>
    affected_products:Array<Record<string,unknown>>
    paths:IndiaRegionalPath[]
    uncertainty:string[]
  }
  details?:unknown
}
export type IndiaRegionalResponse = {
  workspace_id:string
  generated_at:string
  evidence_groups:Record<string,IndiaRegionalEvidence[]>
  evidence_count:number
  summary:Record<string,number>
  sources:{
    imd_cap:{
      provider:string
      source_name:string
      source_url:string
      documentation_url:string
      source_page:string
      status:string
      freshness:string
      fetched_at:string
      last_build_at:string|null
      warning_count:number
      warnings:IndiaRegionalEvidence[]
      errors:string[]
      truncated:boolean
      details_status?:string
      retrieval_status?:string
      archive_status?:string
      archive_error?:string
      archive_retrieval_id?:number|null
      archived_alert_count?:number|null
      archived_payload_count?:number|null
      new_alert_message_count?:number
      feed_payload_sha256?:string|null
      ingestion_health?:{
        last_attempted_at:string|null
        last_successful_at:string|null
        last_status:string
        freshness:string
        new_alert_count:number
        updated_alert_count:number
        cancelled_alert_count:number
        archive_size_bytes:number
        last_error:string|null
      }
    }
    forecast_reference:Record<string,unknown>
    geography:Record<string,unknown>
  }
  geography:{
    regions:IndiaGeographyRecord[]
    states:IndiaGeographyRecord[]
    districts:IndiaGeographyRecord[]
    industrial_clusters:IndiaGeographyRecord[]
    ports:IndiaGeographyRecord[]
    logistics_locations:IndiaGeographyRecord[]
  }
  unresolved_locations:Array<Record<string,unknown>>
  unresolved_locations_truncated:boolean
  graph:Record<string,unknown>
  matching_contract:Record<string,unknown>
  limitations:string[]
}
export type IndiaRegionalFilters = {
  state?:string
  district?:string
  severity?:string
  evidence_type?:string
}
export type IndiaEvidencePackProvenance = {
  source_name?:string|null
  source_url?:string|null
  source_published_date?:string|null
  retrieval_date?:string|null
  source_record_id?:string|null
  evidence_class?:string|null
  location_precision?:string|null
  verification_status?:string|null
  caveats?:string[]
}
export type IndiaEvidencePackRecord = {
  record_id:string
  record_type:string
  name?:string|null
  status_as_of_source?:string|null
  approval_status?:string|null
  operational_status?:string|null
  state_or_ut?:string|null
  district_name_source_exact?:string|null
  district_resolution?:{
    status:string
    region_id:string|null
    canonical_name:string|null
    reason:string
  }
  resolution?:{
    status:string
    region_id:string|null
    canonical_name:string|null
    state_lgd_code:string|null
    lgd_district_code:string|null
    matching_basis?:Record<string,unknown>|null
    reason:string
  }
  risk_propagation_enabled:boolean
  is_live_alert?:boolean
  provenance:IndiaEvidencePackProvenance
  [key:string]:unknown
}
export type IndiaEvidencePackResponse = {
  pack_name:string
  snapshot_date:string|null
  mode:string
  validation:{
    status:string
    errors:string[]
    warnings:string[]
    files:Array<{
      path:string
      row_count:number
      expected_row_count:number
      sha256:string|null
      status:string
    }>
    raw_sources_immutable:boolean
    active_geography_files_modified:boolean
  }
  lgd_district_master:{
    available:boolean
    record_count:number
    canonical_identity:string
  }
  district_registry:{
    status:string
    verified_district_count:number
    state_count_with_districts:number
    state_count:number
    resolved_candidate_count:number
    unresolved_candidate_count:number
    source_name:string
    source_url:string
    source_updated_at:string|null
    retrieved_at:string|null
    source_file_name:string|null
    source_file_sha256:string|null
    source_workbook_name:string|null
    source_workbook_sha256:string|null
    freshness:string
    age_days:number|null
    registry_path:string
    validation_errors:string[]
    candidate_mapping_errors:string[]
    candidate_resolutions:Array<Record<string,unknown>>
    limitations:string[]
  }
  summary:Record<string,number>
  ports_by_status:Record<string,IndiaEvidencePackRecord[]>
  emc_cfc_projects:IndiaEvidencePackRecord[]
  semiconductor_projects:IndiaEvidencePackRecord[]
  sez_approvals:IndiaEvidencePackRecord[]
  approval_for_relations:Array<{
    from:string
    to:string
    relationship:string
    source_record_id:string
    provenance:IndiaEvidencePackProvenance
    risk_propagation_enabled:boolean
  }>
  district_name_candidates:IndiaEvidencePackRecord[]
  sachet_scope_candidates:IndiaEvidencePackRecord[]
  official_alert_sources:IndiaEvidencePackRecord[]
  source_catalog:IndiaEvidencePackRecord[]
  risk_propagation:{
    enabled:boolean
    reason:string
  }
}
export function getIndiaRegionalIntelligence(
  workspaceId:string,
  filters:IndiaRegionalFilters = {},
){
  const params=new URLSearchParams({workspace_id:workspaceId})
  for(const [key,value] of Object.entries(filters)){
    if(value)params.set(key,value)
  }
  return request<IndiaRegionalResponse>(`/regional/india?${params.toString()}`)
}
export function getIndiaEvidencePack(){
  return request<IndiaEvidencePackResponse>('/regional/india/evidence-pack')
}

export type ImpactTrace = { event:Event; graph_event_node_id:string; warehouses:Array<{node_id:string;name:string;product_ids:string[];location_ids?:string[]}>; product_ids:string[]; supplier_ids:string[]; product_paths?:unknown[]; supplier_paths?:Array<{supplier_id:string;brand_id:string;product_id:string;warehouse_id:string;location_ids:string[];event_id:string}>; risk_levels:Record<string,number>; product_risk_levels?:Record<string,number>; network_risk_levels?:Record<string,number>; provenance:string }
export type RiskWatchlistRow = {entity_id:string;entity_name:string;entity_type:string;risk_score:number|null;risk_level:string;risk_availability:string;operational_event_count:number;active_signal_count:number;top_event:string|null;top_event_severity:string|null;location:string|null;inventory_relationship_available:boolean|null;catalog_only:boolean|null;risk_components:Record<string,number|null>;reason:string;updated_at:string|null}
export type GraphNeighbor = {node_id:string;node_type:string;name:string;relationship:string;provenance:string;exposure_scope?:string;exposure_location?:string;resolution_provenance?:string}
export type GraphEntity = {node_id:string;node_type:string;name:string;attributes:Record<string,unknown>;neighbors:GraphNeighbor[]}
export type CatalogAssociation = {node_id:string;product_model:string;brand:string;category:string;subcategory:string;product_source_url?:string;catalog_as_of?:string;association_basis?:string;inventory_verified:false;operational_inventory_relation:false;provenance:string}
export type QueryPlan = {
  primary_intent:string
  secondary_intents:string[]
  entity_mentions:string[]
  resolved_entity_ids:string[]
  requested_entity_types:string[]
  needs_graph:boolean
  needs_risk:boolean
  needs_events:boolean
  needs_delivery:boolean
  needs_historical:boolean
  needs_freshness:boolean
  needs_weather?:boolean
  operational_events_only?:boolean
}
export type GraphPath = {nodes?:string[];edges?:Array<Record<string,unknown>>}
export type DeliveryRisk = Record<string,unknown> & {status?:string;message?:string}
export type AgenticTimings = Record<string,number>
export type StructuredAnswer = {
  answer:string
  primary_intent:string
  secondary_intents:string[]
  entities:Entity[]
  risk_level:string|null
  evidence_used:string[]
  warnings:string[]
  provenance_notes:string[]
  current_data_fresh:boolean|null
  llm_used:boolean
  fallback_used:boolean
}
export type AgenticResponse = {
  query:string
  answer:string
  query_plan:QueryPlan
  entities:Entity[]
  informational_entities:Entity[]
  graph_paths:GraphPath[]
  events:Event[]
  weather?:Record<string,unknown>[]
  risk_evidence:unknown[]
  delivery_risk?:DeliveryRisk|null
  historical_evidence?:Record<string,unknown>
  current_metadata?:Record<string,unknown>
  evidence_count:number
  evidence_used:string[]
  warnings:string[]
  current_data_fresh:boolean|null
  llm_used:boolean
  fallback_used:boolean
  workflow_trace:string[]
  timings:AgenticTimings
  structured_answer?:StructuredAnswer
  limitations?:string[]
  query_intent?:string
  evidence?:Array<Record<string,unknown>>
  scenario_result?:Record<string,unknown>|null
  catalog_context?:Record<string,unknown>|null
}
// Development uses Vite's same-origin proxy; production must configure the
// backend origin so API requests cannot fall through to the frontend SPA.
const configuredBase = String(import.meta.env.VITE_API_BASE_URL || '').trim()
const base = (configuredBase || (import.meta.env.DEV ? '/api' : '')).replace(/\/+$/, '')
const DEFAULT_REQUEST_TIMEOUT_MS = 20_000
const LONG_REQUEST_TIMEOUT_MS = 60_000

async function request<T>(path:string, init?:RequestInit, timeoutMs = DEFAULT_REQUEST_TIMEOUT_MS):Promise<T> {
  if (import.meta.env.PROD && !configuredBase) {
    throw new Error('VITE_API_BASE_URL must be set to the deployed backend origin.')
  }
  const url = `${base}${path}`
  const controller = new AbortController()
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs)
  try {
    const response = await fetch(url, {...init, signal: controller.signal})
    if (!response.ok) {
      const detail = await response.text().catch(() => '')
      throw new Error(`SupplyBeacon API request failed at ${url}: ${response.status}${detail ? ` ${detail}` : ''}`)
    }
    return await response.json() as T
  } catch (error) {
    if (controller.signal.aborted) {
      throw new Error(`SupplyBeacon API request timed out after ${Math.round(timeoutMs / 1000)} seconds at ${url}. The backend may be overloaded or the endpoint may be stalled.`)
    }
    if (error instanceof Error && error.message.startsWith('SupplyBeacon API request failed at ')) {
      throw error
    }
    throw new Error(`SupplyBeacon API could not be reached at ${url}: ${(error as Error).message}`)
  } finally {
    window.clearTimeout(timeoutId)
  }
}
export function getCurrentSummary(){return request<CurrentSummary>('/current/summary')}
export function getCurrentEvents(){return request<Event[]>('/current/events?operational_only=true')}
export function getProducts(){return request<Entity[]>('/current/products')}
export function getProduct(nodeId:string){return request<Entity>(`/current/products/${encodeURIComponent(nodeId)}`)}
export function getWarehouses(){return request<Entity[]>('/current/warehouses')}
export function getWarehouse(nodeId:string){return request<Entity>(`/current/warehouses/${encodeURIComponent(nodeId)}`)}
export function getWarehouseCatalog(nodeId:string){return request<CatalogAssociation[]>(`/current/warehouse-catalog/${encodeURIComponent(nodeId)}`)}
export function getSuppliers(){return request<Entity[]>('/current/suppliers')}
export function getCurrentMetadata(){return request<Record<string,unknown>>('/current/metadata')}
export function getCurrentWeather(){return request<CurrentWeather>('/current/weather')}
export function getCurrentImpact(){return request<ImpactTrace[]>('/current/impact')}
export function getCurrentRiskWatchlist(entityType:'Warehouse'|'Product'|'Supplier'='Warehouse'){return request<RiskWatchlistRow[]>(`/current/risk-watchlist?entity_type=${entityType}`)}
export function getLiveSituation(){return request<LiveSituation>('/current/live-situation')}
export type ScenarioResponse = { scenario_id:string; generated_at:string; scenario:Record<string,unknown>; current_state:Record<string,unknown>; scenario_state:Record<string,unknown>; delta:{newly_exposed_products:string[];newly_exposed_suppliers:string[];overlap_products:string[];overlap_suppliers:string[]}; newly_exposed_product_ids:string[]; overlap_product_ids:string[]; product_ids:string[]; supplier_ids:string[]; warehouse_ids:string[]; location_ids:string[]; alternative_warehouse_candidates:Array<Record<string,unknown>>; alternative_supplier_candidates:Array<Record<string,unknown>>; assumptions:string[]; provenance:string; inventory_relationship_available:boolean; catalog_only:boolean; catalog_association_count:number; affected_product_ids:string[]; affected_product_count:number; affected_supplier_ids:string[]; affected_supplier_count:number; current_risk_score:number|null; current_risk_level:string; impact_status:string; limitations:string[]; evidence_basis:string[]; explanation:string }
export function simulateScenario(input:{scenario_type:string;target_node_id:string;duration_hours:number;scenario_severity:string}){return request<ScenarioResponse>('/scenario/simulate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(input)})}
export function explainScenarioCandidate(input:{candidate_type:'warehouse'|'supplier';evidence:Record<string,unknown>}){return request<{answer:string;provenance:string;limitations:string[];explanation_mode:'LLM_GROUNDED'|'DETERMINISTIC_FALLBACK'}>('/scenario/explain',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(input)})}
export type MasterStatus = {write_enabled:boolean;database_initialized:boolean;draft_change_count:number;published_version:number;published_at:string;last_modified?:string|null;overlay_available:boolean;validation_error_count:number;validation_warning_count:number;entity_counts?:Record<string,number>}
export function getMasterStatus(){return request<MasterStatus>('/master/status')}
export function getMasterEntities(type:string){return request<Entity[]>(`/master/${type}`)}
export function getMasterBrands(){return request<Entity[]>('/master/brands')}
export function getMasterRelationships(){return request<Record<string,unknown>[]>('/master/relationships')}
export function createMasterRelationship(payload:Record<string,unknown>){return request<Record<string,unknown>>('/master/relationships',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})}
export function deactivateMasterRelationship(id:string){return request<Record<string,unknown>>(`/master/relationships/${encodeURIComponent(id)}/deactivate`,{method:'POST'})}
export function getMasterChangeLog(){return request<Record<string,unknown>[]>('/master/change-log')}
export function createMasterEntity(type:string,payload:Record<string,unknown>){return request<Record<string,unknown>>(`/master/${type}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})}
export function updateMasterEntity(type:string,id:string,payload:Record<string,unknown>){return request<Record<string,unknown>>(`/master/${type}/${encodeURIComponent(id)}`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})}
export function deactivateMasterEntity(type:string,id:string){return request<Record<string,unknown>>(`/master/${type}/${encodeURIComponent(id)}/deactivate`,{method:'POST'})}
export function getMasterValidation(){return request<{errors:Array<Record<string,string>>;warnings:Array<Record<string,string>>}>('/master/validate',{method:'POST'})}
export function getMasterPreview(){return request<Record<string,unknown>>('/master/preview')}
export function publishMaster(){return request<Record<string,unknown>>('/master/publish',{method:'POST'})}
export async function previewMasterImport(type:string,file:File){const form=new FormData();form.append('file',file);return request<Record<string,unknown>>(`/master/import/preview?import_type=${encodeURIComponent(type)}`,{method:'POST',body:form})}
export function confirmMasterImport(batchId:string){return request<Record<string,unknown>>(`/master/import/${encodeURIComponent(batchId)}/confirm`,{method:'POST'})}
export function getGraphEntity(nodeId:string){return request<GraphEntity>(`/current/graph/entity/${encodeURIComponent(nodeId)}`)}
export function getHistoricalMetrics(){return request<Record<string,unknown>>('/historical/model-metrics')}
export function refreshExternalSignals(){return request<Record<string,unknown>>('/current/refresh',{method:'POST'})}
type CurrentSnapshotPayload = Pick<Snapshot, 'summary'|'liveSituation'|'events'|'products'|'warehouses'|'suppliers'|'metadata'>

export async function getCurrentSnapshot():Promise<Snapshot>{
  // Keep the dashboard to one request so the backend computes each derived view
  // once rather than rebuilding/traversing the same graph for seven concurrent calls.
  const payload = await request<CurrentSnapshotPayload>('/current/snapshot', undefined, 60_000)
  const normalize = (items:Entity[], node_type:string) => items.map(item => ({
    ...item,
    Node_ID:item.node_id,
    node_type,
    Node_Name:item.name,
    Risk_Level:item.risk_level,
    Risk_Score:item.risk_score,
    Connected_Events:item.connected_events,
  }))
  const normalizedProducts=normalize(payload.products,'Product')
  const normalizedWarehouses=normalize(payload.warehouses,'Warehouse')
  const normalizedSuppliers=normalize(payload.suppliers,'Supplier')
  return {
    ...payload,
    products:normalizedProducts,
    warehouses:normalizedWarehouses,
    suppliers:normalizedSuppliers,
    entities:[...normalizedProducts,...normalizedWarehouses,...normalizedSuppliers],
    provenance:'DERIVED / RULE_BASED',
  }
}
export function askSupplyBeacon(query:string){return request<any>('/query',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query})},LONG_REQUEST_TIMEOUT_MS)}
export function askSupplyBeaconAgentic(query:string){return request<AgenticResponse>('/query/agentic',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query})},LONG_REQUEST_TIMEOUT_MS)}
