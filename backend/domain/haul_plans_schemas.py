from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints


class PlanHaul(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    lot: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    route: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    cycle: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class ConfirmPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
