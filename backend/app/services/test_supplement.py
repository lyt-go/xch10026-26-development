"""试验补件领域服务：参数统计缺项时凭补件回执追试验。

业务规则（A42 压缩场景）：
  - 同一「钻孔 + 参数 + 样品」仍在处理的补件申请只允许一笔，重复补件找回原申请；
  - 补件携带的独立复核值（如 13.2）复核通过后可直接作为本孔该项的一份样本；
  - 已领试样的处置二选一：
      * 停做交还：联动把仍在重做的工单置为「已停止」，记录停止原因与交还凭据，
        并把土样领用状态更新为已交还；
      * 继续重做：保留原工单「试验中」，原实验员仍可在该工单录入结果、提交复核；
  - 统计侧按样品去重：同一试样的旧结果、补件复核值、重做新值只采用一份，
    采用优先级：已核准的重做结果 > 普通已复核试验 > 已复核补件独立值。
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


def _parse_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if value is None:
        return None
    text = str(value).replace(",", "")
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(match.group(0)) if match else None


def _today() -> str:
    return date.today().isoformat()


class TestSupplementService(BaseModuleService):
    MODULE = "test_supplement"
    ENTITY = "试验补件"
    OPERATION_TERM = "回执受理"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "补件编号", "补件回执号", "关联统计", "钻孔编号", "参数名称", "样品编号",
        "试验项目", "补件类型", "补送结果", "复核结论", "补件人", "补件日期",
        "关联工单", "原试验编号", "试样领用凭据", "试样处置", "交还凭据",
        "处置说明", "备注说明",
    ]
    # 不作为表格列、但需要持久化的结构化字段
    EXTRA_FIELDS = ["关联统计ID", "结果数值", "处置日期", "处置人"]
    EDITABLE_FIELDS = ["补送结果", "复核结论", "备注说明", "处置说明"]
    REQUIRED_FIELDS = ["钻孔编号", "参数名称", "样品编号"]
    STATUS_ORDER = ["待受理", "已回执", "已复核", "已作废"]
    ACTION_RULES = {
        "回执受理": "已回执",
        "复核通过": "已复核",
        "作废补件": "已作废",
    }
    # 处置类动作不走通用状态赋值，由 _handle_disposition 编排跨模块联动
    DISPOSITION_ACTIONS = {"停做交还", "继续重做"}
    NEGATIVE_ACTIONS = ["作废补件"]

    # ------------------------------------------------------------------
    # 登记：重复补件找回同一笔仍待处理的申请
    # ------------------------------------------------------------------

    def _business_key(self, values: dict[str, Any]) -> tuple[str, str, str]:
        return (
            str(values.get("钻孔编号", "")).strip(),
            str(values.get("参数名称", "")).strip(),
            str(values.get("样品编号", "")).strip(),
        )

    def _find_pending_application(
        self, borehole_id: str, param_name: str, sample_id: str
    ) -> dict[str, Any] | None:
        """找回同一业务键下未作废的最近一笔补件申请（含已回执/已复核待处置）。"""
        rows = store.rows(self.MODULE)
        for row in reversed(rows):
            if row.get("status") == "已作废":
                continue
            if (
                str(row.get("钻孔编号", "")).strip() == borehole_id
                and str(row.get("参数名称", "")).strip() == param_name
                and str(row.get("样品编号", "")).strip() == sample_id
            ):
                return row
        return None

    def _create_entry(
        self, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str], str | None]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, ["register_missing_" + field for field in missing], None

        borehole_id, param_name, sample_id = self._business_key(values)

        # 重复点补件：找回同一笔仍待处理的申请，不新增记录
        existing = self._find_pending_application(borehole_id, param_name, sample_id)
        if existing is not None:
            receipt = existing.get("补件回执号") or "待出具"
            return (
                existing,
                [],
                f"重复补件已找回同一笔仍在处理的申请：{existing.get('补件编号')}"
                f"（补件回执 {receipt}，当前状态「{existing.get('status')}」，"
                f"试样处置「{existing.get('试样处置') or '待决定'}」），未重复登记",
            )

        rows = store.rows(self.MODULE)
        entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        compact_date = _today().replace("-", "")
        entry: dict[str, Any] = {"id": entry_id}
        for field in self.LIST_FIELDS:
            entry[field] = values.get(field, "")
        for field in self.EXTRA_FIELDS:
            if field in values:
                entry[field] = values.get(field)

        if not str(entry.get("补件编号") or "").strip():
            entry["补件编号"] = f"BJ-{borehole_id}-{compact_date}-{entry_id:02d}"
        if not str(entry.get("补件回执号") or "").strip():
            # 登记即生成回执号；「回执受理」动作完成正式受理
            entry["补件回执号"] = f"HZ-{borehole_id}-{compact_date}-{entry_id:02d}"
        if not str(entry.get("补件日期") or "").strip():
            entry["补件日期"] = _today()
        if not str(entry.get("试样处置") or "").strip():
            entry["试样处置"] = "待决定"
        numeric = entry.get("结果数值")
        if numeric in (None, ""):
            entry["结果数值"] = _parse_number(entry.get("补送结果"))

        requested_status = values.get("status")
        if requested_status in self.STATUS_ORDER:
            entry["status"] = requested_status
        else:
            entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = entry["status"] not in ("已复核", "已作废")
        entry["abnormal"] = False
        rows.append(entry)
        return entry, [], f"试验补件已登记，补件回执号 {entry['补件回执号']}"

    # ------------------------------------------------------------------
    # 动作分派：标准生命周期 + 试样处置编排
    # ------------------------------------------------------------------

    def _run_action(
        self, entry_id: int, action: str, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action in self.DISPOSITION_ACTIONS:
            return self._handle_disposition(entry, action, remark)

        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        constraint_err = self._check_cross_constraint(entry, action, target)
        if constraint_err:
            return None, constraint_err

        entry["status"] = target
        entry["pending"] = target not in ("已复核", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        if action == "回执受理" and not entry.get("补件回执号"):
            entry["补件回执号"] = f"HZ-{entry.get('钻孔编号', 'A42')}-{_today().replace('-', '')}"
        if action == "复核通过":
            value = entry.get("结果数值")
            if value in (None, ""):
                value = _parse_number(entry.get("补送结果"))
                entry["结果数值"] = value
            if value is None:
                return None, "补件复核未通过：补送结果缺少可核验的数值"
        self._propagate_status_change(entry, action, target)
        return entry, f"{self.ENTITY}已{action}"

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        if action == "复核通过":
            if entry.get("status") not in ("已回执", "已复核"):
                return (
                    f"test_supplement_review_requires_receipt：补件「{entry.get('补件编号')}」"
                    f"当前状态「{entry.get('status')}」，请先「回执受理」再复核通过"
                )
            if _parse_number(entry.get("补送结果")) is None and entry.get("结果数值") in (None, ""):
                return "test_supplement_review_no_value：补送结果无数值，无法复核"
        if action == "作废补件" and entry.get("试样处置") in ("停做交还", "继续重做"):
            return "test_supplement_cannot_void_disposed：该补件已作出试样处置，请先核对处置凭据"
        return None

    # ------------------------------------------------------------------
    # 试样处置：停做交还 / 继续重做
    # ------------------------------------------------------------------

    def _find_work_order(self, supplement: dict[str, Any]) -> dict[str, Any] | None:
        """按关联工单（id 或试验编号）找到仍在重做的室内试验工单。"""
        linked = supplement.get("关联工单")
        lab_rows = store.rows("lab_test")
        if isinstance(linked, int) or (isinstance(linked, str) and linked.isdigit()):
            found = next((r for r in lab_rows if int(r.get("id", 0)) == int(linked)), None)
            if found:
                return found
        if linked:
            found = next(
                (r for r in lab_rows if str(r.get("试验编号", "")) == str(linked)), None
            )
            if found:
                return found
        # 回退：同一样品 + 压缩项目 + 试验中/需重做 的工单
        sample_id = supplement.get("样品编号")
        param = str(supplement.get("参数名称", "压缩"))
        return next(
            (
                r for r in lab_rows
                if r.get("样品编号") == sample_id
                and param in str(r.get("试验项目", ""))
                and r.get("status") in ("试验中", "需重做")
            ),
            None,
        )

    def _handle_disposition(
        self, entry: dict[str, Any], action: str, remark: str | None
    ) -> tuple[dict[str, Any] | None, str]:
        if entry.get("status") == "已作废":
            return None, "补件已作废，不能再办理试样处置"
        if entry.get("试样处置") in ("停做交还", "继续重做"):
            return (
                None,
                f"该补件已记录处置方式「{entry.get('试样处置')}」，"
                f"处置凭据：{entry.get('交还凭据') or '见工单记录'}；请勿重复办理",
            )

        today = _today()
        receipt_no = str(entry.get("补件回执号") or entry.get("补件编号") or "BJ")
        work_order = self._find_work_order(entry)
        sample_id = str(entry.get("样品编号") or (work_order or {}).get("样品编号") or "")

        if action == "继续重做":
            entry["试样处置"] = "继续重做"
            entry["处置日期"] = today
            entry["处置人"] = remark or entry.get("补件人") or "统计员"
            entry["处置说明"] = (
                "凭补件独立复核值继续完成已开始的重做以供核对；原工单仍由原实验员录入结果并复核"
            )
            if work_order is not None:
                with store.edit("lab_test"):
                    lab_rows = store.rows("lab_test")
                    for lab in lab_rows:
                        if lab.get("id") == work_order.get("id"):
                            lab["补件处置"] = f"继续重做（与补件 {receipt_no} 的 {entry.get('补送结果')} 并行核对）"
                            lab["关联补件回执"] = receipt_no
                            break
            return entry, (
                f"已记录「继续重做」：原工单 {work_order.get('试验编号') if work_order else entry.get('关联工单')} "
                f"仍为试验中，原实验员可继续录入合格值并提交复核；补件 {entry.get('补件编号')} 保留 {entry.get('补送结果')} 作为核对值"
            )

        # 停做交还：停止重做 + 生成交还凭据 + 试样归还
        return_no = f"JH-{entry.get('钻孔编号', 'A42')}-{today.replace('-', '')}-{entry['id']:02d}"
        entry["试样处置"] = "停做交还"
        entry["交还凭据"] = return_no
        entry["处置日期"] = today
        entry["处置人"] = remark or entry.get("补件人") or "统计员"
        entry["处置说明"] = (
            f"凭补件回执 {receipt_no} 的独立复核值 {entry.get('补送结果')} 办理停做交还；"
            f"重做工单停止，原试样已交还（交还凭据 {return_no}）"
        )

        stopped_no = work_order.get("试验编号") if work_order else str(entry.get("关联工单") or "")
        if work_order is not None:
            with store.edit("lab_test"):
                lab_rows = store.rows("lab_test")
                for lab in lab_rows:
                    if lab.get("id") == work_order.get("id"):
                        lab["status"] = "已停止"
                        lab["pending"] = False
                        lab["abnormal"] = False
                        lab["停止重做原因"] = (
                            f"迟到的独立复核补件 {entry.get('补件编号')}（回执 {receipt_no}）"
                            f"已提供合格压缩值 {entry.get('补送结果')}，实验室同意凭补件停止重做并办理试样交还"
                        )
                        lab["停止日期"] = today
                        lab["交还凭据"] = return_no
                        lab["关联补件回执"] = receipt_no
                        break

        if sample_id:
            with store.edit("soil_sample"):
                soil_rows = store.rows("soil_sample")
                for soil in soil_rows:
                    if soil.get("样品编号") == sample_id:
                        soil["领用状态"] = "已交还"
                        soil["归还状态"] = "已交还"
                        soil["归还凭据"] = return_no
                        soil["归还日期"] = today
                        if not soil.get("归还说明"):
                            soil["归还说明"] = f"凭补件回执 {receipt_no} 停做交还，交还凭据 {return_no}"
                        break

        return entry, (
            f"已办理停做交还：重做工单 {stopped_no} 记录停止重做，"
            f"原试样 {sample_id} 已交还，交还凭据 {return_no}；"
            f"本孔压缩统计可直接采用补件回执 {receipt_no} 的 {entry.get('补送结果')}"
        )
