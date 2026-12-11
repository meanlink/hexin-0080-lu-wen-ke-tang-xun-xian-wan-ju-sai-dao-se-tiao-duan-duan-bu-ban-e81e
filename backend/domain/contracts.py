from typing import Annotated
from pydantic import BaseModel, Field, StringConstraints

Code=Annotated[str,StringConstraints(pattern=r"^[A-Z0-9-]{2,20}$")]
Gap=Annotated[float,Field(ge=0,le=25,allow_inf_nan=False)]


class CreateSheet(BaseModel):
    code:Code
    edition:Code


class Scan(BaseModel):
    tile:Code
    longest_gap:Gap
    light_fraction:Annotated[float,Field(ge=0,le=1,allow_inf_nan=False)]
    contrast:Annotated[float,Field(ge=0,le=100,allow_inf_nan=False)]
    edge_hops:Annotated[int,Field(ge=0,le=40)]


class Patch(BaseModel):
    tile:Code
    patch_ref:Code
    longest_gap:Gap
    entry_node:Code
    exit_node:Code
