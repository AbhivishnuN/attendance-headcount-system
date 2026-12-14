"""
Laptop USB Serial Bridge for Arduino MFRC522 RFID + 16x2 LCD.
Runs standalone on the faculty laptop (not imported by the FastAPI backend).

Usage:
    python hardware/rfid_bridge.py --port COM4 --api-url https://attendance-headcount-system.onrender.com
    python hardware/rfid_bridge.py --port COM4 --api-url http://127.0.0.1:8000
"""

import argparse
import sys
import time

import requests
import serial


def parse_args():
    parser = argparse.ArgumentParser(description="Bridge Arduino RFID scans to Smart Attendance API.")
    parser.add_argument("--port", default="COM4", help="Serial COM port (default: COM4)")
    parser.add_argument("--baud", type=int, default=9600, help="Serial baud rate (default: 9600)")
    parser.add_argument(
        "--api-url",
        default="https://attendance-headcount-system.onrender.com",
        help="Backend API base URL (default: https://attendance-headcount-system.onrender.com)",
    )
    return parser.parse_args()


def check_initial_status(api_url: str) -> None:
    try:
        resp = requests.get(f"{api_url}/api/hardware/status", timeout=20)
        if resp.ok:
            data = resp.json()
            if data.get("session_active"):
                print(
                    f"[Bridge] Active session detected: #{data.get('session_id')} ({data.get('subject')})"
                )
            else:
                print("[Bridge] No active session yet — scans will be blocked until a teacher starts attendance.")
        else:
            print(f"[Bridge] Status check returned HTTP {resp.status_code}")
    except Exception as exc:
        print(f"[Bridge] Initial status check warning (server may be waking up): {exc}")


def format_arduino_reply(data: dict) -> str:
    status = str(data.get("status") or "").upper()
    name = str(data.get("student_name") or "").replace("|", " ").strip()
    message = str(data.get("message") or "").replace("|", " ").strip()

    if status == "OK":
        return f"OK|{name or 'Student'}\n"
    if status == "DUPLICATE":
        return f"DUP|{name or 'Student'}\n"
    return f"ERR|{message or 'Session Inactive'}\n"


def handle_uid_scan(uid: str, api_url: str) -> str:
    try:
        resp = requests.post(
            f"{api_url}/api/hardware/rfid-scan",
            json={"rfid_uid": uid},
            timeout=60,
        )
        if resp.status_code >= 500:
            return f"ERR|Server Error {resp.status_code}\n"
        data = resp.json()
        return format_arduino_reply(data)
    except requests.Timeout:
        return "ERR|API Timeout\n"
    except Exception as exc:
        print(f"[Bridge] Request error for UID {uid}: {exc}")
        return "ERR|Network Error\n"


def main():
    args = parse_args()
    api_url = args.api_url.rstrip("/")

    print(f"[Bridge] Connecting to {args.port} @ {args.baud} baud -> {api_url}")
    try:
        ser = serial.Serial(args.port, args.baud, timeout=1)
    except Exception as exc:
        print(f"[Bridge] Failed to open serial port {args.port}: {exc}")
        sys.exit(1)

    # Give Arduino Uno 2 seconds to finish auto-reset on serial open
    time.sleep(2.0)
    ser.reset_input_buffer()
    check_initial_status(api_url)
    print("[Bridge] Listening for RFID card taps (Ctrl+C to stop)...")

    try:
        while True:
            raw_line = ser.readline().decode("utf-8", errors="ignore").strip()
            if not raw_line:
                continue
            if raw_line.upper().startswith("UID:"):
                uid = raw_line[4:].strip().replace(" ", "").upper()
                print(f"[Bridge] Card tapped -> UID: {uid}")
                reply = handle_uid_scan(uid, api_url)
                print(f"[Bridge] -> Arduino: {reply.strip()}")
                ser.write(reply.encode("utf-8"))
                ser.flush()
    except KeyboardInterrupt:
        print("\n[Bridge] Stopping serial bridge.")
    finally:
        ser.close()


if __name__ == "__main__":
    main()
