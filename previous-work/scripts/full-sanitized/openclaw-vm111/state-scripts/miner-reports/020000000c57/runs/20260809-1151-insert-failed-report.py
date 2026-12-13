import json
import sqlite3

db_path = "redacted-location/176f10709a7b9b41"
report_path = "redacted-location/43be26a136578617"

with open(report_path, "r", encoding="utf-8") as handle:
    report_text = handle.read()

values = (
    "2026-08-09T11:51:00-05:00",
    "02:00:00:00:AF:0F",
    "020000000c57",
    "192.0.2.67",
    "Antminer S21 188T",
    "VNish 1.2.7",
    "020000000c57",
    report_path,
    "TEST_PRINTER",
    None,
    "FAIL - red chip marker on chain 2; MCP pause returned success:false but VNish readback stopped at 0 W",
    192.04,
    104,
    0,
    "PCB 42-54 C; chip 56-84 C",
    "7000, 7000, 7000, 7000 RPM",
    report_text,
)

with sqlite3.connect(db_path) as db:
    row = db.execute(
        "SELECT id, mac_key, report_path, status_summary, hashrate_ths, print_job_id FROM miner_reports WHERE report_path = ?",
        (report_path,),
    ).fetchone()
    if row is None:
        cursor = db.execute(
            """INSERT INTO miner_reports (
                created_at, mac, mac_key, ip, model, firmware, worker_suffix,
                report_path, printer, print_job_id, status_summary, hashrate_ths,
                accepted, rejected, temps_c, fans_rpm, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            values,
        )
        db.commit()
        row = db.execute(
            "SELECT id, mac_key, report_path, status_summary, hashrate_ths, print_job_id FROM miner_reports WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()

print(json.dumps({"row": row}))
