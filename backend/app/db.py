import os
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import DateTime, ForeignKey, JSON, String, UniqueConstraint, CheckConstraint, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column as col, sessionmaker

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./mediflow.db")
if DATABASE_URL.startswith(("postgres://", "postgresql://")):
    DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL.split("://", 1)[1]
DEMO_MODE = os.getenv("DEMO_MODE", "true").lower() == "true"
MODEL_DIR = Path(os.getenv("MODEL_DIR", "../data/model_artifacts"))
CONFIRMED = ("confirmed", "in_transit")
GOOD = "released"
def DAY():
    fixed_date = os.getenv("MEDIFLOW_AS_OF")
    return date.fromisoformat(fixed_date) if fixed_date else date.today()


def now():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    type_annotation_map = {str: String(240), dict: JSON, list: JSON}


class Facility(Base):
    __tablename__ = "facilities"
    id: Mapped[int] = col(primary_key=True)
    name: Mapped[str] = col(unique=True)
    facility_type: Mapped[str]
    address: Mapped[str]
    latitude: Mapped[float]
    longitude: Mapped[float]
    storage_capacity: Mapped[int]
    cold_chain_supported: Mapped[bool]
    status: Mapped[str] = col(default="active")


class Medicine(Base):
    __tablename__ = "medicines"
    id: Mapped[int] = col(primary_key=True)
    name: Mapped[str]
    generic_name: Mapped[str]
    category: Mapped[str] = col(index=True)
    strength: Mapped[str]
    dosage_form: Mapped[str]
    unit: Mapped[str]
    criticality: Mapped[int]
    storage_requirements: Mapped[str]
    unit_cost: Mapped[float]
    __table_args__ = (UniqueConstraint("generic_name", "strength", "dosage_form", "unit"),)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = col(primary_key=True)
    name: Mapped[str]
    email: Mapped[str] = col(unique=True)
    password_hash: Mapped[str]
    role: Mapped[str]
    facility_id: Mapped[int | None] = col(ForeignKey("facilities.id"), index=True)
    created_at: Mapped[datetime] = col(DateTime(timezone=True), default=now)


class Supplier(Base):
    __tablename__ = "suppliers"
    id: Mapped[int] = col(primary_key=True)
    name: Mapped[str]
    average_lead_time: Mapped[int]
    reliability_score: Mapped[float]
    transportation_cost: Mapped[float]
    cold_chain_supported: Mapped[bool]
    minimum_order_quantity: Mapped[int]
    status: Mapped[str] = col(default="active")


class Batch(Base):
    __tablename__ = "inventory_batches"
    id: Mapped[int] = col(primary_key=True)
    facility_id: Mapped[int] = col(ForeignKey("facilities.id"), index=True)
    medicine_id: Mapped[int] = col(ForeignKey("medicines.id"), index=True)
    supplier_id: Mapped[int] = col(ForeignKey("suppliers.id"))
    batch_number: Mapped[str]
    quantity: Mapped[int]
    reserved_quantity: Mapped[int] = col(default=0)
    manufacturing_date: Mapped[date]
    expiry_date: Mapped[date] = col(index=True)
    unit_cost: Mapped[float]
    storage_requirements: Mapped[str]
    quality_status: Mapped[str] = col(default=GOOD)
    __table_args__ = (
        CheckConstraint("quantity >= 0 AND reserved_quantity >= 0 AND reserved_quantity <= quantity"),
        CheckConstraint("manufacturing_date < expiry_date"),
        UniqueConstraint("facility_id", "medicine_id", "batch_number"),
    )


class Consumption(Base):
    __tablename__ = "consumption_records"
    id: Mapped[int] = col(primary_key=True)
    facility_id: Mapped[int] = col(ForeignKey("facilities.id"))
    medicine_id: Mapped[int] = col(ForeignKey("medicines.id"))
    consumption_date: Mapped[date]
    quantity_consumed: Mapped[int]
    demand_quantity: Mapped[int]
    stockout_flag: Mapped[bool]
    __table_args__ = (UniqueConstraint("facility_id", "medicine_id", "consumption_date"),)


class Order(Base):
    __tablename__ = "purchase_orders"
    id: Mapped[int] = col(primary_key=True)
    facility_id: Mapped[int] = col(ForeignKey("facilities.id"))
    medicine_id: Mapped[int] = col(ForeignKey("medicines.id"))
    supplier_id: Mapped[int] = col(ForeignKey("suppliers.id"))
    quantity: Mapped[int] = col(CheckConstraint("quantity > 0"))
    order_date: Mapped[date]
    expected_delivery_date: Mapped[date]
    status: Mapped[str] = col(index=True)
    total_cost: Mapped[float]


class Forecast(Base):
    __tablename__ = "demand_forecasts"
    id: Mapped[int] = col(primary_key=True)
    facility_id: Mapped[int] = col(ForeignKey("facilities.id"))
    medicine_id: Mapped[int] = col(ForeignKey("medicines.id"))
    forecast_date: Mapped[date]
    predicted_demand: Mapped[float]
    lower_bound: Mapped[float | None]
    upper_bound: Mapped[float | None]
    model_name: Mapped[str]
    model_version: Mapped[str] = col(default="1")
    generated_at: Mapped[datetime] = col(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("facility_id", "medicine_id", "model_name", "forecast_date"),)


class Accuracy(Base):
    __tablename__ = "forecast_accuracy"
    id: Mapped[int] = col(primary_key=True)
    facility_id: Mapped[int] = col(ForeignKey("facilities.id"))
    medicine_id: Mapped[int] = col(ForeignKey("medicines.id"))
    model_name: Mapped[str]
    metrics: Mapped[dict]
    selected: Mapped[bool]
    __table_args__ = (UniqueConstraint("facility_id", "medicine_id", "model_name"),)


class Stockout(Base):
    __tablename__ = "stockout_predictions"
    id: Mapped[int] = col(primary_key=True)
    facility_id: Mapped[int] = col(ForeignKey("facilities.id"))
    medicine_id: Mapped[int] = col(ForeignKey("medicines.id"))
    predicted_stockout_date: Mapped[date | None]
    estimated_shortage: Mapped[float]
    risk_level: Mapped[str] = col(index=True)
    days_remaining: Mapped[int | None]
    stockout_probability: Mapped[float | None]
    evidence: Mapped[dict]
    generated_at: Mapped[datetime] = col(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("facility_id", "medicine_id"),)


class Expiry(Base):
    __tablename__ = "expiry_predictions"
    id: Mapped[int] = col(primary_key=True)
    batch_id: Mapped[int] = col(ForeignKey("inventory_batches.id"), unique=True)
    predicted_unused_quantity: Mapped[float]
    estimated_loss: Mapped[float]
    risk_level: Mapped[str]
    evidence: Mapped[dict]
    generated_at: Mapped[datetime] = col(DateTime(timezone=True), default=now)


class Route(Base):
    __tablename__ = "transportation_routes"
    id: Mapped[int] = col(primary_key=True)
    source_facility_id: Mapped[int] = col(ForeignKey("facilities.id"))
    destination_facility_id: Mapped[int] = col(ForeignKey("facilities.id"))
    distance_km: Mapped[float]
    estimated_duration: Mapped[float]
    transportation_cost: Mapped[float]
    cold_chain_supported: Mapped[bool]
    capacity: Mapped[int]
    status: Mapped[str] = col(default="active")
    __table_args__ = (UniqueConstraint("source_facility_id", "destination_facility_id"),)


class Proposal(Base):
    __tablename__ = "redistribution_proposals"
    id: Mapped[int] = col(primary_key=True)
    source_facility_id: Mapped[int] = col(ForeignKey("facilities.id"), index=True)
    destination_facility_id: Mapped[int] = col(ForeignKey("facilities.id"), index=True)
    medicine_id: Mapped[int] = col(ForeignKey("medicines.id"))
    batch_id: Mapped[int] = col(ForeignKey("inventory_batches.id"))
    route_id: Mapped[int] = col(ForeignKey("transportation_routes.id"))
    quantity: Mapped[int] = col(CheckConstraint("quantity > 0"))
    estimated_cost: Mapped[float]
    estimated_delivery_time: Mapped[float]
    status: Mapped[str] = col(index=True)
    explanation: Mapped[str] = col(String(1200))
    evidence: Mapped[dict]
    created_at: Mapped[datetime] = col(DateTime(timezone=True), default=now)
    approved_by: Mapped[int | None] = col(ForeignKey("users.id"))


class Procurement(Base):
    __tablename__ = "procurement_recommendations"
    id: Mapped[int] = col(primary_key=True)
    facility_id: Mapped[int] = col(ForeignKey("facilities.id"))
    medicine_id: Mapped[int] = col(ForeignKey("medicines.id"))
    supplier_id: Mapped[int] = col(ForeignKey("suppliers.id"))
    recommended_quantity: Mapped[int]
    estimated_cost: Mapped[float]
    recommended_order_date: Mapped[date]
    expected_delivery_date: Mapped[date]
    urgency: Mapped[str]
    explanation: Mapped[str] = col(String(1200))
    status: Mapped[str]
    evidence: Mapped[dict]


class Simulation(Base):
    __tablename__ = "simulation_runs"
    id: Mapped[int] = col(primary_key=True)
    owner_id: Mapped[int] = col(ForeignKey("users.id"), index=True)
    scenario_name: Mapped[str]
    scenario_parameters: Mapped[dict]
    baseline_results: Mapped[dict]
    optimized_results: Mapped[dict]
    created_at: Mapped[datetime] = col(DateTime(timezone=True), default=now)


class Transaction(Base):
    __tablename__ = "inventory_transactions"
    id: Mapped[int] = col(primary_key=True)
    facility_id: Mapped[int] = col(ForeignKey("facilities.id"), index=True)
    batch_id: Mapped[int | None] = col(ForeignKey("inventory_batches.id"))
    medicine_id: Mapped[int] = col(ForeignKey("medicines.id"))
    transaction_type: Mapped[str]
    quantity: Mapped[int]
    reference_id: Mapped[int | None]
    created_at: Mapped[datetime] = col(DateTime(timezone=True), default=now)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = col(primary_key=True)
    facility_id: Mapped[int] = col(ForeignKey("facilities.id"), index=True)
    medicine_id: Mapped[int] = col(ForeignKey("medicines.id"))
    alert_type: Mapped[str]
    severity: Mapped[str]
    message: Mapped[str]
    status: Mapped[str]


class Audit(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = col(primary_key=True)
    user_id: Mapped[int] = col(ForeignKey("users.id"))
    action: Mapped[str]
    entity_type: Mapped[str]
    entity_id: Mapped[int]
    previous_value: Mapped[dict]
    new_value: Mapped[dict]
    timestamp: Mapped[datetime] = col(DateTime(timezone=True), default=now)


class Setting(Base):
    __tablename__ = "settings"
    id: Mapped[int] = col(primary_key=True)
    policy: Mapped[dict]
    revision: Mapped[int] = col(default=0)


engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False, "timeout": 45} if DATABASE_URL.startswith("sqlite") else {},
                       pool_pre_ping=True, hide_parameters=True)
Session = sessionmaker(engine, expire_on_commit=False)


if engine.dialect.name == "sqlite":
    @event.listens_for(engine, "connect")
    def sqlite_options(connection, _):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()


def acquire_write_lock(db):
    # One database row serializes multi-entity inventory changes across workers.
    db.query(Setting).filter_by(id=1).update({Setting.revision: Setting.revision + 1})
    db.expire_all()


@contextmanager
def transaction():
    with Session.begin() as db:
        yield db


def serialize(row):
    return {column.key: getattr(row, column.key) for column in row.__table__.columns}


def record(db, user, action, entity, key, before=None, after=None):
    db.add(Audit(user_id=user.id, action=action, entity_type=entity, entity_id=key,
                 previous_value=before or {}, new_value=after or {}))
