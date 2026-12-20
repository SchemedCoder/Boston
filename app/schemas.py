import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

CUSTOMER_ID_RE = re.compile(r"^CUST-\d{4,10}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
FUTURE_SKEW_TOLERANCE = timedelta(minutes=5)


class RecordInput(BaseModel):
    """Canonical schema for an incoming order/payment data record."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    record_id: str = Field(..., min_length=1, max_length=64)
    customer_id: str = Field(..., description="Format: CUST-XXXX (4-10 digits)")
    event_type: Literal["order_created", "payment_captured", "refund_issued"]
    amount: Decimal = Field(..., gt=0, max_digits=12, decimal_places=2)
    currency: Literal["USD", "EUR", "GBP", "INR"]
    event_timestamp: datetime
    discount_amount: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=2)
    email: str = Field(..., min_length=5, max_length=254)

    @field_validator("customer_id")
    @classmethod
    def check_customer_id(cls, value: str) -> str:
        if not CUSTOMER_ID_RE.match(value):
            raise ValueError("must match pattern CUST- followed by 4 to 10 digits")
        return value

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        if not EMAIL_RE.match(value):
            raise ValueError("must be a valid email address")
        return value.lower()

    @field_validator("event_timestamp")
    @classmethod
    def check_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("must include timezone information (ISO 8601)")
        now = datetime.now(UTC)
        if value.astimezone(UTC) > now + FUTURE_SKEW_TOLERANCE:
            raise ValueError("cannot be more than 5 minutes in the future")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def check_business_rules(self) -> "RecordInput":
        if self.discount_amount > self.amount:
            raise ValueError("discount_amount cannot exceed amount")
        if self.event_type == "refund_issued" and self.discount_amount > 0:
            raise ValueError("discount_amount must be 0.00 for refund_issued events")
        return self


class ValidationErrorDetail(BaseModel):
    field: str
    code: str
    message: str


class SingleValidationRequest(BaseModel):
    record: dict[str, Any]


class SingleValidationResponse(BaseModel):
    valid: bool
    normalized_record: RecordInput | None = None
    errors: list[ValidationErrorDetail] = Field(default_factory=list)


class BatchValidationRequest(BaseModel):
    records: list[dict[str, Any]] = Field(..., min_length=1)


class BatchRecordResult(BaseModel):
    index: int
    valid: bool
    record_id: str | None = None
    errors: list[ValidationErrorDetail] = Field(default_factory=list)


class BatchValidationResponse(BaseModel):
    total: int
    valid_count: int
    invalid_count: int
    results: list[BatchRecordResult]


def format_pydantic_errors(exc: ValidationError) -> list[ValidationErrorDetail]:
    """Convert Pydantic ValidationError into stable API error objects."""
    details: list[ValidationErrorDetail] = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ())) or "__root__"
        details.append(
            ValidationErrorDetail(
                field=loc,
                code=err.get("type", "validation_error"),
                message=err.get("msg", "Invalid value"),
            )
        )
    return details


def validate_record_payload(payload: dict[str, Any]) -> SingleValidationResponse:
    """Validate one raw record dictionary against RecordInput."""
    try:
        normalized = RecordInput.model_validate(payload)
        return SingleValidationResponse(valid=True, normalized_record=normalized)
    except ValidationError as exc:
        return SingleValidationResponse(valid=False, errors=format_pydantic_errors(exc))
