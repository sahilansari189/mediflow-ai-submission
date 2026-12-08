"""Migrate the database, optionally seed it, and compute the first forecasts."""
import argparse
import os
from pathlib import Path
from time import perf_counter

from alembic import command
from alembic.config import Config
from sqlalchemy import select

from app.auth import ADMIN, passwords
from app.db import DEMO_MODE, Forecast, Setting, User, transaction
from app.forecasting import generate
from app.policy import Policy
from app.seed import seed


def initialize(config, seed_number, *, skip_forecasts=False, forecast_medicine=None):
    command.upgrade(config, "head")
    start = perf_counter()
    seed_data = DEMO_MODE or os.getenv("SEED_SYNTHETIC_DATA", "false").lower() == "true"
    with transaction() as db:
        if not DEMO_MODE:
            administrators = list(db.scalars(select(User).where(User.role == ADMIN)))
            if any(user.email.endswith("@mediflow.demo") for user in administrators):
                raise ValueError("Hosted deployments require a database without demo administrators")
            if not administrators:
                email, password = os.getenv("BOOTSTRAP_ADMIN_EMAIL"), os.getenv("BOOTSTRAP_ADMIN_PASSWORD")
                email = (email or "").strip().lower()
                if ("@" not in email or email.endswith("@mediflow.demo") or not password
                        or not 12 <= len(password) <= 128 or password == "MediFlowDemo!42"):
                    raise ValueError("Set a private administrator email and a unique password of 12–128 characters")
                db.add(User(name="Network Administrator", email=email,
                            password_hash=passwords.hash(password), role=ADMIN))
        if seed_data:
            created = seed(db, seed_number, create_demo_users=DEMO_MODE)
            print(f"Synthetic data {'created' if created else 'already present'} ({perf_counter() - start:.1f}s)", flush=True)
        if db.get(Setting, 1) is None:
            db.add(Setting(id=1, policy=Policy().model_dump()))
        has_forecasts = db.scalar(select(Forecast.id).limit(1))
    if seed_data and not has_forecasts and not skip_forecasts:
        print("Training synthetic demand models…", flush=True)
        print(generate(medicine_id=forecast_medicine), flush=True)


def deployment_config():
    return Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=int(os.getenv("DEMO_SEED", "42")))
    parser.add_argument("--reset-synthetic", action="store_true", help="Destroy and regenerate the configured synthetic demo database")
    parser.add_argument("--yes", action="store_true", help="Confirm synthetic database reset")
    parser.add_argument("--skip-forecasts", action="store_true")
    parser.add_argument("--forecast-medicine", type=int, help="Limit initial forecasts to one SKU for focused development")
    args = parser.parse_args()
    config = deployment_config()
    if args.reset_synthetic:
        if not (args.yes and DEMO_MODE):
            parser.error("Synthetic reset requires DEMO_MODE=true and --yes")
        command.downgrade(config, "base")
    try:
        initialize(config, args.seed, skip_forecasts=args.skip_forecasts, forecast_medicine=args.forecast_medicine)
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
