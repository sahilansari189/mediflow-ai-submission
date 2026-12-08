"use client";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, ChevronLeft, ChevronRight, Inbox, LoaderCircle } from "lucide-react";
import { cloneElement, createContext, isValidElement, useContext, useId, type ReactElement, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Button } from "./ui/button";
import { request, type Job, type User } from "@/lib/api";

export { Button, cn };
export const WorkspaceContext = createContext<{ token: string; user: User; toast: (message: string, error?: boolean) => void } | null>(null);
export function useWorkspace() {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("Workspace context is required");
  return value;
}
export function useData<T>(path: string | null) {
  const { token } = useWorkspace();
  return useQuery({ queryKey: [path, token], queryFn: () => request<T>(path!, token), enabled: !!path, staleTime: 20000 });
}
export async function waitForJob(id: string, token: string) {
  for (let i = 0; i < 380; i++) {
    await new Promise(resolve => setTimeout(resolve, 900));
    const job = await request<Job>("/jobs/" + id, token);
    if (job.status === "completed") return job.result;
    if (job.status === "failed") throw new Error(job.message ?? "Job failed");
  }
  throw new Error("This job is still running. Check the list again shortly.");
}

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: string }) {
  return <span className={cn("badge", "tone-" + tone.toLowerCase().replaceAll(" ", "-"))}><i />{children}</span>;
}
export function Loading() {
  return <div role="status" aria-label="Loading" className="loading-grid"><div /><div /><div /></div>;
}
export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  return <div className="empty"><AlertCircle size={23} /><strong>Unable to load data</strong><p>{error instanceof Error ? error.message : "Try again in a moment."}</p>{retry && <Button onClick={retry}>Try again</Button>}</div>;
}
export function Empty({ message = "No records match these filters." }: { message?: string }) {
  return <div className="empty"><Inbox size={23} /><p>{message}</p></div>;
}
export function Panel({ title, subtitle, action, children, className }: { title: string; subtitle?: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return <section className={cn("panel", className)}>
    <div className="panel-head"><div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>{action}</div>
    {children}
  </section>;
}
export type Column<T> = { label: string; render: (row: T) => ReactNode };
export function Table<T>({ rows, columns, onRow, selected, rowKey, empty }: { rows: T[]; columns: Column<T>[]; onRow?: (row: T) => void; selected?: unknown; rowKey?: (row: T) => string | number; empty?: string }) {
  if (!rows.length) return <Empty message={empty} />;
  return <div className="table-wrap"><table><thead><tr>{columns.map(col => <th key={col.label} scope="col">{col.label}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => {
      const key = rowKey?.(row) ?? index;
      return <tr key={key} className={cn(onRow && "clickable", selected === key && "selected")} onClick={onRow && (() => onRow(row))}
        onKeyDown={onRow && (e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onRow(row); } })} tabIndex={onRow ? 0 : undefined}>
        {columns.map(col => <td key={col.label}>{col.render(row)}</td>)}</tr>;
    })}</tbody></table></div>;
}
export function Pager({ page, total, size, onChange }: {page: number; total: number; size: number; onChange: (page: number) => void}) {
  return <div className="pager"><span>{total ? `${page * size + 1}–${Math.min((page + 1) * size, total)} of ${total.toLocaleString("en-IN")}` : "0 records"}</span>
    <div><Button aria-label="Previous page" disabled={!page} onClick={() => onChange(page - 1)}><ChevronLeft size={15}/></Button>
      <Button aria-label="Next page" disabled={(page + 1) * size >= total} onClick={() => onChange(page + 1)}><ChevronRight size={15}/></Button></div></div>;
}
export function Busy({ busy, children }: { busy: boolean; children: ReactNode }) {
  return <>{busy && <LoaderCircle className="spin" size={15} />}{children}</>;
}
export function Field({ label, children }: {label: string; children: ReactNode}) {
  const id = useId();
  return <div className="field"><label htmlFor={id}>{label}</label>{isValidElement(children) &&
    cloneElement(children as ReactElement<{ id?: string }>, { id })}</div>;
}
