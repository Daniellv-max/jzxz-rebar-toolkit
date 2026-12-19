# -*- coding: utf-8 -*-
"""
build_layer_views.py —— 「按层建平面检查视图 + apply 原生过滤器 + DXF 逐层计数核对」一条命令

背景（硬机制，务必先读）
------------------------
1. **一楼平面图只切一个 z 层**：Revit 楼层平面只投影「剖切平面到该层之间」的钢筋，cut 以上被截。
   → 多 z 层叠放的板 / 基础底板必须**按层各建一张平面视图**（cut = 该层 z）。
2. **非本构件钢筋只能用原生视图过滤器隐藏**，且 `create_view_filter` 的 `isVisible=false`
   **必须走本地 TCP JSON-RPC 直传**（MCP 封装无此参数，不传 = apply 了但不隐藏）。
   已 apply 后再 apply 报 "Filter is already applied to the view."（无 toggle，属正常）。
   `activate_view` 部署版未注册 → `operate_element(hide)` 只有 doc.ActiveView 可用，那条路走不通。
3. **判据**：Σ(各层平面图 DXF 的 S-RBAR-OTLN 单位根数) + 竖向件回读根数 == 构件总根数。

用法（两个子命令）
------------------
  # 1) 按层建视图 + 调 cut + apply 过滤器
  python build_layer_views.py create spec.json [--dry]

  # 2) 导完 DXF 后逐层计数（sum 与期望值核对）
  python build_layer_views.py count <dxf目录> [--expected 2444] [--layer-suffix OTLN]

spec.json
---------
{
  "levelId": 522372,          # 板所在标高 id（必需）
  "levelZ": 8000,             # 该标高 z（mm，必需）
  "scale": 50,
  "detailLevel": "Fine",
  "filters": [554217, 554218],   # 待 apply 的过滤器 id（原生隐藏，isVisible=false）
  "views": [
    {"name": "8m_下层俯视_底筋层_检查", "z": 7846},
    {"name": "8m_上层俯视_顶负筋X向层_检查", "z": 7974, "cutBelowMm": 30}
  ]
}

偏移语义（batch_modify_view_range，均相对 level 标高的 mm）：
  cutPlaneOffset = -(levelZ - z)            # 把剖切平面放到该层 z
  topOffset      = 0                        # 最高可见面 = level
  bottomOffset / viewDepthOffset = cut - 200
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    from rc_call import call
except Exception as e:  # pragma: no cover
    print("需要同目录 rc_call.py:", e)
    raise


def _ok(r):
    return isinstance(r, dict) and "result" in r


def cmd_create(spec_path, dry=False):
    with open(spec_path, "r", encoding="utf-8") as f:
        spec = json.load(f)
    level_id = spec["levelId"]
    level_z = float(spec["levelZ"])
    scale = int(spec.get("scale", 50))
    detail = spec.get("detailLevel", "Fine")
    filters = spec.get("filters") or []
    views = spec.get("views") or []
    print("levelId=%s levelZ=%s scale=%s detail=%s filters=%s views=%d"
          % (level_id, level_z, scale, detail, filters, len(views)))

    created = []
    for v in views:
        name = v["name"]
        z = float(v["z"])
        cut = -(level_z - z)
        bottom = cut - 200.0
        print("\n--- %s  z=%s  cutPlaneOffset=%.0f bottom=%.0f" % (name, z, cut, bottom))
        if dry:
            created.append({"name": name, "z": z, "viewId": None})
            continue
        # 1) 建平面视图
        r = call("create_view", {
            "viewType": "floorplan", "levelId": level_id, "name": name,
            "scale": scale, "detailLevel": detail,
        }, timeout=120)
        if not _ok(r):
            print("   create_view FAILED:", json.dumps(r, ensure_ascii=False)[:400])
            continue
        vres = r["result"]
        vid = vres.get("viewId") or vres.get("elementId") or (vres.get("view") or {}).get("elementId")
        print("   created viewId=%s" % vid)
        if not vid:
            print("   !! 未拿到 viewId，返回:", json.dumps(vres, ensure_ascii=False)[:400])
            continue
        # 2) 调 cut 平面到该层 z
        r2 = call("batch_modify_view_range", {
            "viewIds": [vid], "topOffset": 0, "cutPlaneOffset": cut,
            "bottomOffset": bottom, "viewDepthOffset": bottom,
        }, timeout=120)
        print("   view_range:", json.dumps(r2, ensure_ascii=False)[:260])
        # 3) 逐过滤器 apply（isVisible=false → 原生隐藏）
        for fid in filters:
            r3 = call("create_view_filter", {
                "action": "apply", "filterId": fid, "viewId": vid, "isVisible": False,
            }, timeout=60)
            s = json.dumps(r3, ensure_ascii=False)
            if "already applied" in s:
                s = "already applied (ok)"
            print("   apply filter %s -> %s" % (fid, s[:200]))
        created.append({"name": name, "z": z, "viewId": vid})
    print("\n=== created ===")
    print(json.dumps(created, ensure_ascii=False, indent=1))


def cmd_count(dxf_dir, expected=None):
    import collections
    try:
        import ezdxf
    except Exception as e:
        print("需要 ezdxf:", e)
        sys.exit(2)
    files = sorted(n for n in os.listdir(dxf_dir) if n.lower().endswith(".dxf"))
    total_lines = 0
    per = []
    for n in files:
        doc = ezdxf.readfile(os.path.join(dxf_dir, n))
        msp = doc.modelspace()
        cnt = collections.Counter()
        for e in msp:
            lay = e.dxf.layer
            if "RBAR" in lay and lay.endswith("OTLN"):
                cnt[e.dxftype()] += 1
        tot = sum(cnt.values())
        total_lines += tot
        per.append((n, tot, dict(cnt)))
        print("%-46s %6d  %s" % (n, tot, dict(cnt)))
    print("-" * 80)
    print("Σ OTLN lines = %d" % total_lines)
    print("注意：逐根单根创建的筋每根 2 条轮廓线（长线 + 端头筋径）→ 根数 = lines/2；"
          "多站位 Layout 组 DXF 只导第 1 根代表筋 → 其根数须用 numberOfBarPositions 回读。")
    if expected is not None:
        print("expected lines/groups = %s -> %s" % (expected, "MATCH" if int(expected) == total_lines else "MISMATCH"))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__); sys.exit(2)
    cmd = sys.argv[1]
    if cmd == "create":
        cmd_create(sys.argv[2], dry=("--dry" in sys.argv))
    elif cmd == "count":
        exp = None
        if "--expected" in sys.argv:
            exp = sys.argv[sys.argv.index("--expected") + 1]
        cmd_count(sys.argv[2], exp)
    else:
        print(__doc__); sys.exit(2)
