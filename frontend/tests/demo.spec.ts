import { expect, test, type Page } from "@playwright/test";

async function login(page: Page) {
  await page.goto("/");
  await page.getByRole("button", { name: "Sign in as demo administrator" }).click();
  await expect(page.getByRole("heading", { name: "Command Center", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Network at a glance" })).toBeVisible();
}

test("shortage detection to simulated transfer receipt", async ({ page }, info) => {
  await login(page);
  await page.screenshot({ path: info.outputPath("command-center.png"), fullPage: true });
  await page.getByRole("link", { name: "Predictive Intelligence" }).click();
  await page.getByRole("combobox", { name: "Facility", exact: true }).selectOption({ label: "Aarogyam Central Hospital" });
  await page.getByRole("combobox", { name: "Medicine", exact: true }).selectOption({ label: "Paracetamol 500 mg" });
  await expect(page.getByRole("heading", { name: "Paracetamol 500 mg", exact: true })).toBeVisible();
  const coverage = page.locator(".detail-stats > span").filter({ hasText: "Days remaining" }).locator("strong");
  await expect(coverage).toHaveText("4");
  await page.getByRole("link", { name: "Redistribution", exact: true }).click();
  await page.getByRole("combobox", { name: "Facility", exact: true }).selectOption({ label: "Aarogyam Central Hospital" });
  await page.getByRole("combobox", { name: "Medicine", exact: true }).selectOption({ label: "Paracetamol 500 mg" });
  const donor = page.getByRole("row").filter({ hasText: "Shantivan Medical Centre" }).filter({ hasText: "Aarogyam Central Hospital" });
  await donor.first().click();
  await expect(page.getByRole("heading", { name: /Transfer #.*Paracetamol/ })).toBeVisible();
  await page.getByRole("button", { name: "Approve transfer" }).click();
  await expect(page.getByRole("button", { name: "Simulate completion" })).toBeVisible();
  await page.getByRole("button", { name: "Simulate completion" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Transfer completed" })).toBeVisible();
  await expect(page.getByText("Completed", { exact: true }).last()).toBeVisible();
  await page.getByRole("combobox", { name: "Status", exact: true }).selectOption("completed");
  await expect(page.getByRole("row").filter({ hasText: "Shantivan Medical Centre" })).toBeVisible();
  await page.getByRole("link", { name: "Predictive Intelligence" }).click();
  await page.getByRole("combobox", { name: "Facility", exact: true }).selectOption("1");
  await page.getByRole("combobox", { name: "Medicine", exact: true }).selectOption("1");
  await expect(coverage).toBeVisible();
  await expect(coverage).not.toHaveText("4");
});

test("simulation, evidence, reports, and mobile navigation", async ({ page }) => {
  await login(page);
  const cookies = await page.context().cookies();
  expect(cookies).toEqual(expect.arrayContaining([
    expect.objectContaining({ name: "mediflow_session", httpOnly: true, sameSite: "Strict" }),
  ]));
  await page.reload();
  await expect(page.getByRole("heading", { name: "Command Center", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Simulation Lab" }).click();
  await page.getByRole("button", { name: "Run simulation" }).click();
  await expect(page.getByRole("heading", { name: "Demand surge · estimated outcomes" })).toBeVisible({ timeout: 45000 });
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Export CSV" }).click()]);
  expect(download.suggestedFilename()).toBe("mediflow-simulation.csv");
  await page.getByRole("link", { name: "AI Copilot" }).click();
  await page.getByRole("button", { name: "What happens if medicine demand increases by 30%?" }).click();
  await expect(page.getByText(/Simulation #.*30% demand change/)).toBeVisible();
  const composer = page.getByRole("textbox", { name: "Ask the copilot" });
  await composer.fill("Show inventory for Paracetamol at Aarogyam");
  await page.getByRole("button", { name: "Send question" }).click();
  await expect(page.getByRole("link", { name: "Inventory records" })).toHaveAttribute("href", "/inventory?facility_id=1&medicine_id=1");
  await composer.fill("And what transfer options are available?");
  await page.getByRole("button", { name: "Send question" }).click();
  await expect(page.getByRole("link", { name: "Redistribution proposals" })).toHaveAttribute("href", "/redistribution?facility_id=1&medicine_id=1");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Open navigation" }).click();
  await page.getByRole("link", { name: "Reports & Analytics" }).click();
  await expect(page.getByRole("heading", { name: "Reports & Analytics" })).toBeVisible();
  await page.getByRole("button", { name: "Switch to dark mode" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Sign in to MediFlow" })).toBeVisible();
});
