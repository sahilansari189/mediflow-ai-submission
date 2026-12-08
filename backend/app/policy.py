from pydantic import BaseModel, ConfigDict, Field, model_validator

from .db import Setting


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    safety_days: int = Field(4, ge=0, le=30)
    protection_days: int = Field(14, ge=7, le=45)
    shelf_days: int = Field(7, ge=1, le=30)
    budget: float = Field(250000, ge=0, le=100000000)
    critical_days: int = Field(3, ge=1, le=14)
    high_days: int = Field(7, ge=2, le=30)
    medium_days: int = Field(14, ge=3, le=45)
    forecast_days: int = Field(60, ge=60, le=60)
    weights: dict[str, float] = Field(default_factory=lambda: {
        "severity": .30, "criticality": .25, "proximity": .20, "expiry": .15, "transport": .10,
    })

    @model_validator(mode="after")
    def ordered_thresholds(self):
        if not self.critical_days < self.high_days < self.medium_days:
            raise ValueError("Risk windows must be strictly increasing")
        if set(self.weights) != {"severity", "criticality", "proximity", "expiry", "transport"}:
            raise ValueError("All five priority factors are required")
        if any(not 0 <= weight <= 1 for weight in self.weights.values()) or not sum(self.weights.values()):
            raise ValueError("Priority weights must be between zero and one with a positive total")
        return self


def policy(db):
    row = db.get(Setting, 1)
    return Policy.model_validate(row.policy) if row else Policy()
