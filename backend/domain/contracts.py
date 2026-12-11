from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

Code=Annotated[str,StringConstraints(pattern=r"^[A-Z0-9-]{2,20}$")]
LooseCode=Annotated[str,StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
Gap=Annotated[float,Field(ge=0,le=25,allow_inf_nan=False)]


class CreateSheet(BaseModel):
    code:Code
    edition:Code
    # 按桌登记的可选归属信息（不填则保持原有的独立送检版流程）
    class_code:LooseCode|None=None
    desk_code:LooseCode|None=None
    paper_code:LooseCode|None=None
    waiting_count:Annotated[int,Field(ge=0,le=100000)]=0
    route_kind:Literal["main","branch","mixed"]="main"
    route_tiles:list[str]=Field(default_factory=list)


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


# ---------------------------------------------------------------- 班级/桌/纸/补条

class PaperCreate(BaseModel):
    code:LooseCode
    name:str=Field(default="",max_length=80)


class PeelSampleIn(BaseModel):
    tile:str=Field(default="",max_length=40)
    sheet:str|None=None
    class_code:LooseCode|None=None
    longest_gap:Gap|None=None
    light_fraction:Annotated[float,Field(ge=0,le=1,allow_inf_nan=False)]|None=None
    contrast:Annotated[float,Field(ge=0,le=100,allow_inf_nan=False)]|None=None
    edge_hops:Annotated[int,Field(ge=0,le=40)]|None=None
    broken:bool


class PeelSamplesBatch(BaseModel):
    samples:list[PeelSampleIn]=Field(min_length=1,max_length=500)


class CreateClass(BaseModel):
    code:LooseCode
    title:str=Field(default="",max_length=120)
    paper_code:LooseCode|None=None
    paper_name:str=Field(default="",max_length=80)
    edition:Code="LINE-F4"
    expected_desks:int=Field(default=12,ge=1,le=200)
    desk_count:int=Field(default=0,ge=0,le=200)


class DeskRegistration(BaseModel):
    desk_code:LooseCode
    plate_code:LooseCode|None=None
    edition:Code|None=None
    route_kind:Literal["main","branch","mixed"]="main"
    route_tiles:list[str]=Field(default_factory=list)
    waiting_count:int=Field(default=0,ge=0,le=100000)
    paper_code:LooseCode|None=None
    scans:list[Scan]=Field(default_factory=list)


class TopDeskRegistration(DeskRegistration):
    class_code:LooseCode


class PeelItem(BaseModel):
    plate_code:LooseCode|None=None
    desk_code:LooseCode|None=None
    tile:Code
    broken:bool


class PeelBatch(BaseModel):
    items:list[PeelItem]=Field(default_factory=list,max_length=1000)
    plate_code:LooseCode|None=None
    desk_code:LooseCode|None=None
    tile:Code|None=None
    broken:bool|None=None


class StockAdd(BaseModel):
    quantity:int=Field(default=0,ge=0,le=100000)
    strip_refs:list[str]=Field(default_factory=list,max_length=1000)
    paper_code:LooseCode|None=None
    prefix:str=Field(default="",max_length=20)


class ClaimRequest(BaseModel):
    receipt:str|None=Field(default=None,min_length=1,max_length=120)
    batch_key:str=Field(default="",max_length=120)
    class_code:LooseCode|None=None
    desk_code:LooseCode|None=None
    sheet_code:LooseCode|None=None
    tile:Code|None=None
    waiting_count:int=Field(default=0,ge=0,le=100000)
    critical:bool=False


class AllocationDemand(BaseModel):
    desk_code:LooseCode|None=None
    plate_code:LooseCode|None=None
    sheet_code:LooseCode|None=None
    tile:Code|None=None
    waiting_count:int=Field(default=0,ge=0,le=100000)
    critical:bool|None=None


class AllocationRequest(BaseModel):
    idempotency_key:str|None=Field(default=None,max_length=120)
    demands:list[AllocationDemand]=Field(default_factory=list,max_length=1000)
