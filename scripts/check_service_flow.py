"""A42 场景服务层核对：在全新临时库上走两条验收分支并断言关键口径。

用法：WORKBENCH_DB=/tmp/xxx.sqlite3 python -I scripts/check_service_flow.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.services import service_for  # noqa: E402
from app.store import store  # noqa: E402

ps = service_for("parameter_stat")
sup_svc = service_for("test_supplement")
lab_svc = service_for("lab_test")
soil_svc = service_for("soil_sample")

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("PASS" if cond else "FAIL"), "-", name, detail)
    if not cond:
        failures.append(name)


# ---- 0. 初始场景齐备 ----
sup = sup_svc.get_entry(1)
check("原补件存在且携带13.2已复核", sup and sup["补送结果"] == "13.2" and sup["status"] == "已复核",
      f"receipt={sup.get('补件回执号')}")
stat4 = ps.get_entry(4)
check("原统计 A42/压缩 待统计且样本数0", stat4["status"] == "待统计" and stat4["样本数量"] == 0)
lab5 = lab_svc.get_entry(5)
check("重做工单 LAB-A42-YZ 试验中且无结果", lab5["status"] == "试验中" and lab5["试验结果"] == "")
zj = lab_svc.get_entry(6)
check("直剪 LAB-A42-ZJ 已报告", zj["status"] == "已报告" and "直剪" in zj["试验项目"])
a43 = ps.get_entry(5)
ev43 = ps.evaluate(a43)
check("A43 缺项原因=no_sample", ev43["reason_code"] == "param_stat_no_sample", ev43["reason_code"])

# ---- 1. 重复点补件找回同一笔 ----
entry2, missing2, msg2 = sup_svc.create_entry({
    "钻孔编号": "A42", "参数名称": "压缩", "样品编号": "S-A42-01",
    "补送结果": "13.2", "关联统计": "STAT-A42-YS",
})
check("重复补件找回原申请(id=1)", entry2 and entry2["id"] == 1 and not missing2, msg2)
check("补件总数仍为1", len(store.rows("test_supplement")) == 1, str(len(store.rows("test_supplement"))))

# 新业务键的补件应正常新建
entry_new, miss_new, msg_new = sup_svc.create_entry({
    "钻孔编号": "A44", "参数名称": "压缩", "样品编号": "S-A44-01", "补送结果": "15.0",
})
check("新键补件正常登记", entry_new and entry_new["id"] == 2 and not miss_new, msg_new)
entry_dup_new, _, msg_dup_new = sup_svc.create_entry({
    "钻孔编号": "A44", "参数名称": "压缩", "样品编号": "S-A44-01", "补送结果": "15.0",
})
check("新键重复补件也找回", entry_dup_new["id"] == 2, msg_dup_new)

# ---- 2. 从原统计提交 A42 压缩 -> 用13.2得到样本数1 ----
updated, msg = ps.run_action(4, "提交统计")
check("提交统计成功", updated is not None, msg)
check("原统计样本数=1", updated and updated["样本数量"] == 1, f"n={updated and updated['样本数量']}")
adopted = updated["统计依据"]["adopted_sources"]
check("采用来源是补件回执13.2", len(adopted) == 1 and adopted[0]["source_type"] == "test_supplement"
      and adopted[0]["value"] == 13.2 and adopted[0]["回执号"] == "HZ-A42-20261203-01",
      str([(s["source_type"], s["value"]) for s in adopted]))
check("旧压缩/重做/直剪均未入统",
      all(s["来源编号"] not in ("LAB-A42-YS", "LAB-A42-YZ", "LAB-A42-ZJ") for s in adopted))

# A43 提交统计应失败并给区分原因
bad, badmsg = ps.run_action(5, "提交统计")
check("A43提交统计被拒且提示未取样", bad is None and "param_stat_no_sample" in badmsg and "尚未取样" in badmsg,
      badmsg[:100])
check("A43统计状态仍为待统计", ps.get_entry(5)["status"] == "待统计")

# ---- 3. 继续重做分支：原工单录入合格值 -> 提交报告 -> 复核通过 ----
lab_entry, err = lab_svc.update_entry(5, {"试验结果": "压缩模量 Es=13.8 MPa（重做合格）"})
check("原工单可继续录入结果", lab_entry is not None and "13.8" in lab_entry["试验结果"], err or "")
r5, m5 = lab_svc.run_action(5, "提交报告")
check("重做工单提交报告", r5 is not None and r5["status"] == "已报告", m5)
soil4 = soil_svc.get_entry(4)
check("提交报告联动土样检测完成", soil4["status"] == "检测完成", soil4["status"])
r6, m6 = lab_svc.run_action(5, "复核通过")
check("重做结果复核通过", r6 is not None and r6["status"] == "已复核" and r6["pending"] is False, m6)

# 未复核的直剪不能被统计采用（仍已报告）
ev_before = ps.evaluate(ps.get_entry(4))
# 重新统计
st, mst = ps.run_action(4, "重新统计")
check("重开原统计成功", st is not None, mst)
check("重开后仍只采用一份结果(n=1)", st["样本数量"] == 1, f"n={st['样本数量']}")
adopted2 = st["统计依据"]["adopted_sources"]
cross2 = st["统计依据"]["cross_check_sources"]
check("本次改用已核准重做值13.8", len(adopted2) == 1 and adopted2[0]["source_type"] == "lab_test"
      and adopted2[0]["来源编号"] == "LAB-A42-YZ" and adopted2[0]["value"] == 13.8,
      str([(s["source_type"], s["来源编号"], s["value"]) for s in adopted2]))
check("13.2补件作为同一样品对照、不重复计数",
      len(cross2) == 1 and cross2[0]["source_type"] == "test_supplement" and cross2[0]["value"] == 13.2,
      str([(s["来源编号"], s["value"]) for s in cross2]))
check("统计备注可查到实际采用来源", "LAB-A42-YZ" in st["备注说明"] and "13.8" in st["备注说明"], st["备注说明"][:120])

# 直剪复核后仍不进入压缩统计
zj2, _ = lab_svc.run_action(6, "复核通过")
st2, _ = ps.run_action(4, "重新统计")
check("直剪复核后压缩统计仍只有1份(项目隔离)", st2["样本数量"] == 1 and st2["统计依据"]["adopted_sources"][0]["来源编号"] == "LAB-A42-YZ")

print()
if failures:
    print(f"FLOW CHECK FAILED: {len(failures)} -> {failures}")
    sys.exit(1)
print("ALL SERVICE-FLOW CHECKS PASSED")
