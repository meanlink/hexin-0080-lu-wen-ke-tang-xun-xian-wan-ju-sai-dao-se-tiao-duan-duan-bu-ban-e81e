from core.errors import DomainError
from domain import layout,sheets


def add(conn,code,entry,actor):
    sheet=sheets.find(conn,code,lock=True)
    if sheet["state"]!="collecting" or sheet["author"]!=actor:
        raise DomainError(409,"Only the print owner can add samples before inspection")
    if entry.tile not in {tile["tile"] for tile in layout.tiles(conn,sheet["edition"])}:
        raise DomainError(409,"This tile belongs to another track edition")
    return conn.execute(
        "INSERT INTO print_samples(sheet,edition,tile,longest_gap,light_fraction,contrast,edge_hops) "
        "VALUES (%(sheet)s,%(edition)s,%(tile)s,%(longest_gap)s,%(light_fraction)s,%(contrast)s,%(edge_hops)s) RETURNING *",
        {"sheet":code,"edition":sheet["edition"],**entry.model_dump()},
    ).fetchone()
