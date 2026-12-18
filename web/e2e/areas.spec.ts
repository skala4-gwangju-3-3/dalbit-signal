import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import type { S } from "../src/lib/labels";

// The contract sample can contain fewer areas than the live API.
const { areas }: S["AreaList"] = JSON.parse(
  readFileSync("../contracts/mock/areas.json", "utf8"),
);

test("전체 상권에서 한 상권으로 좁히고 구역별 QR을 인쇄한다", async ({
  page,
}) => {
  await page.goto("/ops?area=all");
  const rows = page.locator(".area-summary tbody tr");
  await expect(rows).toHaveCount(areas.length);
  const last = areas.at(-1)!;
  await rows.last().getByRole("button").click();
  const select = page.getByRole("combobox", { name: "상권" });
  await expect(select).toHaveAttribute("data-value", last.id);
  await expect(page.locator(".zone")).toHaveCount(last.zones.length);

  await page.goto("/ops/print/qr");
  const wall = page.locator('.proof .sheet:not(.desk) canvas[width="900"]');
  const printable = (a: S["Area"]) => a.zones.filter((z) => z.qr_token);
  await expect(wall).toHaveCount(areas.flatMap(printable).length);
  await select.click();
  await page.locator(`[role=option][data-value="${last.id}"]`).click();
  await expect(wall).toHaveCount(printable(last).length);
  await expect(page.locator(".sheet-group header h2").first()).toHaveText(
    last.name,
  );
});

test("360px 상생지원단과 가게 목록에서 창동 구역과 민원 번호가 한 줄에 남는다", async ({
  page,
}) => {
  const { items }: S["ReportList"] = JSON.parse(
    readFileSync("../contracts/mock/reports_list.json", "utf8"),
  );
  const report = {
    ...items[0],
    area_id: "changdong",
    zone_id: "CD-3",
    zone_name: "창동 신경제 중심지 3구역",
    public_code: "CD3-XXXX",
    status: "assigned",
    needs_review: false,
  };
  await page.setViewportSize({ width: 360, height: 800 });
  await page.addInitScript((row) => {
    localStorage.setItem("dalbit.mock.reports", JSON.stringify([row]));
  }, report);
  for (const role of ["duty", "merchant"]) {
    await page.goto(`/m?mock=${role}&tab=open`);
    const location = page.locator("article .report-location").first();
    await expect(location).toHaveText("창동 3구역 CD3-XXXX");
    const [zone, code] = await location
      .locator("span")
      .evaluateAll((nodes) =>
        nodes.map((el) => el.getBoundingClientRect().toJSON()),
      );
    expect(zone.right).toBeLessThan(code.left);
    expect(code.top).toBeLessThan(zone.bottom);
    expect(code.right).toBeLessThanOrEqual(360);
  }
});
