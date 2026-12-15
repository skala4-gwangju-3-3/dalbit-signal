"""최소 shapefile 읽기(점·폴리곤). 외부 패키지 없이 struct 로만 읽는다. 읽기 전용."""

from __future__ import annotations

import struct
import zipfile
from dataclasses import dataclass, field


@dataclass
class ShpRecord:
    attrs: dict[str, str]
    shape_type: int
    parts: list[list[tuple[float, float]]] = field(default_factory=list)  # 고리(점은 [[(x,y)]])


def read_dbf(data: bytes, encoding: str = "utf-8") -> list[dict[str, str]]:
    n, header_len, rec_len = struct.unpack("<xxxxIHH", data[:12])
    fields: list[tuple[str, int]] = []
    p = 32
    while data[p] != 0x0D:
        name = data[p : p + 11].split(b"\0")[0].decode("ascii", "replace")
        fields.append((name, data[p + 16]))
        p += 32
    rows = []
    for i in range(n):
        rec = data[header_len + i * rec_len : header_len + (i + 1) * rec_len]
        if rec[:1] == b"*":  # 삭제 표시
            rows.append({})
            continue
        off = 1
        row = {}
        for name, ln in fields:
            row[name] = rec[off : off + ln].decode(encoding, "replace").strip()
            off += ln
        rows.append(row)
    return rows


def signed_area(ring: list[tuple[float, float]]) -> float:
    """양수면 반시계. shapefile 바깥 고리는 시계 방향(음수)."""
    s = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1], strict=True):
        s += x1 * y2 - x2 * y1
    return s / 2


def read_shp(data: bytes) -> list[tuple[int, list[list[tuple[float, float]]]]]:
    """[(shape_type, parts)] 레코드 순서대로. 폴리곤(5)·폴리라인(3)은 고리별 좌표, 점(1)은 [[(x,y)]]."""
    out = []
    pos = 100
    n = len(data)
    while pos + 8 <= n:
        _rec_no, clen = struct.unpack(">ii", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + clen * 2]
        pos += 8 + clen * 2
        stype = struct.unpack("<i", body[:4])[0]
        if stype == 0:
            out.append((0, []))
        elif stype == 1:
            x, y = struct.unpack("<dd", body[4:20])
            out.append((1, [[(x, y)]]))
        elif stype in (3, 5):
            nparts, npts = struct.unpack("<ii", body[36:44])
            parts_idx = list(struct.unpack(f"<{nparts}i", body[44 : 44 + 4 * nparts]))
            pts_off = 44 + 4 * nparts
            pts = [struct.unpack("<dd", body[pts_off + 16 * i : pts_off + 16 * i + 16]) for i in range(npts)]
            bounds = parts_idx + [npts]
            out.append((stype, [pts[bounds[i] : bounds[i + 1]] for i in range(nparts)]))
        else:
            raise ValueError(f"지원하지 않는 shape type {stype}")
    return out


def read_zip_shapefile(zip_path, encoding: str = "utf-8") -> list[ShpRecord]:
    with zipfile.ZipFile(zip_path) as z:
        by_ext = {i.filename.rsplit(".", 1)[-1].lower(): i for i in z.infolist() if not i.is_dir()}
        attrs = read_dbf(z.read(by_ext["dbf"]), encoding)
        shapes = read_shp(z.read(by_ext["shp"]))
    if len(attrs) != len(shapes):
        raise ValueError("dbf 와 shp 레코드 수가 다르다")
    return [ShpRecord(a, t, p) for a, (t, p) in zip(attrs, shapes, strict=True)]


def polygon_wkt(parts: list[list[tuple[float, float]]]) -> str:
    """고리 목록 → MULTIPOLYGON WKT. 시계 방향=바깥, 반시계=구멍(마지막 바깥에 붙임)."""
    polys: list[list[list[tuple[float, float]]]] = []
    for ring in parts:
        if ring[0] != ring[-1]:
            ring = [*ring, ring[0]]
        if signed_area(ring[:-1]) <= 0 or not polys:
            polys.append([ring])
        else:
            polys[-1].append(ring)

    def ring_txt(r):
        return "(" + ",".join(f"{x:.9f} {y:.9f}" for x, y in r) + ")"

    return "MULTIPOLYGON(" + ",".join("(" + ",".join(ring_txt(r) for r in poly) + ")" for poly in polys) + ")"
