<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
        <button v-if="showCrossFeatures" class="btn accent" data-testid="cross-chain" type="button" @click="loadCrossSummary">
          跨模块链路
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <!-- 参数统计专属：缺项原因诊断 + 从统计发起试验补件 -->
    <div v-if="meta.key === 'parameter_stat'" class="dashboard-section diagnosis-panel" data-testid="stat-diagnosis-panel">
      <h3>缺项原因诊断 · 试验补件核对</h3>
      <p class="panel-hint">
        统计口径：按「统计范围（钻孔编号或层序编号）+ 参数」只采用本孔该项<b>已复核</b>结果；
        未取样与已有试验待重做给出不同缺项原因，直剪等其他项目不能充作压缩样本；
        同一试样的旧值、补件复核值与重做值按样本去重，只计一份。
      </p>
      <div v-for="row in rows" :key="`diag-${row.id}`" class="diag-card" :data-testid="`diagnosis-card-${row.id}`">
        <div class="diag-card-head">
          <strong class="diag-title">{{ row['统计范围'] }} · {{ row['参数名称'] }}</strong>
          <span :class="diagBadgeClass(statDiagnoses[row.id])" class="badge" :data-testid="`diagnosis-badge-${row.id}`">
            {{ diagStatusText(statDiagnoses[row.id]) }}
          </span>
          <button
            class="btn small accent"
            type="button"
            :data-testid="`supplement-from-stat-${row.id}`"
            :disabled="supplementBusyId === Number(row.id)"
            @click="requestSupplement(row)"
          >
            {{ supplementBusyId === Number(row.id) ? '处理中…' : '发起/找回试验补件' }}
          </button>
        </div>
        <p class="diag-reason" :data-testid="`diagnosis-reason-${row.id}`">
          {{ statDiagnoses[row.id]?.reason || '正在读取诊断…' }}
        </p>
        <div v-if="statDiagnoses[row.id]?.sample_count" class="source-list">
          <span class="source-count" :data-testid="`diagnosis-count-${row.id}`">
            有效样本数：<b>{{ statDiagnoses[row.id].sample_count }}</b>
          </span>
          <span
            v-for="(source, idx) in statDiagnoses[row.id].adopted_sources"
            :key="`adopt-${idx}`"
            class="source-tag adopted"
            :data-testid="`adopted-source-${row.id}-${idx}`"
          >
            本次采用：{{ sourceLabel(source) }} = {{ source.value }}
          </span>
          <span
            v-for="(source, idx) in statDiagnoses[row.id].cross_check_sources"
            :key="`cross-${idx}`"
            class="source-tag cross"
            :data-testid="`cross-source-${row.id}-${idx}`"
          >
            对照不重复计：{{ sourceLabel(source) }} = {{ source.value }}
          </span>
        </div>
        <div v-else-if="statDiagnoses[row.id]" class="diag-next">
          可在下方表格对该统计执行「提交统计」；缺项时请先发起试验补件，或完成取样/重做复核。
        </div>
      </div>
      <p v-if="!rows.length" class="empty-inline">暂无统计申请。</p>
    </div>

    <!-- 试验补件专属：补件回执与已领试样处置 -->
    <div v-if="meta.key === 'test_supplement'" class="dashboard-section supplement-panel" data-testid="supplement-panel">
      <h3>补件回执 · 已领试样处置</h3>
      <p class="panel-hint">
        先打开原补件核对已领试样的处置：实验员已领走原试样并在压缩仪登记重做。
        凭合格补件值可「停做交还」（联动停止重做工单并生成交还凭据），
        也可「继续重做」（原工单仍可录入结果、提交复核）。
      </p>
      <div
        v-for="row in rows"
        :key="`sup-card-${row.id}`"
        class="supp-card"
        :data-testid="`supplement-card-${row.id}`"
        :data-status="String(row.status)"
      >
        <div class="supp-card-head">
          <strong>{{ row['补件编号'] }}</strong>
          <span :class="suppBadgeClass(String(row.status))" class="badge">{{ row.status }}</span>
          <span class="receipt-no" data-testid="supplement-receipt">补件回执：{{ row['补件回执号'] || '待出具' }}</span>
        </div>
        <div class="supp-grid">
          <span>孔/参数：{{ row['钻孔编号'] }} · {{ row['参数名称'] }}</span>
          <span>样品：{{ row['样品编号'] }}</span>
          <span>补送值：<b data-testid="supplement-value">{{ row['补送结果'] }}</b></span>
          <span>关联工单：{{ row['关联工单'] || '—' }}</span>
          <span>领用凭据：{{ row['试样领用凭据'] || '—' }}</span>
          <span>
            试样处置：
            <b :class="dispositionClass(String(row['试样处置'] || '待决定'))" data-testid="supplement-disposition">
              {{ row['试样处置'] || '待决定' }}
            </b>
          </span>
          <span v-if="row['交还凭据']">
            交还凭据：<b class="text-ok" :data-testid="`return-receipt-${row.id}`">{{ row['交还凭据'] }}</b>
          </span>
        </div>
        <p class="supp-note">{{ row['处置说明'] || row['备注说明'] }}</p>
      </div>
      <p v-if="!rows.length" class="empty-inline">暂无试验补件，可点击右上角「登记试验补件」。</p>
    </div>

    <!-- 钻孔进度看板 (borehole_record 专属) -->
    <div v-if="meta.key === 'borehole_record'" class="dashboard-section">
      <h3>钻孔进度看板</h3>
      <div class="progress-board">
        <div v-for="(bh, idx) in boreholeProgress" :key="idx" class="progress-bar-row">
          <span class="bh-label">{{ bh.id }}</span>
          <div class="progress-track">
            <div class="progress-fill" :style="{ width: bh.pct + '%', backgroundColor: bh.color }"></div>
          </div>
          <span class="bh-status">{{ bh.status }}</span>
          <span class="bh-depth">{{ bh.depth }}m</span>
        </div>
      </div>
    </div>

    <!-- 地层可视化 (stratum_layer 专属) -->
    <div v-if="meta.key === 'stratum_layer'" class="dashboard-section">
      <h3>地层柱状可视化</h3>
      <div class="stratum-viz">
        <div v-for="(layer, idx) in stratumVisualData" :key="idx" class="stratum-bar"
             :style="{ height: layer.height + 'px', backgroundColor: layer.color }">
          <span class="stratum-name">{{ layer.name }}</span>
          <span class="stratum-depth">{{ layer.depth }}m</span>
        </div>
      </div>
    </div>

    <!-- 试验数据联动 (lab_test 专属) -->
    <div v-if="meta.key === 'lab_test'" class="dashboard-section">
      <h3>试验数据联动</h3>
      <div class="test-linkage">
        <div v-for="(test, idx) in testLinkageData" :key="idx" class="linkage-card">
          <div class="linkage-header">
            <strong>{{ test.id }}</strong>
            <span :class="'badge ' + test.statusClass">{{ test.status }}</span>
          </div>
          <div class="linkage-body">
            <span>样品: {{ test.sampleId }}</span>
            <span>项目: {{ test.project }}</span>
            <span v-if="test.result">结果: {{ test.result }}</span>
          </div>
        </div>
      </div>
    </div>

    <!-- 跨模块链路摘要面板 -->
    <div v-if="crossSummary" class="dashboard-section cross-chain-panel">
      <h3>跨模块链路摘要</h3>
      <div class="chain-stats">
        <span class="chain-item">链路深度: {{ crossSummary.chain_depth }}</span>
        <span class="chain-item" :class="{ broken: !crossSummary.chain_valid }">
          {{ crossSummary.chain_valid ? '链路完整' : '链路断裂: ' + crossSummary.broken_at }}
        </span>
        <span class="chain-item">子记录: {{ crossSummary.children_count }}</span>
      </div>
      <div v-if="crossSummary.children_summary" class="children-list">
        <span v-for="(cnt, module) in crossSummary.children_summary" :key="module" class="child-tag">
          {{ module }}: {{ cnt }}
        </span>
      </div>
    </div>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)"
            @click="rowClick(row)" class="clickable-row">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>
            <span :class="statusBadge(String(row.status))">{{ row.status }}</span>
            <span v-if="row.abnormal" class="abnormal-dot" title="异常标记">!</span>
          </td>
          <td class="row-actions">
            <button
              class="link edit-link"
              type="button"
              :data-testid="`edit-row-${row.id}`"
              @click.stop="openEdit(row)"
            >
              {{ meta.key === 'lab_test' ? '录入结果' : '编辑' }}
            </button>
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click.stop="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <!-- 记录详情/联动弹窗 -->
    <div v-if="selectedRow" class="modal-backdrop" data-testid="detail-modal">
      <div class="modal wide-modal">
        <h3>{{ meta.entity }}详情 — {{ selectedRow[meta.fields[0]] }}</h3>
        <div class="detail-grid">
          <div v-for="field in meta.fields" :key="field" class="detail-field">
            <label>{{ field }}</label>
            <span>{{ selectedRow[field] || '—' }}</span>
          </div>
        </div>
        <div v-if="rowCrossChain" class="detail-chain">
          <h4>数据链路追溯</h4>
          <div class="chain-path">
            <span v-for="(node, idx) in rowCrossChain.chain" :key="idx" class="chain-node">
              {{ node.module }}
              <span v-if="idx < rowCrossChain.chain.length - 1" class="chain-arrow">&rarr;</span>
            </span>
          </div>
        </div>
        <button class="btn" type="button" @click="selectedRow = null; rowCrossChain = null">关闭</button>
      </div>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="requiredFields.includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 既有记录录入/编辑弹窗（如在重做工单上补录合格结果） -->
    <div v-if="showEdit" class="modal-backdrop" data-testid="edit-modal">
      <form class="modal" @submit.prevent="submitEdit">
        <h3>录入/编辑{{ meta.entity }} — {{ editRow?.[meta.fields[0]] }}</h3>
        <label v-for="field in meta.fields" :key="`edit-${field}`" class="create-field">
          <span>{{ field }}</span>
          <input v-model="editValues[field]" :data-testid="`edit-${field}`" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showEdit = false">取消</button>
          <button class="btn primary" data-testid="submit-edit" type="submit" :disabled="editing">
            {{ editing ? '保存中…' : '保存录入' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="noticeMessage" class="notice-text" data-testid="notice-message">{{ noticeMessage }}</span>
      <span v-if="errorMessage" class="error-text" data-testid="error-message">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, toRef, watch } from 'vue'
import { useWorkbench } from '@/composables/useWorkbench'
import {
  createSupplementForStat,
  fetchStatDiagnosis,
  updateEntry,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const moduleKeyRef = toRef(props, 'moduleKey')

const {
  meta, rows, total, errorMessage, noticeMessage, filters, filterFields,
  showCreate, creating, createValues, showCrossFeatures,
  crossSummary, selectedRow, rowCrossChain,
  stats, statusSummary, boreholeProgress, stratumVisualData,
  testLinkageData, statusBadge,
  resetFilters, exportRows, openCreate, submitCreate,
  runAction, loadCrossSummary, rowClick, reload,
} = useWorkbench(moduleKeyRef)

const requiredFields = computed<string[]>(() => meta.requiredFields ?? meta.fields.slice(0, 3))

// ---- 参数统计：逐条加载缺项诊断与采用来源 ----
const statDiagnoses = ref<Record<number, any>>({})
const supplementBusyId = ref<number | null>(null)

async function refreshStatDiagnoses() {
  if (meta.key !== 'parameter_stat') {
    statDiagnoses.value = {}
    return
  }
  const map: Record<number, any> = {}
  await Promise.all(
    rows.value.map(async (row) => {
      try {
        map[Number(row.id)] = await fetchStatDiagnosis(Number(row.id))
      } catch {
        // 单条诊断失败不阻断列表
      }
    }),
  )
  statDiagnoses.value = map
}

watch(rows, () => {
  void refreshStatDiagnoses()
})

function diagStatusText(diagnosis: any): string {
  if (!diagnosis) return '诊断中'
  if (diagnosis.ok) return `有效样本 ${diagnosis.sample_count}`
  const labels: Record<string, string> = {
    param_stat_scope_not_found: '范围无法定位',
    param_stat_no_sample: '未取样',
    param_stat_parameter_mismatch: '参数项目不匹配',
    param_stat_redo_pending: '重做待出值',
    param_stat_review_pending: '待复核',
    param_stat_no_valid_result: '无已复核结果',
    param_stat_no_test: '尚无试验',
  }
  return labels[diagnosis.reason_code] || '无有效数据'
}

function diagBadgeClass(diagnosis: any): string {
  if (!diagnosis) return 'badge pending'
  return diagnosis.ok ? 'badge done' : 'badge pending'
}

function sourceLabel(source: any): string {
  if (source.source_type === 'test_supplement') {
    return `补件回执 ${source['回执号'] || source['来源编号']}`
  }
  return `工单 ${source['来源编号']}`
}

async function requestSupplement(row: EntryRow) {
  supplementBusyId.value = Number(row.id)
  errorMessage.value = ''
  try {
    const result = await createSupplementForStat(Number(row.id))
    if (!result.ok) {
      errorMessage.value = result.message
      return
    }
    noticeMessage.value = result.message || '试验补件已登记'
    await reload()
    await refreshStatDiagnoses()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '补件申请失败'
  } finally {
    supplementBusyId.value = null
  }
}

// ---- 试验补件面板徽标 ----
function suppBadgeClass(status: string): string {
  if (status === '已复核') return 'badge done'
  if (status === '已作废') return 'badge pending'
  return 'badge in-progress'
}

function dispositionClass(disposition: string): string {
  if (disposition === '停做交还') return 'text-ok'
  if (disposition === '继续重做') return 'text-info'
  return 'text-warn'
}

// ---- 既有记录录入/编辑（原工单补录结果） ----
const showEdit = ref(false)
const editing = ref(false)
const editRow = ref<EntryRow | null>(null)
const editValues = ref<Record<string, string>>({})

function openEdit(row: EntryRow) {
  editRow.value = row
  editValues.value = Object.fromEntries(
    meta.fields.map((field) => [field, String(row[field] ?? '')]),
  )
  showEdit.value = true
}

async function submitEdit() {
  if (!editRow.value) return
  editing.value = true
  errorMessage.value = ''
  try {
    const result = await updateEntry(meta.key, Number(editRow.value.id), editValues.value)
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message || '记录已保存'
    showEdit.value = false
    await reload()
    if (meta.key === 'parameter_stat') await refreshStatDiagnoses()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '保存失败'
  } finally {
    editing.value = false
  }
}
</script>

<style scoped>
.dashboard-section {
  margin: 12px 0;
  padding: 12px 16px;
  background: var(--card-bg, #f8fafc);
  border: 1px solid var(--border-color, #e2e8f0);
  border-radius: 8px;
}
.progress-board { display: flex; flex-direction: column; gap: 8px; }
.progress-bar-row { display: flex; align-items: center; gap: 10px; }
.bh-label { min-width: 90px; font-weight: 600; font-size: 13px; }
.progress-track { flex: 1; height: 10px; background: #e5e7eb; border-radius: 5px; overflow: hidden; }
.progress-fill { height: 100%; border-radius: 5px; transition: width 0.4s; }
.bh-status { min-width: 70px; font-size: 12px; color: #6b7280; }
.bh-depth { min-width: 50px; font-size: 12px; color: #374151; text-align: right; }

.stratum-viz { display: flex; flex-direction: column-reverse; border-left: 2px solid #374151; border-bottom: 2px solid #374151; min-height: 200px; padding: 0 8px; }
.stratum-bar { display: flex; flex-direction: column; justify-content: center; align-items: center; border: 1px solid rgba(0,0,0,0.15); border-radius: 3px 3px 0 0; min-width: 120px; transition: all 0.2s; }
.stratum-bar:hover { opacity: 0.85; transform: scaleX(1.05); }
.stratum-name { font-size: 12px; font-weight: 600; color: #1f2937; }
.stratum-depth { font-size: 11px; color: #4b5563; }

.test-linkage { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 8px; }
.linkage-card { padding: 10px; background: #fff; border: 1px solid #e5e7eb; border-radius: 6px; }
.linkage-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
.linkage-body { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: #6b7280; }
.badge { padding: 1px 8px; border-radius: 10px; font-size: 11px; font-weight: 600; }
.badge.done { background: #dcfce7; color: #166534; }
.badge.in-progress { background: #dbeafe; color: #1e40af; }
.badge.pending { background: #fef3c7; color: #92400e; }

.cross-chain-panel { background: #f0fdf4; border-color: #bbf7d0; }
.chain-stats { display: flex; gap: 16px; flex-wrap: wrap; }
.chain-item { font-size: 13px; color: #374151; }
.chain-item.broken { color: #dc2626; font-weight: 600; }
.children-list { margin-top: 8px; display: flex; gap: 6px; flex-wrap: wrap; }
.child-tag { padding: 2px 8px; background: #dbeafe; border-radius: 10px; font-size: 11px; color: #1e40af; }

.wide-modal { max-width: 640px; }
.detail-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 12px 0; }
.detail-field { display: flex; flex-direction: column; }
.detail-field label { font-size: 11px; color: #9ca3af; }
.detail-field span { font-size: 14px; color: #1f2937; }
.detail-chain { margin: 12px 0; padding: 10px; background: #f0fdf4; border-radius: 6px; }
.chain-path { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; }
.chain-node { font-size: 12px; padding: 2px 6px; background: #dbeafe; border-radius: 4px; color: #1e40af; }
.chain-arrow { color: #9ca3af; margin: 0 2px; }

.clickable-row { cursor: pointer; }
.clickable-row:hover { background: #f0fdf4; }

.abnormal-dot { display: inline-block; width: 8px; height: 8px; background: #ef4444; border-radius: 50%; margin-left: 6px; vertical-align: middle; }

.badge-pending { color: #92400e; font-weight: 600; }
.badge-active { color: #1e40af; font-weight: 600; }
.badge-progress { color: #047857; font-weight: 600; }
.badge-done { color: #6b7280; }

/* 参数统计诊断面板 */
.diagnosis-panel { background: #f4f8f5; border-color: #bcd6c6; }
.panel-hint { margin: 4px 0 10px; font-size: 12px; color: #50665e; line-height: 1.7; }
.diag-card { background: #fff; border: 1px solid var(--border-color, #cfdbd5); border-radius: 8px; padding: 10px 14px; margin-bottom: 10px; }
.diag-card-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.diag-title { font-size: 14px; color: #192e27; }
.diag-card-head .badge { font-size: 11px; }
.btn.small { min-height: 32px; padding: 3px 12px; font-size: 12px; }
.btn.accent { background: #175849; border-color: #175849; color: #fff; }
.btn.accent:disabled { opacity: 0.6; cursor: wait; }
.diag-reason { margin: 8px 0 6px; font-size: 13px; color: #374151; line-height: 1.6; }
.source-list { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.source-count { font-size: 13px; color: #192e27; margin-right: 4px; }
.source-tag { padding: 2px 10px; border-radius: 12px; font-size: 12px; }
.source-tag.adopted { background: #dcfce7; color: #166534; font-weight: 600; }
.source-tag.cross { background: #eef2ff; color: #3730a3; }
.diag-next { font-size: 12px; color: #6b7280; margin-top: 4px; }

/* 试验补件面板 */
.supplement-panel { background: #f6f8fc; border-color: #c7d6e8; }
.supp-card { background: #fff; border: 1px solid var(--border-color, #d8dee6); border-radius: 8px; padding: 10px 14px; margin-bottom: 10px; }
.supp-card-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.receipt-no { font-size: 12px; color: #1e40af; font-weight: 600; }
.supp-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 6px 16px; margin: 8px 0; font-size: 12.5px; color: #374151; }
.supp-note { margin: 6px 0 0; font-size: 12px; color: #6b7280; line-height: 1.6; }
.text-ok { color: #166534; }
.text-info { color: #1e40af; }
.text-warn { color: #92400e; }
.empty-inline { font-size: 13px; color: #6b7280; padding: 8px 0; }

.notice-text { color: #166534; font-weight: 600; }
.edit-link { font-size: 12px; font-weight: 600; white-space: nowrap; }
</style>