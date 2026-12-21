import { expect, test } from "@playwright/test";

test("向量供应商预设、维度及密钥输入", async ({ page }) => {
  const services = { bocha_enabled: false, bocha_key_configured: false, embedding_key_configured: false,
    embedding: { enabled: false, provider: "", model: "", base_url: "", dimensions: null, request_dimensions: false } };
  let saved: Record<string, unknown> | undefined;
  await page.route(/\/api\/desktop\/services(?:\/embedding)?$/, async route => {
    if (route.request().method() === "PUT") {
      saved = route.request().postDataJSON();
      await route.fulfill({ json: { ...services, embedding: saved } });
    } else await route.fulfill({ json: services });
  });
  await page.goto("/#/settings/desktop/embedding");
  await page.getByRole("switch", { name: "启用向量服务" }).click();
  await page.getByRole("combobox", { name: "向量供应商" }).click();
  await page.getByTitle("OpenAI", { exact: true }).last().click();
  await expect(page.getByRole("combobox", { name: "模型 ID" })).toHaveValue("text-embedding-3-small");
  await expect(page.getByLabel("Base URL")).toHaveValue("https://api.openai.com/v1");
  await expect(page.getByRole("spinbutton", { name: "向量维度" })).toHaveValue("1024");
  const apiKey = page.getByLabel("Embedding API Key");
  await expect(apiKey).toHaveAttribute("type", "text");
  await expect(apiKey).toHaveAttribute("autocomplete", "off");
  await apiKey.fill("test-key");
  await page.getByRole("button", { name: "保存设置" }).click();
  await expect.poll(() => saved?.request_dimensions).toBe(true);
  expect(saved?.dimensions).toBe(1024);

  await page.getByRole("combobox", { name: "向量供应商" }).click();
  await page.getByTitle("DashScope", { exact: true }).last().click();
  await expect(page.getByLabel("Base URL")).toHaveValue("https://dashscope.aliyuncs.com/compatible-mode/v1");
  const model = page.getByRole("combobox", { name: "模型 ID" });
  await model.click();
  await page.getByTitle("text-embedding-v2", { exact: true }).last().click();
  await expect(page.getByRole("spinbutton", { name: "向量维度" })).toHaveValue("1536");
  await page.getByLabel("Base URL").fill("https://example.test/v1");
  await expect(page.getByLabel("Base URL")).toHaveValue("https://example.test/v1");
  await page.getByRole("spinbutton", { name: "向量维度" }).fill("1024");
  await expect(page.getByRole("alert")).toContainText("当前维度不受该模型支持");
  await expect(page.getByRole("button", { name: "保存设置" })).toBeDisabled();
});

test("向量密钥提示显示当前供应商使用的环境变量", async ({ page }) => {
  const services = { bocha_enabled: false, bocha_key_configured: false, embedding_key_configured: false,
    embedding_environment_keys: ["DASHSCOPE_API_KEY"],
    embedding: { enabled: true, provider: "dashscope", model: "text-embedding-v4", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", dimensions: 1024, request_dimensions: true } };
  await page.route(/\/api\/desktop\/services$/, route => route.fulfill({ json: services }));
  await page.goto("/#/settings/desktop/embedding");
  await expect(page.getByLabel("Embedding API Key")).toHaveAttribute("placeholder", "已使用环境变量：DASHSCOPE_API_KEY");
  await page.getByRole("combobox", { name: "向量供应商" }).click();
  await page.getByTitle("OpenAI", { exact: true }).last().click();
  await expect(page.getByLabel("Embedding API Key")).toHaveAttribute("placeholder", "未配置");
});
