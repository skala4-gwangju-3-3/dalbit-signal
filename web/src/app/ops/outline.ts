// 팀이 영업 점포 점마다 버퍼를 합쳐 만든 추정 경계(공식 야장 구역 아님).
export const estimated = new Set([
  "yj-kondae-mat",
  "yj-sadang-orak",
  "yj-serosu",
  "yj-sangbong",
]);
export const estimatedNote = "추정 경계(팀 작성, 공식 야장 구역 아님)";
// 화면 표시용 단순화(Douglas-Peucker, 허용 약 6m). 원본 값은 바꾸지 않는다.
export function simplify(ring: number[][], meters = 6) {
  if (ring.length < 6) return ring;
  const kx = 111320 * Math.cos((ring[0][1] * Math.PI) / 180);
  const xy = ring.map(([lng, lat]) => [lng * kx, lat * 110540]);
  const keep = new Set([0, ring.length - 1]);
  const stack = [[0, ring.length - 1]];
  while (stack.length) {
    const [a, b] = stack.pop()!;
    const [ax, ay] = xy[a];
    const [bx, by] = xy[b];
    const len = Math.hypot(bx - ax, by - ay);
    let far = -1;
    let max = meters;
    for (let i = a + 1; i < b; i++) {
      const [x, y] = xy[i];
      const d = len
        ? Math.abs((bx - ax) * (ay - y) - (ax - x) * (by - ay)) / len
        : Math.hypot(x - ax, y - ay);
      if (d > max) [far, max] = [i, d];
    }
    if (far > 0) {
      keep.add(far);
      stack.push([a, far], [far, b]);
    }
  }
  const out = ring.filter((_, i) => keep.has(i));
  return out.length >= 4 ? out : ring;
}
