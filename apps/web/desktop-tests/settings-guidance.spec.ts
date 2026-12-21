import { expect, test } from "@playwright/test";

const services = { bocha_enabled: true, bocha_key_configured: true, embedding_key_configured: true,
  embedding: { enabled: true, provider: "openai", model: "text-embedding-3-small", base_url: "https://api.openai.com/v1", dimensions: 1024, request_dimensions: true } };

test.beforeEach(async ({ page }) => {
  await page.route("**/api/desktop/status", route => route.fulfill({ json: { configured: true } }));
  await page.route("**/api/desktop/provider-presets", route => route.fulfill({ json: [] }));
  await page.route("**/api/memory/settings", route => route.fulfill({ json: { enabled: true } }));
  await page.route("**/api/memories?*", route => route.fulfill({ status: 503, json: { detail: "尚未配置记忆向量模型，请设置 EMBEDDING_PROVIDER。" } }));
});

test("未配置记忆向量模型时可直达设置", async ({ page }) => {
  await page.route("**/api/desktop/services", route => route.fulfill({ json: services }));
  await page.goto("/#/settings/memory");
  await page.getByRole("link", { name: "配置向量服务" }).click();
  await expect(page).toHaveURL(/#\/settings\/desktop\/embedding/);
  await expect(page.getByRole("heading", { name: "向量服务" }).first()).toBeVisible();
});

test("博查密钥可立即清除且不保存其他草稿", async ({ page }) => {
  let deletes = 0;
  let writes = 0;
  await page.route("**/api/desktop/services**", async route => {
    const method = route.request().method();
    if (method === "DELETE") { deletes++; await route.fulfill({ json: { ...services, bocha_key_configured: false } }); }
    else { if (method !== "GET") writes++; await route.fulfill({ json: services }); }
  });
  await page.goto("/#/settings/desktop/search");
  await expect(page.getByRole("link", { name: /获取 API Key/ })).toHaveAttribute("href", "https://open.bochaai.com/api-keys");
  const key = page.getByLabel("博查 API Key");
  await expect(key).toHaveAttribute("placeholder", "已设置，留空表示不修改");
  await key.fill("draft-key");
  await page.getByRole("button", { name: "清除已保存的密钥" }).click();
  await expect(page.getByRole("status")).toContainText("已清除保存的密钥");
  await expect(key).toHaveValue("draft-key");
  expect(deletes).toBe(1);
  expect(writes).toBe(0);
});
