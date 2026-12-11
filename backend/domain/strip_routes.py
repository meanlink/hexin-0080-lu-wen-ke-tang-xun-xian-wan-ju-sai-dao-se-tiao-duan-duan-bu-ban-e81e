"""班级按桌登记、同纸备条核算、补条库存与领条回执路由。"""

from fastapi import APIRouter, Depends, Query

from core.access import allow
from core.db import transaction
from domain import school, strips
from domain.contracts import (
    AllocationRequest,
    ClaimRequest,
    CreateClass,
    DeskRegistration,
    PeelBatch,
    PeelSamplesBatch,
    PaperCreate,
    StockAdd,
    TopDeskRegistration,
)

router = APIRouter(tags=["Class & Strips"])


# ---------------------------------------------------------------- 纸种 / 往届揭纸样本

@router.get("/paper-types")
def paper_types(_user=Depends(allow())):
    with transaction() as conn:
        rows = conn.execute(
            "SELECT p.*, "
            "(SELECT count(*) FROM peel_samples s WHERE s.paper_code=p.code) AS peel_samples, "
            "(SELECT count(*) FROM track_classes c WHERE c.paper_code=p.code) AS classes "
            "FROM paper_types p ORDER BY p.code",
        ).fetchall()
        return {"paper_types": rows, "items": rows}


@router.post("/paper-types", status_code=201)
def create_paper(body: PaperCreate, _user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return school.ensure_paper(conn, body.code, body.name)


@router.get("/paper-types/{code}")
def paper_detail(code: str, _user=Depends(allow())):
    with transaction() as conn:
        paper = conn.execute("SELECT * FROM paper_types WHERE code=%s", (code,)).fetchone()
        if paper is None:
            from core.errors import DomainError
            raise DomainError(404, "Paper type not found")
        stats = conn.execute(
            "SELECT count(*) AS samples, COALESCE(sum(broken::int),0) AS broken "
            "FROM peel_samples WHERE paper_code=%s", (code,),
        ).fetchone()
        return {"paper": paper, "stats": stats, "accuracy": school.accuracy(conn, paper_code=code)}


@router.post("/paper-types/{code}/peel-samples", status_code=201)
def add_peel_samples(code: str, body: PeelSamplesBatch,
                     _user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return school.add_paper_samples(conn, code, body)


@router.get("/paper-types/{code}/strip-accuracy")
def paper_accuracy(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return school.accuracy(conn, paper_code=code)


# ---------------------------------------------------------------- 班级 / 桌

@router.get("/track-classes")
def list_classes(_user=Depends(allow())):
    with transaction() as conn:
        rows = school.list_classes(conn)
        return {"classes": rows, "items": rows}


@router.post("/track-classes", status_code=201)
def create_class(body: CreateClass, user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return school.create_class(conn, body, user["id"])


@router.get("/track-classes/{code}")
def class_detail(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return school.class_results(conn, code)


@router.post("/track-classes/{code}/desks", status_code=201)
def register_desk(code: str, body: DeskRegistration,
                   user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return school.register_desk(conn, code, body, user["id"])


@router.post("/track-classes/{code}/registrations", status_code=201)
def register_by_desk(code: str, body: DeskRegistration,
                     user=Depends(allow("operator", "admin"))):
    """按桌一次登记四格扫描、上课路段与等车人数。"""
    with transaction() as conn:
        return school.register_desk(conn, code, body, user["id"])


@router.post("/track-classes/{code}/inspect")
def inspect_class(code: str, user=Depends(allow("operator", "admin"))):
    """12 桌四格版一次性送检：模型只拟合一次，返回各桌备料数。"""
    with transaction() as conn:
        return school.inspect_class(conn, code, user["id"])


@router.get("/track-classes/{code}/results")
def class_results(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return school.class_results(conn, code)


@router.get("/track-classes/{code}/forecast")
def class_forecast(code: str, _user=Depends(allow())):
    with transaction() as conn:
        results = school.class_results(conn, code)
        numbers = school._class_forecast_numbers(conn, code)
        results["forecast"] = numbers
        return results


@router.post("/track-classes/{code}/peel", status_code=201)
def record_class_peel(code: str, body: PeelBatch,
                      user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return school.record_peel(conn, code, body, user["id"])


@router.post("/track-classes/{code}/allocate-strips")
def allocate_class(code: str, body: AllocationRequest,
                    user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return strips.allocate_class(conn, code, body, user["id"])


# ---------------------------------------------------------------- 印版号备料查询 / 揭纸别名

@router.get("/track-sheets/{code}/materials")
def sheet_materials(code: str, _user=Depends(allow())):
    with transaction() as conn:
        materials = school.plate_materials(conn, code)
        if materials is None:
            from core.errors import DomainError
            raise DomainError(404, "Printed toy track sheet not found")
        return materials


@router.post("/track-sheets/{code}/peel", status_code=201)
def record_sheet_peel(code: str, body: PeelBatch,
                      user=Depends(allow("operator", "admin"))):
    # 单版揭纸：把 path 上的 plate_code 补齐后复用班级落账
    if not body.items and body.tile is not None:
        body.plate_code = code
    if body.items:
        for item in body.items:
            if item.plate_code is None and item.desk_code is None:
                item.plate_code = code
    with transaction() as conn:
        sheet = conn.execute("SELECT class_code FROM track_sheets WHERE code=%s", (code,)).fetchone()
        if sheet is None:
            from core.errors import DomainError
            raise DomainError(404, "Printed toy track sheet not found")
        class_code = sheet["class_code"]
        if not class_code:
            from core.errors import DomainError
            raise DomainError(409, "Plate is not registered to a class; register it first")
        return school.record_peel(conn, class_code, body, user["id"])


# ---------------------------------------------------------------- 补条库存 / 领条

@router.get("/strip-stock")
def strip_stock(_user=Depends(allow())):
    with transaction() as conn:
        return strips.stock_summary(conn)


@router.post("/strip-stock", status_code=201)
def add_stock(body: StockAdd, user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return strips.add_stock(conn, body, user["id"])


@router.get("/strip-claims")
def list_claims(class_code: str | None = None, desk_code: str | None = None,
                receipt: str | None = None, limit: int = Query(100, ge=1, le=500),
                _user=Depends(allow())):
    with transaction() as conn:
        return {"claims": strips.list_claims(
            conn, class_code=class_code, desk_code=desk_code, receipt=receipt, limit=limit)}


@router.post("/strip-claims", status_code=201)
def claim_strip(body: ClaimRequest, user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return strips.claim(conn, body, user["id"])


@router.get("/strip-claims/{receipt}")
def claim_by_receipt(receipt: str, _user=Depends(allow())):
    with transaction() as conn:
        return strips.get_claim_by_receipt(conn, receipt)


@router.get("/strip-shortages")
def list_shortages(class_code: str | None = None, limit: int = Query(100, ge=1, le=500),
                   _user=Depends(allow())):
    with transaction() as conn:
        return {"shortages": strips.list_shortages(conn, class_code=class_code, limit=limit)}


@router.get("/strip-accuracy")
def strip_accuracy(paper_code: str | None = None, class_codes: str | None = None,
                   _user=Depends(allow())):
    codes = [c.strip() for c in class_codes.split(",") if c.strip()] if class_codes else None
    with transaction() as conn:
        return school.accuracy(conn, paper_code=paper_code, class_codes=codes)


# ---------------------------------------------------------------- 路径别名（业务说法 → 规范资源）

alias_router = APIRouter(tags=["Class & Strips alias"])


@alias_router.post("/strips/claim", status_code=201)
def alias_claim(body: ClaimRequest, user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return strips.claim(conn, body, user["id"])


@alias_router.get("/strips/stock")
def alias_stock(_user=Depends(allow())):
    with transaction() as conn:
        return strips.stock_summary(conn)


@alias_router.post("/strips/stock", status_code=201)
def alias_add_stock(body: StockAdd, user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return strips.add_stock(conn, body, user["id"])


@alias_router.post("/track-classes/{code}/issue-strips")
def alias_allocate(code: str, body: AllocationRequest,
                   user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return strips.allocate_class(conn, code, body, user["id"])


# ---------------------------------------------------------------- 更多约定别名

@alias_router.get("/papers/{code}/strip-accuracy")
def alias_paper_accuracy(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return school.accuracy(conn, paper_code=code)


@alias_router.post("/paper-types/{code}/samples", status_code=201)
def alias_paper_samples(code: str, body: PeelSamplesBatch,
                         _user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return school.add_paper_samples(conn, code, body)


@alias_router.get("/track-classes/{code}/materials")
def alias_class_materials(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return school.class_results(conn, code)


@alias_router.post("/track-classes/{code}/reveal", status_code=201)
def alias_class_reveal(code: str, body: PeelBatch,
                       user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return school.record_peel(conn, code, body, user["id"])


@alias_router.post("/track-desks", status_code=201)
def alias_register_top_desk(body: TopDeskRegistration,
                             user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return school.register_desk(conn, body.class_code, body, user["id"])


@alias_router.get("/strips")
def alias_strips_list(_user=Depends(allow())):
    with transaction() as conn:
        return strips.stock_summary(conn)


@alias_router.post("/strips", status_code=201)
def alias_strips_add(body: StockAdd, user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return strips.add_stock(conn, body, user["id"])


@alias_router.post("/strip-issues", status_code=201)
def alias_strip_issue(body: ClaimRequest, user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return strips.claim(conn, body, user["id"])


@alias_router.get("/strip-receipts/{receipt}")
def alias_receipt(receipt: str, _user=Depends(allow())):
    with transaction() as conn:
        return strips.get_claim_by_receipt(conn, receipt)


@alias_router.get("/strip-shortage")
def alias_shortage_list(class_code: str | None = None, limit: int = Query(100, ge=1, le=500),
                        _user=Depends(allow())):
    with transaction() as conn:
        return {"shortages": strips.list_shortages(conn, class_code=class_code, limit=limit)}
