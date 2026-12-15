import { expect, test } from "@playwright/test";

test("斜杠补全、帮助、模板和未知命令确认走真实 API", async ({ page }) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  await expect(input).toBeEnabled();
  await input.fill("/h");
  const options = page.getByRole("listbox", { name: "斜杠命令" });
  await expect(options.getByRole("option")).toContainText("/help");
  await input.press("Escape");
  await expect(options).toHaveCount(0);
  await input.fill("/he");
  await expect(options).toBeVisible();
  await expect(options.getByRole("option").first()).toHaveAttribute("aria-selected", "true");
  await input.press("Enter");
  const help = page.getByRole("dialog", { name: "斜杠命令" });
  await expect(help).toContainText('/review {"topic": "…"}');
  await expect(help).not.toContainText("/exit");
  await help.getByRole("button", { name: "关闭弹窗" }).click();
  await input.fill("/rev");
  await expect(options.getByRole("option").first()).toHaveAttribute("aria-selected", "true");
  await input.press("Enter");
  await expect(input).toHaveValue('/review {"topic": "…"}');
  await input.fill('/review {"topic":"索引"}');
  await input.press("Enter");
  await expect(page.getByText("已收到，检查 索引", { exact: true })).toBeVisible();
  await expect(input).toHaveValue("");
  await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
  await input.fill("/unknown");
  await input.press("Enter");
  await page.getByRole("button", { name: "按原文发送" }).click();
  await expect(page.getByText("已收到，/unknown", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
  await input.fill("/new");
  await input.press("Enter");
  await expect(page.getByText("已收到，/unknown", { exact: true })).toHaveCount(0);
});

test("斜杠压缩期间锁定输入，完成后直接应用并保留记录", async ({ page }) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  for (const text of ["第一轮斜杠测试", "第二轮斜杠测试"]) {
    await input.fill(text);
    await input.press("Enter");
    await expect(page.getByText(`已收到，${text}`, { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
  }
  let release: () => void = () => {};
  const gate = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/summary/compact", async (route) => { await gate; await route.continue(); });
  const progress = page.getByRole("log", { name: "对话消息" }).getByText("正在压缩上下文…");
  const record = page.getByRole("button", { name: "compact 已经压缩" });
  try {
    await input.fill("/compact");
    await input.press("Enter");
    await expect(progress).toBeVisible();
    await expect(progress.locator(".spin")).toHaveCSS("animation-name", "spin");
    for (const size of [{ width: 1280, height: 800 }, { width: 390, height: 844 }]) {
      await page.setViewportSize(size);
      await expect.poll(async () => {
        const contentCenter = await progress.evaluate((element) => {
          const range = document.createRange();
          range.selectNodeContents(element);
          const bounds = range.getBoundingClientRect();
          return bounds.left + bounds.width / 2;
        });
        const composer = (await page.locator("form.composer").boundingBox())!;
        return Math.abs(contentCenter - (composer.x + composer.width / 2));
      }).toBeLessThan(2);
    }
    await expect(input).toBeDisabled();
    await expect(page.getByRole("button", { name: "添加图片" })).toBeDisabled();
    await expect(page.getByRole("button", { name: "发送消息", exact: true })).toBeDisabled();
    await expect(record).toHaveCount(0);
  } finally {
    release();
  }
  await expect(record).toBeVisible();
  await expect(progress).toHaveCount(0);
  await expect(input).toBeEnabled();
  await expect(page.getByRole("button", { name: "应用此摘要" })).toHaveCount(0);
  await expect(page.getByText("已收到，第一轮斜杠测试", { exact: true })).toBeVisible();
  await page.reload();
  await record.click();
  await expect(page.getByRole("dialog", { name: "压缩后的摘要" })).toBeVisible();
});

test("历史不足导致压缩失败时恢复输入", async ({ page }) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  await input.fill("压缩前唯一一轮");
  await input.press("Enter");
  await expect(page.getByText("已收到，压缩前唯一一轮", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "停止任务" })).toHaveCount(0);
  await input.fill("/compact");
  await input.press("Enter");
  await expect(page.getByRole("alert")).toContainText("还没有可摘要的较早轮次");
  await expect(input).toBeEnabled();
  await expect(page.getByRole("button", { name: "compact 已经压缩" })).toHaveCount(0);
});

test("子 Agent 走真实图和资料库，引用刷新后仍可打开", async ({ page, request }) => {
  const response = await request.post("/api/library/documents", {
    multipart: { files: { name: "委派部署.md", mimeType: "text/markdown", buffer: Buffer.from("部署口令用于委派验证。") } },
  });
  expect(response.ok()).toBeTruthy();
  const [document] = await response.json();
  try {
    await expect.poll(async () => (await (await request.get("/api/library/documents")).json())
      .find((item: { id: string }) => item.id === document.id)?.status).toBe("available");
    await page.goto("/");
    const input = page.getByRole("textbox", { name: "消息", exact: true });
    const stream = page.waitForResponse((response) => response.url().endsWith("/api/chat"));
    await input.fill("委派资料助手验证");
    await input.press("Enter");
    await expect(page.getByText("委派结果：找到部署说明。", { exact: false })).toBeVisible();
    const events = (await (await stream).text()).trim().split("\n").map((line) => JSON.parse(line));
    expect(events.filter((event) => event.type === "tool_progress")
      .map((event) => JSON.parse(event.text).tasks[0].status)).toEqual(["pending", "running", "complete"]);
    const started = events.find((event) => event.type === "start");
    const context = await (await request.get(`/api/threads/${started.thread_id}/context`)).json();
    expect(context.session_usage.request_count).toBe(4);
    const result = page.getByRole("button", { name: "资料", exact: true });
    await result.click();
    await expect(page.getByRole("dialog")).toContainText("部署口令");
    await page.getByRole("button", { name: "关闭弹窗" }).click();
    await page.reload();
    await expect(result).toBeVisible();
    await page.getByRole("button", { name: "已完成，展开执行过程" }).click();
    await page.locator(".tool-card summary").filter({ hasText: "委派子任务" }).click();
    await expect(page.getByRole("group", { name: "委派子任务详情" })).toContainText("查找部署说明");
    await page.getByRole("button", { name: "查看子会话" }).click();
    await expect(page.getByRole("dialog", { name: "子会话记录" })).toContainText("找到部署说明");
  } finally {
    await request.delete(`/api/library/documents/${document.id}`);
  }
});

test("Fork 继承已完成历史，Spawn 隔离历史，第四层被拒绝", async ({ page, request }) => {
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "消息", exact: true });
  await input.fill("用于 Fork 的已完成历史");
  await input.press("Enter");
  await expect(page.getByText("已收到，用于 Fork 的已完成历史", { exact: true })).toBeVisible();
  await expect(input).toBeEnabled();
  const stream = page.waitForResponse((response) => response.url().endsWith("/api/chat"));
  await input.fill("开始验证嵌套");
  await input.press("Enter");
  await expect(page.getByText("已拒绝创建第四层", { exact: true })).toBeVisible();
  const events = (await (await stream).text()).trim().split("\n").map((line) => JSON.parse(line));
  const root = events.find((event) => event.type === "start").thread_id;
  const requests = await (await request.get(`/api/threads/${root}/model-requests`)).json();
  expect(new Set(requests.items.filter((item: { child_thread_id?: string }) => item.child_thread_id)
    .map((item: { child_thread_id: string }) => item.child_thread_id)).size).toBe(2);
});
