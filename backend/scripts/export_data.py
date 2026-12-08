import argparse
import csv
from pathlib import Path

from sqlalchemy import select

from app.db import Batch, Consumption, Facility, Medicine, Order, Route, Session, Supplier, Transaction


def export(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with Session() as db:
        for model in (Facility, Medicine, Supplier, Batch, Consumption, Order, Route, Transaction):
            table = model.__table__
            names = list(table.columns.keys())
            path = directory / f"{table.name}.csv"
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(names)
                for row in db.execute(select(*table.columns).order_by(table.c.id)).yield_per(5000):
                    writer.writerow(row)
            print(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export the reproducible synthetic source data")
    parser.add_argument("--directory", type=Path, default=Path("../data/synthetic"))
    export(parser.parse_args().directory)
