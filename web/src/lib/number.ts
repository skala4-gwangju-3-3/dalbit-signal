export const formatNumber = new Intl.NumberFormat("ko-KR").format;

// Only format quantities in generated prose, never dates, codes or user text.
export function formatUnits(text: string) {
  return text.replace(
    /(?<![\d.,])\d{4,}(?=건|명|곳|회|대|시간|일|분|개|m\b)/g,
    (value) => formatNumber(Number(value)),
  );
}
