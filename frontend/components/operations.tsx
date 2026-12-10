"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Check, Download, RefreshCw, Truck, Upload, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { dayLabel, download, inr, num, params, request, title, type Job, type Page, type Row } from "@/lib/api";
import type { ConsumptionRecord, DemandPoint, Facility, ForecastSeries, Overview, StockoutDetail, TransferDetail } from "@/lib/api-types";
import { ExpiryBars, Timeline } from "./charts";
import { Badge, Busy, Button, Empty, ErrorState, Field, Loading, Pager, Panel, Table, useData, useWorkspace, waitForJob, type Column } from "./ui";

const SIZE = 15;
export const stockoutColumns: Column<Row>[] = [
  { label: "Facility", render: r => <strong>{r.evidence.facility}</strong> }, { label: "Medicine", render: r => r.evidence.medicine },
  { label: "Usable", render: r => num(r.evidence.usable) }, { label: "Risk", render: r => <Badge tone={r.risk_level}>{r.risk_level}</Badge> },
  { label: "Stockout", render: r => dayLabel(r.predicted_stockout_date) }, { label: "Shortage (30d)", render: r => num(r.estimated_shortage, 1) },
];
export const inventoryColumns: Column<Row>[] = [
  { label: "Medicine", render: r => <div className="cell-stack"><strong>{r.medicine}</strong><small>{r.category}</small></div> },
  { label: "Facility", render: r => r.facility }, { label: "Batch", render: r => <code>{r.batch_number}</code> },
  { label: "On hand", render: r => num(r.quantity) }, { label: "Reserved", render: r => num(r.reserved_quantity) },
  { label: "Usable", render: r => num(r.usable_quantity) }, { label: "Expires", render: r => dayLabel(r.expiry_date) },
  { label: "Quality", render: r => <Badge tone={r.quality_status === "released" ? "healthy" : "high"}>{title(r.quality_status)}</Badge> },
];
export const expiryColumns: Column<Row>[] = [
  { label: "Medicine / Batch", render: r => <div className="cell-stack"><strong>{r.evidence.medicine}</strong><small>{r.evidence.batch}</small></div> },
  { label: "Facility", render: r => r.evidence.facility }, { label: "Expiry", render: r => <Badge tone={r.risk_level}>{dayLabel(r.evidence.expiry_date)}</Badge> },
  { label: "Shelf life", render: r => r.evidence.shelf_life_days <= 0 ? "Expired" : `${r.evidence.shelf_life_days} days` },
  { label: "At risk", render: r => num(r.predicted_unused_quantity, 1) }, { label: "Estimated loss", render: r => inr(r.estimated_loss) },
  { label: "Recoverable", render: r => num(r.evidence.recoverable) }, { label: "Action", render: r => r.evidence.action },
];
export const redistributionColumns: Column<Row>[] = [
  { label: "Source → Destination", render: r => <div className="cell-stack"><strong>{r.evidence.source}</strong><small><ArrowRight size={12}/>{r.evidence.destination}</small></div> },
  { label: "Medicine / Batch", render: r => <div className="cell-stack"><strong>{r.evidence.medicine}</strong><small>{r.evidence.batch}</small></div> },
  { label: "Units", render: r => num(r.quantity) }, { label: "Cost", render: r => inr(r.estimated_cost) },
  { label: "Arrival", render: r => dayLabel(r.evidence.arrival_date) },
  { label: "Status", render: r => <Badge tone={r.status}>{title(r.status)}</Badge> },
];
export const procurementColumns: Column<Row>[] = [
  { label: "Medicine", render: r => <div className="cell-stack"><strong>{r.evidence.medicine}</strong><small>{r.evidence.facility}</small></div> },
  { label: "Supplier", render: r => r.evidence.supplier }, { label: "Units", render: r => num(r.recommended_quantity) },
  { label: "Cost", render: r => inr(r.estimated_cost) }, { label: "Order", render: r => dayLabel(r.recommended_order_date) },
  { label: "Arrival", render: r => dayLabel(r.expected_delivery_date) },
  { label: "Urgency", render: r => <Badge tone={r.urgency}>{r.urgency}</Badge> },
  { label: "Transfer option", render: r => `${num(r.evidence.redistribution_units)} units` },
];
export const accuracyColumns: Column<Row>[] = [
  { label: "Model", render: r => <strong>{title(r.model_name)}</strong> },
  { label: "MAE", render: r => num(r.metrics.mae, 3) }, { label: "RMSE", render: r => num(r.metrics.rmse, 3) },
  { label: "WAPE", render: r => r.metrics.wape == null ? "—" : `${num(r.metrics.wape * 100, 1)}%` },
  { label: "Bias", render: r => num(r.metrics.bias, 3) }, { label: "Selection", render: r => r.selected ? <Badge tone="healthy">Selected</Badge> : "Candidate" },
];

export function Select({ label, value, onChange, options, anyLabel }: {
  label: string; value: string; onChange: (value: string) => void; options: {value: string; label: string}[]; anyLabel?: string;
}) {
  return <Field label={label}><select value={value} onChange={e => onChange(e.target.value)}>
    {anyLabel && <option value="">{anyLabel}</option>}
    {options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
  </select></Field>;
}
const options = (strings: string[]) => strings.map(value => ({ value, label: title(value) }));

export function useFilters(initial = "") {
  const { user } = useWorkspace();
  const search = useSearchParams();
  const urlFacility = user.facility_id?.toString() ?? search.get("facility_id") ?? initial;
  const urlMedicine = search.get("medicine_id") ?? "";
  const [facility, setFacility] = useState(urlFacility);
  const [medicine, setMedicine] = useState(urlMedicine);
  useEffect(() => { setFacility(urlFacility); setMedicine(urlMedicine); }, [urlFacility, urlMedicine]);
  const facilityQuery = useData<{ items: Facility[] }>("/facilities");
  const medicineQuery = useData<{ items: Row[] }>("/medicines");
  const controls = (onChange: () => void, required = false) => <>
    <Select label="Facility" value={facility} onChange={v => { setFacility(v); onChange(); }}
      anyLabel={required ? "Select facility" : "All facilities"} options={facilityQuery.data?.items.map(f => ({ value: String(f.id), label: f.name })) ?? []}/>
    <Select label="Medicine" value={medicine} onChange={v => { setMedicine(v); onChange(); }}
      anyLabel={required ? "Select medicine" : "All medicines"} options={medicineQuery.data?.items.map(m => ({ value: String(m.id), label: m.name })) ?? []}/>
  </>;
  return { facility, medicine, setFacility, setMedicine, controls, facilityQuery, medicineQuery };
}

export function DataTable({ path, columns, page, setPage, onRow, selected }: {
  path: string; columns: Column<Row>[]; page: number; setPage: (n: number) => void; onRow?: (r: Row) => void; selected?: number;
}) {
  const query = useData<Page>(path + (path.includes("?") ? "&" : "?") + `limit=${SIZE}&offset=${page * SIZE}`);
  useEffect(() => {
    if (query.data && page > 0 && page * SIZE >= query.data.total) setPage(Math.max(0, Math.ceil(query.data.total / SIZE) - 1));
  }, [query.data, page, setPage]);
  if (query.isPending) return <Loading />;
  if (query.error) return <ErrorState error={query.error} retry={() => void query.refetch()} />;
  return <><Table rows={query.data!.items} columns={columns} onRow={onRow} selected={selected} rowKey={r => r.id}/>
    <Pager page={page} total={query.data!.total} size={SIZE} onChange={setPage}/></>;
}

function DownloadButton({ kind, facility, simulation }: { kind: string; facility?: string; simulation?: number }) {
  const { toast } = useWorkspace();
  return <Button onClick={() => download("/reports/export" + params({ kind, facility_id: facility, simulation_id: simulation }),
    `mediflow-${kind}.csv`).catch(err => toast(err.message, true))}><Download size={16}/> Export CSV</Button>;
}
export { DownloadButton };

export function JobButton({ path, children }: { path: string; children: ReactNode }) {
  const { toast } = useWorkspace();
  const cache = useQueryClient();
  const [busy, setBusy] = useState(false);
  async function run() {
    setBusy(true);
    try {
      const result = await request<Job>(path, "POST");
      await waitForJob(result.id);
      await cache.invalidateQueries();
      toast("Recalculation complete");
    } catch (error) {
      toast((error as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  return <Button variant="primary" disabled={busy} onClick={() => void run()}><Busy busy={busy}>{!busy && <RefreshCw size={15}/>} {busy ? "Working…" : children}</Busy></Button>;
}

export function Inventory() {
  const filters = useFilters();
  const urlSearch = useSearchParams().get("search") ?? "";
  const [search, setSearch] = useState(urlSearch);
  const [category, setCategory] = useState("");
  const [status, setStatus] = useState("");
  const [days, setDays] = useState("");
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<Row>();
  const [showImport, setShowImport] = useState(false);
  const [delta, setDelta] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { setSearch(urlSearch); setPage(0); }, [urlSearch]);
  const { user, toast } = useWorkspace();
  const cache = useQueryClient();
  const canWrite = ["network_admin", "inventory_manager", "facility_manager"].includes(user.role);
  const categories = [...new Set<string>(filters.medicineQuery.data?.items.map(r => r.category) ?? [])].sort();
  const query = params({ facility_id: filters.facility, medicine_id: filters.medicine, search, category, status, expiry_days: days });
  const history = useData<{ history: ConsumptionRecord[] }>(selected ? "/forecasts" + params({ facility_id: selected.facility_id, medicine_id: selected.medicine_id, horizon: 7 }) : null);
  const transactions = useData<Page>(selected ? "/inventory/transactions" + params({ batch_id: selected.id, facility_id: selected.facility_id, limit: 5 }) : null);
  async function upload(file?: File) {
    if (!file) return;
    setBusy(true);
    try {
      const result = await request<{ imported: number }>("/inventory/import", "POST", { content: await file.text() });
      await cache.invalidateQueries();
      toast(`${result.imported} batches imported`);
      setShowImport(false);
    } catch (error) { toast((error as Error).message, true); } finally { setBusy(false); }
  }
  return <>
    <Panel title="Batch inventory" subtitle="Manage usable and reserved stock across facilities" action={<div className="actions">
      {canWrite && <Button onClick={() => setShowImport(!showImport)}><Upload size={16}/> Import CSV</Button>}
      <DownloadButton kind="inventory" facility={filters.facility}/></div>}>
      {showImport && <div className="inline-form"><Field label="Upload inventory CSV"><input type="file" accept=".csv,text/csv" disabled={busy} onChange={e => void upload(e.target.files?.[0])}/></Field>
        <small>Required columns are facility_id, medicine_id, supplier_id, batch_number, quantity, manufacturing_date, expiry_date and unit_cost.</small></div>}
      <div className="filters"><Field label="Search"><input value={search} placeholder="Medicine name or batch" onChange={e => { setSearch(e.target.value); setPage(0); }}/></Field>
        {filters.controls(() => setPage(0))}
        <Select label="Category" value={category} onChange={v => { setCategory(v); setPage(0); }} options={options(categories)} anyLabel="All categories"/>
        <Select label="Expiry" value={days} onChange={v => { setDays(v); setPage(0); }} options={[7, 15, 30, 60, 90].map(n => ({ value: String(n), label: `Next ${n} days` }))} anyLabel="Any date"/>
        <Select label="Stock status" value={status} onChange={v => { setStatus(v); setPage(0); }} options={options(["released", "quarantined", "recalled", "expired", "out_of_stock"])} anyLabel="All statuses"/>
      </div>
      <DataTable path={"/inventory" + query} columns={inventoryColumns} page={page} setPage={setPage} onRow={setSelected} selected={selected?.id}/>
    </Panel>
    {selected && <Panel title={selected.medicine} subtitle={`${selected.facility} · ${selected.batch_number}`}
      action={<Button aria-label="Close batch details" onClick={() => setSelected(undefined)}><X size={16}/></Button>}>
      <div className="detail-stats"><span>On hand<strong>{num(selected.quantity)}</strong></span><span>Reserved<strong>{num(selected.reserved_quantity)}</strong></span>
        <span>Expires<strong>{dayLabel(selected.expiry_date)}</strong></span><span>Storage<strong>{title(selected.storage_requirements)}</strong></span>
        <span>Unit cost<strong>{inr(selected.unit_cost)}</strong></span><span>Manufactured<strong>{dayLabel(selected.manufacturing_date)}</strong></span>
        <span>Supplier<strong>{selected.supplier}</strong></span><span>SKU unit<strong>{selected.unit}</strong></span></div>
      {canWrite && <form className="inline-form" onSubmit={async e => {
        e.preventDefault(); setBusy(true);
        try {
          const updated = await request<Row>("/inventory/adjustments", "POST", { batch_id: selected.id, delta: Number(delta), reason });
          setSelected({ ...selected, ...updated }); setDelta(""); setReason(""); toast("Inventory adjusted");
          await cache.invalidateQueries();
        } catch (error) { toast((error as Error).message, true); } finally { setBusy(false); }
      }}><Field label="Adjustment (+/− units)"><input type="number" required value={delta} onChange={e => setDelta(e.target.value)}/></Field>
        <Field label="Reason"><input required minLength={3} value={reason} onChange={e => setReason(e.target.value)}/></Field>
        <Button variant="primary" disabled={busy}>Save adjustment</Button></form>}
      {history.data && <Timeline rows={history.data.history.map(r => ({ date: r.consumption_date, consumption: r.quantity_consumed }))} series={[{ key: "consumption", label: "Daily consumption" }]} height={200}/>}
      {!!transactions.data?.items.length && <Table rows={transactions.data.items} rowKey={r => r.id} columns={[
        { label: "Recent movement", render: r => title(r.transaction_type) }, { label: "Units", render: r => num(r.quantity) }, { label: "Date", render: r => dayLabel(r.created_at) },
      ]}/>}
    </Panel>}
  </>;
}

export function Predictions() {
  const { user } = useWorkspace();
  const filters = useFilters();
  const [horizon, setHorizon] = useState("30");
  const [model, setModel] = useState("selected");
  const [risk, setRisk] = useState("");
  const [page, setPage] = useState(0);
  const path = params({ facility_id: filters.facility, medicine_id: filters.medicine });
  const pair = !!filters.facility && !!filters.medicine;
  const details = useData<Page<StockoutDetail>>(pair ? "/predictions/stockouts" + path : null);
  const series = useData<ForecastSeries>(pair ? "/forecasts" + params({
    facility_id: filters.facility, medicine_id: filters.medicine, horizon, model,
  }) : null);
  const accuracy = useData<Page>(pair ? "/forecasts/accuracy" + path : null);
  const item = details.data?.items[0];
  const canRun = ["network_admin", "supply_chain_analyst", "facility_manager"].includes(user.role);
  const rows: DemandPoint[] = series.data ? [...series.data.history.slice(-35).map(row => ({ date: row.consumption_date, historical: row.demand_quantity })),
    ...series.data.items.map(row => ({ date: row.forecast_date, forecast: row.predicted_demand, lower_bound: row.lower_bound, upper_bound: row.upper_bound }))] : [];
  return <>
    <Panel title="Stockout watchlist" subtitle="Projected shortages from stored demand forecasts and batch-level FEFO"
      action={canRun && <JobButton path={"/forecasts/generate" + path}>Generate forecasts</JobButton>}>
      <div className="filters">{filters.controls(() => setPage(0))}
        <Select label="Severity" value={risk} onChange={v => { setRisk(v); setPage(0); }} options={options(["Critical", "High", "Medium", "Low", "Healthy"])} anyLabel="All risks"/></div>
      <DataTable path={"/predictions/stockouts" + params({ facility_id: filters.facility, medicine_id: filters.medicine, risk })}
        columns={stockoutColumns} page={page} setPage={setPage} onRow={r => { filters.setFacility(String(r.facility_id)); filters.setMedicine(String(r.medicine_id)); setPage(0); }}/>
    </Panel>
    {pair && <Panel title={item?.evidence.medicine ?? "Demand forecast"} subtitle={item?.evidence.facility} action={item && <Badge tone={item.risk_level}>{item.risk_level}</Badge>}>
      <div className="filters"><Select label="Horizon" value={horizon} onChange={setHorizon}
        options={[7, 14, 30, 60].map(n => ({ value: String(n), label: `${n} days` }))}/>
        <Select label="Demand model" value={model} onChange={setModel} options={options(["selected", "moving_average", "exponential_smoothing", "xgboost", "fallback"])}/></div>
      {item && <div className="detail-stats"><span>Usable stock<strong>{num(item.evidence.usable)}</strong></span><span>First shortage<strong>{dayLabel(item.predicted_stockout_date)}</strong></span>
        <span>Days remaining<strong>{num(item.days_remaining)}</strong></span><span>Safety stock<strong>{num(item.evidence.safety_stock)}</strong></span>
        <span>Intervention<Link className="text-link" href={"/redistribution" + path}>{item.evidence.intervention} <ArrowRight size={14}/></Link></span></div>}
      {series.isPending ? <Loading /> : series.error ? <ErrorState error={series.error}/> : series.data?.items.length ? <>
        <Timeline rows={rows} range series={[{ key: "historical", label: "Observed demand", color: "#8394ad" }, { key: "forecast", label: "Predicted demand", color: "#0fa58d", dash: true }]}/>
        <p className="panel-note">{series.data.interval_basis}</p>
      </> : <Empty message="No forecasts for the selected pair and model."/>}
      {item && <><h3 className="subheading">Projected usable inventory · selected model</h3><Timeline rows={item.evidence.projected_inventory.slice(0, Number(horizon))} series={[{ key: "inventory", label: "Usable inventory" }, { key: "shortage", label: "Unmet demand", color: "#df5c61" }]}/></>}
      {!!accuracy.data?.items.length && <><h3 className="subheading">Chronological validation</h3><Table rows={accuracy.data.items} columns={accuracyColumns} rowKey={r => r.id}/></>}
    </Panel>}
  </>;
}

export function Expiry() {
  const filters = useFilters();
  const [days, setDays] = useState("90");
  const [page, setPage] = useState(0);
  const overview = useData<Overview>("/dashboard/overview");
  return <>
    <Panel title="Expiring batches" subtitle="Expected unused stock under first-expiry, first-out consumption" action={<DownloadButton kind="expiry" facility={filters.facility}/>}>
      <div className="filters">{filters.controls(() => setPage(0))}
        <Select label="Window" value={days} onChange={v => { setDays(v); setPage(0); }} options={[7, 15, 30, 60, 90].map(n => ({ value: String(n), label: `Next ${n} days` }))}/></div>
      <DataTable path={"/expiry/risks" + params({ facility_id: filters.facility, medicine_id: filters.medicine, days })}
        columns={expiryColumns} page={page} setPage={setPage}/>
    </Panel>
    {!!overview.data && <Panel title="Network expiry calendar" subtitle="Weekly projected expiry exposure across the current account scope"><ExpiryBars rows={overview.data.expiry_timeline}/></Panel>}
  </>;
}

export function Redistribution() {
  const filters = useFilters();
  const search = useSearchParams();
  const initial = search.get("id");
  const [selected, setSelected] = useState(initial ? Number(initial) : undefined);
  useEffect(() => { setSelected(initial ? Number(initial) : undefined); }, [initial]);
  const [status, setStatus] = useState("pending_approval");
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState("");
  const { user, toast } = useWorkspace();
  const cache = useQueryClient();
  const query = useData<TransferDetail>(selected ? `/redistribution/proposals/${selected}` : null);
  const r = query.data;
  const evidence = r?.evidence;
  const canChange = user.role === "network_admin" || user.role === "facility_manager" && r?.source_facility_id === user.facility_id;
  async function act(action: string) {
    if (!r) return;
    setBusy(action);
    try {
      const updated = await request<TransferDetail>(`/redistribution/proposals/${r.id}/${action}`, "POST");
      cache.setQueryData([`/redistribution/proposals/${r.id}`, user.id], updated);
      await cache.invalidateQueries();
      toast(`Transfer ${title(updated.status).toLowerCase()}`);
    } catch (error) { toast((error as Error).message, true); } finally { setBusy(""); }
  }
  const timeline = evidence?.before_timeline.map((point, idx) => ({
    date: point.date, before: point.inventory, after: evidence.after_timeline[idx]?.inventory,
  })) ?? [];
  return <>
    <Panel title="Transfer proposals" subtitle="Constrained allocation across the simulated facility network"
      action={<div className="actions"><DownloadButton kind="redistribution" facility={filters.facility}/>
        {["network_admin", "supply_chain_analyst"].includes(user.role) && <JobButton path="/redistribution/optimize">Optimize transfers</JobButton>}</div>}>
      <div className="filters">{filters.controls(() => setPage(0))}
        <Select label="Status" value={status} onChange={v => { setStatus(v); setPage(0); }}
          options={options(["draft", "pending_approval", "approved", "dispatched", "received", "completed", "rejected", "cancelled"])} anyLabel="All transfers"/>
      </div>
      <DataTable path={"/redistribution/proposals" + params({ facility_id: filters.facility, medicine_id: filters.medicine, status })}
        columns={redistributionColumns} page={page} setPage={setPage} onRow={row => setSelected(row.id)} selected={selected}/>
    </Panel>
    {selected && (query.isPending ? <Loading/> : query.error ? <ErrorState error={query.error}/> : r && evidence && <Panel title={`Transfer #${r.id} · ${evidence.medicine}`}
      subtitle={`${evidence.source} → ${evidence.destination}`} action={<Badge tone={r.status}>{title(r.status)}</Badge>}>
      <div className="proposal-detail"><p>{r.explanation}</p>
        <div className="detail-stats"><span>Transfer units<strong>{num(r.quantity)}</strong></span><span>Travel<strong>{num(evidence.distance_km, 1)} km</strong></span>
          <span>Estimated delivery<strong>{num(r.estimated_delivery_time, 1)} h</strong></span><span>Estimated cost<strong>{inr(r.estimated_cost)}</strong></span>
          <span>Batch expiry<strong>{dayLabel(evidence.expiry_date)}</strong></span><span>Shortage reduction<strong>{num(evidence.shortage_reduction, 1)}</strong></span>
          <span>Wastage prevented<strong>{num(evidence.wastage_prevented)}</strong></span></div>
        <div className="detail-stats"><span>Donor usable stock<strong>{num(evidence.donor_before)} → {num(evidence.donor_after)}</strong></span>
          <span>Donor protection floor<strong>{num(evidence.donor_protected)}</strong></span>
          <span>Recipient usable stock<strong>{num(evidence.recipient_before)} → {num(evidence.recipient_after)}</strong></span>
          <span>Priority score<strong>{num(evidence.priority * 100, 1)}</strong></span></div>
        <div className="constraint-list">{Object.entries(evidence.constraints).map(([key, met]) =>
          <Badge key={key} tone={met ? "healthy" : "critical"}>{title(key)}</Badge>)}</div>
        <div className="priority-factors">{Object.entries(evidence.priority_factors).map(([key, value]) =>
          <span key={key}>{title(key)} <strong>{num(Number(value) * 100)}%</strong></span>)}</div>
        <Timeline rows={timeline} series={[{ key: "before", label: "Before transfer", color: "#8394ad" }, { key: "after", label: "After transfer", color: "#0fa58d" }]}/>
        {canChange && <div className="actions">
          {r.status === "draft" && <Button variant="primary" disabled={!!busy} onClick={() => void act("submit")}>Submit for approval</Button>}
          {r.status === "pending_approval" && <><Button variant="primary" disabled={!!busy} onClick={() => void act("approve")}><Busy busy={busy === "approve"}><Check size={16}/> Approve transfer</Busy></Button>
            <Button variant="danger" disabled={!!busy} onClick={() => void act("reject")}>Reject proposal</Button></>}
          {["approved", "dispatched", "received"].includes(r.status) && <Button variant="primary" disabled={!!busy} onClick={() => void act("simulate-completion")}>
            <Busy busy={busy === "simulate-completion"}><Truck size={16}/> Simulate completion</Busy></Button>}
          {r.status === "approved" && <Button disabled={!!busy} onClick={() => void act("dispatch")}>Simulate dispatch</Button>}
          {r.status === "dispatched" && <Button disabled={!!busy} onClick={() => void act("receive")}>Simulate receipt</Button>}
          {r.status === "approved" && <Button disabled={!!busy} onClick={() => void act("cancel")}>Cancel transfer</Button>}
        </div>}
      </div>
    </Panel>)}
  </>;
}

export function Procurement() {
  const filters = useFilters();
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<Row>();
  const { user } = useWorkspace();
  const budget = useData<{ budget: number; recommended: number; remaining: number }>("/procurement/budget");
  return <>
    {budget.data && <div className="summary-strip">
      <div><small>Configured budget</small><strong>{inr(budget.data.budget)}</strong></div>
      <div><small>Recommended spend</small><strong>{inr(budget.data.recommended)}</strong></div>
      <div><small>Remaining budget</small><strong>{inr(budget.data.remaining)}</strong></div>
    </div>}
    <Panel title="Purchase recommendations" subtitle="Budgeted replenishment accounting for feasible redistribution"
      action={<div className="actions"><DownloadButton kind="procurement" facility={filters.facility}/>
        {["network_admin", "procurement_officer", "supply_chain_analyst"].includes(user.role) && <JobButton path="/procurement/generate">Recalculate plan</JobButton>}</div>}>
      <div className="filters">{filters.controls(() => setPage(0))}</div>
      <DataTable path={"/procurement/recommendations" + params({ facility_id: filters.facility, medicine_id: filters.medicine })}
        columns={procurementColumns} onRow={setSelected} selected={selected?.id} page={page} setPage={setPage}/>
    </Panel>
    {selected && <Panel title={selected.evidence.medicine} subtitle={selected.evidence.facility} action={<Badge tone={selected.urgency}>{title(selected.status)}</Badge>}>
      <div className="proposal-detail"><p>{selected.explanation}</p><div className="detail-stats">
        <span>Reorder point<strong>{num(selected.evidence.reorder_point)}</strong></span>
        <span>Required units<strong>{num(selected.evidence.required_quantity)}</strong></span>
        <span>Shortage before transfers<strong>{num(selected.evidence.shortage_before_redistribution, 1)}</strong></span>
        <span>Transfer alternative<strong>{num(selected.evidence.redistribution_units)} units</strong></span>
      </div><Link className="text-link" href={"/redistribution" + params({ facility_id: selected.facility_id, medicine_id: selected.medicine_id })}>Review redistribution <ArrowRight size={14}/></Link></div>
    </Panel>}
  </>;
}
