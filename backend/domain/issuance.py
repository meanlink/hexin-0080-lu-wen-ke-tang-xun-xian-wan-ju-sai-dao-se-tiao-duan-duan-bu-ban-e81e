from core.errors import DomainError
from domain import decisions,sheets


def issue(conn,code,actor):
    card=sheets.find(conn,code,lock=True)
    if card["state"]!="ready" or card["author"]==actor or not decisions.current_path(conn,code):
        raise DomainError(409,"An independent clerk can issue only a connected route through its requested checkpoint")
    return conn.execute(
        "UPDATE track_sheets SET state='issued',checked_by=%s WHERE code=%s RETURNING *",(actor,code),
    ).fetchone()


def reads(conn,code):
    card=sheets.find(conn,code)
    flags=conn.execute("SELECT * FROM print_detections WHERE sheet=%s ORDER BY tile",(code,)).fetchall()
    fixes=conn.execute("SELECT * FROM print_patches WHERE sheet=%s ORDER BY tile",(code,)).fetchall()
    from domain import school
    materials=school.plate_materials(conn,code)
    return {"sheet":card,"flags":flags,"patches":fixes,
            "checkpoint_path":decisions.current_path(conn,code),"materials":materials}
