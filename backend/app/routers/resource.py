"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务。

跨模块增强端点：
  GET /api/cross/chain/{module}/{entry_id}  — 全链路追溯
  GET /api/cross/summary/{module}           — 模块数据汇总
  GET /api/borehole/{bh_id}/chain           — 钻孔完整数据链路
  GET /api/report/{report_id}/completeness  — 报告完备度
  GET /api/equipment/readiness              — 设备就绪状态
  GET /api/quality/audit                    — 质量审计
"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import ActionPayload, ActionResult, EntryPayload, PageResult
from app.services import service_for
from app.services.borehole_record import BoreholeRecordService
from app.services.survey_report import SurveyReportService
from app.services.equipment_calib import EquipmentCalibService
from app.services.quality_check import QualityCheckService
from app.services.parameter_stat import ParameterStatService
from app.services.test_supplement import TestSupplementService

router = APIRouter(prefix="/api", tags=["业务资源"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


# ---- 基础CRUD ----

@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing, message = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=message or f"{service.ENTITY}已登记", entry=entry)


@router.patch("/{module}/{entry_id}", response_model=ActionResult)
def update_entry(module: str, entry_id: int, payload: EntryPayload) -> ActionResult:
    """在既有工单/记录上补录或编辑登记字段（状态流转仍走动作接口）。"""
    service = require_service(module)
    entry, error = service.update_entry(entry_id, payload.values)
    if error:
        return ActionResult(ok=False, message=error)
    return ActionResult(ok=True, message=f"{service.ENTITY}已更新", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    entry, message = service.run_action(entry_id, payload.action.strip(), payload.remark)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


# ---- 参数统计：缺项原因诊断与试验补件 ----

@router.get("/parameter_stat/{entry_id}/diagnosis")
def parameter_stat_diagnosis(entry_id: int) -> dict[str, Any]:
    """诊断一条参数统计申请在当前数据下为何（或如何）取得样本。

    返回结构化缺项原因（未取样 / 参数项目不匹配 / 重做待出值 / 待复核），
    以及本次实际采用的已复核结果来源（补件回执 13.2 或核准重做值）。
    """
    service = ParameterStatService()
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在")
    return service.evaluate(entry)


@router.post("/parameter_stat/{entry_id}/supplement", response_model=ActionResult)
def create_supplement_from_stat(
    entry_id: int, payload: EntryPayload | None = None
) -> ActionResult:
    """从原参数统计申请发起（或找回同一笔待处理的）试验补件。"""
    stat_service = ParameterStatService()
    stat = stat_service.get_entry(entry_id)
    if stat is None:
        raise HTTPException(status_code=404, detail=f"参数统计 {entry_id} 不存在")
    diagnosis = stat_service.evaluate(stat)
    supplement_service = TestSupplementService()

    sample_id = ""
    if diagnosis.get("samples"):
        sample_id = str(diagnosis["samples"][0].get("样品编号") or "")
    values: dict[str, Any] = {
        "关联统计": stat.get("统计编号") or f"参数统计#{entry_id}",
        "关联统计ID": entry_id,
        "钻孔编号": diagnosis.get("borehole_id") or stat.get("统计范围", ""),
        "参数名称": stat.get("参数名称", ""),
        "样品编号": sample_id,
        "试验项目": f"{stat.get('参数名称', '')}试验",
        "补件类型": "参数统计追件",
    }
    if payload and payload.values:
        values.update({k: v for k, v in payload.values.items() if v not in (None, "")})

    entry, missing, message = supplement_service.create_entry(values)
    if missing:
        return ActionResult(ok=False, message=f"补件申请缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=message or "试验补件已登记", entry=entry)


# ---- 跨模块增强端点 ----

@router.get("/cross/chain/{module}/{entry_id}")
def cross_chain(module: str, entry_id: int) -> dict[str, Any]:
    """全链路追溯：从指定记录追溯到顶级的完整体链路。"""
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在")
    return service.validate_full_chain(entry)


@router.get("/cross/summary/{module}")
def cross_summary(
    module: str,
    entry_id: int | None = Query(default=None),
) -> dict[str, Any]:
    """模块跨模块数据汇总。"""
    service = require_service(module)
    return service.cross_chain_summary(entry_id)


@router.get("/borehole/{borehole_id}/chain")
def borehole_chain(borehole_id: str) -> dict[str, Any]:
    """钻孔完整数据链路查询。"""
    service = BoreholeRecordService()
    return service.query_borehole_with_chain(borehole_id)


@router.get("/report/{report_id}/completeness")
def report_completeness(report_id: int) -> dict[str, Any]:
    """报告完备度评估。"""
    service = SurveyReportService()
    return service.generate_report_summary(report_id)


@router.get("/equipment/readiness")
def equipment_readiness() -> dict[str, Any]:
    """设备就绪状态。"""
    service = EquipmentCalibService()
    return service.check_equipment_readiness()


@router.get("/quality/audit")
def quality_audit() -> dict[str, Any]:
    """全模块质量审计。"""
    service = QualityCheckService()
    return service.audit_all_modules()