from core.errors import DomainError
from domain.decisions import score


def run(conn,kind,payload):
    if kind!="line-gap-fit":
        raise DomainError(400,"Unsupported mock track task")
    return score(conn,payload["sheet"])
