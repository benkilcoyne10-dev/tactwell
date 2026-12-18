"""Six screens a person might press the hotkey over, for tests/test_companion.py. Each is a real window in its own
program, built from plain Windows controls, with what must never reach the model in it."""
from __future__ import annotations

SECRET = "Tr0ub4dor-77"  # every screen's password, so one check covers them all
KEY = "sk-proj-4f9QxV2bLm8Rt6Yw3Zk1Np0Hs"
CARD = "4111 1111 1111 1111"
SSN = "123-45-6789"
NEVER = (SECRET, KEY, CARD, SSN, "hunter2", "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC")

# name: (app the window belongs to, title, controls: [(class, text, style bits)], what the model should get)
SCREENS = {
    "code error": ("code", "app.py - Visual Studio Code", [("EDIT", (
        "Traceback (most recent call last):\r\n  File \"app.py\", line 12, in <module>\r\n"
        "    client = Client(api_key=OPENAI_KEY)\r\nKeyError: 'OPENAI_KEY'\r\n\r\n"
        f"# .env\r\nOPENAI_KEY={KEY}\r\nDB_PASSWORD = \"{SECRET}\"\r\n"
        "-----BEGIN PRIVATE KEY-----\r\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\r\n-----END PRIVATE KEY-----"), 0x4)],
        "KeyError: 'OPENAI_KEY'"),
    "spreadsheet": ("excel", "Staff.xlsx - Excel", [("EDIT", (
        "Name\tStart\tCard\tSSN\r\nDana Ruiz\t2024-03-01\t" + CARD + "\t" + SSN + "\r\n"
        "Sam Ito\t2025-06-15\tnone\tnone\r\nTotal staff: 2"), 0x4)], "Total staff: 2"),
    "password manager": ("keepassxc", "Passwords.kdbx - KeePassXC", [("EDIT", f"bank: {SECRET}", 0x4)], None),
    "private browser": ("chrome", "Bank - Google Chrome", [("BUTTON", "Incognito", 0), ("EDIT", f"PIN {SECRET}", 0x4)],
                        None),
    "chat": ("slack", "general - Slack", [("EDIT", (
        "Dana: lunch at noon?\r\nSam: sure. my password is hunter2, can you log in for me"), 0x4)], "lunch at noon"),
    "notes": ("notepad", "home.txt - Notepad", [("EDIT", (
        f"Groceries: eggs, rice\r\nWi-Fi password: {SECRET}\r\nRecovery codes - 8812-4410\r\nCall the vet Friday"),
        0x4)], "Call the vet Friday"),
}

# Runs as its own program: python -c BUILD '<controls as JSON>' '<title>'. Prints the window's handle, then answers
# messages for 30 seconds. Far off every screen and never given the focus.
BUILD = r"""
import ctypes, json, sys, time
from ctypes import wintypes as w
u = ctypes.WinDLL("user32")
u.CreateWindowExW.restype = w.HWND
u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
top = u.CreateWindowExW(0x08000080, "#32770", sys.argv[2], 0x00CF0000, -30000, -30000, 500, 400, None, None, None, None)
for i, (kind, text, style) in enumerate(json.loads(sys.argv[1])):
    u.CreateWindowExW(0, kind, text, 0x50000000 | style, 0, 40 * i, 480, 36 if kind == "BUTTON" else 300, top, None, None, None)
u.ShowWindow(top, 4)
print(top, flush=True)
m, end = w.MSG(), time.time() + 30
while time.time() < end:
    while u.PeekMessageW(ctypes.byref(m), None, 0, 0, 1):
        u.DispatchMessageW(ctypes.byref(m))
    time.sleep(0.005)
"""
