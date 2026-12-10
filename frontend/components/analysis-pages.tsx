"use client";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight, FlaskConical, MapPin, Play, Printer, Send, Settings2, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { dayLabel, inr, num, request, title, type Job, type Page, type Row } from "@/lib/api";
import type { Facility, NetworkGraph, SimulationControls, SimulationMetrics, SimulationPreset, SimulationResult, SimulationSummary, TransferRoute } from "@/lib/api-types";
import { Timeline, riskColors } from "./charts";
import { accuracyColumns, DataTable, DownloadButton, expiryColumns, inventoryColumns, procurementColumns, redistributionColumns, Select, stockoutColumns } from "./operations";
import { Badge, Busy, Button, ErrorState, Field, Loading, Panel, Table, useData, useWorkspace, waitForJob, type Column } from "./ui";

const Map = dynamic(() => import("./map"), { ssr: false, loading: () => <Loading /> });
const NO_ROUTES: TransferRoute[] = [];
export function Network() {
  const search = useSearchParams();
  const [selected, setSelected] = useState(Number(search.get("facility_id")) || undefined);
  const graph = useData<NetworkGraph>("/network/graph");
  const selection = graph.data?.facilities.find(f => f.id === selected);
  const inv = useData<Page>(selection ? `/facilities/${selection.id}/inventory?limit=5` : null);
  const risk = useData<Page>(selection ? `/facilities/${selection.id}/risk?limit=5` : null);
  const expiry = useData<Page>(selection ? `/expiry/risks?facility_id=${selection.id}&limit=5` : null);
  const transfers = useData<Page>(selection ? `/redistribution/proposals?facility_id=${selection.id}&limit=5` : null);
  if (graph.isPending) return <Loading/>;
  if (graph.error) return <ErrorState error={graph.error}/>;
  const { facilities, proposals } = graph.data;
  const linkedTables = [
    { label: "Batch inventory", href: "/inventory", rows: inv.data?.items, columns: inventoryColumns },
    { label: "Stockout risks", href: "/predictions", rows: risk.data?.items, columns: stockoutColumns },
    { label: "Expiry risks", href: "/expiry", rows: expiry.data?.items, columns: expiryColumns },
    { label: "Transfer proposals", href: "/redistribution", rows: transfers.data?.items, columns: redistributionColumns },
  ];
  return <>
    <Panel title="Healthcare network" subtitle="Synthetic facility locations and estimated transfer routes" action={<Badge tone="healthy">Simulation data</Badge>}>
      <div className="map-layout">
        <Map facilities={facilities} routes={proposals} selected={selection?.id} select={setSelected}/>
        <div className="facility-list">{facilities.map(f => <button key={f.id} className={f.id === selection?.id ? "active" : ""} onClick={() => setSelected(f.id)}>
          <MapPin size={16} style={{ color: riskColors[f.risk_level] }}/><span><strong>{f.name}</strong><small>{f.facility_type}</small></span>
        </button>)}</div>
      </div>
      <div className="map-legend">{Object.entries(riskColors).map(([name, color]) => <span key={name}><i style={{ background: color }}/>{name}</span>)}
        <span><i style={{ background: "#397bd3" }}/>Eligible surplus</span></div>
    </Panel>
    {selection && <Panel title={selection.name} subtitle={selection.address} action={<Badge tone={selection.risk_level}>{selection.risk_level}</Badge>}>
      <div className="detail-stats"><span>Facility type<strong>{selection.facility_type}</strong></span>
        <span>High-risk SKU positions<strong>{num(selection.at_risk)}</strong></span><span>Eligible surplus<strong>{num(selection.surplus)}</strong></span></div>
      <div className="linked-tables">{linkedTables.map(({ label, href, rows, columns }) => <div key={label}>
        <h3>{label} <Link className="text-link" href={`${href}?facility_id=${selection.id}`}>View more <ArrowRight size={14}/></Link></h3>
        <Table rows={rows ?? []} columns={columns} rowKey={r => r.id}/></div>)}</div>
    </Panel>}
  </>;
}

type Chat = {
  question: string;
  answer: string;
  rows: Row[];
  evidence: { label: string; href: string }[];
  context?: { facility_id: number | null; medicine_id: number | null };
};
export function Copilot() {
  const { user, toast } = useWorkspace();
  const key = `mediflow-copilot-${user.id}`;
  const [messages, setMessages] = useState<Chat[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const suggestions = useData<{ items: string[] }>("/ai/suggested-questions");
  useEffect(() => {
    try { setMessages(JSON.parse(sessionStorage.getItem(key) ?? "[]")); } catch { setMessages([]); }
  }, [key]);
  async function ask(text: string) {
    const value = text.trim();
    if (value.length < 2 || busy) return;
    setBusy(true);
    setQuestion("");
    try {
      const answer = await request<Omit<Chat, "question">>("/ai/chat", "POST", {
        question: value, context: messages.at(-1)?.context,
      });
      const next = [...messages, { question: value, ...answer }].slice(-20);
      setMessages(next);
      sessionStorage.setItem(key, JSON.stringify(next));
    } catch (error) { toast((error as Error).message, true); setQuestion(value); } finally { setBusy(false); }
  }
  return <Panel title="Supply-chain copilot" subtitle="Ask about computed inventory, forecasts, transfers, and simulations">
    <div className="chat">
      {!messages.length && <div className="chat-intro"><span className="metric-icon icon-teal"><Sparkles size={24}/></span><h3>What would you like to investigate?</h3>
        <div className="suggestions">{suggestions.data?.items.map(s => <button key={s} onClick={() => void ask(s)} disabled={busy}>{s}<ArrowRight size={14}/></button>)}</div></div>}
      <div aria-live="polite">{messages.map((message, index) => <div key={index} className="exchange">
        <div className="chat-user">{message.question}</div><div className="chat-result">
          <span className="metric-icon icon-teal"><Sparkles size={16}/></span><div><p>{message.answer}</p>
          {!!message.rows?.length && <Table<Row> rows={message.rows} columns={Object.keys(message.rows[0]).map(label => ({ label, render: r => String(r[label] ?? "—") }))}/>}
          <div className="actions">{message.evidence?.map(item => <Link className="text-link" key={item.href} href={item.href}>{item.label} <ArrowRight size={14}/></Link>)}</div>
        </div></div></div>)}</div>
      {busy && <div className="chat-pending"><Busy busy>Reading computed evidence…</Busy></div>}
      <form className="composer" onSubmit={e => { e.preventDefault(); void ask(question); }}>
        <input aria-label="Ask the copilot" value={question} onChange={e => setQuestion(e.target.value)} placeholder="Ask about the supply network…" maxLength={1500}/>
        <Button variant="primary" aria-label="Send question" disabled={busy || question.trim().length < 2}><Send size={17}/></Button>
      </form>
    </div>
  </Panel>;
}

const scenarioMetrics: [keyof SimulationMetrics, string][] = [
  ["projected_stockouts", "Projected stockouts"], ["stockout_days", "Stockout days"], ["demand_fulfillment", "Demand fulfillment"],
  ["expiry_wastage", "Expiry wastage (units)"], ["procurement_expenditure", "Procurement expenditure"], ["transportation_expenditure", "Transportation expenditure"],
  ["emergency_procurement_units", "Emergency procurement units"], ["inventory_utilization", "Inventory utilization"],
];
const controlDefaults: SimulationControls = {
  demand_increase: 30, supplier_delay: 0, transport_cost_percent: 100, budget_percent: 100, inventory_percent: 100, duration: 30, capacity_percent: 100, safety_days: 4,
};
const controls = [
  ["demand_increase", "Demand change", -50, 300, "%"], ["supplier_delay", "Supplier delay", 0, 45, " days"],
  ["transport_cost_percent", "Transportation cost", 10, 500, "%"], ["budget_percent", "Procurement budget", 0, 200, "%"],
  ["inventory_percent", "Available inventory", 0, 200, "%"], ["duration", "Duration", 7, 60, " days"],
  ["capacity_percent", "Transportation capacity", 0, 200, "%"], ["safety_days", "Safety stock coverage", 0, 30, " days"],
] as const satisfies ReadonlyArray<readonly [keyof SimulationControls, string, number, number, string]>;

export function SimulationLab() {
  const { user, toast } = useWorkspace();
  const cache = useQueryClient();
  const [preset, setPreset] = useState("demand_surge");
  const [values, setValues] = useState(controlDefaults);
  const [facility, setFacility] = useState("");
  const [timelineFacility, setTimelineFacility] = useState("");
  const [id, setId] = useState<number>();
  const [busy, setBusy] = useState(false);
  const scenarios = useData<{ items: SimulationPreset[] }>("/simulation/scenarios");
  const history = useData<Page<SimulationSummary>>("/simulation/history");
  const facilities = useData<{items: Facility[]}>("/facilities");
  const result = useData<SimulationResult>(id ? `/simulation/results/${id}` : null);
  const allowed = !user.facility_id && ["network_admin", "supply_chain_analyst"].includes(user.role);
  async function start() {
    setBusy(true);
    try {
      const job = await request<Job>("/simulation/run", "POST", { scenario: preset, ...values, facility_id: facility ? Number(facility) : null });
      const data = await waitForJob<{ result_id: number }>(job.id);
      setId(data?.result_id);
      await cache.invalidateQueries({ queryKey: ["/simulation/history"] });
      toast("Simulation completed");
    } catch (error) { toast((error as Error).message, true); } finally { setBusy(false); }
  }
  const record = result.data, base = record?.baseline_results, improved = record?.optimized_results;
  const focusBase = base?.facility_timelines.find(item => String(item.id) === timelineFacility);
  const focusImproved = improved?.facility_timelines.find(item => String(item.id) === timelineFacility);
  const rows = base && improved ? base.timeline.map((point, i) => ({
    date: point.date,
    baseline: focusBase?.inventory[i] ?? point.inventory,
    optimized: focusImproved?.inventory[i] ?? improved.timeline[i]?.inventory,
  })) : [];
  return <>
    <Panel title="Configure a scenario" subtitle="Model a hypothetical disruption with isolated inventory"
      action={<Button variant="primary" disabled={busy || !allowed} onClick={() => void start()}><Busy busy={busy}>{!busy && <Play size={16}/>} {busy ? "Running simulation…" : "Run simulation"}</Busy></Button>}>
      <div className="filters">
        <Select label="Scenario" value={preset} onChange={value => {
          setPreset(value);
          const overrides = scenarios.data?.items.find(s => s.id === value)?.defaults ?? {};
          setValues({ ...controlDefaults, ...Object.fromEntries(Object.entries(overrides).filter(([, v]) => typeof v === "number")) });
        }} options={scenarios.data?.items.map(s => ({ value: s.id, label: s.name })) ?? [{ value: "demand_surge", label: "Demand surge" }]}/>
        <Select label="Apply disruption to" value={facility} onChange={setFacility} anyLabel="All facilities"
          options={facilities.data?.items.map(f => ({ value: String(f.id), label: f.name })) ?? []}/>
        <Select label="Previous runs" value={String(id ?? "")} onChange={v => setId(v ? Number(v) : undefined)} anyLabel="Select a run"
          options={history.data?.items.map(r => ({ value: String(r.id), label: `#${r.id} ${r.scenario_name} · ${dayLabel(r.created_at)}` })) ?? []}/>
      </div>
      <div className="sliders">{controls.map(([key, label, min, max, suffix]) => <label key={key}>
        <span>{label}<strong>{values[key]}{suffix}</strong></span>
        <input type="range" min={min} max={max} value={values[key]} onChange={e => setValues({ ...values, [key]: Number(e.target.value) })}/>
      </label>)}</div>
    </Panel>
    {id && (result.isPending ? <Loading/> : result.error ? <ErrorState error={result.error}/> : record && base && improved && <>
      <Panel title={record.scenario_name + " · estimated outcomes"} subtitle={`Simulated over ${record.scenario_parameters.duration} days under identical demand`}
        action={<DownloadButton kind="simulation" simulation={id}/>}>
        <div className="summary-strip inset"><div><small>Projected stockouts prevented</small><strong>{num(base.projected_stockouts - improved.projected_stockouts)}</strong></div>
          <div><small>Stockout days avoided</small><strong>{num(base.stockout_days - improved.stockout_days)}</strong></div>
          <div><small>Expiry units avoided</small><strong>{num(base.expiry_wastage - improved.expiry_wastage, 1)}</strong></div>
          <div><small>Fulfillment improvement</small><strong>{num(improved.demand_fulfillment - base.demand_fulfillment, 2)} pp</strong></div>
          <div><small>Wastage value avoided</small><strong>{inr(improved.wastage_value_avoided)}</strong></div>
          <div><small>Procurement savings vs. purchase-only</small><strong>{inr(improved.procurement_savings_vs_purchase_only)}</strong></div></div>
        <Table rows={scenarioMetrics} columns={[
          { label: "Metric", render: ([, label]) => <strong>{label}</strong> },
          { label: "Without interventions", render: ([key]) => key.includes("expenditure") ? inr(base[key]) : num(base[key], 2) + (key.includes("fulfillment") || key.includes("utilization") ? "%" : "") },
          { label: "With interventions", render: ([key]) => key.includes("expenditure") ? inr(improved[key]) : num(improved[key], 2) + (key.includes("fulfillment") || key.includes("utilization") ? "%" : "") },
        ]}/>
      </Panel>
      <Panel title="Inventory timeline" subtitle="Baseline and optimized stock, in units" action={<Select label="Facility" value={timelineFacility} onChange={setTimelineFacility} anyLabel="Whole network"
        options={base.facility_timelines.map(f => ({ value: String(f.id), label: f.name }))}/>}>
        <Timeline rows={rows} series={[{ key: "baseline", label: "Without interventions", color: "#8394ad" }, { key: "optimized", label: "With interventions", color: "#0fa58d" }]}/>
      </Panel>
      {!!facilities.data?.items.length && <Panel title="Scenario geography" subtitle="Synthetic locations within this account's scope">
        <Map facilities={facilities.data.items} routes={NO_ROUTES} selected={timelineFacility ? Number(timelineFacility) : undefined} select={id => setTimelineFacility(String(id))} height={320}/>
      </Panel>}
    </>)}
  </>;
}

const reports: Record<string, {label: string; columns: Column<Row>[]}> = {
  stockouts: { label: "Stockout risk", columns: stockoutColumns }, expiry: { label: "Expiry wastage", columns: expiryColumns },
  inventory: { label: "Inventory health", columns: inventoryColumns }, redistribution: { label: "Redistribution performance", columns: redistributionColumns },
  procurement: { label: "Procurement planning", columns: procurementColumns }, accuracy: { label: "Forecast accuracy", columns: [
    { label: "Facility ID", render: r => r.facility_id }, { label: "Medicine ID", render: r => r.medicine_id }, ...accuracyColumns,
  ]},
  facility: { label: "Facility performance", columns: [
    { label: "Facility", render: r => r.name }, { label: "Type", render: r => r.facility_type },
    { label: "Risk", render: r => <Badge tone={r.risk_level}>{r.risk_level}</Badge> },
    { label: "At-risk positions", render: r => num(r.at_risk) }, { label: "Surplus units", render: r => num(r.surplus) },
  ]},
  simulation: { label: "Simulation outcomes", columns: [
    { label: "Run", render: r => `#${r.id}` }, { label: "Scenario", render: r => r.scenario_name }, { label: "Created", render: r => dayLabel(r.created_at) },
  ]},
};
export function Reports() {
  const [kind, setKind] = useState("stockouts");
  const [page, setPage] = useState(0);
  const [simulationId, setSimulationId] = useState<number>();
  const report = reports[kind];
  return <Panel title={report.label} subtitle="Report for the current synthetic network scope" action={<div className="actions">
    <Button onClick={() => window.print()}><Printer size={16}/> Print</Button>
    {(kind !== "simulation" || simulationId) && <DownloadButton kind={kind} simulation={simulationId}/>}
  </div>}><div className="filters"><Select label="Report" value={kind} onChange={v => { setKind(v); setPage(0); }}
    options={Object.entries(reports).map(([value, { label }]) => ({ value, label }))}/></div>
    <DataTable path={`/reports/${kind}`} columns={report.columns} page={page} setPage={setPage}
      onRow={kind === "simulation" ? r => setSimulationId(r.id) : undefined} selected={simulationId}/>
  </Panel>;
}

const editable: Record<string, string[]> = {
  users: ["role", "facility_id"], facilities: ["status", "cold_chain_supported", "storage_capacity"],
  suppliers: ["status", "average_lead_time", "minimum_order_quantity", "transportation_cost", "reliability_score", "cold_chain_supported"],
};
const roleOptions = ["network_admin", "facility_manager", "inventory_manager", "procurement_officer", "supply_chain_analyst", "viewer"];
export function Settings() {
  const { user, toast } = useWorkspace();
  const cache = useQueryClient();
  const policy = useData<{policy: Row; roles: string[]; can_edit: boolean}>("/settings");
  const [draft, setDraft] = useState<Row>();
  const [tab, setTab] = useState("users");
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<Row>();
  const [profile, setProfile] = useState<Row>();
  const [busy, setBusy] = useState(false);
  const admin = user.role === "network_admin";
  const facilities = useData<{ items: Facility[] }>(admin ? "/facilities" : null);
  useEffect(() => { if (policy.data) setDraft(policy.data.policy); }, [policy.data]);
  const adminColumns: Column<Row>[] = tab === "audit" ? [
    { label: "Action", render: r => title(r.action) }, { label: "Object", render: r => `${title(r.entity_type)} #${r.entity_id}` },
    { label: "Actor ID", render: r => r.user_id }, { label: "Date", render: r => dayLabel(r.timestamp) },
    { label: "Change", render: r => <code className="wrap-code">{JSON.stringify(r.new_value)}</code> },
  ] : [
    { label: "ID", render: r => r.id }, { label: "Name", render: r => <strong>{r.name}</strong> },
    ...editable[tab].map(label => ({ label: title(label), render: (r: Row) => typeof r[label] === "boolean" ? r[label] ? "Yes" : "No" : String(r[label] ?? "—") })),
  ];
  async function save(path: string, data: Row, method = "PATCH") {
    setBusy(true);
    try { await request(path, method, data); toast("Changes saved"); await cache.invalidateQueries(); return true; }
    catch (error) { toast((error as Error).message, true); return false; }
    finally { setBusy(false); }
  }
  return <>
    <Panel title="Risk and forecasting policy" subtitle="Configure shortage windows, donor protection, budget, and normalized priorities">
      {policy.isPending ? <Loading/> : policy.error ? <ErrorState error={policy.error}/> : draft && <form onSubmit={e => { e.preventDefault(); void save("/settings", draft); }}>
        <div className="settings-fields">{Object.entries(draft).filter(([, value]) => typeof value === "number").map(([key, value]) =>
          <Field label={title(key)} key={key}><input type="number" min={0} value={value} disabled={!admin || key === "forecast_days"}
            onChange={e => setDraft({ ...draft, [key]: Number(e.target.value) })}/></Field>)}</div>
        <h3 className="subheading">Recommendation weights</h3>
        <div className="settings-fields">{Object.entries(draft.weights as Record<string, number>).map(([key, value]) =>
          <Field label={title(key)} key={key}><input type="number" step=".01" min={0} max={1} value={value} disabled={!admin}
            onChange={e => setDraft({ ...draft, weights: { ...draft.weights, [key]: Number(e.target.value) } })}/></Field>)}</div>
        {admin && <div className="panel-note"><Button variant="primary" disabled={busy}><Settings2 size={16}/> Save policy</Button></div>}
      </form>}
    </Panel>
    {admin && <Panel title="Administration" subtitle="Facility and supplier records, role assignments, and audit history"
      action={tab === "users" && <Button onClick={() => setProfile(profile ? undefined : { email: "", name: "", password: "" })}>Add user</Button>}>
      <div className="tabs">{["users", "facilities", "suppliers", "audit"].map(value => <button key={value} className={tab === value ? "active" : ""} onClick={() => {
        setTab(value); setPage(0); setSelected(undefined); setProfile(undefined);
      }}>{title(value)}</button>)}</div>
      {profile && <form className="inline-form" onSubmit={async e => { e.preventDefault(); if (await save("/auth/register", profile, "POST")) setProfile(undefined); }}>
        {["name", "email", "password"].map(key => <Field label={title(key)} key={key}><input required type={key === "name" ? "text" : key}
          minLength={key === "password" ? 12 : 2} value={profile[key]} onChange={e => setProfile({ ...profile, [key]: e.target.value })}/></Field>)}
        <Button variant="primary" disabled={busy}>Create user</Button></form>}
      <DataTable path={`/admin/${tab}`} columns={adminColumns} page={page} setPage={setPage} onRow={tab === "audit" ? undefined : setSelected} selected={selected?.id}/>
      {selected && <form className="inline-form" onSubmit={async e => {
        e.preventDefault();
        if (await save(`/admin/${tab}/${selected.id}`, Object.fromEntries(editable[tab].map(key => [key, selected[key]])))) setSelected(undefined);
      }}><strong>{selected.name}</strong>
        {editable[tab].map(key => key === "role" || key === "status" || key === "facility_id"
          ? <Select key={key} label={title(key)} value={String(selected[key] ?? "")}
            options={key === "facility_id" ? facilities.data?.items.map(f => ({ value: String(f.id), label: f.name })) ?? [] :
              (key === "role" ? roleOptions : ["active", "inactive"]).map(value => ({ value, label: title(value) }))}
            anyLabel={key === "facility_id" ? "Network scope" : undefined}
            onChange={value => setSelected({ ...selected, [key]: key === "facility_id" ? Number(value) || null : value })}/>
          : <Field label={title(key)} key={key}>{typeof selected[key] === "boolean"
            ? <input type="checkbox" checked={selected[key]} onChange={e => setSelected({ ...selected, [key]: e.target.checked })}/>
            : <input type="number" step="any" min={0} value={selected[key]} onChange={e => setSelected({ ...selected, [key]: Number(e.target.value) })}/>}</Field>)}
        <Button variant="primary" disabled={busy}>Save record</Button>
      </form>}
    </Panel>}
    <div className="footnote"><FlaskConical size={16}/> Policy defaults are for synthetic demonstration scenarios.</div>
  </>;
}
