"use client";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { dayLabel, num } from "@/lib/api";
import type { CountBucket, InventoryPoint } from "@/lib/api-types";
import { Empty } from "./ui";

export const riskColors: Record<string, string> = { Critical: "#df5c61", High: "#e78955", Medium: "#e9b95d", Low: "#75aaa0", Healthy: "#25a891" };
const palette = { emerald: "#0fa58d", teal: "#62bfc0", slate: "#8394ad", red: "#e16d65" };
type TimelinePoint = { date: string; lower_bound?: number | null; upper_bound?: number | null };
type Series<T> = { key: Exclude<Extract<keyof T, string>, keyof TimelinePoint>; label: string; color?: string; dash?: boolean };

export function Timeline<T extends TimelinePoint>({ rows, series, range, height = 248 }: {
  rows: T[]; series: Series<NoInfer<T>>[]; range?: boolean; height?: number;
}) {
  if (!rows.length) return <Empty message="There is no time series for this selection." />;
  const data = range ? rows.map(row => ({ ...row, range: row.lower_bound == null ? null : [row.lower_bound, row.upper_bound] })) : rows;
  return <div className="chart" style={{ height }} role="img" aria-label={series.map(item => item.label).join(", ") + " by date"}>
    <ResponsiveContainer width="100%" height="100%" minWidth={0} initialDimension={{ width: 600, height }}>
      <ComposedChart data={data} margin={{ top: 10, left: -16, right: 12, bottom: 1 }}>
        <CartesianGrid vertical={false} stroke="var(--line)" strokeDasharray="3 5" />
        <XAxis dataKey="date" tickFormatter={dayLabel} tickLine={false} axisLine={false} minTickGap={23} tick={{ fill: "var(--muted)", fontSize: 11 }} />
        <YAxis tickFormatter={value => Intl.NumberFormat("en-IN", { notation: "compact" }).format(value)} tickLine={false} axisLine={false} tick={{ fill: "var(--muted)", fontSize: 11 }} />
        <Tooltip labelFormatter={label => typeof label === "string" ? dayLabel(label) : ""} formatter={(value) => Array.isArray(value) ? value.map(v => num(Number(v), 2)).join("–") : num(Number(value), 2)}
          contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 10, color: "var(--ink)" }} />
        {range && <Area dataKey="range" name="Validation band" type="monotone" stroke="none" fill={palette.teal} fillOpacity={.22} isAnimationActive={false} />}
        {series.map((item, index) => <Line key={item.key} dataKey={item.key} name={item.label} type="monotone" dot={false}
          stroke={item.color ?? (index ? palette.emerald : palette.teal)} strokeWidth={2.6} strokeDasharray={item.dash ? "5 4" : undefined} isAnimationActive={false} />)}
      </ComposedChart>
    </ResponsiveContainer>
  </div>;
}
export function InventoryArea({ rows }: { rows: InventoryPoint[] }) {
  if (!rows.length) return <Empty />;
  return <div className="chart" style={{ height: 220 }} role="img" aria-label="Projected network stock">
    <ResponsiveContainer width="100%" height="100%" minWidth={0} initialDimension={{ width: 500, height: 220 }}>
      <AreaChart data={rows} margin={{ top: 12, left: -13, right: 14 }}><CartesianGrid vertical={false} stroke="var(--line)" strokeDasharray="3 5" />
      <XAxis dataKey="date" tickFormatter={dayLabel} tickLine={false} axisLine={false} tick={{ fill: "var(--muted)", fontSize: 11 }} minTickGap={20}/>
      <YAxis tickFormatter={value => Intl.NumberFormat("en-IN", { notation: "compact" }).format(value)} axisLine={false} tickLine={false} tick={{ fill: "var(--muted)", fontSize: 11 }}/>
      <Tooltip labelFormatter={label => typeof label === "string" ? dayLabel(label) : ""} formatter={v => num(Number(v))} />
      <Area dataKey="inventory" name="Projected units" type="monotone" fill="#21af97" fillOpacity={.12} stroke="#20a48e" strokeWidth={2.6} isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  </div>;
}
export function RiskDonut({ rows }: { rows: CountBucket[] }) {
  const total = rows.reduce((sum, row) => sum + row.value, 0);
  return <div className="risk-body"><div className="donut" role="img" aria-label="Stockout risk distribution">
    {total > 0 && <ResponsiveContainer width="100%" height="100%" minWidth={0} initialDimension={{ width: 190, height: 190 }}>
      <PieChart><Pie data={rows} dataKey="value" nameKey="name" innerRadius="69%" outerRadius="92%" paddingAngle={3} stroke="none" isAnimationActive={false}>
        {rows.map(row => <Cell key={row.name} fill={riskColors[row.name]} />)}
      </Pie><Tooltip formatter={v => num(Number(v))}/></PieChart>
    </ResponsiveContainer>}
    <div className="donut-label"><strong>{num(total)}</strong><span>SKU positions</span></div>
  </div><div className="risk-legend">{rows.map(row => <div key={row.name}><span><i style={{ background: riskColors[row.name] }}/>{row.name}</span><strong>{num(row.value)}</strong></div>)}</div></div>;
}
export function ExpiryBars({ rows }: { rows: CountBucket[] }) {
  return <div className="chart" style={{ height: 220 }} role="img" aria-label="Expiry exposures by week">
    <ResponsiveContainer width="100%" height="100%" minWidth={0} initialDimension={{ width: 500, height: 220 }}><BarChart data={rows} margin={{ top: 8, left: -12, right: 8 }}>
    <CartesianGrid vertical={false} stroke="var(--line)" strokeDasharray="3 5" />
    <XAxis dataKey="name" tickLine={false} axisLine={false} tick={{ fill: "var(--muted)", fontSize: 10 }} minTickGap={18}/>
    <YAxis tickLine={false} axisLine={false} tick={{ fill: "var(--muted)", fontSize: 11 }}/>
    <Tooltip formatter={v => num(Number(v))}/><Bar dataKey="value" name="At-risk units" radius={[5, 5, 0, 0]} isAnimationActive={false}>
      {rows.map((r, i) => <Cell key={r.name} fill={i < 2 ? "#de9a5b" : "#64bcae"} />)}
    </Bar></BarChart></ResponsiveContainer>
  </div>;
}
