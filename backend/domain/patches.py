from core.errors import DomainError
from domain import decisions,layout,sheets


def attach(conn,code,body,actor):
    card=sheets.find(conn,code,lock=True)
    if card["state"]!="mending" or actor!=card["author"]:
        raise DomainError(409,"Only the print owner may mend a disconnected sheet")
    fault=conn.execute("SELECT broken FROM print_detections WHERE sheet=%s AND tile=%s",(code,body.tile)).fetchone()
    if not fault or not fault["broken"]:
        raise DomainError(409,"Only a diagnosed broken tile can receive a reconstructed stripe")
    drawing={cell["tile"]:cell for cell in layout.tiles(conn,card["edition"])}[body.tile]
    if (body.entry_node,body.exit_node)!=(drawing["entry_node"],drawing["exit_node"]) or body.longest_gap>0.8:
        raise DomainError(409,"Reconstructed strip must join the exact tile endpoints and leave at most 0.8 mm")
    row=conn.execute(
        "INSERT INTO print_patches(sheet,tile,patch_ref,longest_gap,entry_node,exit_node,placed_by) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (code,body.tile,body.patch_ref,body.longest_gap,body.entry_node,body.exit_node,actor),
    ).fetchone()
    route=decisions.current_path(conn,code)
    if route:
        conn.execute("UPDATE track_sheets SET state='ready' WHERE code=%s",(code,))
    return {**row,"checkpoint_path":route}
