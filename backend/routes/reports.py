import io
import os

from flask import Blueprint, g, request, send_file
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from PIL import Image as PILImage
from PIL import ImageOps
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import Image as RLImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet

import config
from core import (GPS_FLAG_LABELS, ApiError, audit, auth_required, fmt_minutes, get_settings, month_range, now,
                  ok, parse_dt, read_upload)
from db import get_db, rows
from recap import month_recap, payroll_for

bp = Blueprint("reports", __name__, url_prefix="/api")

LOGO_PTPN = os.path.join(config.FRONTEND_DIR, "img", "logo-ptpn.jpg")
LOGO_SATPAM = os.path.join(config.FRONTEND_DIR, "img", "logo-satpam.jpg")
GREEN, NAVY, GOLD = "1E8E3E", "0F2A44", "E8C61A"

REPORTS = {
    "summary": "Rekap Kehadiran Bulanan",
    "attendance": "Laporan Detail Absensi Harian",
    "late": "Laporan Keterlambatan",
    "overtime": "Laporan Lembur",
    "payroll": "Rekap Penggajian (Payroll)",
}

MONTHS_ID = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober",
             "November", "Desember"]


def _month_label(month):
    y, m = month.split("-")
    return f"{MONTHS_ID[int(m) - 1]} {y}"


def _rp(v):
    return "Rp " + f"{int(v or 0):,}".replace(",", ".")


def _hm(iso):
    return parse_dt(iso).strftime("%H:%M") if iso else "-"


def _users_scope():
    db = get_db()
    u = g.user
    uid = request.args.get("user_id", type=int)
    if u["role"] == "satpam":
        return [u]
    if u["role"] == "atasan":
        users = rows(db.execute("SELECT * FROM users WHERE (supervisor_id=? OR id=?) AND active=1 ORDER BY name",
                                (u["id"], u["id"])))
    else:
        users = rows(db.execute("SELECT * FROM users WHERE role!='admin' AND active=1 ORDER BY name"))
    if uid:
        users = [x for x in users if x["id"] == uid]
    return users


def build_report(kind, month):
    if kind not in REPORTS:
        raise ApiError("Jenis laporan tidak dikenal", 404)
    month_range(month)
    users = _users_scope()
    cols, data, money_cols, photos = [], [], set(), None
    if kind == "summary":
        cols = ["NIP", "Nama", "Jabatan", "Terjadwal", "Hadir", "Terlambat", "Cuti", "Izin", "Sakit", "Alpha",
                "Total Telat", "Jam Kerja", "Lembur Disetujui"]
        for u in users:
            s = month_recap(u, month)["summary"]
            data.append([u["nip"], u["name"], u["position"] or "-", s["scheduled_days"], s["hadir_total"],
                         s["terlambat"], s["cuti"], s["izin"], s["sakit"], s["alpha"], f"{s['late_minutes']} mnt",
                         fmt_minutes(s["work_minutes"]), fmt_minutes(s["approved_overtime_minutes"])])
    elif kind in ("attendance", "late"):
        cols = ["Tanggal", "NIP", "Nama", "Shift", "Masuk", "Pulang", "Status", "Telat", "Jam Kerja", "Lembur",
                "Metode", "Catatan"]
        entries = []
        for u in users:
            for d in month_recap(u, month)["days"]:
                a = d["attendance"] or {}
                if d["status"] in ("tidak_terdaftar", "terjadwal"):
                    continue
                if kind == "late" and not a.get("late_minutes"):
                    continue
                notes = [GPS_FLAG_LABELS.get(f, f) for f in a.get("flags", [])]
                if a.get("note"):
                    notes.append(a["note"])
                if d.get("holiday"):
                    notes.append(d["holiday"])
                entries.append(([d["date"], u["nip"], u["name"], (d["shift"] or {}).get("name", "Libur"),
                                 _hm(a.get("clock_in")), _hm(a.get("clock_out")), d["status_label"],
                                 f"{a.get('late_minutes', 0)} mnt" if a else "-",
                                 fmt_minutes(a.get("work_minutes")) if a else "-",
                                 fmt_minutes(a.get("overtime_minutes")) if a else "-",
                                 "/".join(x for x in (a.get("in_method"), a.get("out_method")) if x) or "-",
                                 "; ".join(notes)], (a.get("in_photo"), a.get("out_photo"))))
        entries.sort(key=lambda e: (e[0][0], e[0][2]))
        data = [e[0] for e in entries]
        photos = [e[1] for e in entries]
    elif kind == "overtime":
        cols = ["Tanggal", "NIP", "Nama", "Mulai", "Selesai", "Durasi", "Alasan", "Status", "Disetujui Oleh"]
        s, e = month_range(month)
        ids = [u["id"] for u in users] or [0]
        q = f"""SELECT o.*, u.nip, u.name, ap.name AS approver FROM overtime_requests o JOIN users u ON u.id=o.user_id
                LEFT JOIN users ap ON ap.id=o.approver_id WHERE o.work_date BETWEEN ? AND ?
                AND o.user_id IN ({','.join('?' * len(ids))}) AND o.status!='cancelled' ORDER BY o.work_date, u.name"""
        status_map = {"pending": "Menunggu", "approved": "Disetujui", "rejected": "Ditolak"}
        for o in rows(get_db().execute(q, [s.isoformat(), e.isoformat(), *ids])):
            data.append([o["work_date"], o["nip"], o["name"], o["start_time"], o["end_time"], fmt_minutes(o["minutes"]),
                         o["reason"], status_map.get(o["status"], o["status"]), o["approver"] or "-"])
    else:
        cols = ["NIP", "Nama", "Gaji Pokok", "Hadir", "Telat (mnt)", "Alpha", "Lembur", "Upah Lembur",
                "Potongan Telat", "Potongan Alpha", "Gaji Bersih"]
        money_cols = {2, 7, 8, 9, 10}
        for u in users:
            p = payroll_for(u, month)
            data.append([p["nip"], p["name"], p["base_salary"], p["hadir"], p["late_minutes"], p["alpha"],
                         fmt_minutes(p["overtime_minutes"]), p["overtime_pay"], p["late_deduction"],
                         p["alpha_deduction"], p["net_salary"]])
        if data:
            total = ["", "TOTAL", sum(r[2] for r in data), "", "", "", "", sum(r[7] for r in data),
                     sum(r[8] for r in data), sum(r[9] for r in data), sum(r[10] for r in data)]
            data.append(total)
    return {"title": REPORTS[kind], "month": month, "month_label": _month_label(month), "columns": cols,
            "rows": data, "money_cols": sorted(money_cols), "photos": photos}


def _thumb(rel, cache, box=(150, 190)):
    """Thumbnail JPEG (BytesIO) dari foto selfie; None jika tidak ada / tidak terbaca."""
    if not rel:
        return None
    if rel not in cache:
        cache[rel] = None
        raw = read_upload(rel)
        if raw:
            try:
                im = ImageOps.exif_transpose(PILImage.open(io.BytesIO(raw))).convert("RGB")
                im.thumbnail(box)
                out = io.BytesIO()
                im.save(out, "JPEG", quality=72)
                cache[rel] = out.getvalue()
            except Exception:
                pass
    return io.BytesIO(cache[rel]) if cache[rel] else None


@bp.get("/reports/<kind>.<fmt>")
@auth_required()
def report(kind, fmt):
    if kind == "payroll" and g.user["role"] == "satpam":
        raise ApiError("Laporan penggajian hanya untuk atasan/admin", 403)
    month = request.args.get("month") or now().strftime("%Y-%m")
    rep = build_report(kind, month)
    if fmt == "json":
        rep.pop("photos", None)
        return ok(rep)
    audit("ekspor_laporan", "reports", kind, after={"month": month, "format": fmt})
    get_db().commit()
    fname = f"{kind}_{month}"
    if fmt == "xlsx":
        return send_file(_to_excel(rep), as_attachment=True, download_name=f"{fname}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    if fmt == "pdf":
        return send_file(_to_pdf(rep), as_attachment=True, download_name=f"{fname}.pdf", mimetype="application/pdf")
    raise ApiError("Format tidak didukung", 404)


@bp.get("/payroll")
@auth_required("atasan", "admin")
def payroll_json():
    month = request.args.get("month") or now().strftime("%Y-%m")
    return ok([payroll_for(u, month) for u in _users_scope()])


def _to_excel(rep):
    s = get_settings()
    wb = Workbook()
    ws = wb.active
    ws.title = rep["title"][:30]
    ncol = max(len(rep["columns"]), 6)
    last = get_column_letter(ncol)
    for path, anchor in ((LOGO_PTPN, "A1"), (LOGO_SATPAM, f"{last}1")):
        if os.path.exists(path):
            img = XLImage(path)
            img.height, img.width = 60, 60 * img.width / img.height
            ws.add_image(img, anchor)
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 20
    ws.row_dimensions[3].height = 20
    for r, text, size, color in ((1, s.get("company_name", ""), 14, NAVY),
                                 (2, f"{rep['title']} — {s.get('unit_name', '')}", 12, GREEN),
                                 (3, f"Periode: {rep['month_label']}", 10, "555555")):
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=ncol - 1)
        c = ws.cell(row=r, column=2, value=text)
        c.font = Font(bold=r < 3, size=size, color=color)
        c.alignment = Alignment(horizontal="center", vertical="center")
    hdr_row = 5
    thin = Side(style="thin", color="C9D3DD")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for i, col in enumerate(rep["columns"], 1):
        c = ws.cell(row=hdr_row, column=i, value=col)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=NAVY)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
    money = set(rep["money_cols"])
    photos = rep.get("photos")
    cache = {}
    if photos is not None:
        base = len(rep["columns"])
        for k, title in enumerate(("Foto Masuk", "Foto Pulang")):
            c = ws.cell(row=hdr_row, column=base + 1 + k, value=title)
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor=NAVY)
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = border
            ws.column_dimensions[get_column_letter(base + 1 + k)].width = 14
    for ri, row in enumerate(rep["rows"], hdr_row + 1):
        if photos is not None:
            ws.row_dimensions[ri].height = 62
            for k, rel in enumerate(photos[ri - hdr_row - 1]):
                th = _thumb(rel, cache, (90, 110))
                if th:
                    img = XLImage(th)
                    img.width, img.height = 52, 62 if img.height >= img.width else 52 * img.height / img.width
                    ws.add_image(img, f"{get_column_letter(len(rep['columns']) + 1 + k)}{ri}")
        for ci, val in enumerate(row, 1):
            c = ws.cell(row=ri, column=ci, value=val)
            c.border = border
            if (ci - 1) in money and isinstance(val, (int, float)):
                c.number_format = '"Rp" #,##0'
            if (ri - hdr_row) % 2 == 0:
                c.fill = PatternFill("solid", fgColor="EEF7F0")
        if row and row[1] == "TOTAL":
            for ci in range(1, len(row) + 1):
                ws.cell(row=ri, column=ci).font = Font(bold=True)
                ws.cell(row=ri, column=ci).fill = PatternFill("solid", fgColor="FFF6D1")
    for i, col in enumerate(rep["columns"], 1):
        width = max([len(str(col))] + [len(str(r[i - 1])) for r in rep["rows"] if i - 1 < len(r)]) + 3
        ws.column_dimensions[get_column_letter(i)].width = min(max(width, 10), 45)
    end = hdr_row + len(rep["rows"]) + 2
    ws.cell(row=end, column=1, value=f"Dicetak: {now().strftime('%d-%m-%Y %H:%M')} {config.TZ_LABEL} oleh {g.user['name']}").font = Font(italic=True, size=9, color="777777")
    ws.freeze_panes = ws.cell(row=hdr_row + 1, column=1)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _to_pdf(rep):
    s = get_settings()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=10 * mm, bottomMargin=12 * mm, title=rep["title"])
    styles = getSampleStyleSheet()
    st_title = styles["Title"].clone("t", fontSize=15, textColor=colors.HexColor("#" + NAVY), spaceAfter=2)
    st_sub = styles["Normal"].clone("s", fontSize=11, alignment=1, textColor=colors.HexColor("#" + GREEN))
    st_small = styles["Normal"].clone("x", fontSize=7.5, leading=9)
    st_foot = styles["Normal"].clone("f", fontSize=8, textColor=colors.grey)

    def logo(p):
        return RLImage(p, width=18 * mm, height=18 * mm) if os.path.exists(p) else ""

    header = Table([[logo(LOGO_PTPN),
                     [Paragraph(s.get("company_name", ""), st_title),
                      Paragraph(f"{rep['title']} — {s.get('unit_name', '')}", st_sub),
                      Paragraph(f"Periode: {rep['month_label']}", st_sub)],
                     logo(LOGO_SATPAM)]], colWidths=[24 * mm, None, 24 * mm])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("LINEBELOW", (0, 0), (-1, 0), 2, colors.HexColor("#" + GOLD))]))
    money = set(rep["money_cols"])
    photos = rep.get("photos")
    cache = {}
    body_rows = []
    for idx, r in enumerate(rep["rows"]):
        cells = [Paragraph(_rp(v) if i in money and isinstance(v, (int, float)) else str(v), st_small)
                 for i, v in enumerate(r)]
        if photos is not None:
            for rel in photos[idx]:
                th = _thumb(rel, cache)
                cells.append(RLImage(th, width=13 * mm, height=16 * mm, kind="proportional") if th else Paragraph("-", st_small))
        body_rows.append(cells)
    columns = rep["columns"] + (["Foto Masuk", "Foto Pulang"] if photos is not None else [])
    head = [Paragraph(f"<b><font color='white'>{c}</font></b>", st_small) for c in columns]
    table = Table([head] + (body_rows or [[Paragraph("Tidak ada data", st_small)] + [""] * (len(head) - 1)]),
                  repeatRows=1)
    ts = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + NAVY)),
          ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9D3DD")),
          ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
          ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#EEF7F0")])]
    if rep["rows"] and rep["rows"][-1][1] == "TOTAL":
        ts.append(("BACKGROUND", (0, len(rep["rows"])), (-1, len(rep["rows"])), colors.HexColor("#FFF6D1")))
    table.setStyle(TableStyle(ts))
    foot = Paragraph(f"Dicetak {now().strftime('%d-%m-%Y %H:%M')} {config.TZ_LABEL} oleh {g.user['name']} — "
                     f"{config.APP_NAME}", st_foot)
    sign = Table([["", f"Mengetahui,\n\n\n\n( ____________________ )\nAdmin HR / Danru"]], colWidths=[None, 70 * mm])
    sign.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9), ("ALIGN", (1, 0), (1, 0), "CENTER")]))
    doc.build([header, Spacer(1, 6 * mm), table, Spacer(1, 6 * mm), sign, Spacer(1, 3 * mm), foot])
    buf.seek(0)
    return buf
