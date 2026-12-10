"use client";
import Link from "next/link";
import { Activity, ArrowRight, ArrowUpRight, Boxes, Building2, CircleAlert, Clock3, FlaskConical, PackageCheck, PackageOpen, ShoppingCart, TriangleAlert, Truck } from "lucide-react";
import { dayLabel, inr, num } from "@/lib/api";
import type { Overview } from "@/lib/api-types";
import { Badge, ErrorState, Loading, Panel, Table, useData } from "./ui";
import { ExpiryBars, InventoryArea, RiskDonut, Timeline, riskColors } from "./charts";

const metrics = [
  { key: "facilities", label: "Facilities", icon: Building2, color: "blue", path: "/network", foot: "Across the network" },
  { key: "skus", label: "Medicine SKUs", icon: Boxes, color: "teal", path: "/inventory", foot: "Active catalog" },
  { key: "facilities_at_risk", label: "Facilities at risk", icon: TriangleAlert, color: "orange", path: "/network", foot: "Critical or high risk" },
  { key: "predicted_stockouts", label: "Predicted stockouts", icon: Activity, color: "red", path: "/predictions", foot: "Next 30 days" },
  { key: "expiry_units", label: "Expiry exposure", icon: Clock3, color: "orange", path: "/expiry", foot: "At-risk units · 90 days" },
  { key: "surplus_units", label: "Eligible surplus", icon: PackageOpen, color: "teal", path: "/redistribution", foot: "Protected donor stock" },
  { key: "pending_proposals", label: "Pending transfers", icon: Truck, color: "blue", path: "/redistribution", foot: "Awaiting approval" },
  { key: "avoidable_wastage", label: "Avoidable wastage", icon: PackageCheck, color: "teal", path: "/expiry", foot: "Estimated value" },
  { key: "procurement", label: "Recommended spend", icon: ShoppingCart, color: "blue", path: "/procurement", foot: "Within configured budget" },
] as const;

export function Dashboard() {
  const query = useData<Overview>("/dashboard/overview");
  if (query.isPending) return <Loading />;
  if (query.error) return <ErrorState error={query.error} retry={() => void query.refetch()} />;
  const data = query.data!;
  const shortfalls = data.kpis.predicted_stockouts ?? 0;
  return <>
    <section className="health-banner">
      <div className="health-copy"><span className="health-tag"><Activity size={14}/> NETWORK HEALTH</span>
        <h2>{data.kpis.facilities_at_risk ? `${num(data.kpis.facilities_at_risk)} facilities need attention` : "Network stock is stable"}</h2>
        <p>{num(shortfalls)} facility–medicine stockouts projected over the next 30 days.</p>
        <Link href="/predictions" className="banner-link">Review stockout risks <ArrowRight size={15}/></Link>
      </div>
      <div className="health-score" title={data.health_formula}>
        <div className="score-ring" style={{ "--score": data.health ?? 0 } as React.CSSProperties}>
          <div><strong>{data.health ?? "—"}</strong><small> / 100</small></div>
        </div>
        <div><strong>Health score</strong><span><i/> {data.health == null ? "Awaiting forecasts" : "Weighted SKU risk"}</span></div>
      </div>
    </section>
    <div className="section-label"><h2>Network at a glance</h2><span><span className="live-dot"/> Snapshot · {dayLabel(data.date)}</span></div>
    <div className="metrics-grid">{metrics.map(({ key, label, icon: Icon, color, path, foot }) => <Link className="metric" href={path} key={key}>
      <div><span className={`metric-icon icon-${color}`}><Icon size={19}/></span><ArrowUpRight className="metric-arrow" size={15}/></div>
      <p>{label}</p><strong>{["avoidable_wastage", "procurement"].includes(key) ? inr(data.kpis[key]) : num(data.kpis[key])}</strong>
      <small>{foot}</small>
    </Link>)}</div>
    <div className="dashboard-grid">
      <Panel title="Demand outlook" subtitle="Historical consumption and 14-day forecast" action={<Link className="text-link" href="/predictions">Forecasts <ArrowUpRight size={13}/></Link>}>
        <div className="chart-key"><span><i style={{ background: "#8394ad" }}/> Consumption</span><span><i style={{ background: "#0fa58d" }}/> Forecast</span></div>
        <Timeline rows={data.demand} series={[{ key: "historical", label: "Consumption", color: "#8394ad" }, { key: "forecast", label: "Forecast", color: "#0fa58d", dash: true }]}/>
      </Panel>
      <Panel title="Stockout risk" subtitle="Risk by facility and medicine"><RiskDonut rows={data.distribution}/></Panel>
    </div>
    <div className="dashboard-halves">
      <Panel title="Projected inventory" subtitle="Network usable stock over the next 14 days"><InventoryArea rows={data.inventory}/></Panel>
      <Panel title="Upcoming expiry" subtitle="Projected unused units by week" action={<Link className="text-link" href="/expiry">Batches <ArrowUpRight size={13}/></Link>}><ExpiryBars rows={data.expiry_timeline}/></Panel>
    </div>
    <Panel title="Priority alerts" subtitle="Critical and high-risk stock positions" action={<Link className="text-link" href="/predictions">View predictions <ArrowRight size={14}/></Link>}>
      <Table rows={data.priority} rowKey={r => r.id} columns={[
        { label: "Facility", render: r => <strong>{r.evidence.facility}</strong> }, { label: "Medicine", render: r => r.evidence.medicine },
        { label: "Risk", render: r => <Badge tone={r.risk_level}>{r.risk_level}</Badge> },
        { label: "Stockout date", render: r => dayLabel(r.predicted_stockout_date) },
        { label: "Shortage", render: r => num(r.estimated_shortage, 1) },
      ]}/>
    </Panel>
    <div className="dashboard-halves">
      <Panel title="Facility risk heatmap" subtitle="Highest forecast risk at each facility">
        <div className="heatmap">{data.facilities.map(f => <Link title={f.name + " · " + f.risk_level} aria-label={f.name + " · " + f.risk_level} key={f.id} href={`/network?facility_id=${f.id}`} style={{ background: riskColors[f.risk_level] ?? "#89afaa" }}>{f.name.split(" ")[0]}</Link>)}</div>
      </Panel>
      <Panel title="Priority transfers" subtitle="Current optimized recommendations" action={<Link className="text-link" href="/redistribution">Transfers <ArrowRight size={14}/></Link>}>
        {data.recommendations.length ? <div className="callout-list">{data.recommendations.slice(0, 4).map(r => <Link key={r.id} href={`/redistribution?id=${r.id}`}><Truck size={17}/><div><strong>{r.evidence.medicine}</strong><span>{r.evidence.source} → {r.evidence.destination}</span></div><span>{num(r.quantity)} units</span></Link>)}</div> : <div className="empty"><CircleAlert size={20}/>No eligible plans at this time.</div>}
      </Panel>
    </div>
    <div className="footnote"><FlaskConical size={15}/> Synthetic network. Financial impact and outcomes are modeled estimates.</div>
  </>;
}
