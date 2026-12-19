# -*- coding: utf-8 -*-
"""
rc_call.py —— RevitCortex 本地 TCP JSON-RPC 直调客户端（跨构件通用）

为什么要它
----------
MCP 层的工具封装**会丢掉一部分参数**，而那几个参数恰好是「出图正确性」的关键：
  · create_view_filter 的 `isVisible`（不传 → apply 但不隐藏，视图里仍混着别的构件钢筋）
  · create_view 的 `width` / `height` / `depth`（section 走 MCP 的 cropMin/cropMax 会被 clamp，出空图）

用法（import）
--------------
    from rc_call import call
    r = call("create_view_filter",
             {"action": "apply", "filterId": 123, "viewId": 456, "isVisible": False},
             timeout=60)

用法（CLI）
-----------
    python rc_call.py <method> '<json params>'
    python rc_call.py create_view_filter '{"action":"apply","filterId":1,"viewId":2,"isVisible":false}'

连接
----
端口取自 %USERPROFILE%\\.revitcortex\\settings.json 的 "Port"（本项目实测 8081）；
可用环境变量 REVITCORTEX_PORT 覆盖。一行一个 JSON 请求，返回一行 JSON。
返回 {"result": ...} 或 {"error": {code,message,data}}。

返回码（脚本）：0 = 拿到 result；1 = 拿到 error；2 = 连不上

已知坑（照抄即可）
------------------
1. `set_element_parameters` 的 `requests` 必须是 **JSON 数组**，传字符串报 error 900。
2. `create_view_filter` 已 apply 后再 apply → error 900
   "Failed: Filter is already applied to the view."（无 toggle / remove，属正常，别再重试）。
3. `activate_view` 部署版**未注册**（MCP 与 TCP 都是 Tool not found）→ 别试。
4. `create_view` 的 viewType 必须小写："section" / "elevation" / "floorplan"。
5. 偶发 "An error occurred invoking 'create_view'" 无更多信息 → 等 3 秒重试同一参数，通常即成功。
"""
import json
import os
import socket
import sys

DEFAULT_PORT = 8081


def _port():
    p = os.environ.get("REVITCORTEX_PORT")
    if p:
        return int(p)
    try:
        cfg = os.path.join(os.path.expanduser("~"), ".revitcortex", "settings.json")
        with open(cfg, "r", encoding="utf-8") as f:
            d = json.load(f)
        for k in ("Port", "port"):
            if k in d and d[k]:
                return int(d[k])
    except Exception:
        pass
    return DEFAULT_PORT


def call(method, params=None, timeout=120, host="127.0.0.1", port=None, rid="1"):
    """一请求一响应。返回 dict：{"result":...} 或 {"error":{...}}；连不上抛 RuntimeError。"""
    port = int(port or _port())
    req = {"jsonrpc": "2.0", "method": method, "params": params or {}, "id": rid}
    data = (json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8")
    s = socket.create_connection((host, port), timeout=timeout)
    try:
        s.settimeout(timeout)
        s.sendall(data)
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    finally:
        s.close()
    line = buf.split(b"\n", 1)[0].decode("utf-8", "replace").strip()
    if not line:
        raise RuntimeError("empty response from %s:%s" % (host, port))
    try:
        return json.loads(line)
    except Exception:
        return {"raw": line}


def call_result(method, params=None, **kw):
    """只取 result（error 抛 RuntimeError）。"""
    r = call(method, params, **kw)
    if isinstance(r, dict) and "error" in r:
        raise RuntimeError("rc_call %s error: %s" % (method, json.dumps(r["error"], ensure_ascii=False)[:300]))
    return r.get("result") if isinstance(r, dict) else r


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    m = sys.argv[1]
    prm = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    try:
        rr = call(m, prm)
    except Exception as e:
        print("CONN_FAIL", repr(e))
        sys.exit(2)
    print(json.dumps(rr, ensure_ascii=False)[:4000])
    sys.exit(0 if "result" in rr else 1)
