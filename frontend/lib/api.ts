const localHost = typeof window !== "undefined" && window.location.hostname === "127.0.0.1" ? "127.0.0.1" : "localhost";
export const API_URL = process.env.NEXT_PUBLIC_API_URL || `http://${localHost}:8000/api/v1`;

export type Row = Record<string, any>;
export type Page<T = Row> = { items: T[]; total: number; limit: number; offset: number };
export type User = { id: number; name: string; email: string; role: string; facility_id: number | null };
export type Job = { id: string; status: string; message?: string; result?: Row };
export type Facility = { id: number; name: string; facility_type: string; address: string; latitude: number; longitude: number; risk_level: string; surplus: number; at_risk: number };
export type Overview = {
  date: string; kpis: Record<string, number>; health: number | null; health_formula: string;
  distribution: { name: string; value: number }[]; facilities: Facility[];
  demand: Row[]; inventory: Row[]; expiry_timeline: Row[]; priority: Row[]; recommendations: Row[];
};

export function params(values: Record<string, string | number | undefined | null>) {
  const query = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value !== "" && value !== undefined && value !== null) query.set(key, String(value));
  });
  return query.size ? "?" + query.toString() : "";
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

export async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const headers = new Headers();
  if (method !== "GET") headers.set("X-MediFlow-Request", "1");
  if (body !== undefined) headers.set("Content-Type", "application/json");
  const response = await fetch(API_URL + path, { method, headers, credentials: "include",
    body: body === undefined ? undefined : JSON.stringify(body) });
  if (!response.ok) {
    const json = await response.json().catch(() => ({}));
    throw new ApiError(response.status, json.error?.message ?? response.statusText ?? "Request failed");
  }
  if (response.status === 204) return undefined as T;
  return (response.headers.get("content-type")?.includes("text/csv") ? await response.text() : await response.json()) as T;
}

export async function download(path: string, filename: string) {
  const csv = await request<string>(path);
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const num = (value: number | undefined | null, digits = 0) =>
  value == null ? "—" : new Intl.NumberFormat("en-IN", { maximumFractionDigits: digits }).format(value);
export const inr = (value: number | undefined | null) => value == null ? "—" : "₹" + num(value);
export const dayLabel = (day?: string | null) => day ? new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(day)) : "—";
export const title = (s: string) => s.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase());
