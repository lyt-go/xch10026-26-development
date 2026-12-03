"""参数统计领域服务：按「钻孔 + 参数」只采用本孔该项已复核结果。

关键口径（A42 压缩补件场景）：
  - 统计范围可以是钻孔编号（A42）或地层层序编号（STRA-...，回溯所属钻孔）；
  - 缺项必须区分原因：未取样 / 有试验但参数项目不匹配（直剪不能充压缩）/
    重做中或待复核（旧结果判废、新值未出）/ 仅有已报告未复核结果；
  - 可入统来源只有两类：lab_test 中「已复核」的试验结果，
    以及 test_supplement 中「已复核」的独立复核补件值（凭补件回执）；
  - 同一试验机样品的旧结果、补件独立值、重做新值属于同一样本，按样品去重，
    只采用一份；采用优先级：已核准的重做结果 > 普通已复核试验 > 已复核补件值；
  - 统计记录保留「采用来源 / 对照来源」，统计员可查到本次实际用的是 13.2
    还是已核准的重做结果。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


def parse_number(value: Any) -> float | None:
    """从 '压缩模量 Es=13.2 MPa' 之类文本中提取第一个数值；结构化数值优先。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if value is None:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", str(value).replace(",", ""))
    return float(match.group(0)) if match else None


def item_matches(item: Any, param: Any) -> bool:
    """试验项目与统计参数是否同一项：压缩试验匹配「压缩」，直剪不匹配。"""
    item_text = str(item or "")
    param_text = str(param or "").strip()
    if not param_text:
        return False
    if param_text in item_text:
        return True
    # 处理「压缩模量」对「压缩试验」、「含水率」对「含水率试验」这类包含关系
    tokens = re.findall(r"[一-龥]{2,}", param_text)
    for token in tokens:
        if token in item_text:
            return True
        if len(token) >= 3 and token[:2] in item_text:
            return True
    # 字母/数字参数（如 Es、c、φ）按原样匹配
    latin = re.findall(r"[A-Za-zφΦ]+", param_text)
    return any(token and token in item_text for token in latin)


def _fmt(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") if value == int(value) else f"{value:.3f}"


class ParameterStatService(BaseModuleService):
    MODULE = "parameter_stat"
    ENTITY = "统计成果"
    OPERATION_TERM = "提交统计"
    ACTION_HOLD = None
    LIST_FIELDS = ["统计范围", "参数名称", "样本数量", "最大值", "最小值", "标准差", "统计人", "备注说明"]
    REQUIRED_FIELDS = ["统计范围", "参数名称", "样本数量"]
    STATUS_ORDER = ["待统计", "已统计", "已复核", "需修正"]
    ACTION_RULES = {
        "提交统计": "已统计",
        "重新统计": "已统计",
        "复核通过": "已复核",
        "申请修正": "需修正",
    }
    NEGATIVE_ACTIONS = []

    # ------------------------------------------------------------------
    # 跨模块约束：提交/重新统计前必须能给出有效样本，否则返回区分原因
    # ------------------------------------------------------------------

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        if action in ("提交统计", "重新统计"):
            evaluation = self.evaluate(entry)
            if evaluation["sample_count"] == 0:
                return f"{evaluation['reason_code']}：{evaluation['reason']}"
        return None

    def _propagate_status_change(
        self, entry: dict[str, Any], action: str, target: str
    ) -> None:
        """提交/重新统计后把分布结果与采用来源写回原统计申请（不新增记录）。"""
        if action in ("提交统计", "重新统计"):
            self.apply_statistics(entry)

    # ------------------------------------------------------------------
    # 核心评估：缺项诊断 + 已复核来源归集 + 按样品去重
    # ------------------------------------------------------------------

    def resolve_borehole(self, scope: str) -> tuple[str | None, dict[str, Any] | None]:
        scope_text = str(scope or "").strip()
        if not scope_text:
            return None, None
        borehole = next(
            (r for r in store.rows("borehole_record")
             if str(r.get("钻孔编号", "")).strip() == scope_text),
            None,
        )
        if borehole:
            return str(borehole.get("钻孔编号")), borehole
        layer = next(
            (r for r in store.rows("stratum_layer")
             if str(r.get("层序编号", "")).strip() == scope_text),
            None,
        )
        if layer:
            return str(layer.get("所属钻孔", "")).strip() or None, layer
        # 大小写/空白兜底
        for bh in store.rows("borehole_record"):
            if scope_text.casefold() == str(bh.get("钻孔编号", "")).strip().casefold():
                return str(bh.get("钻孔编号")), bh
        return None, None

    def evaluate(self, entry: dict[str, Any]) -> dict[str, Any]:
        """返回一条统计申请的完整诊断与采用明细（只读，不写库）。"""
        scope = str(entry.get("统计范围", "") or "")
        param = str(entry.get("参数名称", "") or "").strip()
        borehole_id, _borehole_row = self.resolve_borehole(scope)

        result: dict[str, Any] = {
            "ok": False,
            "entry_id": entry.get("id"),
            "stat_no": entry.get("统计编号"),
            "scope": scope,
            "param_name": param,
            "borehole_id": borehole_id,
            "reason_code": None,
            "reason": None,
            "missing_kind": None,
            "sample_count": 0,
            "values": [],
            "stats": None,
            "adopted_sources": [],
            "cross_check_sources": [],
            "blocked_candidates": [],
            "samples": [],
            "all_items": [],
            "non_matching_items": [],
            "generated_at": datetime.now().isoformat(timespec="seconds"),
        }

        if not borehole_id:
            result.update(
                reason_code="param_stat_scope_not_found",
                missing_kind="scope",
                reason=f"统计范围「{scope}」既不是钻孔编号也不是地层层序编号，无法定位本孔数据，请核对统计范围。",
            )
            return result

        soil_rows = store.rows("soil_sample")
        samples = [
            r for r in soil_rows
            if str(r.get("取样钻孔", "")).strip() == borehole_id
        ]
        effective_samples = [s for s in samples if s.get("status") != "待取样"]
        result["samples"] = [
            {
                "样品编号": s.get("样品编号"),
                "status": s.get("status"),
                "领用状态": s.get("领用状态", ""),
                "归还状态": s.get("归还状态", ""),
            }
            for s in effective_samples
        ]

        if not effective_samples:
            result.update(
                reason_code="param_stat_no_sample",
                missing_kind="no_sample",
                reason=(
                    f"钻孔 {borehole_id} 尚未取样：土样采集模块没有该孔的有效样品档案"
                    f"（{len(samples)} 条待取样记录不计），无法统计「{param}」。"
                    "请先完成取样登记；未取样孔不能用任何试验结果顶替。"
                ),
            )
            return result

        sample_ids = {str(s.get("样品编号")) for s in effective_samples}
        lab_rows = [
            t for t in store.rows("lab_test")
            if str(t.get("样品编号", "")) in sample_ids
        ]
        result["all_items"] = sorted({
            str(t.get("试验项目", "")) for t in lab_rows if t.get("试验项目")
        })
        matching_lab = [
            t for t in lab_rows if item_matches(t.get("试验项目"), param)
        ]
        result["non_matching_items"] = sorted({
            str(t.get("试验项目", "")) for t in lab_rows
            if t.get("试验项目") and not item_matches(t.get("试验项目"), param)
        })

        sources: list[dict[str, Any]] = []
        blocked: list[dict[str, Any]] = []

        for lab in matching_lab:
            value = parse_number(lab.get("结果数值"))
            if value is None:
                value = parse_number(lab.get("试验结果"))
            is_redo = bool(
                lab.get("原试验编号")
                or lab.get("重做来源")
                or "重做" in str(lab.get("试验方法", ""))
                or lab.get("status") == "需重做"
            )
            candidate = {
                "source_type": "lab_test",
                "id": lab.get("id"),
                "来源编号": lab.get("试验编号"),
                "样品编号": lab.get("样品编号"),
                "试验项目": lab.get("试验项目"),
                "value": value,
                "status": lab.get("status"),
                "试验人": lab.get("试验人"),
                "日期": lab.get("试验日期"),
                "is_redo": is_redo,
                "label": f"室内试验工单 {lab.get('试验编号')}（{lab.get('试验项目')}）",
            }
            if lab.get("status") == "已复核" and value is not None:
                sources.append(candidate)
            else:
                candidate["block_reason"] = self._lab_block_reason(lab, value)
                blocked.append(candidate)

        for sup in store.rows("test_supplement"):
            if str(sup.get("钻孔编号", "")).strip() != borehole_id:
                continue
            if not (
                item_matches(sup.get("试验项目"), param)
                or item_matches(sup.get("参数名称"), param)
                or str(sup.get("参数名称", "")).strip() == param
            ):
                continue
            value = parse_number(sup.get("结果数值"))
            if value is None:
                value = parse_number(sup.get("补送结果"))
            candidate = {
                "source_type": "test_supplement",
                "id": sup.get("id"),
                "来源编号": sup.get("补件编号"),
                "回执号": sup.get("补件回执号"),
                "样品编号": sup.get("样品编号"),
                "试验项目": sup.get("试验项目") or f"{param}试验",
                "value": value,
                "status": sup.get("status"),
                "补件人": sup.get("补件人"),
                "日期": sup.get("补件日期"),
                "is_redo": False,
                "试样处置": sup.get("试样处置"),
                "label": (
                    f"试验补件 {sup.get('补件编号')}"
                    f"（回执 {sup.get('补件回执号') or '待出具'}，独立复核）"
                ),
            }
            if sup.get("status") == "已复核" and value is not None:
                sources.append(candidate)
            elif sup.get("status") != "已作废":
                candidate["block_reason"] = (
                    f"补件 {sup.get('补件编号')} 尚未完成复核（当前「{sup.get('status')}」）"
                )
                blocked.append(candidate)

        result["blocked_candidates"] = blocked

        # 按样品分组去重：同一样本的多份测量/复核只采用优先级最高的一份
        groups: dict[str, list[dict[str, Any]]] = {}
        for src in sources:
            groups.setdefault(str(src.get("样品编号") or ""), []).append(src)

        adopted: list[dict[str, Any]] = []
        cross_check: list[dict[str, Any]] = []

        def rank(src: dict[str, Any]) -> int:
            if src["source_type"] == "lab_test" and src.get("is_redo"):
                return 3  # 已核准的重做结果（原工单复核通过）
            if src["source_type"] == "lab_test":
                return 2  # 普通已复核试验
            return 1      # 已复核补件独立值（重做未完成时的合格依据）

        for sample_id, group in groups.items():
            group.sort(key=lambda s: (rank(s), str(s.get("日期") or "")), reverse=True)
            chosen = group[0]
            chosen["adopted"] = True
            chosen["采用说明"] = self._adoption_note(chosen)
            adopted.append(chosen)
            for other in group[1:]:
                other["adopted"] = False
                other["counted"] = False
                other["去重说明"] = (
                    f"与采用来源同属样品 {sample_id} 的「{param}」测量，"
                    "按有效样本去重，不与采用值一起计数"
                )
                cross_check.append(other)

        if not adopted:
            result.update(self._no_source_reason(borehole_id, param, lab_rows, matching_lab, blocked))
            return result

        values = sorted(float(s["value"]) for s in adopted)
        n = len(values)
        avg = sum(values) / n
        variance = sum((v - avg) ** 2 for v in values) / (n - 1) if n > 1 else 0.0
        stdev = variance ** 0.5
        result.update(
            ok=True,
            reason_code="param_stat_ok",
            reason=self._ok_reason(borehole_id, param, adopted, cross_check),
            missing_kind=None,
            sample_count=n,
            values=values,
            stats={
                "sample_count": n,
                "min": values[0],
                "max": values[-1],
                "mean": round(avg, 3),
                "stdev": round(stdev, 3),
                "cv_percent": round(stdev / avg * 100, 1) if avg else 0,
                "sorted_values": values,
            },
            adopted_sources=adopted,
            cross_check_sources=cross_check,
        )
        return result

    # ------------------------------------------------------------------
    # 原因归类与文案
    # ------------------------------------------------------------------

    @staticmethod
    def _lab_block_reason(lab: dict[str, Any], value: float | None) -> str:
        status = lab.get("status")
        no = lab.get("试验编号")
        if status == "已停止":
            return f"工单 {no} 已停止重做（{lab.get('停止重做原因') or '凭补件停做交还'}），不再出值"
        if status == "需重做":
            return f"旧压缩结果 {no} 已判废并申请重做（{lab.get('作废原因') or '结果异常'}），旧值不得计数"
        if status == "试验中":
            if value is None:
                return f"重做工单 {no} 试验中：原试样已领用登记，尚未出具新值"
            return f"工单 {no} 试验中已有录入值，但尚未提交/复核"
        if status == "已报告":
            return f"试验 {no} 已报告但尚未复核通过，按口径暂不入统"
        if status == "待试验":
            return f"试验 {no} 待试验，尚无结果"
        if value is None:
            return f"试验 {no} 缺少可解析数值"
        return f"试验 {no} 当前状态「{status}」不可入统"

    def _no_source_reason(
        self,
        borehole_id: str,
        param: str,
        lab_rows: list[dict[str, Any]],
        matching_lab: list[dict[str, Any]],
        blocked: list[dict[str, Any]],
    ) -> dict[str, Any]:
        redo_open = [
            c for c in blocked
            if c["source_type"] == "lab_test"
            and c.get("status") in ("试验中", "需重做")
        ]
        sup_pending = [
            c for c in blocked if c["source_type"] == "test_supplement"
        ]
        reviewed_pending = [
            c for c in blocked if c.get("status") == "已报告"
        ]

        if redo_open or sup_pending:
            details = []
            for c in redo_open:
                details.append(c["block_reason"])
            for c in sup_pending:
                details.append(c["block_reason"])
            return {
                "reason_code": "param_stat_redo_pending",
                "missing_kind": "redo_pending",
                "reason": (
                    f"钻孔 {borehole_id} 的「{param}」试验已有安排但暂无已复核结果："
                    + "；".join(details)
                    + "。可凭试验补件回执中的已复核值继续核对样本数，或等重做结果复核后重开统计。"
                ),
            }

        if reviewed_pending:
            return {
                "reason_code": "param_stat_review_pending",
                "missing_kind": "review_pending",
                "reason": (
                    f"钻孔 {borehole_id} 的「{param}」结果已报告但尚未完成复核"
                    f"（{ '、'.join(str(c['来源编号']) for c in reviewed_pending) }），"
                    "复核通过后才能进入参数统计。"
                ),
            }

        if lab_rows and not matching_lab:
            items = "、".join(sorted({str(t.get("试验项目", "")) for t in lab_rows if t.get("试验项目")}))
            return {
                "reason_code": "param_stat_parameter_mismatch",
                "missing_kind": "parameter_mismatch",
                "reason": (
                    f"钻孔 {borehole_id} 已有室内试验（{items}），但没有「{param}」项目的已复核结果；"
                    f"其他项目（如直剪）不能充作{param}样本。请针对「{param}」发起试验补件或安排重做。"
                ),
            }

        if lab_rows:
            return {
                "reason_code": "param_stat_no_valid_result",
                "missing_kind": "no_valid_result",
                "reason": (
                    f"钻孔 {borehole_id} 的「{param}」试验均未形成可入统的已复核结果，"
                    "请通过试验补件回执或重做工单补齐。"
                ),
            }

        return {
            "reason_code": "param_stat_no_test",
            "missing_kind": "no_test",
            "reason": f"钻孔 {borehole_id} 已有样品但尚无任何室内试验记录，无法统计「{param}」，请先登记试验。",
        }

    @staticmethod
    def _adoption_note(src: dict[str, Any]) -> str:
        if src["source_type"] == "test_supplement":
            return (
                f"本次采用补件回执 {src.get('回执号') or src.get('来源编号')} 的独立复核值 "
                f"{src['value']}（重做尚未完成时该值单独构成一份样本）"
            )
        if src.get("is_redo"):
            return f"本次采用原重做工单 {src.get('来源编号')} 已核准的重做结果 {src['value']}"
        return f"本次采用已复核试验 {src.get('来源编号')} 的结果 {src['value']}"

    @staticmethod
    def _ok_reason(
        borehole_id: str, param: str, adopted: list[dict[str, Any]], cross: list[dict[str, Any]]
    ) -> str:
        parts = [
            f"钻孔 {borehole_id}「{param}」按样品去重后有效样本 {len(adopted)} 份："
            + "；".join(ParameterStatService._adoption_note(s) for s in adopted)
        ]
        if cross:
            parts.append(
                "另有 " + "；".join(
                    f"{s.get('来源编号')}={s.get('value')}" for s in cross
                ) + " 为同一样品的重复/复核来源，仅作对照，不重复计数"
            )
        return "。".join(parts) + "。"

    # ------------------------------------------------------------------
    # 把评估结果写回原统计申请
    # ------------------------------------------------------------------

    def apply_statistics(self, entry: dict[str, Any]) -> dict[str, Any]:
        evaluation = self.evaluate(entry)
        if evaluation["sample_count"] == 0:
            return evaluation
        stats = evaluation["stats"]
        entry["样本数量"] = stats["sample_count"]
        entry["最大值"] = _fmt(stats["max"])
        entry["最小值"] = _fmt(stats["min"])
        entry["标准差"] = _fmt(stats["stdev"]) if stats["sample_count"] > 1 else "0"
        entry["统计依据"] = {
            "borehole_id": evaluation["borehole_id"],
            "param_name": evaluation["param_name"],
            "generated_at": evaluation["generated_at"],
            "adopted_sources": evaluation["adopted_sources"],
            "cross_check_sources": evaluation["cross_check_sources"],
            "blocked_candidates": evaluation["blocked_candidates"],
            "stats": stats,
        }
        entry["采用来源摘要"] = "；".join(
            self._adoption_note(s) for s in evaluation["adopted_sources"]
        )
        entry["最近统计时间"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        entry["备注说明"] = evaluation["reason"]
        return evaluation

    # ------------------------------------------------------------------
    # 兼容旧入口：按钻孔 + 参数做分布统计
    # ------------------------------------------------------------------

    def cross_chain_summary(self, entry_id: int | None = None) -> dict[str, Any]:
        """未指定记录时，默认取能解析到钻孔的统计申请（A42 场景），而非通用样例行。"""
        if entry_id is None:
            for row in store.rows(self.MODULE):
                if self.resolve_borehole(str(row.get("统计范围", "")))[0]:
                    entry_id = int(row.get("id", 0))
                    break
        return super().cross_chain_summary(entry_id)

    def compute_parameter_distribution(
        self, borehole_id: str, param_name: str
    ) -> dict[str, Any]:
        fake_entry = {"统计范围": borehole_id, "参数名称": param_name}
        evaluation = self.evaluate(fake_entry)
        if evaluation["sample_count"] == 0:
            return {
                "borehole_id": borehole_id,
                "param_name": param_name,
                "error": evaluation["reason"],
                "reason_code": evaluation["reason_code"],
            }
        stats = evaluation["stats"]
        return {
            "borehole_id": borehole_id,
            "param_name": param_name,
            "sample_count": stats["sample_count"],
            "min": stats["min"],
            "max": stats["max"],
            "mean": stats["mean"],
            "stdev": stats["stdev"],
            "cv_percent": stats["cv_percent"],
            "sorted_values": stats["sorted_values"],
            "adopted_sources": evaluation["adopted_sources"],
        }
