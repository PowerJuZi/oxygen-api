#!/usr/bin/env python3
"""WorkBuddyManager 实例沙盒联调测试（会创建并清理假账号 / 假线路，不动真实数据）。

用法（需 WorkBuddyManager 运行中）：
    ../.runtime/python/python.exe scripts/manager_sandbox_test.py
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]  # WorkBuddyManager
AUTHS = ROOT / "upstream" / "auths"
DATA = ROOT / "data"
SANDBOX_ROOT = DATA / "sandboxes"
STATE_FILE = DATA / "sandbox.json"
BASE = "http://127.0.0.1:7864"

ROUTES = ["sbx-line-a", "sbx-line-b", "sbx-line-c"]
ACCOUNTS = [
    ("workbuddy-sbxt1.json", "sbxuid0000000000000000000000000001", "沙盒测试甲"),
    ("workbuddy-sbxt2.json", "sbxuid0000000000000000000000000002", "沙盒测试乙"),
    ("workbuddy-sbxt3.json", "sbxuid0000000000000000000000000003", "沙盒测试丙"),
    ("workbuddy-sbxt4.json", "sbxuid0000000000000000000000000004", "沙盒测试丁"),
    ("workbuddy-sbxt5.json", "sbxuid0000000000000000000000000005", "沙盒测试戊"),
]


def ok(msg: str) -> None:
    print(f"  [PASS] {msg}")


def write_account(filename: str, uid: str, nickname: str, proxy: str | None = None) -> Path:
    doc = {
        "auth": {
            "accessToken": "sbx-fake-access-" + uid,
            "refreshToken": "sbx-fake-refresh-" + uid,
            "expiresAt": 4102444800,
            "domain": "",
            "realm": "cn",
        },
        "account": {"uid": uid, "enterpriseId": "", "nickname": nickname},
    }
    if proxy is not None:
        doc["proxy"] = proxy
    p = AUTHS / filename
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def read_proxy(filename: str) -> str:
    return str(json.loads((AUTHS / filename).read_text(encoding="utf-8")).get("proxy") or "")


def admin_password() -> str:
    con = sqlite3.connect(ROOT / "oxygen-api" / "data" / "oxygen.db")
    row = con.execute("select value from settings where key='manager_admin_password'").fetchone()
    con.close()
    assert row and row[0], "relay 尚未保存管理器管理员密码"
    return row[0]


def derive(uid: str, purpose: str) -> str:
    return hashlib.sha256(("wb2a:" + purpose + ":" + uid).encode("utf-8")).hexdigest()[:36]


def main() -> int:
    c = httpx.Client(base_url=BASE, timeout=40)
    r = c.post("/api/login", json={"username": "admin", "password": admin_password()})
    assert r.status_code == 200, r.text
    ok("管理员登录")

    try:
        # 0) 干净起点（若上次异常中断）
        for f in ("workbuddy-sbxt1.json", "workbuddy-sbxt2.json", "workbuddy-sbxt3.json",
                  "workbuddy-sbxt4.json", "workbuddy-sbxt5.json"):
            (AUTHS / f).unlink(missing_ok=True)
        if STATE_FILE.exists():
            try:
                c.put("/api/sandbox", json={"enabled": False})
            except Exception:  # noqa: BLE001
                pass
            STATE_FILE.unlink(missing_ok=True)
        for n in ROUTES:
            c.delete(f"/api/proxy-routes/{n}?force=true")

        # 1) 建三条测试线路
        for i, n in enumerate(ROUTES):
            r = c.post("/api/proxy-routes", json={"name": n, "url": f"http://127.0.0.1:{18091 + i}"})
            assert r.status_code == 200, r.text
        ok("创建 3 条测试线路")

        # 2) 建 4 个假纳管账号
        for f, uid, nick in ACCOUNTS[:4]:
            write_account(f, uid, nick)
        accs = c.get("/api/accounts").json()
        uids = {a["uid"] for a in accs.get("accounts", [])}
        assert all(a[1] in uids for a in ACCOUNTS[:4]), f"假账号未被 Manager 识别: {uids}"
        ok("WorkBuddyManager 识别到 4 个测试账号")

        # 3) 初始状态：未开启、不绑定线路
        st = c.get("/api/sandbox").json()
        assert st["enabled"] is False and st["routes"] == sorted(ROUTES), st
        assert all(read_proxy(a[0]) == "" for a in ACCOUNTS[:4])
        ok("初始状态：沙盒未开启，未改动任何账号文件")

        # 4) 开启沙盒
        r = c.put("/api/sandbox", json={"enabled": True})
        assert r.status_code == 200, r.text
        st = c.get("/api/sandbox").json()
        assert st["enabled"] is True, st
        routes = {a["uid"]: a["route"] for a in st["accounts"]}
        print("         assignments:", routes)
        # 均匀分配：a,b,c,a
        counts = {n: list(routes.values()).count(n) for n in ROUTES}
        assert counts == {"sbx-line-a": 2, "sbx-line-b": 1, "sbx-line-c": 1}, counts
        for f, uid, nick in ACCOUNTS[:4]:
            assert read_proxy(f) == routes[uid], (f, read_proxy(f), routes[uid])
        ok("开启后：4 个账号各获线路、均匀分布并写入账号文件 proxy 字段")

        # 5) 沙盒目录与指纹档案
        for f, uid, nick in ACCOUNTS[:4]:
            p = SANDBOX_ROOT / uid.replace("sbxuid000000000000000000000000000", "sbxuid000000000000000000000000000") / "profile.json"
            # 目录名为 key：uid 经 _safe_key 处理（字母数字原样）
            prof = SANDBOX_ROOT / uid / "profile.json"
            assert prof.is_file(), prof
            d = json.loads(prof.read_text(encoding="utf-8"))
            assert d["uid"] == uid and d["machine_id"] == derive(uid, "machine") and d["session_id"] == derive(uid, "session"), d
            assert d["enabled"] is True and d["route"] == routes[uid] and d["nickname"] == nick, d
        ok("每个账号生成独立 sandbox 目录 + profile.json（含独立 machine_id / session_id）")

        # 6) 开启状态下新增第 5 个账号：列表读取自动补齐（最少使用的线路优先）
        write_account(ACCOUNTS[4][0], ACCOUNTS[4][1], ACCOUNTS[4][2])
        _ = c.get("/api/accounts")
        st = c.get("/api/sandbox").json()
        routes = {a["uid"]: a["route"] for a in st["accounts"]}
        print("         after add #5:", routes[ACCOUNTS[4][1]])
        assert routes[ACCOUNTS[4][1]] in ("sbx-line-b", "sbx-line-c"), routes
        assert read_proxy(ACCOUNTS[4][0]) == routes[ACCOUNTS[4][1]]
        assert (SANDBOX_ROOT / ACCOUNTS[4][1] / "profile.json").is_file()
        ok(f"新增账号自动入盒并分配给较空闲线路 {routes[ACCOUNTS[4][1]]}")

        # 7) 手动绑定的线路不被沙盒覆盖
        p1 = AUTHS / ACCOUNTS[0][0]
        doc = json.loads(p1.read_text(encoding="utf-8"))
        doc["proxy"] = "sbx-line-c"  # 模拟用户在账号页手动改成 c 线
        p1.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        r = c.post("/api/sandbox/sync")
        assert r.status_code == 200, r.text
        st = c.get("/api/sandbox").json()
        a1 = next(a for a in st["accounts"] if a["uid"] == ACCOUNTS[0][1])
        assert a1["route"] == "sbx-line-c" and a1["route_source"] == "manual", a1
        assert read_proxy(ACCOUNTS[0][0]) == "sbx-line-c"
        ok("手动改绑的线路被保留（标记 manual，不被沙盒覆盖）")

        # 8) 关闭沙盒：解绑自动分配的线路，保留手动绑定的线路
        r = c.put("/api/sandbox", json={"enabled": False})
        assert r.status_code == 200, r.text
        st = c.get("/api/sandbox").json()
        assert st["enabled"] is False
        assert read_proxy(ACCOUNTS[0][0]) == "sbx-line-c", "手动绑定被误清"
        for f, uid, nick in ACCOUNTS[1:]:
            assert read_proxy(f) == "", (f, read_proxy(f))
        ok("关闭沙盒：自动分配的线路全部解绑，手动绑定原样保留")

        # 9) 重新开启：已解绑的再次分配，手动账号仍保留
        r = c.put("/api/sandbox", json={"enabled": True})
        assert r.status_code == 200, r.text
        st = c.get("/api/sandbox").json()
        a1 = next(a for a in st["accounts"] if a["uid"] == ACCOUNTS[0][1])
        assert a1["route"] == "sbx-line-c" and read_proxy(ACCOUNTS[0][0]) == "sbx-line-c"
        others = [a for a in st["accounts"] if a["uid"] != ACCOUNTS[0][1]]
        assert all(a["route"] in ROUTES and read_proxy(a["file"]) == a["route"] for a in others), others
        ok("再次开启：其余账号重新获得独立线路，手动账号不受影响")
    finally:
        # 清理：关闭沙盒、移除测试账号 / 线路 / 沙盒目录与状态
        try:
            c.put("/api/sandbox", json={"enabled": False})
        except Exception:  # noqa: BLE001
            pass
        for f, uid, nick in ACCOUNTS:
            (AUTHS / f).unlink(missing_ok=True)
            d = SANDBOX_ROOT / uid
            if d.is_dir():
                for p in sorted(d.rglob("*"), reverse=True):
                    p.unlink() if p.is_file() else p.rmdir()
                d.rmdir()
        for n in ROUTES:
            c.delete(f"/api/proxy-routes/{n}?force=true")
        STATE_FILE.unlink(missing_ok=True)
        if SANDBOX_ROOT.is_dir() and not any(SANDBOX_ROOT.iterdir()):
            SANDBOX_ROOT.rmdir()
        print("  [CLEAN] 测试账号 / 线路 / 沙盒目录已清理")

    print("\n实例沙盒测试全部通过 ✔")
    return 0


if __name__ == "__main__":
    sys.exit(main())
