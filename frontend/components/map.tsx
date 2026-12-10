"use client";
import { useEffect, useRef } from "react";
import L from "leaflet";
import type { Facility, TransferRoute } from "@/lib/api-types";
import { riskColors } from "./charts";

export default function NetworkMap({ facilities, routes, selected, select, height = 465 }: {
  facilities: Facility[]; routes: TransferRoute[]; selected?: number; select: (id: number) => void; height?: number;
}) {
  const holder = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);
  const choose = useRef(select);
  choose.current = select;
  useEffect(() => {
    if (!holder.current) return;
    const instance = L.map(holder.current, { scrollWheelZoom: false }).setView([19.4, 74.5], 7);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      maxZoom: 19,
    }).addTo(instance);
    layer.current = L.layerGroup().addTo(instance);
    map.current = instance;
    const observer = new ResizeObserver(() => instance.invalidateSize());
    observer.observe(holder.current);
    return () => { observer.disconnect(); instance.remove(); layer.current = null; map.current = null; };
  }, []);
  useEffect(() => {
    const group = layer.current;
    if (!map.current || !group) return;
    group.clearLayers();
    const byId = new Map(facilities.map(f => [f.id, f]));
    const renderedRoutes = new Set<string>();
    for (const route of routes) {
      const source = byId.get(route.source_facility_id), dest = byId.get(route.destination_facility_id);
      const key = [source?.id, dest?.id].sort().join("/");
      if (!source || !dest || renderedRoutes.has(key)) continue;
      renderedRoutes.add(key);
      L.polyline([[source.latitude, source.longitude], [dest.latitude, dest.longitude]],
        { color: "#167f94", opacity: .75, dashArray: "5 7", weight: 2 }).addTo(group);
    }
    for (const facility of facilities) {
      const tooltip = document.createElement("span");
      tooltip.textContent = facility.name;
      const color = facility.surplus > 0 && ["Healthy", "Low"].includes(facility.risk_level) ? "#397bd3" : riskColors[facility.risk_level] ?? "#28a98d";
      L.circleMarker([facility.latitude, facility.longitude],
        { radius: facility.id === selected ? 12 : 8, color: "#fff", fillColor: color, fillOpacity: 1, weight: 2 })
        .bindTooltip(tooltip).on("click", () => choose.current(facility.id)).addTo(group);
    }
  }, [facilities, routes, selected]);
  useEffect(() => {
    const bounds = L.latLngBounds(facilities.map(f => [f.latitude, f.longitude]));
    if (bounds.isValid()) map.current?.fitBounds(bounds, { padding: [30, 30], maxZoom: 11 });
  }, [facilities]);
  return <div ref={holder} style={{ height }} className="network-map" aria-label="Map of simulated facility locations" />;
}
