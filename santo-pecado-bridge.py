# Santo Pecado 17-29 — puente local de impresora Windows
# Requiere Windows + Python 3 + pywin32. Solo escucha en 127.0.0.1.

import json
import os
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import win32print

HOST = "127.0.0.1"
PORT = 17829
BASE = Path(__file__).resolve().parent
CONFIG_FILE = BASE / "bridge-config.json"
STATE_DIR = Path(os.environ.get("LOCALAPPDATA", str(BASE))) / "SantoPecadoBridge"
STATE_FILE = STATE_DIR / "drawer_jobs.json"
DEFAULT_CONFIG = {
    "allowed_origin": "https://joenvero32-arch.github.io",
    "printer_name": "",
    "drawer_pin": 0,
    "pulse_on": 25,
    "pulse_off": 250
}


def config():
    if not CONFIG_FILE.exists():
        CONFIG_FILE.write_text(json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8")
    data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    merged = dict(DEFAULT_CONFIG)
    merged.update(data if isinstance(data, dict) else {})
    return merged


def printer_name(cfg):
    name = str(cfg.get("printer_name") or "").strip()
    if name:
        return name
    return win32print.GetDefaultPrinter()


def load_jobs():
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def save_jobs(jobs):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix="drawer-", suffix=".json", dir=str(STATE_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(jobs, handle, ensure_ascii=False, indent=2)
        os.replace(temp_path, STATE_FILE)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def send_drawer_pulse(order_no, cfg):
    pin = int(cfg.get("drawer_pin", 0))
    if pin not in (0, 1):
        raise ValueError("drawer_pin debe ser 0 (pin 2) o 1 (pin 5)")
    on_time = max(1, min(255, int(cfg.get("pulse_on", 25))))
    off_time = max(1, min(255, int(cfg.get("pulse_off", 250))))
    command = bytes((0x1B, 0x70, pin, on_time, off_time))
    target = printer_name(cfg)
    handle = win32print.OpenPrinter(target)
    try:
        doc = ("Santo Pecado - Cajon " + order_no, None, "RAW")
        job_id = win32print.StartDocPrinter(handle, 1, doc)
        try:
            win32print.StartPagePrinter(handle)
            try:
                written = win32print.WritePrinter(handle, command)
                if written != len(command):
                    raise RuntimeError("La impresora no aceptó el comando completo")
            finally:
                win32print.EndPagePrinter(handle)
        finally:
            win32print.EndDocPrinter(handle)
    finally:
        win32print.ClosePrinter(handle)
    return target


class Handler(BaseHTTPRequestHandler):
    server_version = "SantoPecadoBridge/1.0"

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        origin = self.headers.get("Origin", "")
        cfg = config()
        if origin == cfg.get("allowed_origin"):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        origin = self.headers.get("Origin", "")
        cfg = config()
        if origin != cfg.get("allowed_origin"):
            self.send_json(403, {"ok": False, "error": "Origen no autorizado"})
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()

    def do_GET(self):
        if self.path != "/health":
            self.send_json(404, {"ok": False, "error": "Ruta no encontrada"})
            return
        try:
            cfg = config()
            target = printer_name(cfg)
            self.send_json(200, {"ok": True, "printer": target, "service": "Santo Pecado Bridge"})
        except Exception as exc:
            self.send_json(500, {"ok": False, "error": str(exc)})

    def do_POST(self):
        if self.path != "/drawer/open":
            self.send_json(404, {"ok": False, "error": "Ruta no encontrada"})
            return
        origin = self.headers.get("Origin", "")
        cfg = config()
        if origin != cfg.get("allowed_origin"):
            self.send_json(403, {"ok": False, "error": "Origen no autorizado"})
            return
        if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            self.send_json(415, {"ok": False, "error": "Se requiere application/json"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 2 or length > 4096:
                raise ValueError("Solicitud vacía o demasiado grande")
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            order_no = str(payload.get("orderNo") or "").strip()
            if not order_no or len(order_no) > 80:
                raise ValueError("Número de pedido inválido")
            jobs = load_jobs()
            if jobs.get(order_no) == "sent":
                self.send_json(200, {"ok": True, "already": True, "message": "Orden ya enviada"})
                return
            target = send_drawer_pulse(order_no, cfg)
            jobs[order_no] = "sent"
            save_jobs(jobs)
            self.send_json(200, {"ok": True, "printer": target, "orderNo": order_no})
        except Exception as exc:
            self.send_json(500, {"ok": False, "error": str(exc)})

    def log_message(self, fmt, *args):
        print("[SantoPecadoBridge] " + (fmt % args))


if __name__ == "__main__":
    print("Santo Pecado Bridge iniciado en http://127.0.0.1:%d" % PORT)
    print("Mantén esta ventana abierta mientras uses el POS.")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
