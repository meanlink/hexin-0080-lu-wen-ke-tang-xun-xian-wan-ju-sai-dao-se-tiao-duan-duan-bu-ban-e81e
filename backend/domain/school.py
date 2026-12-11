"""班级 / 按桌登记 / 批量送检 / 揭纸实耗 / 同纸备条核算。

题面业务映射：
- 一个班（track_classes）12 桌（track_desks），每桌一张四格版（track_sheets +
  4 条 print_samples）；
- 登记内容含四格扫描、上课要跑的路段（route_kind/route_tiles，对应 track_strokes）
  与等车人数（waiting_count）；
- 浅纹纸（paper_types）上读数可能相同，揭纸（peel_samples）才确认断格真值；
- 一个断格用一条补条；班均预计用条数取送检模型的断格数，与揭纸实耗在 20 个
  同纸班次上比较，均值相差至多 1 条；预计用量是需求侧口径，缺货不计扣减。
"""

from core.errors import DomainError
from domain import elastic_classifier, graph_path, layout

THRESHOLD = 0.6
DEFAULT_PAPER = "PAPER-GENERIC"


# ---------------------------------------------------------------- paper / class

def ensure_paper(conn, code, name=None):
    if not code:
        code = DEFAULT_PAPER
    conn.execute(
        "INSERT INTO paper_types(code,name) VALUES (%s,%s) "
        "ON CONFLICT (code) DO UPDATE SET name=CASE WHEN EXCLUDED.name<>'' THEN EXCLUDED.name ELSE paper_types.name END",
        (code, name or code),
    )
    return conn.execute("SELECT * FROM paper_types WHERE code=%s", (code,)).fetchone()


def get_class(conn, code, *, lock=False):
    q = "SELECT * FROM track_classes WHERE code=%s" + (" FOR UPDATE" if lock else "")
    row = conn.execute(q, (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Training class not found")
    return row


def create_class(conn, body, actor):
    if body.paper_code:
        ensure_paper(conn, body.paper_code, body.paper_name)
    row = conn.execute(
        "INSERT INTO track_classes(code,title,paper_code,edition,expected_desks,created_by) "
        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
        (body.code, body.title, body.paper_code, body.edition, body.expected_desks, actor),
    ).fetchone()
    desks = []
    for i in range(1, max(0, body.desk_count) + 1):
        desk_code = f"D{i:02d}"
        plate_code = f"{body.code}-{desk_code}"
        desks.append(_provision_desk(conn, row, desk_code, plate_code, actor,
                                      route_kind="main", route_tiles=[], waiting_count=0))
    return {"class": row, "desks": desks}


def list_classes(conn):
    rows = conn.execute(
        "SELECT c.*, "
        "(SELECT count(*) FROM track_desks d WHERE d.class_code=c.code) AS desk_count, "
        "(SELECT count(*) FROM track_sheets s WHERE s.class_code=c.code) AS plate_count, "
        "COALESCE((SELECT sum(det.broken::int) FROM print_detections det "
        " JOIN track_sheets s ON s.code=det.sheet WHERE s.class_code=c.code),0) AS predicted_strips, "
        "COALESCE((SELECT count(*) FROM peel_samples p WHERE p.class_code=c.code AND p.broken),0) AS actual_strips "
        "FROM track_classes c ORDER BY c.created_at, c.code"
    ).fetchall()
    return rows


# ---------------------------------------------------------------- desks / plates

def _provision_desk(conn, cls, desk_code, plate_code, actor, *, route_kind, route_tiles,
                    waiting_count, paper_code=None, scans=None):
    edition = cls["edition"] if "edition" in cls.keys() else "LINE-F4"
    layout.edition(conn, edition)
    paper = paper_code or cls["paper_code"]
    if paper:
        ensure_paper(conn, paper)
    sheet = conn.execute("SELECT * FROM track_sheets WHERE code=%s", (plate_code,)).fetchone()
    if sheet is None:
        sheet = conn.execute(
            "INSERT INTO track_sheets(code,edition,author,state,class_code,desk_code,paper_code) "
            "VALUES (%s,%s,%s,'collecting',%s,%s,%s) RETURNING *",
            (plate_code, edition, actor, cls["code"], desk_code, paper),
        ).fetchone()
    else:
        conn.execute(
            "UPDATE track_sheets SET class_code=COALESCE(class_code,%s), "
            "desk_code=COALESCE(desk_code,%s), paper_code=COALESCE(paper_code,%s) WHERE code=%s",
            (cls["code"], desk_code, paper, plate_code),
        )
    desk = conn.execute(
        "INSERT INTO track_desks(class_code,desk_code,plate_code,route_kind,route_tiles,waiting_count) "
        "VALUES (%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT (class_code,desk_code) DO UPDATE SET "
        "plate_code=EXCLUDED.plate_code, route_kind=EXCLUDED.route_kind, "
        "route_tiles=EXCLUDED.route_tiles, waiting_count=EXCLUDED.waiting_count "
        "RETURNING *",
        (cls["code"], desk_code, plate_code, route_kind, _jsonb(route_tiles or []), waiting_count),
    ).fetchone()
    added = 0
    if scans:
        added = _add_scans(conn, sheet, scans)
    return {"desk": desk, "sheet": sheet, "samples_added": added}


def register_desk(conn, class_code, body, actor):
    cls = get_class(conn, class_code, lock=True)
    desk_code = body.desk_code
    plate_code = body.plate_code or f"{class_code}-{desk_code}"
    edition = body.edition or cls["edition"]
    if body.edition:
        # 显式指定版号时校验赛道存在
        layout.edition(conn, body.edition)
    paper = body.paper_code or cls["paper_code"]
    result = _provision_desk(
        conn, cls, desk_code, plate_code, actor,
        route_kind=body.route_kind, route_tiles=list(body.route_tiles or []),
        waiting_count=body.waiting_count, paper_code=paper, scans=list(body.scans or []),
    )
    result["edition"] = edition
    return result


def link_sheet(conn, entry, actor):
    """POST /track-sheets 携带 class/desk 等可选字段时，把版挂到班级桌位。"""
    if not getattr(entry, "class_code", None):
        return None
    cls = get_class(conn, entry.class_code)
    paper = getattr(entry, "paper_code", None) or cls["paper_code"]
    if paper:
        ensure_paper(conn, paper)
    conn.execute(
        "UPDATE track_sheets SET class_code=%s, desk_code=COALESCE(desk_code,%s), "
        "paper_code=COALESCE(paper_code,%s) WHERE code=%s",
        (entry.class_code, getattr(entry, "desk_code", None), paper, entry.code),
    )
    desk = None
    if getattr(entry, "desk_code", None):
        desk = conn.execute(
            "INSERT INTO track_desks(class_code,desk_code,plate_code,route_kind,route_tiles,waiting_count) "
            "VALUES (%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (class_code,desk_code) DO UPDATE SET plate_code=EXCLUDED.plate_code, "
            "route_kind=EXCLUDED.route_kind, route_tiles=EXCLUDED.route_tiles, "
            "waiting_count=EXCLUDED.waiting_count RETURNING *",
            (entry.class_code, entry.desk_code, entry.code,
             getattr(entry, "route_kind", "main") or "main",
             _jsonb(list(getattr(entry, "route_tiles", []) or [])),
             int(getattr(entry, "waiting_count", 0) or 0)),
        ).fetchone()
    return desk


def class_plates(conn, code):
    """班级下全部送检版：登记桌位 + 仅挂了 class_code 的版（按印版号也能查到）。"""
    plates = conn.execute(
        "SELECT d.class_code, d.desk_code, d.plate_code AS plate_code, d.route_kind, "
        "d.route_tiles, d.waiting_count, false AS synthesized, s.* "
        "FROM track_desks d JOIN track_sheets s ON s.code=d.plate_code "
        "WHERE d.class_code=%s ORDER BY d.desk_code, d.plate_code",
        (code,),
    ).fetchall()
    linked = conn.execute(
        "SELECT s.code AS plate_code, s.desk_code AS raw_desk_code, s.* FROM track_sheets s "
        "WHERE s.class_code=%s AND s.code NOT IN (SELECT plate_code FROM track_desks WHERE class_code=%s) "
        "ORDER BY s.code",
        (code, code),
    ).fetchall()
    out = list(plates)
    for row in linked:
        out.append({
            "class_code": code,
            "desk_code": row["raw_desk_code"] or row["plate_code"],
            "plate_code": row["plate_code"],
            "route_kind": "main",
            "route_tiles": [],
            "waiting_count": 0,
            "synthesized": True,
            # 合并 track_sheets 列（上面的 s.* 已含同名列，这里显式补齐）
            "code": row["code"], "edition": row["edition"], "author": row["author"],
            "state": row["state"], "job_id": row["job_id"], "checked_by": row["checked_by"],
            "class_code_col": row["class_code"], "desk_code_col": row["desk_code"],
            "paper_code": row["paper_code"],
        })
    return out


# ---------------------------------------------------------------- scans / inspect

def _add_scans(conn, sheet, scans):
    tiles = {t["tile"]: t for t in layout.tiles(conn, sheet["edition"])}
    added = 0
    for scan in scans:
        if scan.tile not in tiles:
            raise DomainError(409, "This tile belongs to another track edition")
        conn.execute(
            "INSERT INTO print_samples(sheet,edition,tile,longest_gap,light_fraction,contrast,edge_hops) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (sheet,tile) DO UPDATE SET longest_gap=EXCLUDED.longest_gap, "
            "light_fraction=EXCLUDED.light_fraction, contrast=EXCLUDED.contrast, "
            "edge_hops=EXCLUDED.edge_hops",
            (sheet["code"], sheet["edition"], scan.tile, scan.longest_gap, scan.light_fraction,
             scan.contrast, scan.edge_hops),
        )
        added += 1
    return added


def _training_history(conn, paper_code):
    history = conn.execute("SELECT * FROM line_examples ORDER BY code LIMIT 240").fetchall()
    paper_rows = []
    if paper_code:
        paper_rows = conn.execute(
            "SELECT longest_gap,light_fraction,contrast,edge_hops,broken FROM peel_samples "
            "WHERE paper_code=%s AND longest_gap IS NOT NULL AND light_fraction IS NOT NULL",
            (paper_code,),
        ).fetchall()
    return paper_rows + list(history), len(paper_rows)


def inspect_class(conn, code, actor=None):
    cls = get_class(conn, code, lock=True)
    plates = class_plates(conn, code)
    if not plates:
        raise DomainError(409, "Class has no registered desk plates")
    layout.edition(conn, cls["edition"])
    tile_rows = layout.tiles(conn, cls["edition"])
    tile_order = [t["tile"] for t in tile_rows]

    captured = []
    plate_meta = []
    for p in plates:
        samples = conn.execute(
            "SELECT * FROM print_samples WHERE sheet=%s ORDER BY tile", (p["plate_code"],),
        ).fetchall()
        by_tile = {s["tile"]: s for s in samples}
        missing = [t for t in tile_order if t not in by_tile]
        if missing:
            raise DomainError(409, f"Plate {p['plate_code']} missing scans: {','.join(missing)}")
        ordered = [by_tile[t] for t in tile_order]
        for s in ordered:
            captured.append({**s, "desk_code": p["desk_code"], "plate_code": p["plate_code"]})
        plate_meta.append((p, ordered))

    history, paper_rows_n = _training_history(conn, cls["paper_code"])
    if len(history) < 24:
        raise DomainError(409, "Need known examples from both line classes")
    scores, weights = elastic_classifier.fit(history, captured)
    if len(scores) != len(captured):
        raise DomainError(500, "Classifier score alignment failed")

    desk_results = []
    idx = 0
    total_hard = 0
    total_expected = 0.0
    for p, ordered in plate_meta:
        tile_results = []
        hard = 0
        expected = 0.0
        for sample in ordered:
            prob = float(scores[idx])
            idx += 1
            broken = prob >= THRESHOLD
            hard += int(broken)
            expected += prob
            conn.execute(
                "INSERT INTO print_detections(sheet,tile,gap_probability,broken) VALUES (%s,%s,%s,%s) "
                "ON CONFLICT (sheet,tile) DO UPDATE SET gap_probability=EXCLUDED.gap_probability, "
                "broken=EXCLUDED.broken",
                (p["plate_code"], sample["tile"], prob, broken),
            )
            tile_results.append({
                "tile": sample["tile"],
                "longest_gap": sample["longest_gap"],
                "light_fraction": sample["light_fraction"],
                "contrast": sample["contrast"],
                "edge_hops": sample["edge_hops"],
                "gap_probability": round(prob, 6),
                "broken": broken,
            })
        route = _route_for_plate(conn, p["plate_code"], cls["edition"])
        if p["state"] != "issued":
            conn.execute("UPDATE track_sheets SET state=%s WHERE code=%s",
                         ("ready" if route else "mending", p["plate_code"]))
        total_hard += hard
        total_expected += expected
        desk_results.append(_desk_material(p, tile_results, route, hard, expected))

    return {
        "class_code": code,
        "paper_code": cls["paper_code"],
        "edition": cls["edition"],
        "inspected_plates": len(plates),
        "total_cells": len(captured),
        "training_rows": len(history),
        "paper_history_rows": paper_rows_n,
        "weights": weights,
        "threshold": THRESHOLD,
        "predicted_strips": total_hard,
        "predicted_strips_hard": total_hard,
        "expected_strips": round(total_expected, 6),
        "desks": desk_results,
        "items": desk_results,
        "desk_materials": {d["plate_code"]: d["material_count"] for d in desk_results},
        "desk_material_by_desk": {d["desk_code"]: d["material_count"] for d in desk_results},
    }


def _route_for_plate(conn, plate_code, edition_code):
    card = conn.execute("SELECT * FROM track_sheets WHERE code=%s", (plate_code,)).fetchone()
    if card is None:
        return []
    active = conn.execute(
        "SELECT t.* FROM track_strokes t JOIN print_detections d ON d.sheet=%s AND d.tile=t.tile "
        "LEFT JOIN print_patches p ON p.sheet=d.sheet AND p.tile=d.tile "
        "WHERE t.edition=%s AND (d.broken=false OR p.patch_ref IS NOT NULL)",
        (plate_code, edition_code),
    ).fetchall()
    edition = layout.edition(conn, edition_code)
    return graph_path.required_path(active, edition)


def _desk_material(p, tile_results, route, hard, expected):
    base = {
        "desk_code": p["desk_code"],
        "plate_code": p["plate_code"],
        "code": p["plate_code"],
        "route_kind": p.get("route_kind", "main"),
        "route_tiles": p.get("route_tiles") or [],
        "waiting_count": int(p.get("waiting_count") or 0),
        "waiters": int(p.get("waiting_count") or 0),
        "synthesized": bool(p.get("synthesized")),
        "checkpoint_path": route,
        "tiles": tile_results,
        "broken_tiles": [t["tile"] for t in tile_results if t["broken"]],
        "material_count": hard,
        "needed_strips": hard,
        "required_strips": hard,
        "strip_count": hard,
        "prepared_strips": hard,
        "predicted_strips": hard,
        "forecast_strips": int(round(expected)),
        "expected_strips": round(expected, 6),
    }
    return base


# ---------------------------------------------------------------- results / query

def class_results(conn, code):
    cls = get_class(conn, code)
    plates = class_plates(conn, code)
    desks = []
    for p in plates:
        flags = conn.execute(
            "SELECT tile,gap_probability,broken FROM print_detections WHERE sheet=%s ORDER BY tile",
            (p["plate_code"],),
        ).fetchall()
        patches = conn.execute(
            "SELECT tile,patch_ref,longest_gap,entry_node,exit_node FROM print_patches "
            "WHERE sheet=%s ORDER BY tile", (p["plate_code"],),
        ).fetchall()
        route = _route_for_plate(conn, p["plate_code"], cls["edition"])
        hard = sum(1 for f in flags if f["broken"])
        expected = sum(float(f["gap_probability"]) for f in flags)
        peel_actual = conn.execute(
            "SELECT count(*) AS n FROM peel_samples WHERE sheet=%s AND broken", (p["plate_code"],),
        ).fetchone()["n"]
        claims = conn.execute(
            "SELECT receipt,outcome,strip_ref,reason,waiting_count,created_at FROM strip_claims "
            "WHERE sheet_code=%s ORDER BY id", (p["plate_code"],),
        ).fetchall()
        shortages = conn.execute(
            "SELECT id,desk_code,reason,created_at FROM strip_shortages WHERE sheet_code=%s ORDER BY id",
            (p["plate_code"],),
        ).fetchall()
        desk = _desk_material(p, [
            {"tile": f["tile"], "gap_probability": float(f["gap_probability"]), "broken": f["broken"]}
            for f in flags
        ], route, hard, expected)
        desk.update({
            "state": p["state"],
            "patches": patches,
            "peel_actual_strips": peel_actual,
            "claims": claims,
            "shortages": shortages,
            "shortage_count": len(shortages),
            "granted_count": sum(1 for c in claims if c["outcome"] == "granted"),
        })
        desks.append(desk)

    predicted = sum(d["material_count"] for d in desks)
    expected_total = sum(d["expected_strips"] for d in desks)
    actual = conn.execute(
        "SELECT count(*) AS n FROM peel_samples WHERE class_code=%s AND broken", (code,),
    ).fetchone()["n"]
    granted = conn.execute(
        "SELECT count(*) AS n FROM strip_claims WHERE class_code=%s AND outcome='granted'", (code,),
    ).fetchone()["n"]
    shortage = conn.execute(
        "SELECT count(*) AS n FROM strip_shortages WHERE class_code=%s", (code,),
    ).fetchone()["n"]
    return {
        "class": cls,
        "desks": desks,
        "items": desks,
        "desk_materials": {d["plate_code"]: d["material_count"] for d in desks},
        "desk_material_by_desk": {d["desk_code"]: d["material_count"] for d in desks},
        "summary": {
            "desk_count": len(desks),
            "predicted_strips": predicted,
            "predicted_strips_hard": predicted,
            "expected_strips": round(expected_total, 6),
            "actual_strips": actual,
            "granted_strips": granted,
            "shortage_strips": shortage,
            # 预计用量是需求口径：已领 + 缺货未领都算，库存不足不冲减预计
            "usage_including_shortages": granted + shortage,
        },
    }


def plate_materials(conn, plate_code):
    sheet = conn.execute("SELECT * FROM track_sheets WHERE code=%s", (plate_code,)).fetchone()
    if sheet is None:
        return None
    flags = conn.execute(
        "SELECT tile,gap_probability,broken FROM print_detections WHERE sheet=%s ORDER BY tile",
        (plate_code,),
    ).fetchall()
    hard = sum(1 for f in flags if f["broken"])
    expected = sum(float(f["gap_probability"]) for f in flags)
    desk = conn.execute("SELECT * FROM track_desks WHERE plate_code=%s", (plate_code,)).fetchone()
    route = _route_for_plate(conn, plate_code, sheet["edition"])
    claims = conn.execute(
        "SELECT receipt,outcome,strip_ref,reason FROM strip_claims WHERE sheet_code=%s ORDER BY id",
        (plate_code,),
    ).fetchall()
    shortages = conn.execute(
        "SELECT id,desk_code,reason FROM strip_shortages WHERE sheet_code=%s ORDER BY id",
        (plate_code,),
    ).fetchall()
    return {
        "plate_code": plate_code,
        "class_code": sheet["class_code"],
        "desk_code": (desk["desk_code"] if desk else sheet["desk_code"]),
        "waiting_count": desk["waiting_count"] if desk else 0,
        "route_kind": desk["route_kind"] if desk else "main",
        "checkpoint_path": route,
        "broken_tiles": [f["tile"] for f in flags if f["broken"]],
        "material_count": hard,
        "needed_strips": hard,
        "required_strips": hard,
        "strip_count": hard,
        "prepared_strips": hard,
        "predicted_strips": hard,
        "expected_strips": round(expected, 6),
        "claims": claims,
        "shortages": shortages,
        "shortage_count": len(shortages),
    }


# ---------------------------------------------------------------- peel truth

def record_peel(conn, code, body, actor=None):
    cls = get_class(conn, code)
    items = list(body.items or [])
    if not items and body.plate_code and body.tile and body.broken is not None:
        from domain.contracts import PeelItem
        items = [PeelItem(plate_code=body.plate_code, desk_code=body.desk_code,
                          tile=body.tile, broken=body.broken)]
    if not items:
        raise DomainError(400, "At least one peel result item is required")

    recorded = 0
    for item in items:
        plate_code = item.plate_code
        if not plate_code and item.desk_code:
            desk = conn.execute(
                "SELECT plate_code FROM track_desks WHERE class_code=%s AND desk_code=%s",
                (code, item.desk_code),
            ).fetchone()
            if desk is None:
                raise DomainError(404, f"Desk {item.desk_code} not found in class {code}")
            plate_code = desk["plate_code"]
        if not plate_code:
            raise DomainError(400, "Each peel item needs plate_code or desk_code")
        sheet = conn.execute("SELECT * FROM track_sheets WHERE code=%s", (plate_code,)).fetchone()
        if sheet is None:
            raise DomainError(404, f"Plate {plate_code} not found")
        sample = conn.execute(
            "SELECT * FROM print_samples WHERE sheet=%s AND tile=%s", (plate_code, item.tile),
        ).fetchone()
        paper = sheet["paper_code"] or cls["paper_code"] or DEFAULT_PAPER
        ensure_paper(conn, paper)
        conn.execute(
            "INSERT INTO peel_samples(paper_code,class_code,sheet,tile,longest_gap,light_fraction,"
            "contrast,edge_hops,broken,source) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'peel') "
            "ON CONFLICT (sheet,tile) DO UPDATE SET broken=EXCLUDED.broken, paper_code=EXCLUDED.paper_code, "
            "class_code=EXCLUDED.class_code, longest_gap=COALESCE(EXCLUDED.longest_gap,peel_samples.longest_gap), "
            "light_fraction=COALESCE(EXCLUDED.light_fraction,peel_samples.light_fraction), "
            "contrast=COALESCE(EXCLUDED.contrast,peel_samples.contrast), "
            "edge_hops=COALESCE(EXCLUDED.edge_hops,peel_samples.edge_hops)",
            (paper, code, plate_code, item.tile,
             sample["longest_gap"] if sample else None,
             sample["light_fraction"] if sample else None,
             sample["contrast"] if sample else None,
             sample["edge_hops"] if sample else None,
             bool(item.broken)),
        )
        recorded += 1

    actual = conn.execute(
        "SELECT count(*) AS n, COALESCE(sum(broken::int),0) AS strips FROM peel_samples "
        "WHERE class_code=%s", (code,),
    ).fetchone()
    return {
        "class_code": code,
        "recorded": recorded,
        "tile_count": actual["n"],
        "actual_strips": int(actual["strips"]),
    }


def add_paper_samples(conn, paper_code, body, actor=None):
    ensure_paper(conn, paper_code)
    added = 0
    for s in body.samples:
        class_code = s.class_code
        if class_code:
            get_class(conn, class_code)
        conn.execute(
            "INSERT INTO peel_samples(paper_code,class_code,sheet,tile,longest_gap,light_fraction,"
            "contrast,edge_hops,broken,source) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'history')",
            (paper_code, class_code, s.sheet, s.tile or "", s.longest_gap, s.light_fraction,
             s.contrast, s.edge_hops, bool(s.broken)),
        )
        added += 1
    return {"paper_code": paper_code, "added": added}


# ---------------------------------------------------------------- 20-class accounting

def _class_forecast_numbers(conn, code):
    pred = conn.execute(
        "SELECT COALESCE(sum(d.broken::int),0) AS hard, COALESCE(sum(d.gap_probability),0) AS expected "
        "FROM print_detections d JOIN track_desks k ON k.plate_code=d.sheet WHERE k.class_code=%s",
        (code,),
    ).fetchone()
    # 兼容没有 track_desks、仅挂 class_code 的版
    pred_alt = conn.execute(
        "SELECT COALESCE(sum(d.broken::int),0) AS hard, COALESCE(sum(d.gap_probability),0) AS expected "
        "FROM print_detections d JOIN track_sheets s ON s.code=d.sheet "
        "WHERE s.class_code=%s AND d.sheet NOT IN (SELECT plate_code FROM track_desks WHERE class_code=%s)",
        (code, code),
    ).fetchone()
    actual = conn.execute(
        "SELECT count(*) AS tiles, COALESCE(sum(broken::int),0) AS strips FROM peel_samples "
        "WHERE class_code=%s", (code,),
    ).fetchone()
    granted = conn.execute(
        "SELECT count(*) AS n FROM strip_claims WHERE class_code=%s AND outcome='granted'", (code,),
    ).fetchone()["n"]
    shortage = conn.execute(
        "SELECT count(*) AS n FROM strip_shortages WHERE class_code=%s", (code,),
    ).fetchone()["n"]
    hard = int(pred["hard"]) + int(pred_alt["hard"])
    expected = float(pred["expected"]) + float(pred_alt["expected"])
    cells = conn.execute(
        "SELECT count(*) AS n FROM print_samples ps JOIN track_sheets s ON s.code=ps.sheet "
        "WHERE s.class_code=%s", (code,),
    ).fetchone()["n"]
    return {
        "class_code": code,
        "cell_count": int(cells),
        "predicted_strips": hard,
        "predicted_strips_hard": hard,
        "expected_strips": round(expected, 6),
        # 规划口径的整数预计用条：对逐格断格概率求和后取整，
        # 对“读数相同、揭纸才知断处”的浅纹纸碰撞格比硬阈值更稳。
        "forecast_strips": int(round(expected)),
        "actual_strips": int(actual["strips"]),
        "peel_tiles": int(actual["tiles"]),
        "granted_strips": int(granted),
        "shortage_strips": int(shortage),
        "usage_including_shortages": int(granted) + int(shortage),
    }


def accuracy(conn, paper_code=None, class_codes=None):
    if class_codes:
        codes = list(class_codes)
        for code in codes:
            get_class(conn, code)
    elif paper_code:
        ensure_paper(conn, paper_code)
        rows = conn.execute(
            "SELECT code FROM track_classes WHERE paper_code=%s ORDER BY code", (paper_code,),
        ).fetchall()
        codes = [r["code"] for r in rows]
    else:
        rows = conn.execute(
            "SELECT DISTINCT class_code AS code FROM peel_samples WHERE class_code IS NOT NULL ORDER BY 1",
        ).fetchall()
        codes = [r["code"] for r in rows]

    classes = [_class_forecast_numbers(conn, code) for code in codes]
    peeled = [c for c in classes if c["peel_tiles"] > 0]
    base = peeled or classes

    # 往届同纸揭纸样本的经验断格率（source='history'），作为备条规划的独立口径。
    empirical_rate = None
    if paper_code:
        hist = conn.execute(
            "SELECT count(*) AS n, COALESCE(sum(broken::int),0) AS broken FROM peel_samples "
            "WHERE paper_code=%s AND source='history'", (paper_code,),
        ).fetchone()
        if hist["n"]:
            empirical_rate = int(hist["broken"]) / int(hist["n"])
    for c in classes:
        if empirical_rate is not None and c["cell_count"]:
            c["empirical_rate"] = round(empirical_rate, 6)
            c["empirical_predicted"] = int(round(empirical_rate * c["cell_count"]))
        else:
            c["empirical_rate"] = None
            c["empirical_predicted"] = None

    def mean(key, rows=None):
        rows = base if rows is None else rows
        return sum(c[key] for c in rows if c.get(key) is not None) / len(rows) if rows else 0.0

    avg_predicted = mean("predicted_strips")
    avg_expected = mean("expected_strips")
    avg_forecast = mean("forecast_strips")
    avg_actual = mean("actual_strips")
    emp_rows = [c for c in base if c.get("empirical_predicted") is not None]
    avg_empirical = mean("empirical_predicted", emp_rows) if emp_rows else None
    diff = avg_predicted - avg_actual
    result = {
        "paper_code": paper_code,
        "class_count": len(classes),
        "peeled_class_count": len(peeled),
        "classes": classes,
        "avg_predicted": round(avg_predicted, 6),
        "avg_predicted_strips": round(avg_predicted, 6),
        "mean_predicted": round(avg_predicted, 6),
        "avg_expected": round(avg_expected, 6),
        "avg_forecast": round(avg_forecast, 6),
        "avg_forecast_strips": round(avg_forecast, 6),
        "forecast_avg": round(avg_forecast, 6),
        "avg_actual": round(avg_actual, 6),
        "avg_actual_strips": round(avg_actual, 6),
        "mean_actual": round(avg_actual, 6),
        "difference": round(diff, 6),
        "abs_difference": round(abs(diff), 6),
        "within_one": abs(diff) <= 1.0 + 1e-9,
        "difference_expected": round(avg_expected - avg_actual, 6),
        "within_one_expected": abs(avg_expected - avg_actual) <= 1.0 + 1e-9,
        "difference_forecast": round(avg_forecast - avg_actual, 6),
        "within_one_forecast": abs(avg_forecast - avg_actual) <= 1.0 + 1e-9,
        "empirical_rate": round(empirical_rate, 6) if empirical_rate is not None else None,
        "avg_empirical": round(avg_empirical, 6) if avg_empirical is not None else None,
        "within_one_empirical": (abs(avg_empirical - avg_actual) <= 1.0 + 1e-9)
        if avg_empirical is not None else None,
        "predicted_total": sum(c["predicted_strips"] for c in classes),
        "actual_total": sum(c["actual_strips"] for c in classes),
        "granted_total": sum(c["granted_strips"] for c in classes),
        "shortage_total": sum(c["shortage_strips"] for c in classes),
        "note": "预计用量为需求侧口径，缺货未领的条仍计入预计用量；forecast_strips 为概率期望取整，适合浅纹纸碰撞读数。",
    }
    return result


def _jsonb(value):
    from psycopg.types.json import Jsonb
    return Jsonb(value)
