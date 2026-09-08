#!/usr/bin/env python3
"""moc3_inspect.py — Live2D Cubism moc3 二进制结构解析工具（纯 Python，供研究用）

不依赖 Node / Cubism Core。用于快速查看 moc3 内容：版本、参数表（min/max）、
参数/部件/Drawable 的 ID 与数量、字符串槽位布局等。

可靠性分级（务必阅读）:
    moc3 是 Live2D 的非公开二进制格式。本工具基于 rlmlr.moc3 (v5, 经 Cubism
    Core 逐字段校准) 逆向出的布局知识 + 内容合法性校验:
    - 可靠: magic/版本字节; ID 字符串（64 字节定长槽位段）; 参数表定位与
      min/max 值（内容校验全通过）; 参数 ID ↔ 数值对齐。
    - 较可靠: default 表（用「max/min/default 等距排布」预测从候选中裁决,
      rlmlr 实测 182/182 与 Core 一致; 但等距假设仅经此一模分校准, 关键用途
      仍以 Core 的 getParameterDefaultValues 为准, 已在 stderr 提示）。
    - 不提供: drawable 顶点数/UV 等几何数据 —— v5 中相关表与其它小 int 表
      交错, 启发式无法可靠切分。需要时请用官方 Cubism Core（见文末对照）。
      另: --drawables 的 index 是本工具枚举顺序, 非 Core 的 drawable 索引。

用法:
    uv run python scripts/moc3_inspect.py <model.moc3> [选项]

选项:
    --summary        概览: 版本/数量/ID 分组统计（默认）
    --strings        输出全部字符串及偏移（含槽位段划分）
    --params         参数表: id / min / max / default（可配 --cdi 附中文名）
    --json           以 JSON 输出（配合以上选项）
    --cdi PATH       对照 cdi3.json，为 ID 附注显示名（中文）

示例:
    uv run python scripts/moc3_inspect.py frontend/public/assets/live2d/rlmlr/rlmlr.moc3 --summary
    uv run python scripts/moc3_inspect.py frontend/public/assets/live2d/rlmlr/rlmlr.moc3 \
        --params --cdi frontend/public/assets/live2d/rlmlr/rlmlr.cdi3.json

Cubism Core 对照（浏览器/Node 内取可靠几何数据）:
    const moc = Live2DCubismCore.Moc.fromArrayBuffer(buf);
    const model = Live2DCubismCore.Model.fromMoc(moc);
    model.parameters.ids / .minimumValues / .maximumValues / .defaultValues / .keyCounts
    model.drawables.ids / .vertexCounts / .vertexUvs / .vertexPositions / .opacities
    model.parts.ids / .opacities
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys

# moc3 版本字节 → Cubism 版本字符串（官方 csmMocVersion 语义）
MOC_VERSIONS = {
    1: "3.0.00",
    2: "3.3.00",
    3: "4.0.00",
    4: "4.2.00",
    5: "5.0.00",  # rlmlr.moc3 实测: 字节 5, Core SDK 报告 5.1.0 兼容加载
}

# 头部布局: v3.x 在偏移 8.. 起有 canvas centerX/centerY/pixelsPerUnit/width/height;
# v5 实测(rlmlr) 头部 64 字节内除 magic+version 外全 0 —— canvas 信息移入数据段,
# 头部解析仅保证 magic/version 可靠。


class Moc3ParseError(Exception):
    """moc3 解析失败（结构不符合预期时抛出，避免输出错误数据）。"""


class Moc3:
    """moc3 文件的启发式解析结果。"""

    def __init__(self, path: str):
        self.path = path
        with open(path, "rb") as f:
            self.data = f.read()
        self._param_ids_cache: list[str] | None = None
        self._param_ids_section_off: int | None = None
        self._parse_header()
        self._collect_strings()
        self._find_sections()

    # ---------- 头部 ----------

    def _parse_header(self) -> None:
        d = self.data
        if len(d) < 64:
            raise Moc3ParseError(f"文件过小: {len(d)} 字节")
        if d[:4] != b"MOC3":
            raise Moc3ParseError(f"magic 不符: {d[:4]!r}（不是 moc3 文件）")
        self.version_byte = d[4]
        self.version = MOC_VERSIONS.get(self.version_byte, f"未知(字节={self.version_byte})")
        # canvas 字段仅 3.x 头部存在; v5 头部为 0, 运行时由数据段提供（Core canvasinfo）
        self.center_x = struct.unpack_from("<f", d, 8)[0]
        self.center_y = struct.unpack_from("<f", d, 12)[0]
        self.pixels_per_unit = struct.unpack_from("<f", d, 16)[0]
        self.canvas_width = struct.unpack_from("<f", d, 20)[0]
        self.canvas_height = struct.unpack_from("<f", d, 24)[0]

    # ---------- 字符串表 ----------

    def _collect_strings(self) -> None:
        """扫描可打印 ASCII 字符串（moc3 将 ID 存放在 64 字节定长槽位中）。"""
        found: list[tuple[int, str]] = []
        for m in re.finditer(rb"[A-Za-z_][A-Za-z0-9_]{1,63}", self.data):
            found.append((m.start(), m.group(0).decode("ascii")))
        self.strings = found
        self._slotted_sections = self._find_slotted_sections(found)

    def _find_slotted_sections(self, found: list[tuple[int, str]]) -> list[list[tuple[int, str]]]:
        """按「64 字节定长槽位」特征切分字符串段。

        moc3 (v3+/v5 实测) 把各 ID 表存为定长槽位（rlmlr: 0x40 字节/条）。
        连续两条字符串偏移差恰为 slot 大小即归入同段; 段内条数即真实表长。
        返回按起始偏移排序的段列表。
        """
        sections: list[list[tuple[int, str]]] = []
        cur: list[tuple[int, str]] = []
        prev_off = None
        slot = 0x40
        for off, s in found:
            if prev_off is not None and off - prev_off == slot:
                cur.append((off, s))
            else:
                if len(cur) >= 4:  # 少于4条的连续段视为噪声
                    sections.append(cur)
                cur = [(off, s)]
            prev_off = off
        if len(cur) >= 4:
            sections.append(cur)
        return sections

    def _param_ids(self) -> list[str]:
        """参数 ID = 槽位段中「最长且全部成员不含 slot 噪声」的段。

        优先匹配同时含 'ParamAngleX' 与 'ParamMouthOpenY'（标准参数必含）的段;
        否则退化为取最长的段。
        """
        if self._param_ids_cache is not None:
            return self._param_ids_cache
        chosen: list[tuple[int, str]] | None = None
        for sec in self._slotted_sections:
            names = [s for _, s in sec]
            if "ParamAngleX" in names and "ParamMouthOpenY" in names:
                chosen = sec
                break
        if chosen is None:
            chosen = max(self._slotted_sections, key=len, default=[])
        self._param_ids_section_off = chosen[0][0] if chosen else None
        param_ids = [s for _, s in chosen]
        self._param_ids_cache = param_ids
        return param_ids

    def _section_by_names(self, prefix: str) -> list[str]:
        """取「全 members 前缀匹配」的最长槽位段; 若该前缀的最大完整段明显
        小于散布在各段的成员总数（多表槽位连排打散了段）, 则合并所有非参数段
        中按前缀匹配的成员（按偏移序去重）。"""
        param_sec = getattr(self, "_param_ids_section_off", None)
        full_match: list[str] = []
        others: list[str] = []
        for sec in self._slotted_sections:
            if sec[0][0] == param_sec:
                continue
            names = [s for _, s in sec]
            if all(n.startswith(prefix) for n in names) and len(names) > len(full_match):
                full_match = names
            others.extend(names)
        # 合并所有段的匹配者（跨段散布情形, 如 rlmlr 的 drawable 段被按键名打断）
        merged: list[str] = []
        seen: set[str] = set()
        for n in others:
            if n.startswith(prefix) and n not in seen:
                seen.add(n)
                merged.append(n)
        return merged if len(merged) > len(full_match) else (full_match or merged)

    def _id_like(self) -> dict[str, list[str]]:
        """按槽位段分类: 参数段（含 ParamAngleX）/ Part* 段 / ArtMesh* 段。"""
        groups: dict[str, list[str]] = {
            "param": self._param_ids(),
            "part": self._section_by_names("Part"),
            "artmesh": self._section_by_names("ArtMesh"),
            "other": [],
        }
        seen = set(groups["param"]) | set(groups["part"]) | set(groups["artmesh"])
        for _, s in self.strings:
            if s not in seen and s not in groups["other"]:
                groups["other"].append(s)
        return groups

    # ---------- 数值段（启发式） ----------

    def _find_sections(self) -> None:
        """定位各数值表。

        v5 实测布局(rlmlr, Core 校准):
          参数 ID 槽位段 0xcbf0-0xf970 → 紧随 max 表@0xf980(182f)
          → min 表@0xfc80(182f) → default 表@0xff80(182f)。
        即: **参数数值表紧随 ID 槽位段之后按序排列, 且 max/min/default 大致等距
        (相邻间距 ≈ 0x300)** —— 该间距关系用于从候选中裁决 default 表位置。

        定位策略: 从 ID 段尾部起在 64KB 窗口内枚举全部 4 字节对齐的
        n-float 候选数组, 用内容特征挑选 min/max/default 组合:
          - 错位副本以 padding 的 0 开头 → 要求 min/max 首元素非零
          - min 表必含负值、max 表必含 ≥10 的值（标准参数 AngleX ±30）
          - default 允许零开头: 取通过 mn<=df<=mx 且最接近「等距预测位置」的候选
        """
        n = len(self._param_ids())
        if n == 0:
            raise Moc3ParseError("未能从槽位段识别参数 ID 表")
        self.param_count = n

        sec_off = getattr(self, "_param_ids_section_off", None)
        if sec_off is None or not self._slotted_sections:
            raise Moc3ParseError("缺少参数 ID 段位置")
        # 找到 ID 段的最后一条字符串, 数值表从其后的槽位边界开始
        ids_section = next(s for s in self._slotted_sections if s[0][0] == sec_off)
        tail = ids_section[-1][0] + 0x40  # 最后槽位结束处
        start = (tail + 3) & ~3
        end_search = min(len(self.data) - n * 4, start + 131072)

        # 扫描策略: 数值表紧随 ID 段之后的区域（Core 校准: max@0xf980 在末槽位
        # 0xf970 后, min@0xfc80 再后, default 更远; 表间夹有零星小数据）。
        # 因此枚举区域内全部 4 字节对齐候选（不去重）, 并用内容特征过滤:
        #   - 真表非平凡: 含负值(min)/含>=10 的值(max)等
        #   - 组合约束: mn<=df<=mx
        arrays: list[tuple[int, list[float]]] = []
        off = start
        win = 65536
        while off <= end_search and off - start < win and len(arrays) < 400:
            if off >= 4 and struct.unpack_from("<f", self.data, off - 4)[0] == 0.0:
                vals = struct.unpack_from(f"<{n}f", self.data, off)
                if all(-1e5 <= v <= 1e5 for v in vals) and any(v != 0 for v in vals[:16]):
                    arrays.append((off, list(vals)))
            off += 4
        # 错位去重: padding 后的真表头会产生含前导零的错位副本, 同簇相距 <64B。
        # 保留全簇成员（不同表的前导零特征不同: min/max 首元非零、default 可为零开头）,
        # 由后续内容校验（首元非零 / 含负值 / 含≥10 / mn<=df<=mx）与「等距预测」裁决。
        clusters: list[list[tuple[int, list[float]]]] = []
        for cand in arrays:
            if clusters and cand[0] - clusters[-1][-1][0] < 64:
                clusters[-1].append(cand)
            else:
                clusters.append([cand])
        arrays = [c for cl in clusters for c in cl]
        # 在相邻数组中找 (mn<=df<=mx) 组合; 枚举所有三元组合（仅 8 个候选）
        found = None
        for i, (off_m, vm) in enumerate(arrays):
            # 错位副本以 padding 的 0 开头, 真实 min/max 表首元素非零;
            # min 表必含负值（AngleX=-30 等标准参数）
            if vm[0] == 0 or not any(v < 0 for v in vm):
                continue
            for j, (off_x, vx) in enumerate(arrays):
                if j == i or vx[0] == 0:
                    continue
                if not all(vm[k] <= vx[k] for k in range(n)):
                    continue
                if not any(v >= 10 for v in vx):
                    continue
                if abs(off_x - off_m) > 8192:
                    continue
                # default 表多为稀疏零值, 与错位副本不可靠区分 —— 收集全部
                # 合法候选, 再按「等距预测」择一（见下方 picked）。
                d_cands: list[tuple[int, list[float]]] = []
                for k2, (off_d, vd) in enumerate(arrays):
                    if k2 in (i, j):
                        continue
                    if not all(vm[k] <= vd[k] <= vx[k] for k in range(n)):
                        continue
                    if vd == vm or vd == vx:
                        continue
                    dist = off_d - off_m if off_d >= off_m else 10**9
                    if dist <= 1024:
                        d_cands.append((off_d, vd))
                # 按偏移去重后, 用「三张参数表等距排布」的间距预测挑候选:
                # max→min→default 在 moc3 中通常等距, 故 default ≈ min + |min - max|。
                # 原「取最远离零区(最大偏移)」的启发式, 会在错位副本地址高于真表时
                # 误选把 min 表尾值串位进来的副本 (rlmlr 实测: 真表@0xff80 被跳过,
                # 错选 0xffa0 的右移 8-float 副本, 致 ParamAngleX/ParamEyeLOpen 默认值错)。
                if d_cands:
                    uniq = {}
                    for off_d, vd in d_cands:
                        uniq[off_d] = (off_d, vd)
                    expected = off_m + abs(off_m - off_x)
                    picked = min(uniq.values(), key=lambda c: abs(c[0] - expected))
                    found = (vm, vx, picked[1], off_m, off_x, picked[0])
                    break
            if found:
                break
        if not found:
            raise Moc3ParseError("ID 段后未找到匹配的 min/max/default 数组")
        vm, vx, vd, off_m, off_x, off_d = found
        self._param_values = {}
        for idx, pid in enumerate(self._param_ids()):
            self._param_values[pid] = (vm[idx], vx[idx], vd[idx])
        self.tables = {"min": off_m, "max": off_x, "default": off_d}
        print(f"提示: 参数表定位 min@{hex(off_m)} max@{hex(off_x)} default@{hex(off_d)}", file=sys.stderr)
        print(
            "注意: min/max 已通过内容校验（可信）; default 用「等距排布」预测裁决"
            "（rlmlr 实测全对, 但仅经此一模校准）, 关键用途请以 Cubism Core 的 "
            "getParameterDefaultValues 为准",
            file=sys.stderr,
        )

    # ---------- 输出 ----------

    def summary(self) -> dict:
        groups = self._id_like()
        # canvas 字段仅 3.x 头部有效; v4+/v5 头部此处为 0, 真值移入数据段
        # (Core 的 model.canvasinfo 才有), 直接照读会误报 0×0, 故屏蔽为 None。
        header_canvas_valid = self.version_byte <= 3
        return {
            "file": self.path,
            "version": self.version,
            "canvas": (
                {
                    "width": self.canvas_width,
                    "height": self.canvas_height,
                    "pixels_per_unit": self.pixels_per_unit,
                    "center": [self.center_x, self.center_y],
                }
                if header_canvas_valid
                else None
            ),
            "counts": {
                "parameters": self.param_count,
                "drawables_artmesh_strings": len(groups["artmesh"]),
                "parts_strings": len(groups["part"]),
            },
            "param_ids_preview": self._param_ids()[:10],
        }

    def params_table(self) -> list[dict]:
        return [{"id": pid, "min": mn, "max": mx, "default": df} for pid, (mn, mx, df) in self._param_values.items()]

    def drawables_table(self) -> list[dict]:
        # 注意: index 是「本解析器枚举 ArtMesh* 字符串的自身顺序」, 且会漏掉被其它
        # 键名打断的条目 —— 不等于 Cubism Core 的 drawable 索引（rlmlr 实测: 解析器
        # 184 条 / ArtMesh300=170, Core 194 条 / ArtMesh300=180）。仅供 ID 速查,
        # 需要真实索引/几何请用 Core 的 model.drawables.ids.indexOf(...)。
        return [{"index": i, "id": aid} for i, aid in enumerate(self._id_like()["artmesh"])]


def _load_cdi_names(cdi_path: str) -> dict[str, str]:
    """从 cdi3.json 读取 id → 显示名对照。"""
    with open(cdi_path, encoding="utf-8") as f:
        cdi = json.load(f)
    names: dict[str, str] = {}
    for p in cdi.get("Parameters", []):
        names[p["Id"]] = p["Name"]
    for pt in cdi.get("Parts", []):
        names[pt["Id"]] = pt["Name"]
    return names


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="moc3 结构解析工具（研究用, 启发式）")
    ap.add_argument("moc3", help="moc3 文件路径")
    ap.add_argument("--summary", action="store_true", help="概览（默认行为，占位以显式化）")
    ap.add_argument("--strings", action="store_true", help="输出原始字符串表")
    ap.add_argument("--params", action="store_true", help="输出参数表")
    ap.add_argument("--drawables", action="store_true", help="输出 drawable(ArtMesh) ID 列表")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    ap.add_argument("--cdi", help="cdi3.json 路径, 为 ID 附注显示名")
    args = ap.parse_args(argv)

    try:
        moc = Moc3(args.moc3)
    except (Moc3ParseError, OSError) as e:
        print(f"错误: {e}", file=sys.stderr)
        return 1

    cdi_names = _load_cdi_names(args.cdi) if args.cdi else {}

    if args.strings:
        for off, s in moc.strings:
            name = cdi_names.get(s)
            suffix = f"  # {name}" if name else ""
            print(f"0x{off:06x}  {s}{suffix}")
        return 0

    if args.params:
        rows = moc.params_table()
        if args.json:
            for r in rows:
                if r["id"] in cdi_names:
                    r["name"] = cdi_names[r["id"]]
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            print(f"{'id':<28} {'min':>10} {'max':>10} {'default':>10}  name")
            for r in rows:
                name = cdi_names.get(r["id"], "")
                print(f"{r['id']:<28} {r['min']:>10.3f} {r['max']:>10.3f} {r['default']:>10.3f}  {name}")
        return 0

    if args.drawables:
        rows = moc.drawables_table()
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            print(f"{'index':>5} {'id':<28}")
            for r in rows:
                print(f"{r['index']:>5} {r['id']:<28}")
        print(
            "\n（注意: 上方 index 是本工具枚举 ArtMesh 字符串的自身顺序, 非 Core 的 drawable 索引;\n"
            "  顶点数/UV/真实索引请用 Cubism Core 的 model.drawables.ids / .vertexCounts / .vertexUvs）",
            file=sys.stderr,
        )
        return 0

    # 默认 --summary
    out = moc.summary()
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"文件: {out['file']}")
        print(f"Cubism 版本: {out['version']} (版本字节 {moc.version_byte})")
        t = moc.tables
        print(
            f"参数表定位: min@{hex(t['min'])} max@{hex(t['max'])} default@{hex(t['default'])}"
            "（default 依等距预测, 以 Core 为准）"
        )
        print(f"参数: {out['counts']['parameters']}")
        print(f"Drawable(ArtMesh) 字符串: {out['counts']['drawables_artmesh_strings']}（Core 真值可能略多）")
        print(f"Part 字符串: {out['counts']['parts_strings']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
