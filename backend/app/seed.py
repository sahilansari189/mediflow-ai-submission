import math
import os
import random
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import insert, select

from .auth import ADMIN, ANALYST, FACILITY, INVENTORY, PROCUREMENT, VIEWER, passwords
from .db import Batch, Consumption, DAY, Facility, Medicine, Order, Route, Setting, Supplier, Transaction, User
from .policy import Policy

CATALOG = [
    ("Paracetamol", "Analgesic", "500 mg", "Tablet", 2, 3),
    ("Amoxicillin", "Antibiotic", "250 mg", "Capsule", 3, 9),
    ("Ceftriaxone", "Antibiotic", "1 g", "Vial", 5, 62),
    ("Insulin", "Endocrine", "100 IU/mL", "Vial", 5, 185),
    ("Metformin", "Endocrine", "500 mg", "Tablet", 3, 4),
    ("Salbutamol", "Respiratory", "100 mcg", "Inhaler", 4, 94),
    ("Oral Rehydration Salts", "Hydration", "20.5 g", "Sachet", 4, 13),
    ("Amlodipine", "Cardiovascular", "5 mg", "Tablet", 3, 4),
    ("Pantoprazole", "Gastrointestinal", "40 mg", "Tablet", 2, 8),
    ("Adrenaline", "Emergency", "1 mg/mL", "Ampoule", 5, 26),
    ("Oxytocin", "Emergency", "10 IU/mL", "Ampoule", 5, 38),
    ("Normal Saline", "Hydration", "0.9%", "Bag", 4, 41),
]
GEO = [
    ("Aarogyam Central Hospital", "Hospital", "Pune", 18.521, 73.854),
    ("Shantivan Medical Centre", "Hospital", "Pune", 18.588, 73.808),
    ("Sahyadri Supply Warehouse", "Warehouse", "Pune", 18.612, 73.925),
    ("Nirvaan Primary Health Centre", "Primary health centre", "Pune", 18.495, 73.902),
    ("Jeevanrekha Community Centre", "Community health centre", "Pune", 18.562, 73.961),
]
HUBS = [
    ("Mumbai", 19.076, 72.877), ("Nashik", 19.997, 73.789), ("Nagpur", 21.145, 79.088),
    ("Aurangabad", 19.876, 75.343), ("Kolhapur", 16.705, 74.243),
]
NAMES = ("Aarohan", "Navjeevan", "Sanjeevika", "Pragati", "Nirmaya", "Ekta", "Sahaya", "Divyavan")


def haversine(a, b):
    lat_a, lat_b = math.radians(a.latitude), math.radians(b.latitude)
    dlat, dlon = lat_b - lat_a, math.radians(b.longitude - a.longitude)
    term = math.sin(dlat / 2) ** 2 + math.cos(lat_a) * math.cos(lat_b) * math.sin(dlon / 2) ** 2
    return round(12742 * math.asin(math.sqrt(term)) * 1.25, 1)


def insert_seed_rows(db, entity, records):
    if db.bind.dialect.name != "postgresql":
        db.execute(insert(entity), records)
        return
    columns = tuple(records[0])
    driver = db.connection().connection.driver_connection
    with driver.cursor() as cursor:
        with cursor.copy(f"COPY {entity.__tablename__} ({', '.join(columns)}) FROM STDIN") as copy:
            for row in records:
                copy.write_row([row[column] for column in columns])


def seed(db, seed_number=42, days=365, *, create_demo_users=True):
    if db.scalar(select(Facility.id).limit(1)):
        return False
    rng = random.Random(seed_number)
    today = DAY()
    if db.get(Setting, 1) is None:
        db.add(Setting(id=1, policy=Policy().model_dump()))
    facilities = []
    for index in range(25):
        if index < len(GEO):
            name, kind, city, lat, lon = GEO[index]
        else:
            city, lat, lon = HUBS[(index - 5) // 4]
            kind = ("Hospital", "Primary health centre", "Community health centre", "Pharmacy")[index % 4]
            name = f"{NAMES[index % 8]} {city} {kind}"
            lat, lon = lat + rng.uniform(-.16, .16), lon + rng.uniform(-.16, .16)
        facilities.append(Facility(name=name, facility_type=kind, address=f"Simulated service area, {city}",
                                   latitude=lat, longitude=lon, storage_capacity=100000,
                                   cold_chain_supported=index % 6 not in (4, 5)))
    medicines = []
    packs = (1, 5, 10, 15, 20, 25, 30, 50, 100)
    for size in packs:
        for name, category, strength, form, criticality, price in CATALOG:
            if len(medicines) >= 100:
                break
            unit = "each" if size == 1 else f"pack of {size}"
            medicines.append(Medicine(name=f"{name} {strength}" + (f" · {size} pack" if size > 1 else ""),
                                      generic_name=name, category=category, strength=strength, dosage_form=form,
                                      unit=unit, criticality=criticality, unit_cost=round(price * size * (1 if size == 1 else .94), 2),
                                      storage_requirements="cold" if name in {"Insulin", "Oxytocin"} else "ambient"))
    suppliers = [Supplier(name=f"{NAMES[i % 8]} Synthetic Supply {i + 1:02d}", average_lead_time=4 + i % 12,
                          reliability_score=round(.83 + i % 9 * .017, 3), transportation_cost=35 + i * 4,
                          cold_chain_supported=i % 3 == 0, minimum_order_quantity=5 + i % 4 * 5,
                          status="inactive" if i in (16, 19) else "active") for i in range(20)]
    db.add_all(facilities + medicines + suppliers)
    db.flush()
    if create_demo_users:
        digest = passwords.hash(os.getenv("DEMO_PASSWORD", "MediFlowDemo!42"))
        for label, role, facility_index in [("admin", ADMIN, None), ("analyst", ANALYST, None),
                                            ("manager", FACILITY, 0), ("inventory", INVENTORY, 0),
                                            ("procurement", PROCUREMENT, None), ("viewer", VIEWER, None)]:
            db.add(User(name=f"Demo {label.title()}", email=f"{label}@mediflow.demo", role=role, password_hash=digest,
                        facility_id=facilities[facility_index].id if facility_index is not None else None))
    for source in facilities:
        for destination in facilities:
            if source == destination:
                continue
            distance = haversine(source, destination)
            db.add(Route(source_facility_id=source.id, destination_facility_id=destination.id, distance_km=distance,
                         estimated_duration=round(2 + distance / 47, 1), transportation_cost=round(18 + distance * 1.5, 2),
                         cold_chain_supported=source.cold_chain_supported and destination.cold_chain_supported,
                         capacity=300, status="active" if distance <= 180 else "inactive"))
    demo_quantity = ((5, 80, 20), (100, 10, 15), (20, 15, 120))
    histories, transactions = [], []
    for f, facility in enumerate(facilities):
        # Twenty-five active catalog entries per facility, with coverage across the entire catalog.
        indices = list(dict.fromkeys([0, 1, 2] + [(f * 17 + j * 7) % 100 for j in range(30)]))[:25]
        indices = [i for i in indices if facility.cold_chain_supported or medicines[i].storage_requirements != "cold"]
        for i in indices:
            medicine = medicines[i]
            supplier = suppliers[(i % 5) * 3 if medicine.storage_requirements == "cold" else i % 16]
            demo = f < 3 and i < 3
            rate = 1.35 if demo else rng.uniform(.3, 4.5)
            if f in (1, 2) and i in (0, 2):
                rate = .55
            total = demo_quantity[f][i] if demo else int(rate * rng.choice((4, 8, 12, 20, 33, 58, 100))) + 4
            near = f == 1 and i == 0 or (not demo and rng.random() < .27)
            opening = 0
            pair = (facility.id, medicine.id)
            for offset in range(days, 0, -1):
                day = today - timedelta(days=offset)
                stamp = datetime.combine(day, time(12), tzinfo=timezone.utc)
                if demo:
                    demand = (1 if offset % 3 else 2) if rate > 1 else int(offset % 2 == 0)
                else:
                    seasonal = 1 + .32 * math.sin(2 * math.pi * (day.timetuple().tm_yday - i * 7) / 365)
                    weekly = .68 if day.weekday() >= 5 else 1.13
                    demand = max(0, round(rate * seasonal * weekly + rng.gauss(0, .7) + (rate * 2 if rng.random() < .026 else 0)))
                if offset % 21 == 0 and (demo or rng.random() > .18):
                    replenishment = max(1, round(rate * rng.uniform(19, 28)))
                    opening += replenishment
                    transactions.append(dict(facility_id=pair[0], medicine_id=pair[1], transaction_type="historical_receipt",
                                             quantity=replenishment, created_at=stamp))
                    if offset % 63 == 0:
                        db.add(Order(facility_id=pair[0], medicine_id=pair[1], supplier_id=supplier.id, quantity=replenishment,
                                     order_date=day - timedelta(days=supplier.average_lead_time + (i % 5 == 0) * 4),
                                     expected_delivery_date=day, status="received", total_cost=replenishment * medicine.unit_cost))
                consumed = min(demand, opening)
                opening -= consumed
                histories.append(dict(facility_id=pair[0], medicine_id=pair[1], consumption_date=day,
                                      demand_quantity=demand, quantity_consumed=consumed, stockout_flag=consumed < demand))
                if consumed:
                    transactions.append(dict(facility_id=pair[0], medicine_id=pair[1], transaction_type="historical_consumption",
                                             quantity=-consumed, created_at=stamp))
            transactions.append(dict(facility_id=pair[0], medicine_id=pair[1], transaction_type="opening_reconciliation",
                                     quantity=total - opening, created_at=datetime.combine(today, time.min, tzinfo=timezone.utc)))
            batch_count = 5
            near_quantity = 42 if f == 1 and i == 0 else total * 2 // 5
            remaining = total
            for b in range(batch_count):
                quantity = remaining if b == batch_count - 1 else (near_quantity if near and b == 0 else remaining // (batch_count - b))
                remaining -= quantity
                expiry = today + timedelta(days=(24 if demo else rng.randint(6, 80)) if b == 0 and near else rng.randint(120, 480))
                db.add(Batch(facility_id=pair[0], medicine_id=pair[1], supplier_id=supplier.id,
                             batch_number=f"MF-{f+1:02d}-{i+1:03d}-{b+1}", quantity=quantity,
                             reserved_quantity=0 if demo or b == 0 else min(quantity, int(quantity * .05)),
                             manufacturing_date=expiry - timedelta(days=550), expiry_date=expiry, unit_cost=medicine.unit_cost,
                             storage_requirements=medicine.storage_requirements,
                             quality_status="quarantined" if not demo and b == 4 and (i + f) % 23 == 0 else "released"))
            if not demo and (f * 11 + i) % 13 == 0:
                order_qty = max(5, round(rate * 14))
                db.add(Order(facility_id=pair[0], medicine_id=pair[1], supplier_id=supplier.id, quantity=order_qty,
                             order_date=today - timedelta(days=2), expected_delivery_date=today + timedelta(days=4 + i % 14),
                             status="confirmed", total_cost=order_qty * medicine.unit_cost))
        db.flush()
        insert_seed_rows(db, Consumption, histories)
        insert_seed_rows(db, Transaction, transactions)
        histories.clear()
        transactions.clear()
    return True
