import { describe, expect, it } from "vitest";
import { parseNavHint } from "./nav-hint";

describe("parseNavHint", () => {
  it("직전 메뉴 힌트를 읽는다", () => {
    expect(parseNavHint("ops.s.1106.320.986.2")).toEqual({
      role: "ops", guest: false, pw: 110.6, ph: 32, aw: 98.6, pk: 2,
    });
    expect(parseNavHint("duty.g.0.0.0.0")?.guest).toBe(true);
  });
  it("모양이 다르면 버린다(표시 힌트일 뿐, 권한이 아니다)", () => {
    for (const bad of [undefined, "", "admin.s.0.0.0.0", "ops.x.0.0.0.0", "ops.s.1.2.3", "ops.s.a.0.0.0"])
      expect(parseNavHint(bad)).toBeNull();
  });
});
