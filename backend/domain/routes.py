from fastapi import APIRouter,Depends

from core.access import allow
from core.db import transaction
from domain import issuance,layout,patches,samples,sheets
from domain.contracts import Code,CreateSheet,Patch,Scan

router=APIRouter()


@router.get("/track-editions/{code}")
def edition(code:Code,_=Depends(allow())):
    with transaction() as conn:
        return {"artwork":layout.edition(conn,code),"tiles":layout.tiles(conn,code)}


@router.post("/track-sheets",status_code=201)
def new(body:CreateSheet,user=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return sheets.create(conn,body,user["id"])


@router.get("/track-sheets/{code}")
def read(code:Code,_=Depends(allow())):
    with transaction() as conn:
        return issuance.reads(conn,code)


@router.post("/track-sheets/{code}/samples",status_code=201)
def scan(code:Code,body:Scan,user=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return samples.add(conn,code,body,user["id"])


@router.post("/track-sheets/{code}/inspect",status_code=202)
def fit(code:Code,user=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return sheets.queue(conn,code,user["id"])


@router.post("/track-sheets/{code}/patches",status_code=201)
def patch(code:Code,body:Patch,user=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return patches.attach(conn,code,body,user["id"])


@router.post("/track-sheets/{code}/issue")
def issue(code:Code,user=Depends(allow("admin"))):
    with transaction() as conn:
        return issuance.issue(conn,code,user["id"])
