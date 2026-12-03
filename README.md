# 岩土工程勘察数据管理系统

岩土工程师、钻探技师和试验员共同管理勘察钻孔数据，记录岩土样品试验结果，核验地层分层后按勘察规范编制报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 项目登记 | `project_register` | 勘察项目 | 项目编号、项目名称、工程地点 |
| 钻孔记录 | `borehole_record` | 钻孔档案 | 钻孔编号、所属项目、钻孔深度 |
| 地层划分 | `stratum_layer` | 地层记录 | 所属钻孔、层序编号、层底深度 |
| 土样采集 | `soil_sample` | 土样档案 | 样品编号、取样钻孔、取样深度 |
| 室内试验 | `lab_test` | 试验记录 | 试验编号、样品编号、试验项目 |
| 试验补件 | `test_supplement` | 试验补件/补件回执 | 补件编号、补件回执号、钻孔编号、参数名称、补送结果、试样处置、交还凭据 |
| 原位测试 | `in_situ_test` | 测试记录 | 测试编号、测试钻孔、测试类型 |
| 岩样鉴定 | `rock_sample` | 岩样档案 | 岩样编号、取样钻孔、岩石名称 |
| 水文观测 | `groundwater_obs` | 水文记录 | 钻孔编号、初见水位、稳定水位 |
| 钻探日志 | `drilling_log` | 钻探记录 | 钻孔编号、钻进回次、进尺深度 |
| 测绘布点 | `survey_point` | 测点档案 | 测点编号、所属项目、坐标X |
| 剖面图编绘 | `profile_section` | 剖面资料 | 剖面编号、所属项目、剖面起点 |
| 承载力分析 | `bearing_capacity` | 分析结果 | 分析对象、持力层深度、承载力特征值 |
| 物探测试 | `seismic_survey` | 物探数据 | 测线编号、测试方法、测线长度 |
| 参数统计 | `parameter_stat` | 统计成果 | 统计范围、参数名称、样本数量 |
| 勘察报告 | `survey_report` | 报告编制 | 报告编号、所属项目、报告章节 |
| 质量审查 | `quality_check` | 审查记录 | 审查对象、审查类型、审查标准 |
| 仪器标定 | `equipment_calib` | 标定记录 | 仪器名称、仪器编号、标定日期 |
| 数据归档 | `data_archive` | 归档档案 | 归档对象、归档类型、数据量 |

## A42 压缩参数统计与试验补件场景

种子数据内置完整验收场景（`app/seed.py` 的 `SCENARIO_ROWS`，首次启动写入 `runtime/workbench.sqlite3`）：

- 钻孔 `A42` 有原状土样 `S-A42-01`；两项室内材料：
  - 压缩：旧工单 `LAB-A42-YS` 结果 4.6 异常已判废（`需重做`），重做工单 `LAB-A42-YZ`
    由实验员赵试验领走原试样（领用凭据 `LY-A42-20261129-01`）并在压缩仪 `YS-COMP-01`
    登记重做（登记号 `YSDJ-20261201-07`），尚未出具新值，状态 `试验中`、结果为空；
  - 直剪：`LAB-A42-ZJ` 已报告（`c=28.0kPa, φ=22.5°`），属于抗剪强度参数，不能充作压缩样本。
- 实验室补送同一试样另一份独立复核压缩值 **13.2**，登记为试验补件
  `BJ-A42-20261203-01` / 补件回执 `HZ-A42-20261203-01`，状态 `已复核`，处置 `待决定`。
- 原参数统计申请 `STAT-A42-YS`（`parameter_stat` id=4，范围 `A42`、参数 `压缩`，`待统计`）；
  另设 `STAT-A43-YS`（id=5，钻孔 `A43` 已终孔但未取样）用于核对「未取样」缺项原因。

领域口径（`app/services/parameter_stat.py`、`app/services/test_supplement.py`）：

- 参数统计按「统计范围（钻孔编号或层序编号）+ 参数项目」归集，只采用本孔该项
  **已复核** 的 `lab_test` 结果与 **已复核** 的补件值；试验项目按关键词匹配，
  `压缩` 不会匹配到 `直接剪切试验（直剪）`。
- 缺项原因结构化区分：`param_stat_no_sample`（未取样）、
  `param_stat_parameter_mismatch`（有试验但无该参数项目）、
  `param_stat_redo_pending`（重做中/补件待复核）、`param_stat_review_pending`（已报告未复核）、
  `param_stat_scope_not_found`。
- 同一试样的旧结果、补件 13.2、重做新值按样品去重，只采用一份；采用优先级为
  已核准重做结果（`lab_test` 已复核且带重做链）> 普通已复核试验 > 已复核补件独立值。
  未被采用的来源记入 `cross_check_sources` 作对照，统计记录的 `统计依据` 与 `备注说明`
  可查到本次实际用的是 13.2 还是已核准重做值。
- 重复提交同一「钻孔+参数+样品」的补件会找回同一笔未作废申请（返回原记录与回执号，不新增）。
- 补件处置：
  - `停做交还`：重做工单置 `已停止` 并记录停止原因/交还凭据，土样领用状态更新为 `已交还`
    （生成交还凭据 `JH-...`），已停止工单不能再提交报告；
  - `继续重做`：原工单保持 `试验中`，原实验员可通过 `PATCH /api/lab_test/{id}` 补录结果，
    再执行 `提交报告`、`复核通过`。

新增/扩展接口：

- `GET /api/parameter_stat/{id}/diagnosis` — 结构化缺项诊断与采用/对照来源；
- `POST /api/parameter_stat/{id}/supplement` — 从原统计发起或找回补件；
- `PATCH /api/{module}/{id}` — 在既有工单上补录/编辑登记字段（状态仍走动作接口）；
- 新模块 `test_supplement` 走统一资源路由：`GET/POST /api/test_supplement`、
  `GET/PATCH /api/test_supplement/{id}`、`POST /api/test_supplement/{id}/actions`
  （动作：`回执受理`、`复核通过`、`停做交还`、`继续重做`、`作废补件`）。
- 前端「试验补件」导航与参数统计页「缺项原因诊断 · 试验补件核对」面板、
  各行「录入结果/编辑」弹窗提供对应操作，关键元素带 `data-testid`
  （如 `diagnosis-card-4`、`diagnosis-count-4`、`adopted-source-4-0`、
  `supplement-from-stat-4`、`supplement-card-1`、`edit-row-5`、`edit-试验结果`、
  `action-5-提交报告`、`action-5-复核通过`、`action-4-重新统计`、`action-1-停做交还`）。

验收脚本（stdlib / Playwright，可复跑）：

```bash
# 服务层两条分支（临时库，直接跑领域服务）
WORKBENCH_DB=/tmp/wb_flow.sqlite3 backend/.venv/bin/python -I scripts/check_service_flow.py

# HTTP 验收：先分别起两个全新后端（continue / stop 分支各一个库）
WORKBENCH_DB=/tmp/wb_http.sqlite3 backend/.venv/bin/uvicorn app.main:app --port 8011 --app-dir backend &
backend/.venv/bin/python -I scripts/verify_http.py http://127.0.0.1:8011 continue
WORKBENCH_DB=/tmp/wb_stop.sqlite3 backend/.venv/bin/uvicorn app.main:app --port 8012 --app-dir backend &
backend/.venv/bin/python -I scripts/verify_http.py http://127.0.0.1:8012 stop

# 浏览器 UI 冒烟（需 Playwright + Chromium，脚本用 /tmp/pw-ui 里的 playwright）
node scripts/ui_smoke.mjs http://127.0.0.1:5174
```

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
