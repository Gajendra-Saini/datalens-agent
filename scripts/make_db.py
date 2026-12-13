"""Build the deterministic DuckDB database (TPC-H + 20 synthetic business tables)."""

from __future__ import annotations

import os
import random
from datetime import date, timedelta
from pathlib import Path

import duckdb

SEED = 42
TPCH_SCALE_FACTOR = 0.01
DEFAULT_DB_PATH = Path(os.environ.get("DATALENS_DB_PATH", "data/datalens.duckdb"))


def _create_tpch(con: duckdb.DuckDBPyConnection, ext_dir: Path) -> None:
    ext_dir.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET extension_directory = '{ext_dir.as_posix()}';")
    try:
        con.execute("LOAD tpch;")
    except duckdb.IOException:
        con.execute("INSTALL tpch; LOAD tpch;")
    con.execute(f"CALL dbgen(sf={TPCH_SCALE_FACTOR});")


def _create_synthetic_tables(con: duckdb.DuckDBPyConnection, rng: random.Random) -> None:
    cust_keys = [r[0] for r in con.execute("SELECT c_custkey FROM customer ORDER BY 1").fetchall()]
    order_rows = con.execute(
        "SELECT o_orderkey, o_custkey, o_orderdate, o_totalprice FROM orders ORDER BY 1"
    ).fetchall()
    part_keys = [r[0] for r in con.execute("SELECT p_partkey FROM part ORDER BY 1").fetchall()]
    nation_keys = [
        r[0] for r in con.execute("SELECT n_nationkey FROM nation ORDER BY 1").fetchall()
    ]
    region_keys = [
        r[0] for r in con.execute("SELECT r_regionkey FROM region ORDER BY 1").fetchall()
    ]

    base_date = date(1995, 1, 1)

    # 1. marketing_campaigns
    con.execute("""
        CREATE TABLE marketing_campaigns (
            campaign_id INTEGER PRIMARY KEY,
            name VARCHAR,
            channel VARCHAR,
            start_date DATE,
            end_date DATE,
            budget DOUBLE,
            status VARCHAR
        );
    """)
    channels = ["email", "paid_search", "social", "webinar", "partner"]
    statuses = ["completed", "active", "paused"]
    campaigns = []
    for cid in range(1, 25):
        s_date = base_date + timedelta(days=rng.randint(0, 900))
        e_date = s_date + timedelta(days=rng.randint(14, 120))
        ch = rng.choice(channels)
        campaigns.append((
            cid,
            f"Campaign_{cid:02d}_{ch}",
            ch,
            s_date,
            e_date,
            round(rng.uniform(5000, 120000), 2),
            rng.choice(statuses),
        ))
    con.executemany("INSERT INTO marketing_campaigns VALUES (?, ?, ?, ?, ?, ?, ?)", campaigns)

    # 2. campaign_touches
    con.execute("""
        CREATE TABLE campaign_touches (
            touch_id INTEGER PRIMARY KEY,
            campaign_id INTEGER,
            c_custkey INTEGER,
            touch_date DATE,
            channel VARCHAR,
            cost DOUBLE,
            converted BOOLEAN
        );
    """)
    touches = []
    for tid in range(1, 601):
        camp = rng.choice(campaigns)
        t_date = camp[3] + timedelta(days=rng.randint(0, 60))
        touches.append((
            tid,
            camp[0],
            rng.choice(cust_keys),
            t_date,
            camp[2],
            round(rng.uniform(1.5, 45.0), 2),
            rng.random() < 0.18,
        ))
    con.executemany("INSERT INTO campaign_touches VALUES (?, ?, ?, ?, ?, ?, ?)", touches)

    # 3. email_subscribers
    con.execute("""
        CREATE TABLE email_subscribers (
            subscriber_id INTEGER PRIMARY KEY,
            c_custkey INTEGER,
            email VARCHAR,
            subscribed_at DATE,
            unsubscribed_at DATE,
            segment VARCHAR
        );
    """)
    segments = ["enterprise", "smb", "mid_market", "newsletter_only"]
    subs = []
    for sid, ck in enumerate(rng.sample(cust_keys, min(120, len(cust_keys))), start=1):
        sub_d = base_date + timedelta(days=rng.randint(0, 800))
        unsub_d = sub_d + timedelta(days=rng.randint(30, 300)) if rng.random() < 0.2 else None
        subs.append((
            sid,
            ck,
            f"contact_{ck}@example-corp.com",
            sub_d,
            unsub_d,
            rng.choice(segments),
        ))
    con.executemany("INSERT INTO email_subscribers VALUES (?, ?, ?, ?, ?, ?)", subs)

    # 4. web_sessions
    con.execute("""
        CREATE TABLE web_sessions (
            session_id INTEGER PRIMARY KEY,
            c_custkey INTEGER,
            session_date DATE,
            source VARCHAR,
            medium VARCHAR,
            page_views INTEGER,
            duration_sec INTEGER,
            bounced BOOLEAN
        );
    """)
    sources = [("google", "cpc"), ("google", "organic"), ("linkedin", "social"), ("direct", "none")]
    sessions = []
    for wsid in range(1, 801):
        src, med = rng.choice(sources)
        pv = rng.randint(1, 15)
        sessions.append((
            wsid,
            rng.choice(cust_keys) if rng.random() < 0.7 else None,
            base_date + timedelta(days=rng.randint(0, 1000)),
            src,
            med,
            pv,
            rng.randint(10, 900),
            pv == 1,
        ))
    con.executemany("INSERT INTO web_sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?)", sessions)

    # 5. support_tickets
    con.execute("""
        CREATE TABLE support_tickets (
            ticket_id INTEGER PRIMARY KEY,
            c_custkey INTEGER,
            o_orderkey INTEGER,
            created_at TIMESTAMP,
            resolved_at TIMESTAMP,
            category VARCHAR,
            priority VARCHAR,
            status VARCHAR,
            csat_score INTEGER
        );
    """)
    categories = ["billing", "shipping_delay", "damaged_item", "account_access", "returns"]
    priorities = ["low", "medium", "high", "urgent"]
    t_statuses = ["closed", "resolved", "open", "pending"]
    tickets = []
    for tid in range(1, 301):
        ord_row = rng.choice(order_rows)
        created = base_date + timedelta(days=rng.randint(0, 1000))
        st = rng.choice(t_statuses)
        resolved = (
            created + timedelta(days=rng.randint(1, 10))
            if st in ("closed", "resolved")
            else None
        )
        csat = rng.randint(1, 5) if st in ("closed", "resolved") else None
        tickets.append((
            tid,
            ord_row[1],
            ord_row[0],
            created.isoformat(),
            resolved.isoformat() if resolved else None,
            rng.choice(categories),
            rng.choice(priorities),
            st,
            csat,
        ))
    con.executemany("INSERT INTO support_tickets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", tickets)

    # 6. ticket_messages
    con.execute("""
        CREATE TABLE ticket_messages (
            message_id INTEGER PRIMARY KEY,
            ticket_id INTEGER,
            sender_role VARCHAR,
            sent_at TIMESTAMP,
            word_count INTEGER,
            body VARCHAR
        );
    """)
    msgs = []
    for mid in range(1, 601):
        t = rng.choice(tickets)
        msgs.append((
            mid,
            t[0],
            rng.choice(["customer", "agent"]),
            t[3],
            rng.randint(12, 180),
            f"Ticket {t[0]} follow-up message #{mid}",
        ))
    con.executemany("INSERT INTO ticket_messages VALUES (?, ?, ?, ?, ?, ?)", msgs)

    # 7. sla_policies
    con.execute("""
        CREATE TABLE sla_policies (
            policy_id INTEGER PRIMARY KEY,
            priority VARCHAR,
            first_response_hours INTEGER,
            resolution_hours INTEGER
        );
    """)
    con.executemany(
        "INSERT INTO sla_policies VALUES (?, ?, ?, ?)",
        [
            (1, "urgent", 1, 8),
            (2, "high", 4, 24),
            (3, "medium", 12, 72),
            (4, "low", 24, 120),
        ],
    )

    # 8. support_agents
    con.execute("""
        CREATE TABLE support_agents (
            agent_id INTEGER PRIMARY KEY,
            full_name VARCHAR,
            team VARCHAR,
            hire_date DATE,
            r_regionkey INTEGER
        );
    """)
    s_agents = [
        (aid, f"Support Agent {aid}", rng.choice(["tier1", "tier2", "billing"]),
         base_date + timedelta(days=rng.randint(-500, 500)), rng.choice(region_keys))
        for aid in range(1, 21)
    ]
    con.executemany("INSERT INTO support_agents VALUES (?, ?, ?, ?, ?)", s_agents)

    # 9. employees
    con.execute("""
        CREATE TABLE employees (
            emp_id INTEGER PRIMARY KEY,
            full_name VARCHAR,
            email VARCHAR,
            department VARCHAR,
            role_title VARCHAR,
            hire_date DATE,
            salary DOUBLE,
            manager_id INTEGER,
            n_nationkey INTEGER
        );
    """)
    depts = ["Engineering", "Sales", "Marketing", "Support", "Finance", "Operations"]
    emps = []
    for eid in range(1, 61):
        dept = rng.choice(depts)
        emps.append((
            eid,
            f"Employee_{eid:03d}",
            f"emp{eid:03d}@datalens-corp.internal",
            dept,
            f"{dept} Specialist" if eid > 6 else f"VP of {dept}",
            base_date + timedelta(days=rng.randint(-1200, 600)),
            round(rng.uniform(55000, 195000), 2),
            None if eid <= 6 else rng.randint(1, 6),
            rng.choice(nation_keys),
        ))
    con.executemany("INSERT INTO employees VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", emps)

    # 10. departments
    con.execute("""
        CREATE TABLE departments (
            dept_id INTEGER PRIMARY KEY,
            dept_name VARCHAR,
            cost_center VARCHAR,
            head_emp_id INTEGER,
            annual_budget DOUBLE
        );
    """)
    con.executemany(
        "INSERT INTO departments VALUES (?, ?, ?, ?, ?)",
        [(i + 1, d, f"CC-{100 + i}", i + 1, round(rng.uniform(400000, 2500000), 2))
         for i, d in enumerate(depts)],
    )

    # 11. employee_reviews
    con.execute("""
        CREATE TABLE employee_reviews (
            review_id INTEGER PRIMARY KEY,
            emp_id INTEGER,
            review_year INTEGER,
            rating INTEGER,
            promotion_eligible BOOLEAN
        );
    """)
    revs = [
        (i, (i % 60) + 1, rng.choice([1995, 1996, 1997]), rng.randint(2, 5), rng.random() < 0.25)
        for i in range(1, 121)
    ]
    con.executemany("INSERT INTO employee_reviews VALUES (?, ?, ?, ?, ?)", revs)

    # 12. pto_requests
    con.execute("""
        CREATE TABLE pto_requests (
            pto_id INTEGER PRIMARY KEY,
            emp_id INTEGER,
            start_date DATE,
            days_taken INTEGER,
            leave_type VARCHAR,
            approved BOOLEAN
        );
    """)
    ptos = [
        (
            i,
            rng.randint(1, 60),
            base_date + timedelta(days=rng.randint(0, 900)),
            rng.randint(1, 10),
            rng.choice(["vacation", "sick", "personal"]),
            rng.random() < 0.9,
        )
        for i in range(1, 151)
    ]
    con.executemany("INSERT INTO pto_requests VALUES (?, ?, ?, ?, ?, ?)", ptos)

    # 13. product_reviews
    con.execute("""
        CREATE TABLE product_reviews (
            review_id INTEGER PRIMARY KEY,
            p_partkey INTEGER,
            c_custkey INTEGER,
            rating INTEGER,
            review_date DATE,
            verified_purchase BOOLEAN,
            review_text VARCHAR
        );
    """)
    previews = [
        (
            i,
            rng.choice(part_keys),
            rng.choice(cust_keys),
            rng.randint(1, 5),
            base_date + timedelta(days=rng.randint(0, 1000)),
            rng.random() < 0.8,
            f"Product review #{i}",
        )
        for i in range(1, 401)
    ]
    con.executemany("INSERT INTO product_reviews VALUES (?, ?, ?, ?, ?, ?, ?)", previews)

    # 14. warehouses
    con.execute("""
        CREATE TABLE warehouses (
            warehouse_id INTEGER PRIMARY KEY,
            name VARCHAR,
            n_nationkey INTEGER,
            capacity_units INTEGER,
            monthly_rent DOUBLE
        );
    """)
    whs = [
        (wid, f"Warehouse_{wid}", rng.choice(nation_keys), rng.randint(5000, 50000),
         round(rng.uniform(4000, 25000), 2))
        for wid in range(1, 11)
    ]
    con.executemany("INSERT INTO warehouses VALUES (?, ?, ?, ?, ?)", whs)

    # 15. warehouse_inventory
    con.execute("""
        CREATE TABLE warehouse_inventory (
            warehouse_id INTEGER,
            p_partkey INTEGER,
            qty_on_hand INTEGER,
            reorder_point INTEGER,
            last_restocked DATE,
            PRIMARY KEY (warehouse_id, p_partkey)
        );
    """)
    inv_pairs = set()
    inv_rows = []
    for _ in range(350):
        wid = rng.randint(1, 10)
        pk = rng.choice(part_keys)
        if (wid, pk) not in inv_pairs:
            inv_pairs.add((wid, pk))
            inv_rows.append((
                wid,
                pk,
                rng.randint(0, 500),
                rng.randint(20, 80),
                base_date + timedelta(days=rng.randint(0, 1000)),
            ))
    con.executemany("INSERT INTO warehouse_inventory VALUES (?, ?, ?, ?, ?)", inv_rows)

    # 16. shipments
    con.execute("""
        CREATE TABLE shipments (
            shipment_id INTEGER PRIMARY KEY,
            o_orderkey INTEGER,
            warehouse_id INTEGER,
            carrier VARCHAR,
            shipped_date DATE,
            delivered_date DATE,
            shipping_cost DOUBLE,
            status VARCHAR
        );
    """)
    carriers = ["FedEx", "UPS", "DHL", "Maersk"]
    ships = []
    for sid, ord_row in enumerate(rng.sample(order_rows, min(400, len(order_rows))), start=1):
        s_date = ord_row[2] + timedelta(days=rng.randint(1, 14))
        d_date = s_date + timedelta(days=rng.randint(2, 12))
        ships.append((
            sid,
            ord_row[0],
            rng.randint(1, 10),
            rng.choice(carriers),
            s_date,
            d_date,
            round(rng.uniform(12.0, 250.0), 2),
            rng.choice(["delivered", "in_transit", "delayed"]),
        ))
    con.executemany("INSERT INTO shipments VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ships)

    # 17. invoices
    con.execute("""
        CREATE TABLE invoices (
            invoice_id INTEGER PRIMARY KEY,
            o_orderkey INTEGER,
            issued_date DATE,
            due_date DATE,
            paid_date DATE,
            amount_due DOUBLE,
            status VARCHAR
        );
    """)
    invs = []
    for iid, ord_row in enumerate(rng.sample(order_rows, min(500, len(order_rows))), start=1):
        iss = ord_row[2]
        due = iss + timedelta(days=30)
        st = rng.choice(["paid", "paid", "paid", "overdue", "pending"])
        paid = iss + timedelta(days=rng.randint(5, 45)) if st == "paid" else None
        invs.append((iid, ord_row[0], iss, due, paid, float(ord_row[3]), st))
    con.executemany("INSERT INTO invoices VALUES (?, ?, ?, ?, ?, ?, ?)", invs)

    # 18. refunds
    con.execute("""
        CREATE TABLE refunds (
            refund_id INTEGER PRIMARY KEY,
            o_orderkey INTEGER,
            c_custkey INTEGER,
            refund_date DATE,
            amount DOUBLE,
            reason VARCHAR
        );
    """)
    reasons = ["defective", "late_delivery", "wrong_item", "customer_changed_mind"]
    refs = []
    for rid, ord_row in enumerate(rng.sample(order_rows, min(120, len(order_rows))), start=1):
        refs.append((
            rid,
            ord_row[0],
            ord_row[1],
            ord_row[2] + timedelta(days=rng.randint(5, 40)),
            round(float(ord_row[3]) * rng.uniform(0.1, 1.0), 2),
            rng.choice(reasons),
        ))
    con.executemany("INSERT INTO refunds VALUES (?, ?, ?, ?, ?, ?)", refs)

    # 19. subscription_plans
    con.execute("""
        CREATE TABLE subscription_plans (
            plan_id INTEGER PRIMARY KEY,
            plan_name VARCHAR,
            monthly_price DOUBLE,
            annual_price DOUBLE,
            max_seats INTEGER
        );
    """)
    con.executemany(
        "INSERT INTO subscription_plans VALUES (?, ?, ?, ?, ?)",
        [
            (1, "Starter", 49.0, 490.0, 5),
            (2, "Growth", 199.0, 1990.0, 25),
            (3, "Enterprise", 799.0, 7990.0, 250),
        ],
    )

    # 20. customer_subscriptions
    con.execute("""
        CREATE TABLE customer_subscriptions (
            sub_id INTEGER PRIMARY KEY,
            c_custkey INTEGER,
            plan_id INTEGER,
            start_date DATE,
            end_date DATE,
            status VARCHAR,
            seats INTEGER
        );
    """)
    c_subs = []
    for sub_id, ck in enumerate(rng.sample(cust_keys, min(150, len(cust_keys))), start=1):
        pid = rng.choice([1, 2, 3])
        s_date = base_date + timedelta(days=rng.randint(0, 700))
        st = rng.choice(["active", "active", "cancelled", "past_due"])
        e_date = s_date + timedelta(days=rng.randint(60, 400)) if st == "cancelled" else None
        c_subs.append((sub_id, ck, pid, s_date, e_date, st, rng.randint(1, 50)))
    con.executemany("INSERT INTO customer_subscriptions VALUES (?, ?, ?, ?, ?, ?, ?)", c_subs)


def build_database(db_path: Path = DEFAULT_DB_PATH) -> Path:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    con = duckdb.connect(str(db_path))
    try:
        _create_tpch(con, db_path.parent / ".duckdb_extensions")
        _create_synthetic_tables(con, random.Random(SEED))
    finally:
        con.close()
    return db_path


if __name__ == "__main__":
    out = build_database()
    con = duckdb.connect(str(out), read_only=True)
    tables = [r[0] for r in con.execute("SHOW TABLES").fetchall()]
    print(f"Built {out} with {len(tables)} tables: {', '.join(tables)}")
    con.close()
