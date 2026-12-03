// 浏览器端验收冒烟：通过真实 Chromium 驱动 Vue 工作台，走 A42 继续重做分支。
// 用法：node /workspace/scripts/ui_smoke.mjs [baseUrl]
import { createRequire } from 'node:module'
import process from 'node:process'

const require = createRequire('/tmp/pw-ui/package.json')
const { chromium } = require('playwright')

const BASE = process.argv[2] || 'http://127.0.0.1:5174'
const LIB_DIRS = [
  '/tmp/pw-libs/root/usr/lib/aarch64-linux-gnu',
  '/tmp/pw-libs/root/usr/lib',
  '/tmp/pw-libs/root/lib/aarch64-linux-gnu',
  '/tmp/pw-libs/root/lib',
].join(':')
const SHELL = '/home/node/.cache/ms-playwright/chromium_headless_shell-1193/chrome-linux/headless_shell'

const failures = []
function check(name, cond, detail = '') {
  if (cond) {
    console.log(`PASS  ${name}`)
  } else {
    failures.push(name)
    console.log(`FAIL  ${name}  ${detail}`)
  }
}

const browser = await chromium.launch({
  executablePath: SHELL,
  headless: true,
  args: ['--no-sandbox', '--disable-dev-shm-usage'],
  env: { ...process.env, LD_LIBRARY_PATH: `${LIB_DIRS}:${process.env.LD_LIBRARY_PATH || ''}` },
})
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
page.on('console', (msg) => {
  if (msg.type() === 'error') console.log('  [browser-console-error]', msg.text().slice(0, 300))
})
page.on('pageerror', (err) => console.log('  [pageerror]', String(err).slice(0, 300)))

try {
  // ---- 1. 试验补件页：打开原补件核对回执与已领试样处置 ----
  await page.goto(`${BASE}/test_supplement`, { waitUntil: 'networkidle' })
  const card = page.locator('[data-testid="supplement-card-1"]')
  await card.waitFor({ timeout: 15000 })
  const cardText = await card.innerText()
  check('补件卡片显示补件编号', cardText.includes('BJ-A42-20261203-01'), cardText.slice(0, 120))
  check('补件卡片显示回执号', cardText.includes('HZ-A42-20261203-01'))
  check('补件卡片显示13.2', cardText.includes('13.2'))
  check('补件卡片显示待决定处置', cardText.includes('待决定'))
  check('补件卡片关联原工单与领用凭据', cardText.includes('LAB-A42-YZ') && cardText.includes('LY-A42-20261129-01'))

  // 行点击打开详情弹窗
  await page.locator('[data-testid="row-1"]').first().click()
  const modal = page.locator('[data-testid="detail-modal"]')
  await modal.waitFor({ timeout: 5000 })
  const modalText = await modal.innerText()
  check('详情弹窗含补送结果13.2与处置说明', modalText.includes('13.2') && modalText.includes('压缩仪'))
  await page.keyboard.press('Escape')
  await modal.locator('button:has-text("关闭")').click().catch(() => {})
  await page.waitForTimeout(300)

  // 自定义处置按钮存在
  check('补件行有停做交还按钮', await page.locator('[data-testid="action-1-停做交还"]').count() === 1)
  check('补件行有继续重做按钮', await page.locator('[data-testid="action-1-继续重做"]').count() === 1)

  // ---- 2. 参数统计页：初始诊断已用13.2得到样本数1；A43 区分未取样 ----
  await page.goto(`${BASE}/parameter_stat`, { waitUntil: 'networkidle' })
  await page.locator('[data-testid="diagnosis-card-4"]').waitFor({ timeout: 15000 })
  const count4 = (await page.locator('[data-testid="diagnosis-count-4"]').innerText()).replace(/\s/g, '')
  check('A42 诊断有效样本数=1', count4.includes('1'), count4)
  const adopted0 = await page.locator('[data-testid="adopted-source-4-0"]').innerText()
  check('诊断采用补件回执13.2', adopted0.includes('13.2') && adopted0.includes('HZ-A42-20261203-01'), adopted0)
  const reason43 = await page.locator('[data-testid="diagnosis-reason-5"]').innerText()
  check('A43 诊断原因为未取样', reason43.includes('param_stat_no_sample') === false && reason43.includes('尚未取样'), reason43.slice(0, 80))

  // 从原统计提交 A42 压缩参数 -> 表格样本数量落为 1
  await page.locator('[data-testid="action-4-提交统计"]').click()
  await page.locator('[data-testid="notice-message"]').waitFor({ timeout: 10000 })
  const notice1 = await page.locator('[data-testid="notice-message"]').innerText()
  check('提交统计成功提示', notice1.includes('已提交统计'), notice1)
  const row4Text = await page.locator('[data-testid="row-4"]').innerText()
  check('原统计表格样本数量=1且最大值13.2', /A42[\s\S]*?压缩[\s\S]*?1[\s\S]*?13\.2/.test(row4Text), row4Text.replace(/\n/g, ' | ').slice(0, 200))

  // 一键发起/找回补件应找回同一笔
  await page.locator('[data-testid="supplement-from-stat-4"]').click()
  await page.waitForTimeout(800)
  const notice2 = await page.locator('[data-testid="notice-message"]').innerText()
  check('从统计发起补件找回同一回执', notice2.includes('找回同一笔') && notice2.includes('HZ-A42-20261203-01'), notice2)
  const supTotal = await page.request.get(`${BASE}/api/test_supplement?size=200`).then((r) => r.json())
  check('补件总数仍为1（UI重复点击不新增）', supTotal.total === 1, String(supTotal.total))

  // A43 提交被拒，页脚显示区分原因
  await page.locator('[data-testid="action-5-提交统计"]').click()
  const errBox = page.locator('[data-testid="error-message"]')
  await errBox.waitFor({ timeout: 10000 })
  const errText = await errBox.innerText()
  check('A43 提交失败且提示未取样原因码', errText.includes('param_stat_no_sample') && errText.includes('尚未取样'), errText.slice(0, 120))

  // ---- 3. 室内试验：原工单录入合格值 -> 提交报告 -> 复核通过 ----
  await page.goto(`${BASE}/lab_test`, { waitUntil: 'networkidle' })
  await page.locator('[data-testid="row-5"]').waitFor({ timeout: 15000 })
  const row5Before = await page.locator('[data-testid="row-5"]').innerText()
  check('原工单 LAB-A42-YZ 初始为试验中且结果为空', row5Before.includes('LAB-A42-YZ') && row5Before.includes('试验中'))

  await page.locator('[data-testid="edit-row-5"]').click()
  await page.locator('[data-testid="edit-modal"]').waitFor({ timeout: 5000 })
  await page.locator('[data-testid="edit-试验结果"]').fill('压缩值 13.8（重做合格）')
  await page.locator('[data-testid="submit-edit"]').click()
  await page.locator('[data-testid="notice-message"]').waitFor({ timeout: 10000 })
  const editNotice = await page.locator('[data-testid="notice-message"]').innerText()
  check('工单结果保存成功', editNotice.includes('已更新'), editNotice)
  const row5AfterEdit = await page.locator('[data-testid="row-5"]').innerText()
  check('录入值显示在原工单', row5AfterEdit.includes('13.8'))

  await page.locator('[data-testid="action-5-提交报告"]').click()
  await page.locator('[data-testid="notice-message"]').filter({ hasText: '已提交报告' }).waitFor({ timeout: 10000 })
  check('UI 提交报告成功', true)
  await page.locator('[data-testid="action-5-复核通过"]').click()
  await page.locator('[data-testid="notice-message"]').filter({ hasText: '已复核通过' }).waitFor({ timeout: 10000 })
  const row5Reviewed = await page.locator('[data-testid="row-5"]').innerText()
  check('工单状态变为已复核', row5Reviewed.includes('已复核'))

  // ---- 4. 重开原统计：仍只采用一份，且改用核准重做值13.8，13.2仅对照 ----
  await page.goto(`${BASE}/parameter_stat`, { waitUntil: 'networkidle' })
  await page.locator('[data-testid="diagnosis-card-4"]').waitFor({ timeout: 15000 })
  await page.locator('[data-testid="action-4-重新统计"]').click()
  await page.locator('[data-testid="notice-message"]').filter({ hasText: '已重新统计' }).waitFor({ timeout: 10000 })
  await page.waitForTimeout(1200) // 等待列表重载与诊断刷新
  const countAfter = (await page.locator('[data-testid="diagnosis-count-4"]').innerText()).replace(/\s/g, '')
  check('重开后样本数仍=1', countAfter.includes('1'), countAfter)
  const adoptedAfter = await page.locator('[data-testid="adopted-source-4-0"]').innerText()
  check('重开后采用已核准重做工单13.8', adoptedAfter.includes('LAB-A42-YZ') && adoptedAfter.includes('13.8'), adoptedAfter)
  const crossAfter = await page.locator('[data-testid="cross-source-4-0"]').innerText()
  check('13.2补件作为对照不重复计数', crossAfter.includes('13.2') && crossAfter.includes('对照'), crossAfter)
  const row4After = await page.locator('[data-testid="row-4"]').innerText()
  check('原统计行备注可查到实际采用重做来源', row4After.includes('LAB-A42-YZ') && row4After.includes('13.8'))

  await page.screenshot({ path: '/tmp/ui-smoke-parameter-stat.png', fullPage: true })
  await page.goto(`${BASE}/test_supplement`, { waitUntil: 'networkidle' })
  await page.screenshot({ path: '/tmp/ui-smoke-supplement.png', fullPage: true })
} catch (err) {
  failures.push(`exception: ${String(err).slice(0, 200)}`)
  console.log('FATAL', err)
  await page.screenshot({ path: '/tmp/ui-smoke-error.png', fullPage: true }).catch(() => {})
} finally {
  await browser.close()
}

console.log(`\nUI SMOKE: ${failures.length === 0 ? 'ALL PASSED' : `FAILURES ${failures.join('; ')}`}`)
process.exit(failures.length === 0 ? 0 : 1)
