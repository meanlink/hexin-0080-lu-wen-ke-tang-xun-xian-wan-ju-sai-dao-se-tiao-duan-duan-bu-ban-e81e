from core.errors import DomainError


def edition(conn,code):
    row=conn.execute("SELECT * FROM track_editions WHERE code=%s",(code,)).fetchone()
    if row is None:
        raise DomainError(404,"Toy track artwork edition not found")
    return row


def tiles(conn,code):
    return conn.execute("SELECT * FROM track_strokes WHERE edition=%s ORDER BY tile",(code,)).fetchall()
