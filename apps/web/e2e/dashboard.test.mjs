import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { mkdir, readFile } from 'node:fs/promises'
import { join } from 'node:path'
import test from 'node:test'
import { chromium } from 'playwright-core'

// Opt-in local journey. Point this only at an isolated instance. It writes real workflows.
test(
  'repository review from sign-in through evidence and failure inspection',
  { timeout: 150000 },
  async (t) => {
    const { IG_E2E_CREDENTIALS, IG_SCREEN_DIR, IG_E2E_OLLAMA } = process.env
    const account = IG_E2E_CREDENTIALS
      ? JSON.parse(await readFile(IG_E2E_CREDENTIALS, 'utf8'))
      : { email: randomUUID() + '@example.org', password: randomUUID() }
    const browser = await chromium.launch({ channel: 'chrome' })
    t.after(() => browser.close())
    const page = await browser.newPage({ viewport: { width: 1536, height: 1000 } })
    page.setDefaultTimeout(10000)
    const errors = [],
      events = []
    page.on('pageerror', (error) => errors.push(error.message))
    page.on('websocket', (ws) => {
      if (ws.url().includes('/stream?'))
        ws.on('framereceived', ({ payload }) => events.push(...JSON.parse(payload).items))
    })
    page.on('response', (res) => {
      if (res.status() >= 400 && !res.url().endsWith('/auth/me'))
        console.log(new URL(res.url()).pathname, res.status())
    })
    const button = (name) => page.getByRole('button', { name, exact: true })
    const navigate = (name) =>
      page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name, exact: true }).click()
    async function capture(name) {
      if (!IG_SCREEN_DIR) return
      await mkdir(IG_SCREEN_DIR, { recursive: true })
      await page.screenshot({ path: join(IG_SCREEN_DIR, name + '.png'), animations: 'disabled' })
    }
    async function template() {
      await navigate('Workflows')
      await page.getByRole('link', { name: 'Repository template' }).click()
      await page.locator('[data-key="architecture"]').click()
      assert.equal(await page.locator('.step').count(), 6)
      await page.locator('.react-flow__edge-path').nth(6).waitFor({ state: 'attached' })
      assert.equal(await page.getByLabel('Analysis topic').inputValue(), 'architecture')
      await button('Run settings').click()
      if (IG_E2E_OLLAMA === '1') await page.getByLabel('Inference provider').selectOption('ollama')
    }
    const noOverflow = async () =>
      assert.ok(
        await page.evaluate(
          () => globalThis.document.documentElement.scrollWidth <= globalThis.innerWidth,
        ),
      )
    try {
      await page.goto('http://127.0.0.1:5173/')
      if (!IG_E2E_CREDENTIALS) await button('Create account').click()
      await page.getByLabel('Email address').fill(account.email)
      await page.getByLabel('Password').fill(account.password)
      await page.locator('form .primary').click()
      await page.getByRole('heading', { name: 'Overview' }).waitFor()
      const operator = (await page.locator('.top').innerText()).toLowerCase().includes('operator')
      await template()
      await button('Validate').click()
      await page.getByText(/Valid workflow/).waitFor()
      await button('Save draft').click()
      await page.getByText(/Saved draft/).waitFor()
      await page.locator('[data-key="architecture"]').click()
      await page.locator('.react-flow__edge-path').nth(6).waitFor({ state: 'attached' })
      await capture('studio')
      await button('Run workflow').click()
      await page.locator('.timeline details').first().waitFor()
      await page
        .locator('.step.RUNNING')
        .first()
        .waitFor({ timeout: 3000 })
        .then(
          () => capture('live'),
          (e) => {
            if (e.name !== 'TimeoutError') throw e
          },
        )
      await button('View report').waitFor({ timeout: 60000 })
      await page.getByText('Recorded', { exact: true }).waitFor()
      assert.ok(events.some((e) => e.kind === 'agent.result'))
      if (operator) assert.ok(events.some((e) => e.kind === 'lease.acquired'))
      await page.locator('[data-key="architecture"]').click()
      await button('Attempts').click()
      await page.locator('.attempt').first().waitFor()
      await button('Result').click()
      await page.locator('.inspector pre').waitFor()
      await page.locator('.react-flow__edge-path').nth(6).waitFor({ state: 'attached' })
      await button('Details').click()
      await noOverflow()
      await capture('monitor')
      console.log(
        'Execution',
        await page.locator('.page-title').innerText(),
        events.length,
        'streamed events',
      )
      await button('Inference').click()
      await page.locator('.call summary').first().click()
      await page.getByText('Policy', { exact: true }).first().waitFor()
      const calls = await page.locator('.call').allInnerTexts()
      assert.ok(
        calls.length > 0 &&
          calls.every((s) => s.includes(IG_E2E_OLLAMA === '1' ? 'Ollama' : 'Simulated')),
      )
      console.log(
        'Calls',
        calls.map((s) => s.split('Policy')[0].trim()),
      )
      await button('View report').click()
      for (const claim of [
        'Declared component is ledger-reader.',
        'Declared PostgreSQL version is 17.',
      ])
        await page.locator('.findings section').first().getByText(claim, { exact: true }).waitFor()
      await page.locator('.findings section').last().locator('.finding').first().waitFor()
      await page.locator('.finding summary').first().click()
      console.log('Report', await page.locator('.findings').innerText())
      await capture('report')
      await page.setViewportSize({ width: 390, height: 844 })
      await noOverflow()
      await button('Monitor').click()
      await page.locator('.step').first().waitFor()
      await noOverflow()
      await page.setViewportSize({ width: 1536, height: 1000 })
      await template()
      await page.getByLabel('Workflow name').fill('Budget boundary review')
      await page.getByLabel(/Token budget/).fill('1')
      // A default claim can be served free from cache, even on a one-token budget.
      await page.locator('[data-key="performance"]').click()
      await page.getByLabel(/Hypothesis/).fill('A fresh measurement is required for performance.')
      await button('Run workflow').click()
      await page.locator('.heading').getByText('Failed').waitFor({ timeout: 30000 })
      await button('Recovery').click()
      await page.locator('.letter').first().waitFor()
      console.log('Dead letter', await page.locator('.letter').first().innerText())
      await button('Inference').click()
      await page
        .locator('.failure')
        .filter({ hasText: /token budget/i })
        .first()
        .waitFor()
      await navigate('Workers & queue')
      if (operator) {
        await page.locator('tbody tr').first().waitFor()
        console.log('Worker', await page.locator('tbody tr').first().innerText())
        await navigate('Inference')
        await page.getByText('Usage by revision').waitFor()
        if (IG_E2E_OLLAMA === '1')
          await page.locator('.model-row').getByText('Healthy').first().waitFor()
      } else await page.getByText(/Infrastructure metrics require/).waitFor()
      await navigate('Overview')
      await page.locator('tbody tr').first().waitFor()
      if (operator)
        await page
          .getByText(/free slot/)
          .first()
          .waitFor()
      await capture('overview')
      await button('Sign out').click()
      await page.getByRole('heading', { name: 'Sign in' }).waitFor()
      assert.deepEqual(errors, [])
    } catch (e) {
      console.log('Dashboard alerts', await page.getByRole('alert').allTextContents(), errors)
      console.log('Screen', (await page.locator('main').innerText()).slice(0, 750))
      throw e
    }
  },
)
