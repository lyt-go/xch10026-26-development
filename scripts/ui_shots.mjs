// 只读截图：canonical 5173（pristine 8000 库）的试验补件与参数统计页。
import { createRequire } from 'node:module'
import process from 'node:process'

const require = createRequire('/tmp/pw-ui/package.json')
const { chromium } = require('playwright')

const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const LIB_DIRS = [
  '/tmp/pw-libs/root/usr/lib/aarch64-linux-gnu',
  '/tmp/pw-libs/root/usr/lib',
  '/tmp/pw-libs/root/lib/aarch64-linux-gnu',
  '/tmp/pw-libs/root/lib',
].join(':')
const SHELL = '/home/node/.cache/ms-playwright/chromium_headless_shell-1193/chrome-linux/headless_shell'

const browser = await chromium.launch({
  executablePath: SHELL,
  headless: true,
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--font-render-hinting=none'],
  env: { ...process.env, LD_LIBRARY_PATH: `${LIB_DIRS}:${process.env.LD_LIBRARY_PATH || ''}` },
})
const page = await browser.newPage({ viewport: { width: 1440, height: 1200 } })
await page.goto(`${BASE}/test_supplement`, { waitUntil: 'networkidle' })
await page.locator('[data-testid="supplement-card-1"]').waitFor({ timeout: 15000 })
await page.waitForTimeout(600)
await page.screenshot({ path: '/tmp/shot-supplement-pristine.png', fullPage: true })
await page.goto(`${BASE}/parameter_stat`, { waitUntil: 'networkidle' })
await page.locator('[data-testid="diagnosis-card-4"]').waitFor({ timeout: 15000 })
await page.waitForTimeout(800)
await page.screenshot({ path: '/tmp/shot-stat-pristine.png', fullPage: true })
await page.goto(`${BASE}/lab_test`, { waitUntil: 'networkidle' })
await page.locator('[data-testid="row-5"]').waitFor({ timeout: 15000 })
await page.waitForTimeout(600)
await page.screenshot({ path: '/tmp/shot-lab-pristine.png', fullPage: true })
await browser.close()
console.log('shots done')
