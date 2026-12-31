import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EXPONENTS = {"USD": 2, "EUR": 2, "GBP": 2, "INR": 2, "JPY": 0}
SIGNS = {"deposit": 1, "transfer_in": 1, "withdrawal": -1, "transfer_out": -1, "fee": -1}
CLIENT_REF = r"^[A-Za-z0-9_-]{1,64}$"


class TransactionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_id: str = Field(min_length=1, max_length=128)
    client_ref: str = Field(pattern=CLIENT_REF)
    type: Literal["deposit", "withdrawal", "fee", "transfer_in", "transfer_out"]
    amount: str = Field(pattern=r"^[0-9]{1,12}(\.[0-9]{1,2})?$")
    currency: Literal["USD", "EUR", "GBP", "INR", "JPY"]
    effective_date: date

    @field_validator("effective_date", mode="before")
    @classmethod
    def iso_date_only(cls, value: Any) -> Any:
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("date must be a YYYY-MM-DD string")
        return value

    @field_validator("effective_date")
    @classmethod
    def not_in_future(cls, value: date) -> date:
        if value > datetime.now(timezone.utc).date():
            raise ValueError("date is in the future")
        if value.year < 1970:
            raise ValueError("date is before 1970")
        return value

    @model_validator(mode="after")
    def check_amount(self):
        value = Decimal(self.amount)
        if value <= 0:
            raise ValueError("amount must be positive")
        scaled = value.scaleb(EXPONENTS[self.currency])
        if scaled != scaled.to_integral_value():
            raise ValueError(f"too many decimal places for {self.currency}")
        return self

    @property
    def signed_minor(self) -> int:
        return int(Decimal(self.amount).scaleb(EXPONENTS[self.currency])) * SIGNS[self.type]


class BatchIn(BaseModel):
    rows: list[Any] = Field(min_length=1, max_length=5000)


class ReversalIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("reason")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if len(value.strip()) < 3:
            raise ValueError("reason is required")
        return value.strip()


def to_decimal(minor: int, currency: str) -> str:
    return f"{Decimal(minor).scaleb(-EXPONENTS[currency]):f}"
