from core.errors import DomainError
from domain import elastic_classifier,graph_path,layout,sheets


def current_path(conn,code):
    card=sheets.find(conn,code)
    active=conn.execute(
        "SELECT t.* FROM track_strokes t JOIN print_detections d ON d.sheet=%s AND d.tile=t.tile "
        "LEFT JOIN print_patches p ON p.sheet=d.sheet AND p.tile=d.tile WHERE t.edition=%s AND (d.broken=false OR p.patch_ref IS NOT NULL)",
        (code,card["edition"]),
    ).fetchall()
    return graph_path.required_path(active,layout.edition(conn,card["edition"]))


def score(conn,code):
    card=sheets.find(conn,code,lock=True)
    if card["state"]!="queued":
        raise DomainError(409,"Sheet is no longer awaiting line classification")
    history=conn.execute("SELECT * FROM line_examples ORDER BY code LIMIT 240").fetchall()
    if len(history)<24:
        raise DomainError(409,"Need known examples from both line classes")
    captured=conn.execute("SELECT * FROM print_samples WHERE sheet=%s ORDER BY tile",(code,)).fetchall()
    scores,coefs=elastic_classifier.fit(history,captured)
    for sample,probability in zip(captured,scores,strict=True):
        conn.execute(
            "INSERT INTO print_detections(sheet,tile,gap_probability,broken) VALUES (%s,%s,%s,%s)",
            (code,sample["tile"],probability,probability>=0.6),
        )
    route=current_path(conn,code)
    signal="ready" if route else "mending"
    conn.execute("UPDATE track_sheets SET state=%s WHERE code=%s",(signal,code))
    return {"sheet":code,"state":signal,"checkpoint_path":route,"weights":coefs,"training_rows":len(history)}
