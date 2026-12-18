import http from 'node:http';
import { createRequire } from 'node:module';
import path from 'node:path';
import readline from 'node:readline';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const playwrightPath = require.resolve('playwright', { paths: [path.resolve(__dirname, '..')] });
const { chromium } = require(playwrightPath);

const IDLE_MS = 10 * 60 * 1000;
let config = { token: '', headless: false, parentPid: 0 };
let browser = null;
let context = null;
let page = null;
const consoleMessages = [];
const pageErrors = [];
let lastActivity = Date.now();
let shuttingDown = false;

function resetIdle() {
  lastActivity = Date.now();
}

function attachPageListeners(targetPage) {
  targetPage.on('console', (msg) => {
    consoleMessages.push({ type: msg.type(), text: msg.text() });
    if (consoleMessages.length > 250) consoleMessages.shift();
  });
  targetPage.on('pageerror', (err) => {
    pageErrors.push({ message: String(err && err.stack ? err.stack : err) });
    if (pageErrors.length > 100) pageErrors.shift();
  });
}

async function ensurePage() {
  if (!browser || !browser.isConnected()) {
    const failures = [];
    const launchOpts = {
      headless: Boolean(config.headless),
      chromiumSandbox: true,
    };
    const channels = process.env.INDRA_BROWSER_CHANNEL
      ? [process.env.INDRA_BROWSER_CHANNEL]
      : ['chrome', 'msedge', undefined];
    for (const channel of channels) {
      try {
        browser = await chromium.launch(channel ? { ...launchOpts, channel } : launchOpts);
        break;
      } catch (err) {
        failures.push(String(err?.message || err).split('\n')[0]);
      }
    }
    if (!browser) {
      throw new Error('Could not launch Chrome, Edge, or Chromium via Playwright: ' + failures.join(' | '));
    }
    context = await browser.newContext({ viewport: { width: 1366, height: 860 } });
    page = await context.newPage();
    attachPageListeners(page);
  } else if (!page || page.isClosed()) {
    if (!context) context = await browser.newContext({ viewport: { width: 1366, height: 860 } });
    page = await context.newPage();
    attachPageListeners(page);
  }
  return page;
}

function resolveRefLocator(targetPage, rawRef) {
  const cleaned = String(rawRef || '').trim();
  const refId = cleaned.startsWith('@') ? cleaned.slice(1) : cleaned;
  if (/^e\d+$/i.test(refId)) {
    return targetPage.locator(`[data-indra-ref="${refId}"]`).first();
  }
  return targetPage
    .getByRole('button', { name: cleaned })
    .or(targetPage.getByRole('link', { name: cleaned }))
    .or(targetPage.locator(cleaned))
    .first();
}

async function buildSnapshot(targetPage, compact) {
  const result = await targetPage.evaluate((isCompact) => {
    for (const el of document.querySelectorAll('[data-indra-ref]')) {
      el.removeAttribute('data-indra-ref');
    }
    const isVisible = (el) => {
      if (!(el instanceof Element)) return false;
      const style = window.getComputedStyle(el);
      if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
      const rect = el.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0;
    };

    const interactiveSelector = [
      'a[href]',
      'button',
      'input:not([type="hidden"])',
      'textarea',
      'select',
      'summary',
      '[role="button"]',
      '[role="link"]',
      '[role="textbox"]',
      '[role="checkbox"]',
      '[role="radio"]',
      '[role="tab"]',
      '[role="menuitem"]',
      '[contenteditable="true"]',
      '[onclick]',
    ].join(',');

    let counter = 0;
    const refs = {};
    const lines = [];
    const seen = new Set();

    const title = document.title || '';
    const href = window.location.href || '';
    lines.push(`[Page] ${title ? JSON.stringify(title) + ' ' : ''}${href}`);

    const headings = Array.from(document.querySelectorAll('h1,h2,h3')).filter(isVisible).slice(0, 12);
    for (const h of headings) {
      const txt = (h.innerText || h.textContent || '').replace(/\s+/g, ' ').trim();
      if (txt) lines.push(`- heading ${JSON.stringify(txt.slice(0, 160))}`);
    }

    const candidates = Array.from(document.querySelectorAll(interactiveSelector));
    for (const el of candidates) {
      if (seen.has(el) || !isVisible(el)) continue;
      seen.add(el);
      counter += 1;
      const refId = `e${counter}`;
      el.setAttribute('data-indra-ref', refId);

      const tag = el.tagName.toLowerCase();
      const role = el.getAttribute('role')
        || (tag === 'a' ? 'link'
          : tag === 'button' ? 'button'
          : tag === 'select' ? 'combobox'
          : tag === 'textarea' ? 'textbox'
          : tag === 'input' ? (el.getAttribute('type') || 'textbox')
          : tag);
      const label = (
        el.getAttribute('aria-label')
        || el.getAttribute('title')
        || el.getAttribute('placeholder')
        || (el.labels && el.labels[0] ? el.labels[0].innerText : '')
        || el.innerText
        || el.getAttribute('value')
        || ''
      ).replace(/\s+/g, ' ').trim().slice(0, 140);

      let extra = '';
      if (tag === 'a' && el.getAttribute('href')) {
        extra = ` href=${JSON.stringify(el.getAttribute('href').slice(0, 140))}`;
      } else if ((tag === 'input' || tag === 'textarea' || tag === 'select') && 'value' in el) {
        const type = (el.getAttribute('type') || '').toLowerCase();
        if (type === 'password') extra = ' value="[redacted]"';
        else if (el.value) extra = ` value=${JSON.stringify(String(el.value).slice(0, 80))}`;
      }

      refs[refId] = { role, name: label };
      lines.push(`- ${role} ${JSON.stringify(label)}${extra} [@${refId}]`);
      if (counter >= 200) break;
    }

    const bodyText = (document.body ? document.body.innerText : '').replace(/\n{3,}/g, '\n\n').trim();
    const maxBody = isCompact ? 1800 : 10000;
    if (bodyText) {
      lines.push('');
      lines.push('--- Visible Text ---');
      lines.push(bodyText.slice(0, maxBody));
    }
    return { snapshot: lines.join('\n'), refs };
  }, compact);
  return result;
}

async function handleCommand(command, args = []) {
  resetIdle();
  if (command === 'close') {
    await shutdown();
    return { success: true, data: {} };
  }
  if (command === 'open') {
    const url = args[0];
    if (!url) return { success: false, error: 'Missing target URL.' };
    const p = await ensurePage();
    await p.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await p.waitForTimeout(150);
    await p.bringToFront().catch(() => {});
    return {
      success: true,
      data: {
        url: p.url(),
        title: await p.title().catch(() => ''),
      },
    };
  }
  const p = await ensurePage();
  if (command === 'snapshot') {
    const compact = args.includes('-c');
    const snap = await buildSnapshot(p, compact);
    return { success: true, data: snap };
  }
  if (command === 'click') {
    const target = args[0];
    if (!target) return { success: false, error: 'Missing ref to click.' };
    const loc = resolveRefLocator(p, target);
    await loc.scrollIntoViewIfNeeded({ timeout: 5000 }).catch(() => {});
    await loc.click({ timeout: 10000 });
    await p.waitForLoadState('domcontentloaded', { timeout: 3000 }).catch(() => {});
    await p.waitForTimeout(120);
    return { success: true, data: { clicked: target, url: p.url() } };
  }
  if (command === 'fill') {
    const target = args[0];
    const text = args[1] ?? '';
    if (!target) return { success: false, error: 'Missing ref to fill.' };
    const loc = resolveRefLocator(p, target);
    await loc.scrollIntoViewIfNeeded({ timeout: 5000 }).catch(() => {});
    await loc.fill(String(text), { timeout: 10000 });
    return { success: true, data: { element: target } };
  }
  if (command === 'scroll') {
    const direction = args[0] === 'up' ? 'up' : 'down';
    const amount = Number(args[1] || 500) || 500;
    await p.evaluate(({ dir, px }) => window.scrollBy(0, dir === 'up' ? -px : px), { dir: direction, px: amount });
    return { success: true, data: { scrolled: direction } };
  }
  if (command === 'back') {
    await p.goBack({ waitUntil: 'domcontentloaded', timeout: 15000 }).catch(() => null);
    return { success: true, data: { url: p.url() } };
  }
  if (command === 'press') {
    const key = args[0];
    if (!key) return { success: false, error: 'Missing key to press.' };
    await p.keyboard.press(String(key));
    await p.waitForTimeout(100);
    return { success: true, data: { pressed: key } };
  }
  if (command === 'console') {
    const clear = args.includes('--clear');
    const out = consoleMessages.slice();
    if (clear) consoleMessages.length = 0;
    return { success: true, data: { messages: out } };
  }
  if (command === 'errors') {
    const clear = args.includes('--clear');
    const out = pageErrors.slice();
    if (clear) pageErrors.length = 0;
    return { success: true, data: { errors: out } };
  }
  if (command === 'eval') {
    const expr = args[0] ?? '';
    const evalOut = await p.evaluate((source) => {
      const fn = new Function(`"use strict"; return (${source});`);
      let val;
      try {
        val = fn();
      } catch {
        val = new Function(`"use strict"; ${source}`)();
      }
      if (val === undefined) return 'undefined';
      if (typeof val === 'string') return val;
      return JSON.stringify(val);
    }, String(expr));
    return { success: true, data: { result: evalOut } };
  }
  if (command === 'screenshot') {
    const fullPage = args.includes('--full');
    const targetPath = args.filter((a) => !a.startsWith('--')).pop();
    if (!targetPath) return { success: false, error: 'Missing screenshot output path.' };
    await p.screenshot({ path: targetPath, fullPage });
    return { success: true, data: { path: targetPath } };
  }
  if (command === 'get') {
    const what = String(args[0] || '').toLowerCase();
    if (what === 'url') return { success: true, data: { url: p.url() } };
    if (what === 'title') return { success: true, data: { title: await p.title() } };
    return { success: false, error: `Unsupported get target: ${what}` };
  }
  return { success: false, error: `Unknown browser command: ${command}` };
}

async function shutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  try { await context?.close(); } catch {}
  try { await browser?.close(); } catch {}
  process.exit(0);
}

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
rl.once('line', (line) => {
  try {
    config = { ...config, ...JSON.parse(line) };
  } catch {
    process.exit(1);
  }
  const server = http.createServer((req, res) => {
    const auth = req.headers.authorization || '';
    if (!config.token || auth !== `Bearer ${config.token}`) {
      res.writeHead(403, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ success: false, error: 'Unauthorized' }));
      return;
    }
    if (req.method !== 'POST' || req.url !== '/cmd') {
      res.writeHead(404, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ success: false, error: 'Not found' }));
      return;
    }
    let body = '';
    req.on('data', (chunk) => {
      body += chunk;
      if (body.length > 2 * 1024 * 1024) {
        req.destroy();
      }
    });
    req.on('end', async () => {
      try {
        const payload = JSON.parse(body || '{}');
        const result = await handleCommand(payload.command, payload.args || []);
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify(result));
      } catch (err) {
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ success: false, error: String(err?.message || err) }));
      }
    });
  });

  server.listen(0, '127.0.0.1', () => {
    const addr = server.address();
    process.stdout.write(JSON.stringify({ port: addr.port }) + '\n');
  });

  const interval = setInterval(() => {
    if (Date.now() - lastActivity > IDLE_MS) {
      clearInterval(interval);
      void shutdown();
    }
    if (config.parentPid > 0) {
      try { process.kill(config.parentPid, 0); } catch { clearInterval(interval); void shutdown(); }
    }
  }, 15000);
  interval.unref();
});

rl.on('close', () => {
  void shutdown();
});
