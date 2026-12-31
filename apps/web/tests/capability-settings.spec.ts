import { test, expect } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

test("Skills 管理可导入目录并支持编辑、启停和删除", async ({
  page,
}, testInfo) => {
  await page.goto("/#/settings/skills");
  await expect(
    page.getByRole("heading", { name: "Skills", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "添加 Skill", exact: true }).click();
  const dialog = page.getByRole("dialog");
  const folder = testInfo.outputPath("browser-skill");
  await mkdir(path.join(folder, "references"), { recursive: true });
  await writeFile(path.join(folder, "SKILL.md"), "---\nname: browser-skill\ndescription: 检查管理页面\n---\n\n## 步骤\n完成检查并保存结果。");
  await writeFile(path.join(folder, "references", "guide.md"), "测试参考资料");
  await dialog.getByLabel("选择 Skill 文件夹", { exact: true }).setInputFiles(folder);
  await expect(dialog.getByRole("status")).toContainText("2 个文件");
  for (const label of ["选择 SKILL.md", "选择 Skill 文件夹"]) {
    await dialog.getByLabel(label, { exact: true }).dispatchEvent("cancel", { bubbles: true, cancelable: false });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("status")).toContainText("2 个文件");
  }
  await dialog.getByRole("button", { name: "导入 Skill", exact: true }).click();
  await expect(dialog).toHaveCount(0);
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
  await expect(dialog.getByLabel("名称", { exact: true })).toHaveClass(/ant-input/);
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
  await page.getByRole("button", { name: "添加 Skill", exact: true }).click();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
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
  await dialog.getByLabel("MCP 配置 JSON").fill(JSON.stringify({
    mcpServers: {
      "browser-mcp": { command: "${PYTHON}", args: ["examples/mcp_documents_server.py"], env: { DOCUMENTS_ROOT: "docs" } },
    },
  }));
  await dialog.getByLabel("选择 JSON 文件", { exact: true }).dispatchEvent("cancel", { bubbles: true, cancelable: false });
  await dialog.getByRole("button", { name: "读取配置" }).click();
  await expect(dialog.getByLabel("ID", { exact: true })).toHaveValue("browser_mcp");
  await expect(dialog.getByLabel("启动命令", { exact: true })).toHaveClass(/ant-input/);
  await dialog.getByText("工作目录与环境变量", { exact: true }).click();
  await expect(dialog.getByLabel("固定环境变量（JSON）")).toHaveValue(/DOCUMENTS_ROOT/);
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

test("MCP 可导入多个配置中的 HTTP 服务并编辑请求头", async ({ page }) => {
  await page.goto("/#/settings/mcp");
  await page.getByRole("button", { name: "添加服务" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("MCP 配置 JSON").fill(JSON.stringify({
    servers: {
      local: { type: "stdio", command: "npx", args: ["example"] },
      remote: { type: "http", url: "https://example.test/mcp", headers: { Authorization: "Bearer ${MCP_TEST_TOKEN}" } },
    },
  }));
  await dialog.getByRole("button", { name: "读取配置" }).click();
  await dialog.getByRole("combobox", { name: "选择要添加的服务" }).click();
  await dialog.getByRole("option", { name: "remote" }).click();
  await expect(dialog.getByLabel("MCP URL")).toHaveValue("https://example.test/mcp");
  await expect(dialog.getByLabel("启动命令")).toHaveCount(0);
  await dialog.getByText("HTTP 请求头", { exact: true }).click();
  await expect(dialog.getByLabel("请求头（JSON）")).toHaveValue(/MCP_TEST_TOKEN/);
  await dialog.getByRole("button", { name: "保存配置" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("https://example.test/mcp")).toBeVisible();
  await page.getByRole("button", { name: "删除 remote" }).click();
  await dialog.getByRole("button", { name: "确认删除" }).click();
  await expect(page.getByText("https://example.test/mcp")).toHaveCount(0);
});
