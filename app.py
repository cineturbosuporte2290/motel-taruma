import os
import secrets
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = "/tmp/motel_taruma.db" if os.getenv("VERCEL") else str(BASE_DIR / "motel_taruma.db")

app = FastAPI(title="Motel Tarumã — Sistema de Reservas & Copa 24h")
app.mount("/images", StaticFiles(directory=str(BASE_DIR / "images")), name="images")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = get_conn()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS suite_availability (
                suite_key TEXT PRIMARY KEY,
                suite_name TEXT NOT NULL,
                total_units INTEGER NOT NULL,
                available_units INTEGER NOT NULL,
                status_label TEXT NOT NULL DEFAULT 'Disponível Agora'
            );
            CREATE TABLE IF NOT EXISTS coupons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL,
                discount_label TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reservations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL,
                suite_key TEXT NOT NULL,
                suite_name TEXT NOT NULL,
                modality TEXT NOT NULL,
                arrival_time TEXT NOT NULL,
                guest_ref TEXT NOT NULL,
                guest_phone TEXT NOT NULL,
                notes TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Aguardando',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS copa_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                suite_number TEXT NOT NULL,
                items_summary TEXT NOT NULL,
                total_brl TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Novo',
                created_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('whatsapp_number', '5551981891345')"
        )
        defaults = [
            ("master", "Suíte Máster", 3, 2),
            ("suite", "Suíte", 4, 3),
            ("luxo", "Apartamento Luxo", 17, 11),
        ]
        try:
            conn.execute("ALTER TABLE suite_availability ADD COLUMN status_label TEXT NOT NULL DEFAULT 'Disponível Agora'")
        except sqlite3.OperationalError:
            pass
        for k, name, tot, avail in defaults:
            conn.execute(
                """
                INSERT OR IGNORE INTO suite_availability (suite_key, suite_name, total_units, available_units, status_label)
                VALUES (?, ?, ?, ?, 'Disponível Agora')
                """,
                (k, name, tot, avail),
            )
        conn.commit()
    finally:
        conn.close()


init_db()


class ReservePayload(BaseModel):
    suite_key: str
    modality: str
    arrival_time: str
    guest_ref: str
    guest_phone: str
    notes: Optional[str] = ""


class OrderPayload(BaseModel):
    suite_number: str
    items_summary: str
    total_brl: str


class StatusPayload(BaseModel):
    status: str


class AvailabilityPayload(BaseModel):
    suite_key: str
    available_units: Optional[int] = None
    status_label: Optional[str] = None


class SettingsPayload(BaseModel):
    whatsapp_number: str


@app.get("/")
def serve_home() -> FileResponse:
    return FileResponse(BASE_DIR / "index.html")


@app.get("/admin")
def serve_admin() -> FileResponse:
    return FileResponse(BASE_DIR / "admin.html")


@app.get("/api/state")
def get_public_state() -> JSONResponse:
    conn = get_conn()
    try:
        wa_row = conn.execute("SELECT value FROM settings WHERE key = 'whatsapp_number'").fetchone()
        suites = [
            dict(r)
            for r in conn.execute("SELECT suite_key, suite_name, total_units, available_units, status_label FROM suite_availability").fetchall()
        ]
        coupons_count = conn.execute("SELECT COUNT(*) FROM coupons").fetchone()[0]
        return JSONResponse(
            {
                "whatsapp_number": wa_row["value"] if wa_row else "5551981891345",
                "suites": suites,
                "coupons_count": coupons_count,
            }
        )
    finally:
        conn.close()


@app.post("/api/reserve")
def create_reservation(payload: ReservePayload) -> JSONResponse:
    suite_names = {
        "master": "Suíte Máster",
        "suite": "Suíte",
        "luxo": "Apartamento Luxo",
    }
    suite_name = suite_names.get(payload.suite_key, "Suíte")
    code = f"TAR-{secrets.token_hex(2).upper()}"
    now_str = datetime.now().strftime("%d/%m %H:%M")
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO reservations (code, suite_key, suite_name, modality, arrival_time, guest_ref, guest_phone, notes, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Aguardando', ?)
            """,
            (
                code,
                payload.suite_key,
                suite_name,
                payload.modality.strip(),
                payload.arrival_time.strip(),
                payload.guest_ref.strip(),
                payload.guest_phone.strip(),
                (payload.notes or "").strip(),
                now_str,
            ),
        )
        conn.commit()
        wa_row = conn.execute("SELECT value FROM settings WHERE key = 'whatsapp_number'").fetchone()
        wa_num = wa_row["value"] if wa_row else "5551981891345"
        return JSONResponse(
            {
                "ok": True,
                "code": code,
                "suite_name": suite_name,
                "whatsapp_number": wa_num,
            }
        )
    finally:
        conn.close()


@app.post("/api/order")
def create_copa_order(payload: OrderPayload) -> JSONResponse:
    now_str = datetime.now().strftime("%d/%m %H:%M")
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO copa_orders (suite_number, items_summary, total_brl, status, created_at)
            VALUES (?, ?, ?, 'Novo', ?)
            """,
            (payload.suite_number.strip(), payload.items_summary.strip(), payload.total_brl.strip(), now_str),
        )
        conn.commit()
        return JSONResponse({"ok": True})
    finally:
        conn.close()


@app.post("/api/coupon")
def generate_flash_coupon() -> JSONResponse:
    code = f"TARUMA20-{secrets.token_hex(2).upper()}"
    now_str = datetime.now().strftime("%d/%m %H:%M")
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO coupons (code, discount_label, created_at) VALUES (?, 'R$ 20 OFF (Site Oficial)', ?)",
            (code, now_str),
        )
        conn.commit()
        wa_row = conn.execute("SELECT value FROM settings WHERE key = 'whatsapp_number'").fetchone()
        return JSONResponse({"ok": True, "code": code, "whatsapp_number": wa_row["value"] if wa_row else "5551981891345"})
    finally:
        conn.close()


@app.get("/api/admin/dashboard")
def admin_dashboard() -> JSONResponse:
    conn = get_conn()
    try:
        wa_row = conn.execute("SELECT value FROM settings WHERE key = 'whatsapp_number'").fetchone()
        suites = [
            dict(r)
            for r in conn.execute("SELECT suite_key, suite_name, total_units, available_units, status_label FROM suite_availability").fetchall()
        ]
        reservations = [
            dict(r)
            for r in conn.execute("SELECT * FROM reservations ORDER BY id DESC LIMIT 50").fetchall()
        ]
        orders = [
            dict(r)
            for r in conn.execute("SELECT * FROM copa_orders ORDER BY id DESC LIMIT 50").fetchall()
        ]
        coupons = [
            dict(r)
            for r in conn.execute("SELECT * FROM coupons ORDER BY id DESC LIMIT 20").fetchall()
        ]
        return JSONResponse(
            {
                "whatsapp_number": wa_row["value"] if wa_row else "5551981891345",
                "suites": suites,
                "reservations": reservations,
                "orders": orders,
                "coupons": coupons,
            }
        )
    finally:
        conn.close()


@app.post("/api/admin/reservation/{res_id}/status")
def update_reservation_status(res_id: int, payload: StatusPayload) -> JSONResponse:
    conn = get_conn()
    try:
        cur = conn.execute("UPDATE reservations SET status = ? WHERE id = ?", (payload.status, res_id))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Reserva não encontrada")
        return JSONResponse({"ok": True})
    finally:
        conn.close()


@app.post("/api/admin/order/{order_id}/status")
def update_order_status(order_id: int, payload: StatusPayload) -> JSONResponse:
    conn = get_conn()
    try:
        cur = conn.execute("UPDATE copa_orders SET status = ? WHERE id = ?", (payload.status, order_id))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Pedido não encontrado")
        return JSONResponse({"ok": True})
    finally:
        conn.close()


@app.post("/api/admin/availability")
def update_availability(payload: AvailabilityPayload) -> JSONResponse:
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT total_units, available_units, status_label FROM suite_availability WHERE suite_key = ?", (payload.suite_key,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Suíte não encontrada")
        clamped = row["available_units"]
        if payload.available_units is not None:
            clamped = max(0, min(row["total_units"], payload.available_units))
        status_label = payload.status_label if payload.status_label is not None else row["status_label"]
        conn.execute(
            "UPDATE suite_availability SET available_units = ?, status_label = ? WHERE suite_key = ?",
            (clamped, status_label, payload.suite_key),
        )
        conn.commit()
        return JSONResponse({"ok": True, "available_units": clamped, "status_label": status_label})
    finally:
        conn.close()


@app.post("/api/admin/settings")
def update_settings(payload: SettingsPayload) -> JSONResponse:
    digits = "".join(ch for ch in payload.whatsapp_number if ch.isdigit())
    if len(digits) < 10:
        raise HTTPException(status_code=400, detail="Número de WhatsApp inválido")
    if not digits.startswith("55"):
        digits = "55" + digits
    conn = get_conn()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES ('whatsapp_number', ?)",
            (digits,),
        )
        conn.commit()
        return JSONResponse({"ok": True, "whatsapp_number": digits})
    finally:
        conn.close()
