// Run manually from web/ with node scripts/brand.mjs (requires rsvg-convert).
import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";

function artwork(suffix) {
  const source = readFileSync(`scripts/brand/logo${suffix}.svg`, "utf8");
  const [, background, capsule, lights] = source.match(
    /<\/title>(<rect [^>]+\/>)(<rect [^>]+\/>)(.+)<\/svg>/,
  );
  // Only crop empty side margins. Keep the source's 16-unit vertical padding.
  writeFileSync(`public/mark${suffix}.svg`, svg(capsule + lights, "96 0 320 512"));
  return { background, capsule, mark: capsule + lights };
}
function svg(body, viewBox = "0 0 512 512") {
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${viewBox}"><title>달빛신호등</title>${body}</svg>\n`;
}
function png(name, size, body) {
  execFileSync("rsvg-convert", ["-w", String(size), "-o", `public/${name}.png`], {
    input: svg(body),
  });
}
const { background, capsule, mark } = artwork("");
artwork("-light");
writeFileSync("src/app/icon.svg", svg(background + mark));
for (const size of [192, 512]) png(`icon-${size}`, size, background + mark);
// Inset the artwork (not the opaque background) inside the central 80% circle.
const inset = `${background}<g transform="translate(64 64) scale(.75)">${mark}</g>`;
png("maskable", 512, inset);
png("apple-touch-icon", 180, inset);
png("badge", 96, capsule.replace("#f1e8c8", "#fff"));
