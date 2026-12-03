from __future__ import annotations

import ctypes
import json
import math
import re
import socket
import sqlite3
import subprocess
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from statistics import mean, pstdev
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "history.sqlite3"
HOST = "127.0.0.1"
PORT = 8765
PING_COUNT = 4
PING_TIMEOUT_MS = 1200


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def run_powershell(command: str, timeout: int = 5):
    try:
        utf8_command = "[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding; " + command
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", utf8_command],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        if result.returncode == 0 and result.stdout.strip():
            output = result.stdout.strip()
            try:
                return json.loads(output)
            except json.JSONDecodeError:
                return output
    except Exception:
        pass
    return None


def get_wifi_telemetry() -> list[dict]:
    """Read connected Wi-Fi signal quality through the Windows Native WLAN API."""
    if __import__("sys").platform != "win32":
        return []
    try:
        wlan = ctypes.WinDLL("wlanapi.dll")

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8),
            ]

        class WLAN_INTERFACE_INFO(ctypes.Structure):
            _fields_ = [
                ("InterfaceGuid", GUID),
                ("strInterfaceDescription", ctypes.c_wchar * 256),
                ("isState", ctypes.c_int),
            ]

        class WLAN_INTERFACE_INFO_LIST_HEAD(ctypes.Structure):
            _fields_ = [("dwNumberOfItems", ctypes.c_uint32), ("dwIndex", ctypes.c_uint32)]

        class DOT11_SSID(ctypes.Structure):
            _fields_ = [("uSSIDLength", ctypes.c_uint32), ("ucSSID", ctypes.c_ubyte * 32)]

        class WLAN_ASSOCIATION_ATTRIBUTES(ctypes.Structure):
            _fields_ = [
                ("dot11Ssid", DOT11_SSID), ("dot11BssType", ctypes.c_int),
                ("dot11Bssid", ctypes.c_ubyte * 6), ("dot11PhyType", ctypes.c_int),
                ("uDot11PhyIndex", ctypes.c_uint32), ("wlanSignalQuality", ctypes.c_uint32),
                ("ulRxRate", ctypes.c_uint32), ("ulTxRate", ctypes.c_uint32),
            ]

        class WLAN_SECURITY_ATTRIBUTES(ctypes.Structure):
            _fields_ = [
                ("bSecurityEnabled", ctypes.c_int), ("bOneXEnabled", ctypes.c_int),
                ("dot11AuthAlgorithm", ctypes.c_int), ("dot11CipherAlgorithm", ctypes.c_int),
            ]

        class WLAN_CONNECTION_ATTRIBUTES(ctypes.Structure):
            _fields_ = [
                ("isState", ctypes.c_int), ("wlanConnectionMode", ctypes.c_int),
                ("strProfileName", ctypes.c_wchar * 256),
                ("wlanAssociationAttributes", WLAN_ASSOCIATION_ATTRIBUTES),
                ("wlanSecurityAttributes", WLAN_SECURITY_ATTRIBUTES),
            ]

        handle = ctypes.c_void_p()
        negotiated = ctypes.c_uint32()
        wlan.WlanOpenHandle.argtypes = [
            ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_void_p)
        ]
        wlan.WlanOpenHandle.restype = ctypes.c_uint32
        if wlan.WlanOpenHandle(2, None, ctypes.byref(negotiated), ctypes.byref(handle)) != 0:
            return []

        interfaces_ptr = ctypes.c_void_p()
        wlan.WlanEnumInterfaces.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
        ]
        wlan.WlanEnumInterfaces.restype = ctypes.c_uint32
        results = []
        try:
            if wlan.WlanEnumInterfaces(handle, None, ctypes.byref(interfaces_ptr)) != 0:
                return []
            head = ctypes.cast(interfaces_ptr, ctypes.POINTER(WLAN_INTERFACE_INFO_LIST_HEAD)).contents
            count = min(int(head.dwNumberOfItems), 32)
            offset = ctypes.sizeof(WLAN_INTERFACE_INFO_LIST_HEAD)
            array_type = WLAN_INTERFACE_INFO * count
            interfaces = ctypes.cast(interfaces_ptr.value + offset, ctypes.POINTER(array_type)).contents

            wlan.WlanQueryInterface.argtypes = [
                ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.c_int, ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_void_p),
                ctypes.POINTER(ctypes.c_int)
            ]
            wlan.WlanQueryInterface.restype = ctypes.c_uint32
            wlan.WlanFreeMemory.argtypes = [ctypes.c_void_p]
            wlan.WlanFreeMemory.restype = None

            for interface in interfaces:
                data_ptr = ctypes.c_void_p()
                data_size = ctypes.c_uint32()
                opcode_type = ctypes.c_int()
                status = wlan.WlanQueryInterface(
                    handle, ctypes.byref(interface.InterfaceGuid), 7, None,
                    ctypes.byref(data_size), ctypes.byref(data_ptr), ctypes.byref(opcode_type)
                )
                if status != 0 or not data_ptr.value:
                    continue
                try:
                    attrs = ctypes.cast(
                        data_ptr, ctypes.POINTER(WLAN_CONNECTION_ATTRIBUTES)
                    ).contents
                    if attrs.isState == 1:
                        assoc = attrs.wlanAssociationAttributes
                        results.append({
                            "interface": str(interface.strInterfaceDescription),
                            "signal_quality": int(assoc.wlanSignalQuality),
                            "rx_rate_kbps": int(assoc.ulRxRate),
                            "tx_rate_kbps": int(assoc.ulTxRate),
                        })
                finally:
                    wlan.WlanFreeMemory(data_ptr)
        finally:
            if interfaces_ptr.value:
                wlan.WlanFreeMemory(interfaces_ptr)
            wlan.WlanCloseHandle(handle, None)
        return results
    except Exception:
        return []


def get_network_snapshot() -> dict:
    adapter_script = (
        "Get-NetAdapter -Physical -ErrorAction SilentlyContinue | "
        "Select-Object Name,Status,LinkSpeed,InterfaceDescription | "
        "ConvertTo-Json -Compress"
    )
    route_script = (
        "$r=Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue | "
        "Sort-Object RouteMetric | Select-Object -First 1; "
        "if($r){$r.NextHop}"
    )
    dns_script = (
        "Get-DnsClientServerAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | "
        "Where-Object {$_.ServerAddresses.Count -gt 0} | "
        "Select-Object InterfaceAlias,ServerAddresses | ConvertTo-Json -Compress"
    )
    adapters = run_powershell(adapter_script)
    gateway = run_powershell(route_script)
    dns = run_powershell(dns_script)
    if isinstance(adapters, dict):
        adapters = [adapters]
    if isinstance(dns, dict):
        dns = [dns]
    active = [a for a in (adapters or []) if str(a.get("Status", "")).lower() == "up"]
    return {
        "adapters": adapters if isinstance(adapters, list) else [],
        "active_adapters": active,
        "gateway": gateway if isinstance(gateway, str) and gateway.strip() else None,
        "dns_servers": dns if isinstance(dns, list) else [],
        "wifi": get_wifi_telemetry(),
    }


def ping_host(host: str, count: int = PING_COUNT) -> dict:
    started = time.perf_counter()
    try:
        proc = subprocess.run(
            ["ping.exe", "-n", str(count), "-w", str(PING_TIMEOUT_MS), host],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=count * 2 + 3, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        output = proc.stdout + "\n" + proc.stderr
        samples = [float(x.replace(",", ".")) for x in re.findall(r"(?:time|時間)[=<]\s*([\d,.]+)\s*ms", output, re.I)]
        received = len(samples)
        loss = max(0.0, (count - received) / count * 100.0)
        return {
            "host": host, "ok": received > 0, "sent": count, "received": received,
            "loss_pct": round(loss, 1),
            "avg_ms": round(mean(samples), 2) if samples else None,
            "min_ms": round(min(samples), 2) if samples else None,
            "max_ms": round(max(samples), 2) if samples else None,
            "jitter_ms": round(pstdev(samples), 2) if len(samples) > 1 else (0 if samples else None),
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        }
    except Exception as exc:
        return {"host": host, "ok": False, "sent": count, "received": 0,
                "loss_pct": 100.0, "avg_ms": None, "error": str(exc)}


def dns_check(hostname: str = "example.com") -> dict:
    started = time.perf_counter()
    try:
        records = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
        return {"ok": bool(records), "hostname": hostname,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "addresses_found": len(records)}
    except Exception as exc:
        return {"ok": False, "hostname": hostname,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "error": str(exc)[:180]}


def tcp_check(host: str, port: int = 443, timeout: float = 2.5) -> dict:
    started = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {"ok": True, "host": host, "port": port,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2)}
    except Exception as exc:
        return {"ok": False, "host": host, "port": port,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "error": str(exc)[:180]}


def diagnose() -> dict:
    snapshot = get_network_snapshot()
    gateway = snapshot.get("gateway")
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = {
            "gateway_ping": pool.submit(ping_host, gateway) if gateway else None,
            "internet_ping": pool.submit(ping_host, "1.1.1.1"),
            "backup_ping": pool.submit(ping_host, "8.8.8.8"),
            "dns": pool.submit(dns_check),
            "https": pool.submit(tcp_check, "1.1.1.1", 443),
        }
        results = {k: (v.result() if v else None) for k, v in jobs.items()}
    diagnosis = []
    adapters = snapshot.get("adapters", [])
    if not snapshot["active_adapters"]:
        diagnosis.append({"level": "critical", "title": "有効なネットワークアダプターが見つかりません",
                          "detail": "Wi-Fiまたは有線LANアダプターが無効・未接続の可能性があります。"})
    for wifi in snapshot.get("wifi", []):
        quality = wifi.get("signal_quality")
        if quality is not None and quality < 35:
            diagnosis.append({"level": "warning", "title": "Wi-Fi電波が弱い可能性があります",
                              "detail": "Windowsの電波品質は" + str(quality) + "%です。端末とルーターの距離や障害物を確認してください。"})
        elif quality is not None and quality < 60:
            diagnosis.append({"level": "warning", "title": "Wi-Fi電波品質がやや低めです",
                              "detail": "Windowsの電波品質は" + str(quality) + "%です。場所を変えて改善するか比較してください。"})
    gp = results["gateway_ping"]
    if not gateway:
        diagnosis.append({"level": "critical", "title": "デフォルトゲートウェイを取得できません",
                          "detail": "IPアドレスの取得やルーターとの接続を確認してください。"})
    elif gp and not gp["ok"]:
        if results["https"]["ok"]:
            diagnosis.append({"level": "warning", "title": "ルーターのPing応答がありません",
                              "detail": "外部へのTCP接続は成功しています。ルーターがPing（ICMP）に応答しない設定の可能性があり、接続断とは断定できません。"})
        else:
            diagnosis.append({"level": "critical", "title": "ルーターへの応答がありません",
                              "detail": "外部へのTCP接続も確認できません。端末とルーター間のWi-Fi・LAN接続を確認してください。"})
    elif gp and gp["avg_ms"] is not None and gp["avg_ms"] >= 30:
        diagnosis.append({"level": "warning", "title": "ルーターまでの遅延が大きめです",
                          "detail": "Wi-Fi電波の弱さ・干渉、ルーター負荷、LAN経路の問題が考えられます。"})
    dns = results["dns"]
    internet_ok = bool(results["https"]["ok"] or results["internet_ping"]["ok"] or results["backup_ping"]["ok"])
    if not dns["ok"] and internet_ok:
        diagnosis.append({"level": "critical", "title": "DNS名前解決に失敗しました",
                          "detail": "IPアドレス宛ての通信は可能でも、ドメイン名をIPに変換できていない可能性があります。"})
    elif not dns["ok"]:
        diagnosis.append({"level": "warning", "title": "DNSと外部接続の両方を確認できません",
                          "detail": "回線側の停止、DNS障害、VPN・ファイアウォールなど複数の可能性があります。"})
    if not internet_ok and gateway and gp and gp["ok"]:
        diagnosis.append({"level": "critical", "title": "ルーターには届きますが外部ネットワークに届きません",
                          "detail": "ルーターのWAN側、プロバイダー回線、上流ネットワークを確認してください。"})
    ipings = [results["internet_ping"], results["backup_ping"]]
    if any(p and p["loss_pct"] >= 25 for p in ipings):
        if results["https"]["ok"]:
            diagnosis.append({"level": "warning", "title": "外部IPからPing応答が十分に返りません",
                              "detail": "TCP接続は成功しています。相手側や経路上でICMPだけが制限・低優先度になっている可能性があり、実通信のパケット損失とは限りません。"})
        else:
            diagnosis.append({"level": "warning", "title": "外部宛てのPing応答が不安定です",
                              "detail": "回線混雑・経路品質・相手側のICMP制限などが考えられます。"})
    if not diagnosis:
        diagnosis.append({"level": "good", "title": "基本的な接続検査は正常です",
                          "detail": "短時間の検査では大きな異常を確認できませんでした。継続監視で瞬断を調べられます。"})
    return {
        "timestamp": now_iso(), "snapshot": snapshot, "checks": results,
        "diagnosis": diagnosis,
        "summary": "critical" if any(x["level"] == "critical" for x in diagnosis)
                   else "warning" if any(x["level"] == "warning" for x in diagnosis) else "good"
    }


def speed_test() -> dict:
    download_bytes = 4_000_000
    upload_bytes = 500_000
    headers = {"User-Agent": "WiFiDoctor/0.1.0 (user-initiated diagnostic)"}
    result = {"timestamp": now_iso(), "download_mbps": None, "upload_mbps": None,
              "download_bytes": download_bytes, "upload_bytes": upload_bytes}
    try:
        req = urllib.request.Request(
            f"https://speed.cloudflare.com/__down?bytes={download_bytes}", headers=headers
        )
        start = time.perf_counter()
        with urllib.request.urlopen(req, timeout=20) as response:
            data = response.read()
        elapsed = max(time.perf_counter() - start, 0.001)
        result["download_mbps"] = round(len(data) * 8 / elapsed / 1_000_000, 2)
        result["download_received"] = len(data)
    except Exception as exc:
        result["download_error"] = str(exc)[:180]
    try:
        payload = b"0" * upload_bytes
        req = urllib.request.Request(
            "https://speed.cloudflare.com/__up", data=payload, headers=headers, method="POST"
        )
        start = time.perf_counter()
        with urllib.request.urlopen(req, timeout=20) as response:
            response.read(1024)
        elapsed = max(time.perf_counter() - start, 0.001)
        result["upload_mbps"] = round(upload_bytes * 8 / elapsed / 1_000_000, 2)
    except Exception as exc:
        result["upload_error"] = str(exc)[:180]
    return result


def init_db():
    db = sqlite3.connect(DB_PATH)
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL, summary TEXT NOT NULL,
            gateway_ms REAL, internet_ms REAL, packet_loss REAL,
            dns_ok INTEGER NOT NULL
        )""")
        db.commit()
    finally:
        db.close()


def save_history(data: dict):
    checks = data["checks"]
    gp, ip = checks.get("gateway_ping") or {}, checks.get("internet_ping") or {}
    losses = [x["loss_pct"] for x in (ip, checks.get("backup_ping") or {}) if x.get("loss_pct") is not None]
    db = sqlite3.connect(DB_PATH)
    try:
        db.execute("INSERT INTO history(timestamp,summary,gateway_ms,internet_ms,packet_loss,dns_ok) VALUES(?,?,?,?,?,?)",
                   (data["timestamp"], data["summary"], gp.get("avg_ms"), ip.get("avg_ms"),
                    max(losses) if losses else None, int(checks["dns"]["ok"])))
        db.commit()
    finally:
        db.close()


class Handler(BaseHTTPRequestHandler):
    server_version = "WiFiDoctor/0.1.0"

    def log_message(self, fmt, *args):
        return

    def send_json(self, value, status=200):
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            content = (ROOT / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        elif path == "/api/diagnose":
            try:
                data = diagnose()
                save_history(data)
                self.send_json(data)
            except Exception as exc:
                self.send_json({"error": str(exc)}, 500)
        elif path == "/api/history":
            db = sqlite3.connect(DB_PATH)
            try:
                rows = db.execute("SELECT timestamp,summary,gateway_ms,internet_ms,packet_loss,dns_ok FROM history ORDER BY id DESC LIMIT 100").fetchall()
            finally:
                db.close()
            self.send_json([{"timestamp":r[0],"summary":r[1],"gateway_ms":r[2],
                             "internet_ms":r[3],"packet_loss":r[4],"dns_ok":bool(r[5])} for r in rows])
        else:
            self.send_json({"error": "Not found"}, 404)

    def do_POST(self):
        if urlparse(self.path).path != "/api/speedtest":
            self.send_json({"error": "Not found"}, 404)
            return
        try:
            self.send_json(speed_test())
        except Exception as exc:
            self.send_json({"error": str(exc)}, 500)


if __name__ == "__main__":
    init_db()
    print(f"WiFi Doctor is running at http://{HOST}:{PORT}")
    print("Press Ctrl+C to stop.")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
