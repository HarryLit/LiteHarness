import { chromium } from "playwright";
import { createInterface } from "node:readline";

let browser;
let page;
let elements = new Map();
let revision = 0;
const selector = 'a[href], button, input:not([type="hidden"]), textarea, select, [role="button"], [role="link"], [contenteditable="true"]';

async function clearElements() {
  const previous = elements;
  elements = new Map();
  await Promise.all([...previous.values()].map((element) => element.dispose().catch(() => {})));
}

async function observe() {
  await clearElements();
  const items = [];
  const handles = await page.locator(selector).elementHandles();
  revision++;
  try {
    for (const handle of handles.slice(0, 100)) {
      if (items.length >= 50) break;
      if (!await handle.isVisible()) continue;
      const item = await handle.evaluate((node) => ({
        tag: node.tagName.toLowerCase(),
        type: node.getAttribute("type"),
        label: (node.getAttribute("aria-label") || node.labels?.[0]?.innerText ||
          node.innerText || node.getAttribute("placeholder") || node.getAttribute("title") || "").trim().slice(0, 200),
      }));
      const id = revision + ":" + (items.length + 1);
      elements.set(id, handle);
      items.push({id, ...item});
    }
    return { url: page.url(), title: await page.title(),
      text: await page.locator("body").evaluate((body) => body.innerText.slice(0, 9000)), elements: items };
  } finally {
    const retained = new Set(elements.values());
    await Promise.all(handles.filter((handle) => !retained.has(handle)).map((handle) => handle.dispose().catch(() => {})));
  }
}

async function dispatch(request) {
  const { action, url, id, text, pixels } = request;
  if (action === "open") {
    const target = new URL(url);
    if (!["http:", "https:"].includes(target.protocol) || target.username || target.password)
      throw new Error("只支持不含登录凭据的 HTTP(S) 地址。");
    if (!browser?.isConnected() || !page || page.isClosed()) {
      await browser?.close().catch(() => {});
      browser = await chromium.launch({ channel: process.env.LITEHARNESS_BROWSER_CHANNEL || (process.platform === "win32" ? "msedge" : undefined),
        headless: process.env.LITEHARNESS_BROWSER_HEADLESS === "1", timeout: 10000 });
      const context = await browser.newContext({ acceptDownloads: false, serviceWorkers: "block" });
      await context.route("**/*", (route) =>
        /^https?:\/\//i.test(route.request().url()) ? route.continue() : route.abort());
      page = await context.newPage();
      page.setDefaultTimeout(5000);
      page.on("popup", (popup) => { void popup.close().catch(() => {}); });
    }
    await clearElements();
    await page.goto(target.href, {waitUntil: "domcontentloaded", timeout: 10000});
  } else {
    if (!page || page.isClosed()) throw new Error("请先使用 browser_open 打开页面。");
    if (action === "click" || action === "fill") {
      const element = elements.get(id);
      if (!element) throw new Error("元素 ID 已失效，请重新观察页面。");
      try {
        if (action === "click") await element.click();
        else await element.fill(text);
      } finally {
        await clearElements();
      }
    } else if (action === "scroll") {
      await page.evaluate((distance) => window.scrollBy(0, distance), pixels);
    } else if (action !== "observe") {
      throw new Error("未知浏览器操作。");
    }
  }
  return observe();
}

try {
  for await (const line of createInterface({input: process.stdin})) {
    try {
      process.stdout.write(JSON.stringify({ok: true, result: await dispatch(JSON.parse(line))}) + "\n");
    } catch (error) {
      process.stdout.write(JSON.stringify({ok: false, error: String(error.message).slice(0, 800)}) + "\n");
    }
  }
} finally {
  await browser?.close();
}
