import json

from core import (approved_leave_on, daterange, get_shift, is_holiday, month_range, now, parse_date, parse_dt,
                  shift_for, shift_window, setting_int)
from db import get_db, one, rows

STATUS_LABELS = {
    "hadir": "Hadir",
    "terlambat": "Terlambat",
    "cuti": "Cuti",
    "izin": "Izin",
    "sakit": "Sakit",
    "libur": "Libur",
    "alpha": "Tanpa Keterangan",
    "belum_absen": "Belum Absen",
    "terjadwal": "Terjadwal",
    "tidak_terdaftar": "-",
}


def attendance_on(user_id, d):
    a = one(get_db().execute("SELECT * FROM attendance WHERE user_id=? AND work_date=?", (user_id, d.isoformat())))
    if a:
        a["flags"] = json.loads(a["flags"] or "[]")
    return a


def day_status(user, d, att=None, shift=None, today=None):
    today = today or now().date()
    created = parse_dt(user["created_at"]).date()
    if att is None:
        att = attendance_on(user["id"], d)
    if att and att.get("clock_in"):
        return att["status"]
    if d < created:
        return "tidak_terdaftar"
    leave = approved_leave_on(user["id"], d)
    if leave:
        return leave["type"]
    if shift is None:
        shift = shift_for(user, d)
    if not shift:
        return "libur"
    if d > today:
        return "terjadwal"
    _, end = shift_window(d, shift)
    if now() < end:
        return "belum_absen"
    return "alpha"


def month_recap(user, month):
    start, end = month_range(month)
    db = get_db()
    atts = {a["work_date"]: a for a in rows(db.execute(
        "SELECT * FROM attendance WHERE user_id=? AND work_date BETWEEN ? AND ? ORDER BY work_date",
        (user["id"], start.isoformat(), end.isoformat())))}
    today = now().date()
    days = []
    summary = {k: 0 for k in ("hadir", "terlambat", "cuti", "izin", "sakit", "libur", "alpha")}
    summary.update(late_minutes=0, work_minutes=0, overtime_minutes=0, early_leave_minutes=0, scheduled_days=0)
    for d in daterange(start, end):
        a = atts.get(d.isoformat())
        if a:
            a["flags"] = json.loads(a["flags"] or "[]")
        sh = get_shift(a["shift_id"]) if a and a.get("shift_id") else shift_for(user, d)
        st = day_status(user, d, att=a or {}, shift=sh, today=today)
        hol = is_holiday(d)
        days.append({
            "date": d.isoformat(), "weekday": d.weekday(), "status": st, "status_label": STATUS_LABELS.get(st, st),
            "shift": sh, "attendance": a, "holiday": hol[0] if hol else None,
        })
        if st in summary:
            summary[st] += 1
        if sh and st not in ("tidak_terdaftar", "terjadwal"):
            summary["scheduled_days"] += 1
        if a:
            summary["late_minutes"] += a["late_minutes"]
            summary["work_minutes"] += a["work_minutes"]
            summary["overtime_minutes"] += a["overtime_minutes"]
            summary["early_leave_minutes"] += a["early_leave_minutes"]
    summary["hadir_total"] = summary["hadir"] + summary["terlambat"]
    summary["approved_overtime_minutes"] = db.execute(
        "SELECT COALESCE(SUM(minutes),0) FROM overtime_requests WHERE user_id=? AND status='approved' AND work_date BETWEEN ? AND ?",
        (user["id"], start.isoformat(), end.isoformat())).fetchone()[0]
    return {"month": month, "days": days, "summary": summary}


def leave_balance(user, year=None):
    year = year or now().year
    used = get_db().execute(
        """SELECT COALESCE(SUM(days),0) FROM leave_requests WHERE user_id=? AND type='cuti'
           AND status='approved' AND substr(start_date,1,4)=?""", (user["id"], str(year))).fetchone()[0]
    pending = get_db().execute(
        """SELECT COALESCE(SUM(days),0) FROM leave_requests WHERE user_id=? AND type='cuti'
           AND status='pending' AND substr(start_date,1,4)=?""", (user["id"], str(year))).fetchone()[0]
    return {"year": year, "quota": user["leave_quota"], "used": used, "pending": pending,
            "remaining": user["leave_quota"] - used}


# ---------------------------------------------------------------- payroll
def overtime_pay(minutes, hourly, holiday):
    """Perhitungan upah lembur sesuai Kepmenakertrans No. 102/2004 (pola 5 hari kerja)."""
    hours = minutes / 60
    if hours <= 0:
        return 0
    if not holiday:
        first = min(hours, 1)
        rest = max(0, hours - 1)
        return first * 1.5 * hourly + rest * 2 * hourly
    h8 = min(hours, 8)
    h9 = min(max(hours - 8, 0), 1)
    h10 = max(hours - 9, 0)
    return h8 * 2 * hourly + h9 * 3 * hourly + h10 * 4 * hourly


def payroll_for(user, month):
    rec = month_recap(user, month)
    s = rec["summary"]
    base = user["base_salary"] or 0
    hourly = base / 173 if base else 0
    start, end = month_range(month)
    ots = rows(get_db().execute(
        "SELECT * FROM overtime_requests WHERE user_id=? AND status='approved' AND work_date BETWEEN ? AND ?",
        (user["id"], start.isoformat(), end.isoformat())))
    ot_pay = 0
    for o in ots:
        d = parse_date(o["work_date"])
        off_day = bool(is_holiday(d)) or shift_for(user, d) is None
        ot_pay += overtime_pay(o["minutes"], hourly, off_day)
    late_rate = setting_int("late_deduction_per_minute", 1000)
    wd = max(setting_int("work_days_per_month", 26), 1)
    late_ded = s["late_minutes"] * late_rate
    alpha_ded = round(s["alpha"] * base / wd)
    net = base + round(ot_pay) - late_ded - alpha_ded
    return {
        "user_id": user["id"], "nip": user["nip"], "name": user["name"], "position": user["position"],
        "month": month, "base_salary": base, "hourly_rate": round(hourly),
        "hadir": s["hadir_total"], "terlambat": s["terlambat"], "alpha": s["alpha"],
        "cuti": s["cuti"], "izin": s["izin"], "sakit": s["sakit"],
        "late_minutes": s["late_minutes"], "overtime_minutes": sum(o["minutes"] for o in ots),
        "overtime_pay": round(ot_pay), "late_deduction": late_ded, "alpha_deduction": alpha_ded,
        "net_salary": max(0, net),
    }
