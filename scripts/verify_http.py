"""A42 场景 HTTP 验收脚本：对运行中的后端按题目验收顺序核对。

用法：
  python -I scripts/verify_http.py http://127.0.0.1:8011 continue
  python -I scripts/verify_http.py http://127.0.0.1:8012 stop
"""
import json
import sys
import urllib.request
import urllib.error

BASE = sys.argv[1].rstrip("/")
BRANCH = sys.argv[2] if len(sys.argv) > 2 else "continue"

failures: list[str] = []
passes = 0


def call(method: str, path: str, body: dict | None = None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def check(name: str, cond: bool, detail: str = "") -> None:
    global passes
    if cond:
        passes += 1
        print(f"PASS  {name}")
    else:
        failures.append(name)
        print(f"FAIL  {name}  {detail}")


def find_row(module: str, **filters) -> dict:
    qs = urllib.parse.urlencode({k: str(v) for k, v in filters.items()})
    _, payload = call("GET", f"/api/{module}?{qs}&size=200")
    rows = payload["items"]
    for key, value in filters.items():
        rows = [r for r in rows if str(r.get(key, "")) == str(value)]
    return rows[0] if rows else None


import urllib.parse  # noqa: E402

# ---------- 0. 原补件与场景初始状态 ----------
sup = find_row("test_supplement", 补件编号="BJ-A42-20261203-01")
check("打开原补件 BJ-A42-...", sup is not None)
if sup:
    check("原补件携带独立复核压缩值13.2", str(sup.get("补送结果")) == "13.2", str(sup.get("补送结果")))
    check("原补件已复核、有补件回执", sup.get("status") == "已复核" and sup.get("补件回执号") == "HZ-A42-20261203-01",
          f"{sup.get('status')}/{sup.get('补件回执号')}")
    check("原补件关联原重做工单 LAB-A42-YZ", sup.get("关联工单") == "LAB-A42-YZ")
    check("已领试样处置初始为待决定且有领用凭据",
          sup.get("试样处置") == "待决定" and sup.get("试样领用凭据") == "LY-A42-20261129-01",
          str(sup.get("试样处置")))
    SUP_ID = sup["id"]
else:
    SUP_ID = 1

stat4 = find_row("parameter_stat", 统计范围="A42", 参数名称="压缩")
check("原统计申请 A42/压缩 存在且待统计", stat4 is not None and stat4.get("status") == "待统计",
      str(stat4 and stat4.get("status")))
STAT_ID = stat4["id"] if stat4 else 4
stat5 = find_row("parameter_stat", 统计范围="A43", 参数名称="压缩")
check("A43 未取样孔统计申请存在", stat5 is not None)
A43_ID = stat5["id"] if stat5 else 5

_, diag40 = call("GET", f"/api/parameter_stat/{STAT_ID}/diagnosis")
check("初始诊断 A42 已有1份可用样本(13.2)",
      diag40.get("sample_count") == 1
      and diag40["adopted_sources"][0]["value"] == 13.2
      and diag40["adopted_sources"][0]["source_type"] == "test_supplement",
      json.dumps(diag40.get("adopted_sources"), ensure_ascii=False))
check("诊断排除直剪项目", "直接剪切试验（直剪）" in diag40.get("non_matching_items", []))
check("诊断保留重做未出值的阻断候选",
      any(c["来源编号"] == "LAB-A42-YZ" and c.get("status") == "试验中" for c in diag40.get("blocked_candidates", [])))

_, diag43 = call("GET", f"/api/parameter_stat/{A43_ID}/diagnosis")
check("A43 诊断区分原因=未取样 no_sample",
      diag43.get("reason_code") == "param_stat_no_sample" and "尚未取样" in diag43.get("reason", ""),
      diag43.get("reason_code"))

# 参数项目不匹配原因（合成一条统计申请）
_, created_mm = call("POST", "/api/parameter_stat",
                     {"values": {"统计范围": "A42", "参数名称": "不存在的参数项", "样本数量": "0"}})
MM_ID = created_mm["entry"]["id"]
_, diag_mm = call("GET", f"/api/parameter_stat/{MM_ID}/diagnosis")
check("有试验但参数不匹配给出 parameter_mismatch（直剪不能充压缩）",
      diag_mm.get("reason_code") == "param_stat_parameter_mismatch"
      and "直剪" in diag_mm.get("reason", ""), diag_mm.get("reason_code"))

# ---------- 1. 重复点补件找回同一笔 ----------
before = call("GET", "/api/test_supplement?size=200")[1]["total"]
st, dup = call("POST", "/api/test_supplement", {"values": {
    "钻孔编号": "A42", "参数名称": "压缩", "样品编号": "S-A42-01",
    "补送结果": "13.2", "关联统计": "STAT-A42-YS"}})
check("重复补件 HTTP 200 且找回同一笔(id不变)",
      dup.get("ok") and dup["entry"]["id"] == SUP_ID,
      f"status={st} body={dup.get('message')}")
check("找回提示包含回执/同一申请", "找回同一笔" in dup.get("message", ""), dup.get("message", ""))
after = call("GET", "/api/test_supplement?size=200")[1]["total"]
check("补件记录总数未增加", before == after, f"{before} -> {after}")

st, from_stat = call("POST", f"/api/parameter_stat/{STAT_ID}/supplement", {})
check("从原统计一键发起补件也找回原回执",
      from_stat.get("ok") and from_stat["entry"]["id"] == SUP_ID
      and from_stat["entry"]["补件回执号"] == "HZ-A42-20261203-01",
      from_stat.get("message", ""))

# ---------- 2. 原工单可继续录入 ----------
lab5 = find_row("lab_test", 试验编号="LAB-A42-YZ")
LAB_ID = lab5["id"]
check("原工单初始试验中、结果为空", lab5["status"] == "试验中" and not lab5.get("试验结果"))
st, upd = call("PATCH", f"/api/lab_test/{LAB_ID}",
               {"values": {"试验结果": "压缩值 13.8（重做合格）"}})
check("PATCH 可在原工单录入结果", upd.get("ok") and "13.8" in upd["entry"]["试验结果"], upd.get("message"))
lab5 = call("GET", f"/api/lab_test/{LAB_ID}")[1]
check("录入值已持久化到原工单", "13.8" in lab5.get("试验结果", ""))

# 试样交还能力在 stop 分支服务器上验证；这里先确认补件处置动作存在且当前可办理继续/停做
sup_now = call("GET", f"/api/test_supplement/{SUP_ID}")[1]
check("原补件仍可办理处置（状态未被改动）", sup_now["试样处置"] == "待决定")

if BRANCH == "stop":
    # ---------- 3A. 凭13.2停做交还 ----------
    st, disp = call("POST", f"/api/test_supplement/{SUP_ID}/actions",
                    {"action": "停做交还", "remark": "HTTP验收核对"})
    check("停做交还动作成功并返回交还凭据", disp.get("ok") and "交还凭据" in disp.get("message", ""),
          disp.get("message", ""))
    sup_after = call("GET", f"/api/test_supplement/{SUP_ID}")[1]
    return_no = sup_after.get("交还凭据", "")
    check("补件记录处置=停做交还且凭据号 JH-",
          sup_after.get("试样处置") == "停做交还" and return_no.startswith("JH-A42-"), return_no)
    lab_after = call("GET", f"/api/lab_test/{LAB_ID}")[1]
    check("室内试验记录停止重做(已停止)且带交还凭据",
          lab_after["status"] == "已停止" and lab_after.get("交还凭据") == return_no
          and "停止" in str(lab_after.get("停止重做原因", "")),
          f"{lab_after['status']}/{lab_after.get('交还凭据')}")
    soil = call("GET", "/api/soil_sample/4")[1]
    check("土样领用记录更新为已交还+凭据",
          soil.get("归还状态") == "已交还" and soil.get("归还凭据") == return_no
          and soil.get("领用状态") == "已交还", str(soil.get("归还状态")))
    st, dup_disp = call("POST", f"/api/test_supplement/{SUP_ID}/actions", {"action": "停做交还"})
    check("重复处置被拒绝", dup_disp.get("ok") is False)
    st, submit_stopped = call("POST", f"/api/lab_test/{LAB_ID}/actions", {"action": "提交报告"})
    check("已停止工单不能再提交结果", submit_stopped.get("ok") is False and "已停止" in submit_stopped.get("message", ""),
          submit_stopped.get("message", ""))
    # 原统计用 13.2 得到样本数 1
    st, stat_res = call("POST", f"/api/parameter_stat/{STAT_ID}/actions", {"action": "提交统计"})
    check("停做分支：原统计提交成功", stat_res.get("ok"), stat_res.get("message", ""))
    entry = stat_res["entry"]
    check("停做分支：原统计样本数=1", entry["样本数量"] == 1, str(entry["样本数量"]))
    adopted = entry["统计依据"]["adopted_sources"]
    check("停做分支：实际采用补件回执13.2",
          len(adopted) == 1 and adopted[0]["source_type"] == "test_supplement"
          and adopted[0]["value"] == 13.2 and adopted[0]["回执号"] == "HZ-A42-20261203-01",
          json.dumps(adopted, ensure_ascii=False))
    check("停做分支：无对照来源（重做未出值即停止）",
          entry["统计依据"]["cross_check_sources"] == [])
    _, diag_after = call("GET", f"/api/parameter_stat/{STAT_ID}/diagnosis")
    check("诊断与统计一致：n=1 采用13.2",
          diag_after["sample_count"] == 1 and diag_after["adopted_sources"][0]["value"] == 13.2)

else:
    # ---------- 3B. 继续重做：提交合格值并完成复核 ----------
    st, submit = call("POST", f"/api/lab_test/{LAB_ID}/actions", {"action": "提交报告"})
    check("重做工单提交报告成功", submit.get("ok") and submit["entry"]["status"] == "已报告",
          submit.get("message", ""))
    st, review = call("POST", f"/api/lab_test/{LAB_ID}/actions", {"action": "复核通过"})
    check("重做合格值完成复核(已复核)", review.get("ok") and review["entry"]["status"] == "已复核",
          review.get("message", ""))
    # 未复核前直剪仍不能充数（这里直剪还是已报告）；复核直剪后项目隔离依旧
    zj = find_row("lab_test", 试验编号="LAB-A42-ZJ")
    st, zj_review = call("POST", f"/api/lab_test/{zj['id']}/actions", {"action": "复核通过"})
    check("直剪完成复核（仅为验证项目隔离）", zj_review.get("ok") and zj_review["entry"]["status"] == "已复核",
          zj_review.get("message", ""))
    # 重开原统计
    st, restat = call("POST", f"/api/parameter_stat/{STAT_ID}/actions", {"action": "重新统计"})
    check("重开原统计(重新统计)成功", restat.get("ok"), restat.get("message", ""))
    entry = restat["entry"]
    check("重开后仍只采用一份结果：样本数=1", entry["样本数量"] == 1, str(entry["样本数量"]))
    adopted = entry["统计依据"]["adopted_sources"]
    cross = entry["统计依据"]["cross_check_sources"]
    check("本次实际等到并采用已核准重做结果13.8(原工单)",
          len(adopted) == 1 and adopted[0]["source_type"] == "lab_test"
          and adopted[0]["来源编号"] == "LAB-A42-YZ" and adopted[0]["value"] == 13.8,
          json.dumps(adopted, ensure_ascii=False))
    check("13.2补件仅作同一样品对照、不一起计数",
          len(cross) == 1 and cross[0]["source_type"] == "test_supplement" and cross[0]["value"] == 13.2,
          json.dumps(cross, ensure_ascii=False))
    check("统计记录可查到实际采用来源(备注含工单与13.8)",
          "LAB-A42-YZ" in entry.get("备注说明", "") and "13.8" in entry.get("备注说明", ""),
          entry.get("备注说明", "")[:160])
    _, diag_after = call("GET", f"/api/parameter_stat/{STAT_ID}/diagnosis")
    check("重开后诊断仍 n=1 且采用重做值",
          diag_after["sample_count"] == 1
          and diag_after["adopted_sources"][0]["来源编号"] == "LAB-A42-YZ")
    # 复核统计成果本身
    st, stat_review = call("POST", f"/api/parameter_stat/{STAT_ID}/actions", {"action": "复核通过"})
    check("原统计可复核通过", stat_review.get("ok") and stat_review["entry"]["status"] == "已复核",
          stat_review.get("message", ""))

# ---------- 4. A43 未取样孔提交统计被拒且原因明确 ----------
st, a43_submit = call("POST", f"/api/parameter_stat/{A43_ID}/actions", {"action": "提交统计"})
check("A43 提交统计被拒", a43_submit.get("ok") is False, "")
check("A43 缺项原因明确为未取样",
      "param_stat_no_sample" in a43_submit.get("message", "") and "尚未取样" in a43_submit.get("message", ""),
      a43_submit.get("message", ""))
a43_after = call("GET", f"/api/parameter_stat/{A43_ID}")[1]
check("A43 统计申请保持待统计、未写入样本数", a43_after["status"] == "待统计" and a43_after["样本数量"] == 0)

print(f"\n[{BRANCH}] {passes} passed, {len(failures)} failed")
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print(f"HTTP ACCEPTANCE ({BRANCH}) PASSED")
