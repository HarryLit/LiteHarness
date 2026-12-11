import { expect, test } from "@playwright/test";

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
    await page.locator(".tool-card summary").filter({ hasText: "委派资料助手" }).click();
    await expect(page.getByRole("group", { name: "委派资料助手详情" })).toContainText("查找部署说明");
  } finally {
    await request.delete(`/api/library/documents/${document.id}`);
  }
});
