from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class CompanyData(BaseModel):
    companyName: str = Field(min_length=1)
    natureOfBusiness: str = ""
    industry: str | None = None
    state: str | None = None


class Event(BaseModel):
    type: Literal["company-upserted", "company-struck-off"]
    registrationNumber: str = Field(pattern=r"^SYN-\d{6}$")
    updatedAt: datetime
    data: CompanyData | None = None


class Card(BaseModel):
    registrationNumber: str
    companyName: str
    industry: str | None
    state: str | None
    similarity: float | None
    matchBasis: Literal["business_description", "same_industry"] = "business_description"


class Recommendations(BaseModel):
    registrationNumber: str
    model: str | None
    reason: Literal["insufficient_business_data"] | None = None
    companies: list[Card]
