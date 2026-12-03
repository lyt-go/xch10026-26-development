"""室内试验领域服务：跨模块约束 — 试验必须以已送检样品为前提，设备状态须有效。

A42 场景扩展：
  - 压缩重做工单（试验中、已领样登记）可在原工单上补录结果 → 提交报告 → 复核通过（已复核）；
  - 凭补件 13.2 停做交还时，工单被联动置为「已停止」并记录停止原因与交还凭据；
  - 只有「已复核」的结果才会被参数统计采用。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class LabTestService(BaseModuleService):
    MODULE = "lab_test"
    ENTITY = "试验记录"
    OPERATION_TERM = "开始试验"
    ACTION_HOLD = None
    LIST_FIELDS = ["试验编号", "样品编号", "试验项目", "试验方法", "试验结果", "试验人", "试验日期", "备注说明"]
    REQUIRED_FIELDS = ["试验编号", "样品编号", "试验项目"]
    EDITABLE_FIELDS = ["试验结果", "试验方法", "试验人", "备注说明"]
    STATUS_ORDER = ["待试验", "试验中", "已报告", "需重做", "已复核", "已停止"]
    ACTION_RULES = {
        "开始试验": "试验中",
        "提交报告": "已报告",
        "申请重做": "需重做",
        "复核通过": "已复核",
        "停止重做": "已停止",
    }
    NEGATIVE_ACTIONS = ["申请重做", "停止重做"]

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        """开始试验前：样品必须已送检，设备标定须有效。"""
        if action == "开始试验":
            sample_id = entry.get("样品编号", "")
            soil_rows = store.rows("soil_sample")
            soil = next((r for r in soil_rows if r.get("样品编号") == sample_id), None)
            if not soil:
                return f"cross_constraint_lab_test_{sample_id}_sample_not_found"
            if soil.get("status") not in ("已送检", "检测完成"):
                return f"cross_constraint_lab_test_{sample_id}_sample_not_sent"
            equip_rows = store.rows("equipment_calib")
            valid_equip = any(
                r.get("status") == "已标定" and not r.get("abnormal")
                for r in equip_rows
            )
            if not valid_equip and equip_rows:
                return "cross_constraint_lab_test_no_valid_equipment"

        if action == "提交报告":
            if entry.get("status") == "已停止":
                return (
                    f"cross_constraint_lab_test_stopped：工单 {entry.get('试验编号')} "
                    "当前状态为「已停止」（已凭补件办理停做交还并记录交还凭据），不能再提交结果"
                )
            if not str(entry.get("试验结果", "")).strip():
                return (
                    "cross_constraint_lab_test_no_result：试验结果为空，"
                    "请先在原工单录入合格结果（编辑/录入）再提交报告"
                )

        if action == "复核通过":
            if entry.get("status") != "已报告":
                return (
                    f"lab_test_review_requires_reported：工单 {entry.get('试验编号')} "
                    f"当前状态「{entry.get('status')}」，只有「已报告」的试验才能复核通过"
                )
            if not str(entry.get("试验结果", "")).strip():
                return "cross_constraint_lab_test_review_no_result：复核缺少试验结果"

        if action == "停止重做":
            if entry.get("status") not in ("试验中", "需重做"):
                return (
                    f"lab_test_stop_invalid_status：工单 {entry.get('试验编号')} "
                    f"当前状态「{entry.get('status')}」，只有试验中/需重做的工单可以停止重做"
                )
        return None

    def _propagate_status_change(
        self, entry: dict[str, Any], action: str, target: str
    ) -> None:
        """提交报告后联动更新土样状态为检测完成；复核/停止后修正待办标记并留痕。"""
        if action == "提交报告":
            sample_id = entry.get("样品编号", "")
            with store.edit("soil_sample"):
                soil_rows = store.rows("soil_sample")
                for soil in soil_rows:
                    if soil.get("样品编号") == sample_id:
                        soil["status"] = "检测完成"
                        soil["pending"] = False
                        soil["abnormal"] = False
                        break
        if action == "复核通过":
            # 已复核是统计可采用的终态
            entry["pending"] = False
            entry["abnormal"] = False
            entry["复核结论"] = entry.get("复核结论") or "复核通过，结果可用于参数统计"
        if action == "停止重做":
            entry["pending"] = False
            entry["停止日期"] = entry.get("停止日期") or date.today().isoformat()
            entry["停止重做原因"] = entry.get("停止重做原因") or "人工停止重做（试样交还/补件替代）"

    def get_tests_by_sample(self, sample_id: str) -> list[dict[str, Any]]:
        """获取某样品的所有试验记录。"""
        rows = store.rows(self.MODULE)
        return [r for r in rows if r.get("样品编号") == sample_id]

    def compute_test_summary(self, sample_id: str) -> dict[str, Any]:
        """对一个样品所有试验进行汇总统计。"""
        tests = self.get_tests_by_sample(sample_id)
        completed = sum(1 for t in tests if t.get("status") in ("已报告", "已复核"))
        reviewed = sum(1 for t in tests if t.get("status") == "已复核")
        return {
            "sample_id": sample_id,
            "total_tests": len(tests),
            "completed": completed,
            "reviewed": reviewed,
            "pending_tests": len(tests) - completed,
            "all_done": all(t.get("status") in ("已报告", "已复核") for t in tests),
        }
