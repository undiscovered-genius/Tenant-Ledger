from .auth import create_key
from .db import connect, init_db

USERS = [
    ("northbridge", "nb-advisor", "writer"),
    ("northbridge", "nb-support", "support"),
    ("harbor", "hb-advisor", "writer"),
]


def main() -> None:
    init_db()
    conn = connect()
    for firm_id, actor, role in USERS:
        print(f"{actor} ({role}): {create_key(conn, firm_id, actor, role)}")
    conn.close()


if __name__ == "__main__":
    main()
