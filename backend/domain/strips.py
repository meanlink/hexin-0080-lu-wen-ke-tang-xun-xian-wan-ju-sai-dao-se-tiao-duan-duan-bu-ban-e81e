"""补条库存、领条回执幂等与稀缺时的按规分配。

并发正确性全部下推到 PostgreSQL：
- strip_items 每条补条有唯一原条号；领取用
  ``SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1`` 锁定一条可用条；
- strip_claims.receipt 唯一，作为领条回执的幂等键；回执丢失重试时
  原样返回首次领到的 strip_ref，库存只扣一次；
- 库存为 0 时生成 outcome='shortage' 的申请与 strip_shortages 缺条台账
  （一桌记缺一条）。
- 班级批量分配按“能否补上必经折返点（TURN 所在主路段）优先，
  其次等车人数多者优先”排序，再走同一套原子领取逻辑。
"""

from uuid import uuid4

from core.errors import DomainError
from domain import graph_path, layout

GRANT_REASON_CRITICAL = "mandatory_checkpoint"
GRANT_REASON_WAITING = "waiting_queue"
SHORT_REASON = "out_of_stock"


# ---------------------------------------------------------------- inventory

def stock_summary(conn):
    counts = conn.execute(
        "SELECT state, count(*) AS n FROM strip_items GROUP BY state",
    ).fetchall()
    by_state = {r["state"]: int(r["n"]) for r in counts}
    items = conn.execute(
        "SELECT strip_ref,paper_code,state,claim_id,created_at,issued_at "
        "FROM strip_items ORDER BY strip_ref LIMIT 1000",
    ).fetchall()
    return {
        "total": sum(by_state.values()),
        "available": by_state.get("available", 0),
        "issued": by_state.get("issued", 0),
        "strips": items,
    }


def add_stock(conn, body, actor=None):
    refs = [str(r).strip() for r in (body.strip_refs or []) if str(r).strip()]
    quantity = int(body.quantity or 0)
    prefix = (body.prefix or body.paper_code or "STRIP").strip() or "STRIP"
    for _ in range(quantity):
        seq = conn.execute("SELECT nextval('strip_ref_seq') AS n").fetchone()["n"]
        refs.append(f"{prefix}-{int(seq):06d}")
    if not refs:
        raise DomainError(400, "Provide quantity or strip_refs to stock replacement strips")
    if len(refs) > 2000:
        raise DomainError(400, "Too many strip refs in one request")
    added = 0
    for ref in refs:
        if len(ref) > 80:
            raise DomainError(400, f"Strip ref too long: {ref[:20]}...")
        cur = conn.execute(
            "INSERT INTO strip_items(strip_ref,paper_code) VALUES (%s,%s) "
            "ON CONFLICT (strip_ref) DO NOTHING",
            (ref, body.paper_code),
        )
        added += int(cur.rowcount or 0)
    summary = stock_summary(conn)
    summary["added"] = added
    summary["requested_refs"] = refs
    return summary


# ---------------------------------------------------------------- claims

def _claim_payload(conn, claim, *, replay):
    # 只统计本事务当前能锁住的可用条：并发窗口里已被别家事务锁定的最后一条
    # 不会被计作“仍可领”，保证竞态响应里的余量与裁决一致。
    remaining = conn.execute(
        "SELECT count(*) AS n FROM (SELECT strip_ref FROM strip_items "
        "WHERE state='available' FOR UPDATE SKIP LOCKED) AS free",
    ).fetchone()["n"]
    return {
        "claim_id": claim["id"],
        "receipt": claim["receipt"],
        "batch_key": claim["batch_key"],
        "class_code": claim["class_code"],
        "desk_code": claim["desk_code"],
        "sheet_code": claim["sheet_code"],
        "plate_code": claim["sheet_code"],
        "tile": claim["tile"],
        "waiting_count": claim["waiting_count"],
        "critical": bool(claim["critical"]),
        "outcome": claim["outcome"],
        "granted": claim["outcome"] == "granted",
        "shortage": claim["outcome"] == "shortage",
        "strip_ref": claim["strip_ref"],
        "strip_number": claim["strip_ref"],
        "reason": claim["reason"],
        "idempotent_replay": bool(replay or claim["idempotent_replay"]),
        "stock_available": int(remaining),
    }


def get_claim_by_receipt(conn, receipt):
    claim = conn.execute("SELECT * FROM strip_claims WHERE receipt=%s", (receipt,)).fetchone()
    if claim is None:
        raise DomainError(404, "Claim receipt not found")
    return _claim_payload(conn, claim, replay=False)


def _validate_refs(conn, body):
    if getattr(body, "class_code", None):
        if conn.execute("SELECT 1 FROM track_classes WHERE code=%s", (body.class_code,)).fetchone() is None:
            raise DomainError(404, f"Class {body.class_code} not found")
    if getattr(body, "sheet_code", None):
        if conn.execute("SELECT 1 FROM track_sheets WHERE code=%s", (body.sheet_code,)).fetchone() is None:
            raise DomainError(404, f"Plate {body.sheet_code} not found")


def claim(conn, body, actor=None):
    """领取一条补条；同一 receipt 重试永远返回原结果。"""
    receipt = (getattr(body, "receipt", None) or f"RCP-{uuid4().hex}").strip()
    if not receipt or len(receipt) > 120:
        raise DomainError(400, "A non-empty receipt of at most 120 chars is required")
    _validate_refs(conn, body)

    existing = conn.execute("SELECT * FROM strip_claims WHERE receipt=%s", (receipt,)).fetchone()
    if existing is not None:
        return _claim_payload(conn, existing, replay=True)

    # 先占回执位：并发的相同回执只有一个 INSERT 能 RETURNING 到行。
    inserted = conn.execute(
        "INSERT INTO strip_claims(receipt,batch_key,class_code,desk_code,sheet_code,tile,"
        "requester,waiting_count,critical,outcome,reason) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending','') "
        "ON CONFLICT (receipt) DO NOTHING RETURNING id",
        (receipt, getattr(body, "batch_key", "") or "", getattr(body, "class_code", None),
         getattr(body, "desk_code", None), getattr(body, "sheet_code", None),
         getattr(body, "tile", None), actor, int(getattr(body, "waiting_count", 0) or 0),
         bool(getattr(body, "critical", False))),
    ).fetchone()
    if inserted is None:
        winner = conn.execute("SELECT * FROM strip_claims WHERE receipt=%s", (receipt,)).fetchone()
        if winner is None:  # 理论不可达
            raise DomainError(409, "Receipt conflict; please retry")
        return _claim_payload(conn, winner, replay=True)
    claim_id = inserted["id"]

    strip = conn.execute(
        "SELECT strip_ref FROM strip_items WHERE state='available' "
        "ORDER BY strip_ref FOR UPDATE SKIP LOCKED LIMIT 1",
    ).fetchone()

    if strip is None:
        reason = SHORT_REASON
        conn.execute(
            "UPDATE strip_claims SET outcome='shortage', reason=%s, resolved_at=now() WHERE id=%s",
            (reason, claim_id),
        )
        conn.execute(
            "INSERT INTO strip_shortages(claim_id,class_code,desk_code,sheet_code,tile,"
            "waiting_count,reason) VALUES (%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (claim_id) DO NOTHING",
            (claim_id, getattr(body, "class_code", None), getattr(body, "desk_code", "") or "",
             getattr(body, "sheet_code", None), getattr(body, "tile", None),
             int(getattr(body, "waiting_count", 0) or 0), reason),
        )
        claim = conn.execute("SELECT * FROM strip_claims WHERE id=%s", (claim_id,)).fetchone()
        return _claim_payload(conn, claim, replay=False)

    strip_ref = strip["strip_ref"]
    conn.execute(
        "UPDATE strip_items SET state='issued', issued_at=now(), claim_id=%s "
        "WHERE strip_ref=%s AND state='available'",
        (claim_id, strip_ref),
    )
    reason = GRANT_REASON_CRITICAL if getattr(body, "critical", False) else GRANT_REASON_WAITING
    conn.execute(
        "UPDATE strip_claims SET outcome='granted', strip_ref=%s, reason=%s, resolved_at=now() "
        "WHERE id=%s",
        (strip_ref, reason, claim_id),
    )
    claim = conn.execute("SELECT * FROM strip_claims WHERE id=%s", (claim_id,)).fetchone()
    return _claim_payload(conn, claim, replay=False)


def list_claims(conn, *, class_code=None, desk_code=None, receipt=None, limit=100):
    limit = max(1, min(int(limit or 100), 500))
    sql = "SELECT * FROM strip_claims WHERE 1=1"
    args = []
    if class_code:
        sql += " AND class_code=%s"
        args.append(class_code)
    if desk_code:
        sql += " AND desk_code=%s"
        args.append(desk_code)
    if receipt:
        sql += " AND receipt=%s"
        args.append(receipt)
    sql += " ORDER BY id DESC LIMIT %s"
    args.append(limit)
    return conn.execute(sql, args).fetchall()


def list_shortages(conn, *, class_code=None, limit=100):
    limit = max(1, min(int(limit or 100), 500))
    sql = ("SELECT sh.*, c.receipt AS receipt FROM strip_shortages sh "
           "LEFT JOIN strip_claims c ON c.id=sh.claim_id WHERE 1=1")
    args = []
    if class_code:
        sql += " AND sh.class_code=%s"
        args.append(class_code)
    sql += " ORDER BY sh.id DESC LIMIT %s"
    args.append(limit)
    return conn.execute(sql, args).fetchall()


# ---------------------------------------------------------------- priority allocation

def required_edge_pairs(conn, edition_code):
    """完整赛道上必经折返路径经过的有向路段集合，用于判定补条是否解必经点。"""
    edition = layout.edition(conn, edition_code)
    tiles = layout.tiles(conn, edition_code)
    route = graph_path.required_path(tiles, edition)
    pairs = {(route[i], route[i + 1]) for i in range(len(route) - 1)}
    drawing = {(t["entry_node"], t["exit_node"]): t for t in tiles}
    return pairs, drawing, route


def _derive_demands(conn, cls, body):
    demands = []
    if body.demands:
        for d in body.demands:
            plate = d.plate_code or d.sheet_code
            desk = d.desk_code
            if not plate and desk:
                row = conn.execute(
                    "SELECT plate_code FROM track_desks WHERE class_code=%s AND desk_code=%s",
                    (cls["code"], desk),
                ).fetchone()
                if row is None:
                    raise DomainError(404, f"Desk {desk} not found in class {cls['code']}")
                plate = row["plate_code"]
            waiting = int(d.waiting_count or 0)
            critical = d.critical
            tile = d.tile
            if plate:
                desk_row = conn.execute(
                    "SELECT desk_code,waiting_count,route_kind FROM track_desks WHERE plate_code=%s",
                    (plate,),
                ).fetchone()
                if desk_row:
                    desk = desk or desk_row["desk_code"]
                    waiting = waiting or int(desk_row["waiting_count"] or 0)
            demands.append({
                "desk_code": desk or plate or "",
                "plate_code": plate,
                "tile": tile,
                "waiting_count": waiting,
                "critical_override": critical,
            })
        return demands

    # 默认：每个桌版上每个诊断断格 = 一条待补条
    desks = conn.execute(
        "SELECT * FROM track_desks WHERE class_code=%s ORDER BY desk_code", (cls["code"],),
    ).fetchall()
    for d in desks:
        flags = conn.execute(
            "SELECT tile FROM print_detections WHERE sheet=%s AND broken=true ORDER BY tile",
            (d["plate_code"],),
        ).fetchall()
        for f in flags:
            demands.append({
                "desk_code": d["desk_code"],
                "plate_code": d["plate_code"],
                "tile": f["tile"],
                "waiting_count": int(d["waiting_count"] or 0),
                "critical_override": None,
            })
    return demands


def allocate_class(conn, code, body, actor=None):
    cls = conn.execute("SELECT * FROM track_classes WHERE code=%s FOR UPDATE", (code,)).fetchone()
    if cls is None:
        raise DomainError(404, "Training class not found")

    pairs, drawing, required_route = required_edge_pairs(conn, cls["edition"])
    demands = _derive_demands(conn, cls, body)
    if not demands:
        raise DomainError(409, "No outstanding strip demand for this class (inspect plates first)")

    for d in demands:
        if d["critical_override"] is not None:
            d["critical"] = bool(d["critical_override"])
            d["critical_reason"] = "explicit"
            continue
        tile = d["tile"]
        stroke = drawing.get(tile) if tile else None
        if stroke is not None:
            on_required = (stroke["entry_node"], stroke["exit_node"]) in pairs
        else:
            # 未指定格时，用该桌版任一断格是否落在必经路段上判定
            on_required = False
            if d["plate_code"]:
                broken_tiles = conn.execute(
                    "SELECT t.tile,t.entry_node,t.exit_node FROM track_strokes t "
                    "JOIN print_detections d ON d.sheet=%s AND d.tile=t.tile AND d.broken=true "
                    "WHERE t.edition=%s",
                    (d["plate_code"], cls["edition"]),
                ).fetchall()
                on_required = any((t["entry_node"], t["exit_node"]) in pairs for t in broken_tiles)
        d["critical"] = on_required
        d["critical_reason"] = GRANT_REASON_CRITICAL if on_required else "branch_line"

    # 必经折返点优先；同优先级按等车人数降序；再按桌号/格号稳定排序
    ordered = sorted(
        demands,
        key=lambda d: (not d["critical"], -d["waiting_count"], str(d["desk_code"]), str(d["tile"] or "")),
    )

    batch_key = body.idempotency_key or f"ALLOC-{uuid4().hex}"
    decisions = []
    for i, d in enumerate(ordered):
        raw_receipt = f"{batch_key}#{d['desk_code']}#{d['tile'] or i}"
        if len(raw_receipt) <= 120:
            receipt = raw_receipt
        else:
            import hashlib
            receipt = f"{batch_key[:60]}#{hashlib.sha1(raw_receipt.encode()).hexdigest()[:24]}"
        from domain.contracts import ClaimRequest
        claim_body = ClaimRequest(
            receipt=receipt, batch_key=batch_key, class_code=code,
            desk_code=d["desk_code"] or None, sheet_code=d["plate_code"], tile=d["tile"],
            waiting_count=d["waiting_count"], critical=d["critical"],
        )
        result = claim(conn, claim_body, actor)
        decisions.append({
            "priority": i + 1,
            "desk_code": d["desk_code"],
            "plate_code": d["plate_code"],
            "code": d["plate_code"],
            "tile": d["tile"],
            "waiting_count": d["waiting_count"],
            "waiters": d["waiting_count"],
            "critical": d["critical"],
            "critical_reason": d["critical_reason"],
            **result,
        })

    granted = sum(1 for x in decisions if x["granted"])
    shortage = sum(1 for x in decisions if x["shortage"])
    remaining = conn.execute(
        "SELECT count(*) AS n FROM strip_items WHERE state='available'",
    ).fetchone()["n"]
    return {
        "class_code": code,
        "batch_key": batch_key,
        "required_route": required_route,
        "priority_rule": "mandatory_checkpoint_first_then_waiting_count_desc",
        "decisions": decisions,
        "items": decisions,
        "by_desk": {d["desk_code"]: d for d in decisions},
        "summary": {
            "demand_count": len(decisions),
            "granted": granted,
            "shortage": shortage,
            "available_remaining": int(remaining),
        },
    }
