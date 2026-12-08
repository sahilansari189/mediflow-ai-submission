import os
import re
from collections import Counter

import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from .db import Facility, Forecast, Medicine, Proposal, Simulation, Stockout
from .queries import batches_query, dashboard, expiry_query, filtered, proc_query, proposal_query, selected_forecasts, stockout_query

QUESTIONS = [
    "Which facilities are likely to face shortages this week?",
    "Why is Aarogyam Central Hospital running out of Paracetamol?",
    "Which nearby facility has eligible surplus?",
    "How much inventory is likely to expire this month?",
    "Can we prevent a shortage without purchasing more stock?",
    "What happens if medicine demand increases by 30%?",
    "Which redistribution plan is most cost-effective?",
    "Which medicines should we procure today?",
    "What is the most critical supply-chain risk right now?",
]
TOOLS = {
    "get_facility_inventory": ("/inventory", "Inventory records"),
    "get_stockout_predictions": ("/predictions", "Stockout predictions"),
    "get_expiry_risks": ("/expiry", "Batch expiry projections"),
    "get_surplus_inventory": ("/network", "Eligible surplus projections"),
    "get_redistribution_options": ("/redistribution", "Redistribution proposals"),
    "get_procurement_recommendations": ("/procurement", "Procurement recommendations"),
    "get_demand_forecast": ("/predictions", "Stored demand forecasts"),
    "get_network_health": ("/", "Network health"),
    "get_simulation_results": ("/simulation", "Simulation results"),
}

FOLLOW_UP = re.compile(r"^(and\b|what about\b|how about\b)|\b(same|this|that) (facility|hospital|medicine|sku)\b|\binstead\b")
WIDER_SCOPE = re.compile(r"\b(network[- ]wide|whole network|all facilities|all hospitals|all medicines|all skus)\b")


class ChatContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    facility_id: int | None = Field(None, gt=0)
    medicine_id: int | None = Field(None, gt=0)


def named_facility(question, names):
    exact = next((key for key, name in sorted(names.items(), key=lambda item: -len(item[1]))
                  if name.lower() in question), None)
    if exact:
        return exact
    aliases = {key: name.split()[0].lower() for key, name in names.items()}
    counts = Counter(aliases.values())
    return next((key for key, alias in aliases.items() if counts[alias] == 1 and
                 re.search(r"\b" + re.escape(alias) + r"\b", question)), None)


def local_intent(question):
    for words, tool in [
        (("what happens", "simulation", "surge", "increases by"), "get_simulation_results"),
        (("expiry", "expire", "waste"), "get_expiry_risks"),
        (("surplus", "donor"), "get_surplus_inventory"),
        (("redistribut", "transfer", "without purchasing", "cost-effective"), "get_redistribution_options"),
        (("procure", "purchase", "reorder"), "get_procurement_recommendations"),
        (("forecast", "demand"), "get_demand_forecast"),
        (("inventory", "batch"), "get_facility_inventory"),
        (("network health", "health score"), "get_network_health"),
    ]:
        if any(word in question for word in words):
            return tool
    return "get_stockout_predictions"


def provider_intent(question, fallback):
    base, model, key = (os.getenv(name) for name in ("AI_BASE_URL", "AI_MODEL", "AI_API_KEY"))
    if not all((base, model, key)):
        return fallback
    try:
        response = httpx.post(f"{base.rstrip('/')}/chat/completions", headers={"Authorization": f"Bearer {key}"},
                              json={"model": model, "temperature": 0, "messages": [
                                  {"role": "system", "content": "Choose exactly one read-only tool for the question. Return its name only. Valid names: " + ", ".join(TOOLS)},
                                  {"role": "user", "content": question},
                              ]}, timeout=4.)
        response.raise_for_status()
        proposed = response.json()["choices"][0]["message"]["content"].strip()
        return proposed if proposed in TOOLS else fallback
    except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return fallback


def answer(db, user, question, context=None):
    q = question.strip().lower()
    fallback = local_intent(q)
    facilities = {f.id: f.name for f in db.scalars(select(Facility))}
    medicines = {m.id: m.name for m in db.scalars(select(Medicine))}
    f = named_facility(q, facilities)
    m = next((key for key, name in sorted(medicines.items(), key=lambda item: -len(item[1])) if name.lower() in q), None)
    if not m:
        m = next((key for key, name in medicines.items() if re.search(r"\b" + re.escape(name.split()[0].lower()) + r"\b", q)), None)
    if context and FOLLOW_UP.search(q) and not WIDER_SCOPE.search(q):
        if f is None and context.facility_id in facilities:
            f = context.facility_id
        if m is None and context.medicine_id in medicines:
            m = context.medicine_id
    f = f or user.facility_id
    if user.facility_id and f != user.facility_id:
        return {"answer": "Your account can read records for its assigned facility.",
                "evidence": [], "rows": [], "tool": fallback, "synthetic": True}
    tool = provider_intent(question, fallback)
    rows = []
    intro = ""
    if tool == "get_stockout_predictions":
        query = stockout_query(f, m).where(Stockout.days_remaining.is_not(None))
        if "week" in q:
            query = query.where(Stockout.days_remaining <= 7)
        predictions = list(db.scalars(query.limit(8)))
        for p in predictions:
            d = p.evidence
            rows.append({"Facility": d["facility"], "Medicine": d["medicine"], "Risk": p.risk_level,
                         "Days": p.days_remaining, "Usable units": d["usable"], "30-day shortage": p.estimated_shortage})
        if predictions:
            p = predictions[0]
            d = p.evidence
            intro = (f"{d['facility']} has {d['usable']} usable units of {d['medicine']}. Expected daily demand "
                     f"averages {d['daily_demand']:g} units in the next two weeks, and the first unmet demand is "
                     f"projected for {p.predicted_stockout_date.isoformat()}. Review eligible transfers and compare "
                     f"the supplier's {d['lead_time']}-day lead time. Stockout probability is unavailable.")
    elif tool == "get_expiry_risks":
        risks = list(db.scalars(expiry_query(f, m, 30 if "month" in q else 90)))
        intro = f"FEFO projections identify {sum(p.predicted_unused_quantity for p in risks):,.0f} units with expiry exposure across {len(risks)} batches."
        rows = [{"Facility": r.evidence["facility"], "Batch": r.evidence["batch"], "At-risk units": r.predicted_unused_quantity,
                 "Action": r.evidence["action"]} for r in risks[:8]]
    elif tool in ("get_redistribution_options", "get_surplus_inventory"):
        proposals = list(db.scalars(proposal_query(f, m).where(Proposal.status.in_(("pending_approval", "approved")))))
        proposals.sort(key=lambda p: p.estimated_cost / max(.01, p.evidence["shortage_reduction"])
                       if "cost-effective" in q else -p.evidence["priority"])
        rows = [{"Donor": r.evidence["source"], "Recipient": r.evidence["destination"], "Medicine": r.evidence["medicine"],
                 "Units": r.quantity, "Estimated INR": r.estimated_cost} for r in proposals[:8]]
        if proposals:
            intro = proposals[0].explanation + " Shelf life, donor coverage, and approved reservations are checked before dispatch."
        elif tool == "get_surplus_inventory":
            rows = [{"Facility": r.evidence["facility"], "Medicine": r.evidence["medicine"], "Eligible surplus": r.evidence["surplus"]}
                    for r in db.scalars(stockout_query(f, m)) if r.evidence["surplus"] > 0][:8]
            intro = "These facilities have projected surplus after protected demand and safety stock."
    elif tool == "get_procurement_recommendations":
        recommendations = list(db.scalars(proc_query(f, m).limit(8)))
        rows = [{"Facility": r.evidence["facility"], "Medicine": r.evidence["medicine"], "Supplier": r.evidence["supplier"],
                 "Units": r.recommended_quantity, "Estimated INR": r.estimated_cost} for r in recommendations]
        if recommendations:
            intro = recommendations[0].explanation
    elif tool == "get_facility_inventory":
        rows = [{"Facility": facilities[b.facility_id], "Medicine": medicines[b.medicine_id],
                 "Batch": b.batch_number, "Stock": b.quantity, "Reserved": b.reserved_quantity}
                for b in db.scalars(batches_query(f, m).limit(8))]
    elif tool == "get_demand_forecast":
        rows = [{"Facility": facilities[r.facility_id], "Medicine": medicines[r.medicine_id],
                 "Date": r.forecast_date.isoformat(), "Demand": r.predicted_demand, "Model": r.model_name}
                for r in db.scalars(filtered(selected_forecasts(), Forecast, f, m).order_by(Forecast.forecast_date).limit(8))]
    elif tool == "get_simulation_results":
        simulations = db.scalars(select(Simulation).where(Simulation.owner_id == user.id)
                                 .order_by(Simulation.id.desc()).limit(20)).all()
        percentage = re.search(r"(\d+)\s*%", q)
        latest = next((s for s in simulations if not percentage or s.scenario_parameters["demand_increase"] == int(percentage[1])), None)
        if latest:
            fields = ("projected_stockouts", "stockout_days", "demand_fulfillment", "expiry_wastage")
            rows = [{"Metric": k.replace("_", " ").title(), "Baseline": latest.baseline_results[k],
                     "With interventions": latest.optimized_results[k]} for k in fields]
            intro = f"Simulation #{latest.id} used {latest.scenario_parameters['demand_increase']}% demand change for {latest.scenario_parameters['duration']} days."
        else:
            intro = "Run this scenario in Simulation Lab to compare the same demand under both intervention policies."
    elif tool == "get_network_health":
        overview = dashboard(db, f)
        intro = f"Network health is {overview['health']} out of 100. {overview['health_formula']}"
        rows = [{"Risk": r["name"], "SKUs": r["value"]} for r in overview["distribution"]]
    href, label = TOOLS[tool]
    if f or m:
        params = "&".join(f"{name}={value}" for name, value in (("facility_id", f), ("medicine_id", m)) if value)
        href += "?" + params
    return {"answer": intro or ("The table shows the matching computed records." if rows else "No matching results were found for the selected scope."),
            "tool": tool, "rows": rows, "evidence": [{"label": label, "href": href}],
            "context": {"facility_id": f, "medicine_id": m}, "synthetic": True}
