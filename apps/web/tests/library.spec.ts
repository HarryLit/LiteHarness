import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

async function openLibraryFromSidebar(page: Page) {
  const library = page.getByRole("button", { name: "资料库", exact: true });
  const settings = page.getByRole("button", { name: "设置", exact: true });
  const conversations = page.getByRole("navigation", { name: "会话列表" });
  await expect(settings).toBeVisible();
  const listBox = (await conversations.boundingBox())!;
  const libraryBox = (await library.boundingBox())!;
  const settingsBox = (await settings.boundingBox())!;
  expect(listBox.y + listBox.height).toBeLessThanOrEqual(libraryBox.y + 1);
  expect(libraryBox.y + libraryBox.height).toBeLessThanOrEqual(settingsBox.y);
  await library.click();
}

test("资料库支持批量导入、刷新、查询文件名、重试和删除", async ({ page }) => {
  await page.goto("/");
  await openLibraryFromSidebar(page);
  await expect(page.getByRole("heading", { name: "资料库", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "新建资料库" })).toHaveCount(0);

  const files = page.getByLabel("选择资料文件");
  const textFile = { name: "安装.txt", mimeType: "text/plain", buffer: Buffer.from("安装前请备份。") };
  await files.setInputFiles([
    textFile,
    { name: "日志.md", mimeType: "text/markdown", buffer: Buffer.from("# 更新\n支持中文。") },
    { name: "损坏.txt", mimeType: "text/plain", buffer: Buffer.from([0xff, 0xfe]) },
  ]);
  await page.getByRole("button", { name: "确认上传", exact: true }).click();
  await expect(page.getByText("可用", { exact: true })).toHaveCount(2);
  await expect(page.getByText("读取失败", { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '查看 日志.md' }).click();
  const markdownPreview = page.getByRole('dialog', { name: '日志.md' });
  await expect(markdownPreview.getByRole('heading', { name: '更新', exact: true })).toBeVisible();
  expect((await markdownPreview.boundingBox())!.width).toBeGreaterThan(800);
  await markdownPreview.getByRole('button', { name: '关闭弹窗' }).click();
  await page.getByRole("textbox", { name: "检索词" }).fill("备份");
  await page.getByRole("button", { name: "检索", exact: true }).click();
  await expect(page.getByRole('combobox', { name: '检索方式' })).toHaveCount(0);
  await expect(page.getByText('关键词检索（未配置向量服务）', { exact: false })).toBeVisible();
  await expect(page.getByRole("region", { name: "检索测试" })).toContainText("安装前请备份。");
  const resultsTable = page.getByRole('region', { name: '检索结果列表' });
  await expect(resultsTable.getByRole('columnheader')).toHaveText(['文件名', '位置', '内容摘要', 'BM25 分数', '相似度', '混合分数（RRF）', '操作']);
  await expect(resultsTable.locator('tbody tr').first().getByRole('cell').nth(4)).toHaveText('—');
  await resultsTable.getByRole('button', { name: /^查看片段/ }).first().click();
  const snippet = page.getByRole('dialog', { name: '安装.txt' });
  await expect(snippet).toContainText('安装前请备份。');
  await snippet.getByRole('button', { name: '关闭弹窗' }).click();
  await files.setInputFiles({ ...textFile, name: "副本.txt" });
  await page.getByRole("button", { name: "确认上传", exact: true }).click();
  const failedUpload = page.getByRole("dialog", { name: "确认上传资料" });
  await expect(failedUpload).toContainText("内容与「安装.txt」重复");
  await failedUpload.getByRole("button", { name: "取消", exact: true }).click();

  await page.reload();
  await expect(page.getByText("可用", { exact: true })).toHaveCount(2);
  await page.getByRole("button", { name: "重试 损坏.txt" }).click();
  await expect(page.getByRole("status")).toContainText("已重新提交处理");
  await expect(page.getByText("读取失败", { exact: true })).toBeVisible();
  await page.getByRole("searchbox", { name: "搜索文件名" }).fill("安装");
  await expect(page.getByText("日志.md", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "查看 安装.txt" }).click();
  const preview = page.getByRole("dialog", { name: "安装.txt" });
  await expect(preview).toContainText("安装前请备份。");
  await preview.getByRole("button", { name: "关闭弹窗" }).click();

  await page.getByRole("button", { name: "删除 安装.txt" }).click();
  await page.getByRole("button", { name: "确认删除" }).click();
  await expect(page.getByText("没有匹配的文件")).toBeVisible();
  await page.getByRole("searchbox", { name: "搜索文件名" }).clear();
  await page.getByRole("button", { name: "替换 日志.md" }).click();
  const replace = page.getByRole("dialog", { name: "替换文件" });
  await replace.locator("input[type=file]").setInputFiles({
    name: "新日志.md", mimeType: "text/markdown", buffer: Buffer.from("# 新日志\n索引词 ZEBRA。"),
  });
  await replace.getByRole("button", { name: "确认替换" }).click();
  await expect(page.getByRole("button", { name: "查看 新日志.md" })).toBeVisible();
  await page.getByRole("textbox", { name: "检索词" }).fill("ZEBRA");
  await page.getByRole("button", { name: "检索", exact: true }).click();
  await expect(page.getByRole("region", { name: "检索测试" })).toContainText("索引词 ZEBRA");
  for (const filename of ["新日志.md", "损坏.txt"]) {
    await page.getByRole("button", { name: `删除 ${filename}` }).click();
    await page.getByRole("button", { name: "确认删除" }).click();
  }
  await expect(page.getByRole("heading", { name: "还没有文件" })).toBeVisible();
});

test("手机上可以从侧栏打开资料库", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "打开会话列表" }).click();
  await openLibraryFromSidebar(page);
  await expect(page.getByRole("heading", { name: "资料库" })).toBeVisible();
  await expect(page.getByRole("button", { name: "添加文件" })).toBeVisible();
  expect(await page.locator("body").evaluate((body) => body.scrollWidth)).toBeLessThanOrEqual(390);
});

test("聊天自动检索资料库并查看历史引用", async ({ page, request }) => {
  const response = await request.post("/api/library/documents", {
    multipart: { files: { name: "部署.md", mimeType: "text/markdown", buffer: Buffer.from("部署口令是 西区-73。") } },
  });
  const [document] = await response.json();
  await expect.poll(async () => {
    const result = await request.get("/api/library/documents");
    return (await result.json()).find((item: { id: string }) => item.id === document.id)?.status;
  }).toBe("available");
  try {
    await page.goto("/");
    const toggle = page.getByRole("checkbox", { name: "使用资料库" });
    await expect(toggle).toHaveCount(0);
    const send = async () => {
      const input = page.locator("textarea").first();
      await input.fill("请查资料库中的部署口令");
      await input.press("Enter");
    };
    await send();
    await expect(page.locator(".message.assistant").filter({ hasText: "西区-73" })).toBeVisible();
    await expect(page.getByText("虚构出处", {exact:true})).toHaveCount(0);
    await expect(page.getByRole("button", { name: "停止", exact: true })).toHaveCount(0);
    await expect.poll(async () => {
      const threads = await (await request.get('/api/threads')).json();
      return threads.some((thread: { active_run_id: string | null }) => thread.active_run_id);
    }).toBe(false);
    await page.reload();
    await expect(toggle).toHaveCount(0);
    await send();
    await expect(page.locator(".message.assistant").filter({ hasText: "西区-73" })).toHaveCount(2);
    await request.delete(`/api/library/documents/${document.id}`);
    await page.getByRole("button", { name: "资料 1" }).last().click();
    const preview = page.getByRole("dialog", { name: "部署.md" });
    await expect(preview).toContainText("原文件已删除");
    await expect(preview).toContainText("西区-73");
  } finally {
    await request.delete(`/api/library/documents/${document.id}`);
  }
});


test("检索时显示加载状态并可清空检索词", async ({ page }) => {
  let finishSearch!: () => void;
  const pending = new Promise<void>((resolve) => { finishSearch = resolve; });
  await page.route("**/api/library/search?*", async (route) => {
    await pending;
    await route.fulfill({ json: [] });
  });
  await page.goto("/#/libraries");
  const query = page.getByRole("textbox", { name: "检索词" });
  await query.fill("测试");
  await page.getByRole("button", { name: "检索", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "正在检索资料" })).toBeVisible();
  await expect(page.getByRole("button", { name: "检索中…" })).toBeDisabled();
  finishSearch();
  await expect(page.getByText("没有找到相关资料。", { exact: true })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "正在检索资料" })).toHaveCount(0);
  await page.getByRole("button", { name: "清空检索词" }).click();
  await expect(query).toBeEmpty();
  await expect(query).toBeFocused();
  await expect(page.getByRole("button", { name: "清空检索词" })).toHaveCount(0);
});

test("上传时选择项目、修改归属并限定检索范围", async ({ page, request }) => {
  const project = await (await request.post("/api/projects", { data: { name: "资料项目" } })).json();
  const ids: string[] = [];
  try {
    await page.goto("/#/libraries");
    const file = { name: "归属验证.txt", mimeType: "text/plain", buffer: Buffer.from("SCOPEKEY 项目资料") };
    await page.getByRole("combobox", { name: "上传归属" }).click();
    await expect(page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').getByText('默认项目', { exact: true })).toHaveCount(0);
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText("资料项目", { exact: true }).click();
    await page.getByLabel("选择资料文件").setInputFiles(file);
    await page.getByRole("button", { name: "确认上传", exact: true }).click();
    await expect(page.getByRole("button", { name: "查看 归属验证.txt" })).toBeVisible();
    let documents = await (await request.get("/api/library/documents")).json();
    const document = documents.find((item: { name: string }) => item.name === file.name);
    ids.push(document.id);
    expect(document.project_id).toBe(project.id);
    await page.reload();
    const row = page.getByRole("row").filter({ hasText: file.name });
    await expect(row).toContainText("资料项目");
    await page.getByRole("button", { name: "更改归属 归属验证.txt" }).click();
    const dialog = page.getByRole("dialog", { name: "更改资料归属" });
    await dialog.getByRole("combobox", { name: "资料归属项目" }).click();
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText("全局", { exact: true }).click();
    await dialog.getByRole("button", { name: "保存归属" }).click();
    await expect(row).toContainText("全局");
    await page.getByRole("combobox", { name: "检索范围" }).click();
    await expect(page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText("全部资料", { exact: true })).toHaveCount(0);
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText("资料项目", { exact: true }).click();
    await page.getByRole("textbox", { name: "检索词" }).fill("SCOPEKEY");
    await page.getByRole("button", { name: "检索", exact: true }).click();
    await expect(page.getByText("没有找到相关资料。", { exact: true })).toBeVisible();
    await page.getByRole("combobox", { name: "检索范围" }).click();
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText("仅全局", { exact: true }).click();
    await page.getByRole("button", { name: "检索", exact: true }).click();
    await expect(page.getByRole("region", { name: "检索测试" })).toContainText("SCOPEKEY 项目资料");
    await page.locator(".library-scope-select").hover();
    await page.locator(".library-scope-select .ant-select-clear").click();
    const allSearch = page.waitForRequest((request) => request.url().includes("/library/search?") && request.url().includes("scope=all"));
    await page.getByRole("button", { name: "检索", exact: true }).click();
    await allSearch;
    await expect(page.getByRole("region", { name: "检索测试" })).toContainText("SCOPEKEY 项目资料");
    // An unselected owner uploads globally.
    await page.getByLabel("选择资料文件").setInputFiles({ ...file, name: "默认全局.txt", buffer: Buffer.from("DEFAULTGLOBAL") });
    await page.getByRole("button", { name: "确认上传", exact: true }).click();
    await expect(page.getByRole("button", { name: "查看 默认全局.txt" })).toBeVisible();
    documents = await (await request.get("/api/library/documents")).json();
    const global = documents.find((item: { name: string }) => item.name === "默认全局.txt");
    ids.push(global.id);
    expect(global.project_id).toBeNull();
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.locator("body").evaluate((body) => body.scrollWidth)).toBeLessThanOrEqual(390);
  } finally {
    for (const id of ids) await request.delete(`/api/library/documents/${id}`);
  }
});


test("上传确认可增删文件、填写备注，已上传备注可修改并恢复", async ({ page, request }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window.crypto, "randomUUID", { value: undefined });
  });
  const names = ["备注保留.md", "备注移除.txt", "备注新增.txt", "备注取消.txt"];
  const file = (name: string) => ({ name, mimeType: "text/plain", buffer: Buffer.from(`备注验收正文 ${name}`) });
  try {
    await page.goto("/#/libraries");
    await page.getByLabel("选择资料文件", { exact: true }).setInputFiles([file(names[0]), file(names[1])]);
    const dialog = page.getByRole("dialog", { name: "确认上传资料" });
    await expect(dialog).toBeVisible();
    let documents = await (await request.get("/api/library/documents")).json();
    expect(documents.some((item: {name: string}) => names.includes(item.name))).toBeFalsy();
    await dialog.getByRole("textbox", { name: `备注 ${names[0]}` }).fill("首个文件备注");
    await dialog.getByRole("button", { name: `移除 ${names[1]}` }).click();
    await dialog.getByLabel("继续选择资料文件").setInputFiles(file(names[2]));
    await dialog.getByRole("textbox", { name: `备注 ${names[2]}` }).fill("新增文件备注");
    await dialog.getByRole("button", { name: "确认上传", exact: true }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByRole("button", { name: `查看 ${names[0]}` })).toBeVisible();
    await expect(page.getByText("新增文件备注", { exact: true })).toBeVisible();
    documents = await (await request.get("/api/library/documents")).json();
    expect(documents.find((item: {name: string}) => item.name === names[0]).note).toBe("首个文件备注");
    expect(documents.find((item: {name: string}) => item.name === names[2]).note).toBe("新增文件备注");
    expect(documents.some((item: {name: string}) => item.name === names[1])).toBeFalsy();
    await page.getByRole("button", { name: `编辑备注 ${names[0]}` }).click();
    const editor = page.getByRole("dialog", { name: "编辑资料备注" });
    await editor.getByRole("textbox", { name: "资料备注", exact: true }).fill("修改后的备注");
    await editor.getByRole("button", { name: "保存备注" }).click();
    await expect(editor).toHaveCount(0);
    await page.reload();
    await expect(page.getByText("修改后的备注", { exact: true })).toBeVisible();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByLabel("选择资料文件", { exact: true }).setInputFiles(file(names[3]));
    await expect(dialog).toBeVisible();
    expect((await dialog.boundingBox())!.width).toBeLessThanOrEqual(390);
    await dialog.getByRole("button", { name: `移除 ${names[3]}` }).click();
    await expect(dialog.getByRole("button", { name: "确认上传", exact: true })).toBeDisabled();
    await dialog.getByRole("button", { name: "取消", exact: true }).click();
    documents = await (await request.get("/api/library/documents")).json();
    expect(documents.some((item: {name: string}) => item.name === names[3])).toBeFalsy();
  } finally {
    const documents = await (await request.get("/api/library/documents")).json();
    for (const item of documents.filter((item: {name: string}) => names.includes(item.name))) await request.delete(`/api/library/documents/${item.id}`);
  }
});
