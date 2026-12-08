"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { motion, useReducedMotion } from "framer-motion";
import { Activity, ArrowRight, Bell, Boxes, ChartNoAxesCombined, ChevronDown, CircleCheck, FlaskConical, LayoutDashboard, LogOut, Map, Menu, Moon, Search, Settings2, Shield, ShoppingCart, Sparkles, Sun, Timer, Truck, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { ApiError, request, title, type Page, type User } from "@/lib/api";
import { Copilot, Network, Reports, Settings, SimulationLab } from "./analysis-pages";
import { Dashboard } from "./dashboard";
import { Expiry, Inventory, Predictions, Procurement, Redistribution } from "./operations";
import { Badge, Busy, Button, Field, Loading, WorkspaceContext, cn, useData } from "./ui";

const groups = [
  { label: "WORKSPACE", items: [
    { path: "/", title: "Command Center", icon: LayoutDashboard, component: Dashboard, description: "Monitor inventory health, forecast shortages, and prioritize interventions." },
    { path: "/network", title: "Network Map", icon: Map, component: Network, description: "Explore facility stock positions and potential redistribution routes." },
    { path: "/inventory", title: "Inventory", icon: Boxes, component: Inventory, description: "Track usable inventory, reservations, and batch movements." },
  ]},
  { label: "INTELLIGENCE", items: [
    { path: "/predictions", title: "Predictive Intelligence", icon: Activity, component: Predictions, description: "Compare forecasts and identify stock positions that need intervention." },
    { path: "/expiry", title: "Expiry Intelligence", icon: Timer, component: Expiry, description: "Identify batches at risk and recover stock before it expires." },
    { path: "/redistribution", title: "Redistribution", icon: Truck, component: Redistribution, description: "Review feasible transfers and manage the simulated approval workflow." },
    { path: "/procurement", title: "Procurement", icon: ShoppingCart, component: Procurement, description: "Plan purchases against forecasts, inventory, and budget." },
    { path: "/copilot", title: "AI Copilot", icon: Sparkles, component: Copilot, description: "Investigate inventory decisions using evidence from the network." },
  ]},
  { label: "OPERATIONS", items: [
    { path: "/simulation", title: "Simulation Lab", icon: FlaskConical, component: SimulationLab, description: "Test supply disruptions and compare intervention outcomes." },
    { path: "/reports", title: "Reports & Analytics", icon: ChartNoAxesCombined, component: Reports, description: "Review and export supply-chain reports." },
    { path: "/settings", title: "Settings", icon: Settings2, component: Settings, description: "Manage forecasting policy, facility assignments, and audit history." },
  ]},
];
const pages = groups.flatMap(g => g.items);
const sessionKey = "mediflow-session";

function Brand() {
  return <div className="brand"><span className="brand-mark"><Activity size={23} strokeWidth={2.6}/></span>
    <span><strong>MediFlow<span> AI</span></strong><small>SUPPLY INTELLIGENCE</small></span></div>;
}

function SignIn({ onLogin }: { onLogin: (token: string, user: User) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function login(address: string, credential: string) {
    setBusy(true);
    setError("");
    try {
      const data = await request<{ access_token: string; user: User }>("/auth/login", "", "POST", { email: address, password: credential });
      onLogin(data.access_token, data.user);
    } catch (error) {
      setError(error instanceof TypeError ? "The MediFlow API is unreachable. Start the backend and try again." : (error as Error).message);
    } finally { setBusy(false); }
  }
  return <div className="sign-in">
    <section className="sign-story"><Brand/><div className="sign-copy"><span><Activity size={16}/> MEDICINE SUPPLY INTELLIGENCE</span>
      <h1>See shortages<br/>before they happen.</h1>
      <p>Forecast demand, evaluate expiry exposure, and coordinate inventory across a simulated healthcare network.</p>
    </div><div className="sign-footer"><Shield size={15}/> Synthetic operations environment</div></section>
    <section className="sign-form"><form onSubmit={e => { e.preventDefault(); void login(email, password); }}>
      <div className="sign-mobile-brand"><Brand/></div><h2>Sign in to MediFlow</h2><p>Enter your workspace credentials.</p>
      <Field label="Email address"><input type="email" required value={email} autoComplete="username" onChange={e => setEmail(e.target.value)} placeholder="name@example.com"/></Field>
      <Field label="Password"><input type="password" required value={password} autoComplete="current-password" onChange={e => setPassword(e.target.value)} placeholder="Your password"/></Field>
      {error && <div className="form-error" role="alert">{error}</div>}
      <Button variant="primary" disabled={busy}><Busy busy={busy}>Sign in <ArrowRight size={17}/></Busy></Button>
      {process.env.NEXT_PUBLIC_DEMO_MODE !== "false" && <Button type="button" disabled={busy} onClick={() => void login("admin@mediflow.demo", "MediFlowDemo!42")}><FlaskConical size={16}/> Sign in as demo administrator</Button>}
    </form></section>
  </div>;
}

function Alerts({ close }: { close: () => void }) {
  const query = useData<Page>("/dashboard/alerts?limit=5");
  return <div className="popover alert-popover"><div className="popover-title"><strong>Priority alerts</strong><button aria-label="Close alerts" onClick={close}><X size={16}/></button></div>
    {query.data?.items.map(a => <Link key={a.id} onClick={close} href={`/predictions?facility_id=${a.facility_id}&medicine_id=${a.medicine_id}`}>
      <Badge tone={a.severity}>{a.severity}</Badge><span>{a.message}</span></Link>)}
    {query.isPending && <p>Loading alerts…</p>}{query.error && <p>Unable to load alerts.</p>}{query.data?.total === 0 && <p>No priority alerts.</p>}
  </div>;
}

function Shell({ user, logOut }: { user: User; logOut: () => void }) {
  const router = useRouter();
  const path = usePathname();
  const reducedMotion = useReducedMotion();
  const page = pages.find(p => p.path === path);
  const Component = page?.component;
  const [drawer, setDrawer] = useState(false);
  const [open, setOpen] = useState("");
  const [dark, setDark] = useState(false);
  const [search, setSearch] = useState("");
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const selected = localStorage.getItem("mediflow-theme") === "dark";
    document.documentElement.classList.toggle("dark", selected);
    setDark(selected);
    function shortcuts(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") { event.preventDefault(); input.current?.focus(); }
      if (event.key === "Escape") { setOpen(""); setDrawer(false); }
    }
    window.addEventListener("keydown", shortcuts);
    return () => window.removeEventListener("keydown", shortcuts);
  }, []);
  const initials = user.name.trim().split(/\s+/).slice(0, 2).map(s => s[0]).join("").toUpperCase();
  return <div className="app-shell">
    <a className="skip-link" href="#main">Skip to content</a>
    {drawer && <button className="drawer-overlay" aria-label="Close navigation" onClick={() => setDrawer(false)}/>}
    <aside className={cn("sidebar", drawer && "drawer-open")}>
      <Link href="/" className="brand-link" aria-label="MediFlow AI Command Center" onClick={() => setDrawer(false)}><Brand/></Link>
      <div className="sidebar-tenant"><span className="tenant-icon"><Activity size={17}/></span><div><strong>Healthcare Network</strong><small>{user.facility_id ? "Facility workspace" : "Network workspace"}</small></div></div>
      <nav aria-label="Workspace navigation">{groups.map(g => <div className="nav-group" key={g.label}><div>{g.label}</div>
        {g.items.map(item => <Link className={cn("nav-link", path === item.path && "current")} href={item.path} key={item.path}
          aria-current={path === item.path ? "page" : undefined} onClick={() => { setDrawer(false); setOpen(""); }}>
          <item.icon size={17} strokeWidth={1.9}/><span>{item.title}</span>{path === item.path && <i/>}</Link>)}
      </div>)}</nav>
      <div className="sidebar-footer"><FlaskConical size={17}/><div><strong>Simulation workspace</strong><small>Synthetic data only</small></div></div>
    </aside>
    <div className="content-shell">
      <header className="topbar">
        <button className="icon-button mobile-menu" aria-label="Open navigation" onClick={() => setDrawer(!drawer)}><Menu size={22}/></button>
        <div className="breadcrumb"><span>Workspace</span><span>/</span><strong>{page?.title ?? "Page"}</strong></div>
        <div className="top-actions">
          <form className="global-search" role="search" onSubmit={e => { e.preventDefault(); if (search.trim()) router.push("/inventory?search=" + encodeURIComponent(search.trim())); }}>
            <Search size={16}/><input ref={input} aria-label="Search medicine or batch" value={search} onChange={e => setSearch(e.target.value)} placeholder="Search inventory…"/><kbd>Ctrl K</kbd></form>
          <button className="icon-button" aria-label={dark ? "Switch to light mode" : "Switch to dark mode"} onClick={() => {
            setDark(!dark); document.documentElement.classList.toggle("dark", !dark); localStorage.setItem("mediflow-theme", dark ? "light" : "dark");
          }}>{dark ? <Sun size={18}/> : <Moon size={18}/>}</button>
          <div className="pop-anchor"><button className="icon-button bell" aria-label="Priority alerts" aria-expanded={open === "alerts"} onClick={() => setOpen(open === "alerts" ? "" : "alerts")}><Bell size={19}/><i/></button>
            {open === "alerts" && <Alerts close={() => setOpen("")}/>}</div>
          <div className="pop-anchor"><button className="account-button" aria-label="Account menu" aria-expanded={open === "account"} onClick={() => setOpen(open === "account" ? "" : "account")}>
            <span className="avatar">{initials}</span><span className="account-label"><strong>{user.name}</strong><small>{title(user.role)}</small></span><ChevronDown size={13}/></button>
            {open === "account" && <div className="popover account-popover"><p>{user.email}</p><Button onClick={logOut}><LogOut size={16}/> Sign out</Button></div>}</div>
        </div>
      </header>
      <main id="main" className="main">
        <div className="page-head"><div><h1>{page?.title ?? "Page unavailable"}</h1><p>{page?.description}</p></div>
          <div className="page-meta"><Badge tone="healthy"><FlaskConical size={13}/> Simulation mode</Badge></div></div>
        <Suspense fallback={<Loading/>}>{Component ? <motion.div key={path} className="page-body" initial={reducedMotion ? false : { opacity: .84, y: 4 }}
          animate={{ opacity: 1, y: 0 }} transition={{ duration: .18 }}><Component/></motion.div>
          : <Link className="text-link" href="/">Back to Command Center <ArrowRight size={15}/></Link>}</Suspense>
      </main>
    </div>
  </div>;
}

export function Workspace() {
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } }));
  const [auth, setAuth] = useState<{token: string; user: User}>();
  const [ready, setReady] = useState(false);
  const [notice, setNotice] = useState<{text: string; error: boolean}>();
  const timeout = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  function toast(message: string, error = false) {
    setNotice({ text: message, error }); clearTimeout(timeout.current);
    timeout.current = setTimeout(() => setNotice(undefined), 4700);
  }
  function signOut() {
    sessionStorage.removeItem(sessionKey);
    if (auth) sessionStorage.removeItem(`mediflow-copilot-${auth.user.id}`);
    client.clear(); setAuth(undefined); document.documentElement.classList.remove("dark");
  }
  useEffect(() => {
    const token = sessionStorage.getItem(sessionKey);
    if (!token) { setReady(true); return; }
    request<User>("/auth/me", token).then(user => setAuth({ token, user })).catch(error => {
      if (error instanceof ApiError && error.status === 401) sessionStorage.removeItem(sessionKey);
    }).finally(() => setReady(true));
  }, []);
  return <QueryClientProvider client={client}>
    {!ready ? <div className="splash"><Brand/><Loading/></div> : !auth ? <SignIn onLogin={(token, user) => {
      sessionStorage.setItem(sessionKey, token); setAuth({ token, user });
    }}/> : <WorkspaceContext.Provider value={{ ...auth, toast }}><Shell user={auth.user} logOut={signOut}/></WorkspaceContext.Provider>}
    {notice && <div className={cn("toast", notice.error && "toast-error")} role={notice.error ? "alert" : "status"}>
      {notice.error ? <X size={18}/> : <CircleCheck size={18}/>}<span>{notice.text}</span><button aria-label="Dismiss notification" onClick={() => setNotice(undefined)}><X size={17}/></button>
    </div>}
  </QueryClientProvider>;
}
