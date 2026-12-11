from core.errors import DomainError
from core.jobs import enqueue
from domain import layout


def find(conn,code,*,lock=False):
    q="SELECT * FROM track_sheets WHERE code=%s"+(" FOR UPDATE" if lock else "")
    row=conn.execute(q,(code,)).fetchone()
    if row is None:
        raise DomainError(404,"Printed toy track sheet not found")
    return row


def create(conn,entry,actor):
    layout.edition(conn,entry.edition)
    row=conn.execute(
        "INSERT INTO track_sheets(code,edition,author) VALUES (%s,%s,%s) RETURNING *",(entry.code,entry.edition,actor),
    ).fetchone()
    if getattr(entry,"class_code",None):
        from domain import school
        school.link_sheet(conn,entry,actor)
        row=conn.execute("SELECT * FROM track_sheets WHERE code=%s",(entry.code,)).fetchone()
    return row


def queue(conn,code,actor):
    row=find(conn,code,lock=True)
    if row["state"]!="collecting" or row["author"]!=actor:
        raise DomainError(409,"Printing owner can submit only a collecting sheet")
    scanned=conn.execute("SELECT count(*) AS total FROM print_samples WHERE sheet=%s",(code,)).fetchone()["total"]
    if scanned!=len(layout.tiles(conn,row["edition"])):
        raise DomainError(409,"Every printed tile must have an edge sample")
    job=enqueue(conn,"line-gap-fit",{"sheet":code})
    conn.execute("UPDATE track_sheets SET state='queued',job_id=%s WHERE code=%s",(job["id"],code))
    return job
