import argparse
import json

from app.forecasting import generate


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train and persist MediFlow demand forecasts")
    parser.add_argument("--facility", type=int)
    parser.add_argument("--medicine", type=int)
    args = parser.parse_args()
    print(json.dumps(generate(args.facility, args.medicine), indent=2))
