export const lang = { ko: "한국어", en: "English", zh: "中文", ja: "日本語" };
export const keys = <T extends object>(o: T) =>
  Object.keys(o) as Array<keyof T>;
