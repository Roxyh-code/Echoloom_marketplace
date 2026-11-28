import { expect, type Page } from "@playwright/test";
export const galleryCapture = process.env.ECHOLOOM_GALLERY_CAPTURE === "1";
const backend = "http://127.0.0.1:8001";

/** Real session and portrait endpoints; only the isolated test provider is mocked. */
export async function galleryAccount(page: Page, username = "gallery_creator") {
  const response = await page.request.post(backend + "/api/account/register", {
    data: { username, password: "gallery-fixture-password-2026" },
  });
  expect(response.ok()).toBeTruthy();
}
export async function galleryPortrait(page: Page, id: string) {
  const response = await page.request.post(backend + "/api/creator/characters/" + id + "/portrait", {
    data: { request_id: crypto.randomUUID(), editing: false, instruction: "", expected_image_id: null },
  });
  expect(response.ok()).toBeTruthy();
  const images = await page.request.get(backend + "/api/characters/" + id + "/images");
  expect(images.ok()).toBeTruthy();
  const portraits = await images.json() as { id: string }[];
  expect(portraits.length).toBeGreaterThan(0);
  const selected = await page.request.post(backend + "/api/characters/" + id + "/images/" + portraits[0].id + "/select", { data: {} });
  expect(selected.ok()).toBeTruthy();
  await galleryWaitPortrait(page, id);
}
export async function galleryWaitPortrait(page: Page, id: string) {
  await expect.poll(async () => {
    const response = await page.request.get(backend + "/api/characters/" + id);
    if (!response.ok()) return false;
    return Boolean((await response.json()).current_image_id);
  }, { timeout: 20000 }).toBe(true);
}
export async function galleryShot(page: Page, name: string) {
  await page.evaluate(() => document.fonts.ready);
  await expect(page.getByText(/Listing status unavailable|Connection unavailable|Portrait generation failed/)).toHaveCount(0);
  await expect.poll(async () => page.locator("img:visible").evaluateAll(nodes =>
    nodes.every(node => {
      const img = node as HTMLImageElement;
      return img.complete && img.naturalWidth > 0;
    })
  ), { timeout: 15000 }).toBe(true);
  await page.screenshot({ path: "test-results/editorial-" + name + ".png", fullPage: false, animations: "disabled" });
}
