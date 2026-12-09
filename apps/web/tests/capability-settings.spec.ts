import { test, expect } from "@playwright/test";

test("Skills 管理支持新增、编辑、启停、刷新和删除", async ({
  page,
}, testInfo) => {
  await page.goto("/#/settings/skills");
  await expect(
    page.getByRole("heading", { name: "Skills", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "添加 Skill", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("ID", { exact: true }).fill("browser-skill");
  await dialog.getByLabel("名称", { exact: true }).fill("浏览器方法");
  await dialog.getByLabel("适用说明", { exact: true }).fill("检查管理页面");
  await dialog
    .getByLabel("方法内容", { exact: true })
    .fill("## 步骤\n完成检查并保存结果。");
  await dialog.getByRole("button", { name: "保存配置" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("浏览器方法", { exact: true })).toBeVisible();
  const toggle = page.getByRole("switch", {
    name: "启用 browser-skill",
    exact: true,
  });
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-checked", "false");
  await page.reload();
  await expect(toggle).toHaveAttribute("aria-checked", "false");
  await page
    .getByRole("button", { name: "编辑 browser-skill", exact: true })
    .click();
  await expect(dialog.getByLabel("方法内容", { exact: true })).toHaveValue(
    "## 步骤\n完成检查并保存结果。",
  );
  await dialog.getByLabel("名称", { exact: true }).fill("更新的方法");
  await dialog.getByRole("button", { name: "保存配置" }).click();
  await expect(page.getByText("更新的方法", { exact: true })).toBeVisible();
  await expect(page.locator(".capability-restart")).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("skills-settings.png") });
  await page
    .getByRole("button", { name: "删除 browser-skill", exact: true })
    .click();
  await dialog.getByRole("button", { name: "确认删除" }).click();
  await expect(page.getByText("更新的方法", { exact: true })).toHaveCount(0);
});

test("MCP 管理可配置服务并在手机上编辑、停用和删除", async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#/settings");
  await page.getByRole("link", { name: "MCP", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "MCP", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "添加服务" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("ID", { exact: true }).fill("browser_mcp");
  await dialog.getByLabel("启动命令", { exact: true }).fill("${PYTHON}");
  await dialog
    .getByLabel("参数（每行一项）", { exact: true })
    .fill("examples/mcp_documents_server.py");
  await dialog.getByText("环境变量", { exact: true }).click();
  await dialog
    .getByLabel("固定环境变量（JSON）", { exact: true })
    .fill('{"DOCUMENTS_ROOT":"docs"}');
  await dialog.getByRole("button", { name: "保存配置" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("尚未加载", { exact: true })).toBeVisible();
  await page
    .getByRole("switch", { name: "启用 browser_mcp", exact: true })
    .click();
  await page.reload();
  await expect(
    page.getByRole("switch", { name: "启用 browser_mcp", exact: true }),
  ).toHaveAttribute("aria-checked", "false");
  await page
    .getByRole("button", { name: "编辑 browser_mcp", exact: true })
    .click();
  await expect(
    dialog.getByLabel("参数（每行一项）", { exact: true }),
  ).toHaveValue("examples/mcp_documents_server.py");
  await dialog.getByLabel("操作超时（秒）", { exact: true }).fill("20");
  await dialog.getByRole("button", { name: "保存配置" }).click();
  await expect(dialog).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    390,
  );
  await page.screenshot({
    path: testInfo.outputPath("mcp-settings-mobile.png"),
    fullPage: true,
  });
  await page
    .getByRole("button", { name: "删除 browser_mcp", exact: true })
    .click();
  await dialog.getByRole("button", { name: "确认删除" }).click();
  await expect(page.getByText("browser_mcp", { exact: true })).toHaveCount(0);
  await page.getByRole("link", { name: "长期记忆", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "长期记忆", exact: true }),
  ).toBeVisible();
});
