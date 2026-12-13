"""Deterministic, offline, actual-byte selection for a batch of upload files.

Variant 0 is always the original. 100 is reserved for an original or a
verified lossless variant. Other scores are comparative product heuristics,
not percentages of readable characters or a guarantee of acceptance.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class _Option:
    index: int
    size: int
    quality: int
    pages: int

    @property
    def cost(self):
        return (int(self.quality < 100), int(self.index != 0),
                100 - self.quality, self.pages)


def _nat(x, label):
    if type(x) is not int or x < 0:
        raise ValueError(label + "必须是非负整数字节数")
    return x


def _option(index, item):
    data = item.get("data")
    if data is not None:
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise ValueError("候选 data 必须为二进制数据")
        size = memoryview(data).nbytes   # never trust an estimate when actual bytes exist
    else:
        size = _nat(item.get("size"), "候选大小")
    quality = 100 if index == 0 else item.get("quality")
    if type(quality) is not int or not 0 <= quality <= 100:
        raise ValueError("候选质量应为 0 到 100 的整数")
    pages = item.get("changed_pages", int(index != 0))
    if isinstance(pages, (list, tuple, set)):
        pages = len(pages)
    if type(pages) is not int or pages < 0:
        raise ValueError("changed_pages 必须为页数或页号列表")
    return _Option(index, size, quality, pages if index else 0)


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2], a[3] + b[3])


# Keeps pathological huge batches from exhausting local memory. When reached,
# actual-byte feasibility and the best possible worst-file grade remain exact.
# Only tie-breaking *within* that grade can then be approximate.
_FRONTIER_LIMIT = 4096


def budget_choose(items, per_limit: int, total_limit: int):
    """Return ok, index choices, actual total bytes and a human-readable reason.

    A failure includes the smallest available files as a *diagnostic*, never
    an export recommendation. Empty input trivially fits. Inclusive limits.
    Preferences: maximize worst file grade; then minimize count of files with
    fidelity loss, number of files changed, aggregate grade loss, touched pages,
    and actual total bytes. 'optimal' describes only those tie-breaks.
    """
    per_limit = _nat(per_limit, "单文件上限")
    total_limit = _nat(total_limit, "整批上限")
    rows, names = [], []
    for item in items:
        if not item.get("variants"):
            raise ValueError("每个文件至少需要一个原件候选")
        rows.append([_option(i, v) for i, v in enumerate(item["variants"])])
        names.append(str(item.get("name", "未命名文件")))
    n = len(rows)
    original_total = sum(row[0].size for row in rows)
    if original_total <= total_limit and all(row[0].size <= per_limit for row in rows):
        return dict(ok=True, choices=[0] * n, total=original_total,
                    reason="原件已符合单文件及总量上限，无需压缩。", optimal=True)
    smallest = [min(row, key=lambda x: (x.size, x.cost, x.index)) for row in rows]
    minimum_total = sum(v.size for v in smallest)
    failed = [i for i, v in enumerate(smallest) if v.size > per_limit]
    if failed or minimum_total > total_limit:
        reasons = []
        if failed:
            shown = "、".join(names[i] for i in failed[:3])
            reasons.append("即使选取最小可用版本，" + shown +
                           (" 等" if len(failed) > 3 else "") + "仍超过单文件上限")
        if minimum_total > total_limit:
            reasons.append(f"整批最小仍为 {minimum_total:,} 字节，比总上限多 {minimum_total-total_limit:,} 字节")
        return dict(ok=False, choices=[v.index for v in smallest], total=minimum_total,
                    reason="；".join(reasons) + "。未生成达标方案。", optimal=True)

    valid = [[v for v in row if v.size <= per_limit] for row in rows]
    def feasible_at(grade):
        total = 0
        for row in valid:
            best = min((v.size for v in row if v.quality >= grade), default=total_limit+1)
            total += best
            if total > total_limit:
                return False
        return True
    lo, hi = 0, 100
    while lo < hi:
        grade = (lo + hi + 1) // 2
        if feasible_at(grade):
            lo = grade
        else:
            hi = grade - 1

    pruned = []
    for row in valid:
        candidates = sorted((v for v in row if v.quality >= lo),
                            key=lambda v: (v.size, v.cost, v.index))
        keep, best = [], None
        for v in candidates:
            if best is None or v.cost < best:
                keep.append(v)
                best = v.cost
        pruned.append(keep)
    suffix = [0] * (n + 1)
    for j in range(n - 1, -1, -1):
        suffix[j] = suffix[j + 1] + pruned[j][0].size

    # A path is (total bytes, lexicographic additive cost, chosen indices).
    frontier = [(0, (0, 0, 0, 0), ())]
    exact = True
    for i, row in enumerate(pruned):
        maximum = total_limit - suffix[i + 1]
        by_cost = {}
        for size, cost, path in frontier:
            for v in row:
                nxt = size + v.size
                if nxt > maximum:
                    break
                nc = _add(cost, v.cost)
                prev = by_cost.get(nc)
                if prev is None or nxt < prev[0] or (nxt == prev[0] and path + (v.index,) < prev[1]):
                    by_cost[nc] = (nxt, path + (v.index,))
        ordered = sorted((sz, c, path) for c, (sz, path) in by_cost.items())
        frontier, best = [], None
        for entry in ordered:
            if best is None or entry[1] < best:
                frontier.append(entry)
                best = entry[1]
        if len(frontier) > _FRONTIER_LIMIT:
            exact = False
            last, div = len(frontier) - 1, _FRONTIER_LIMIT - 1
            frontier = [frontier[k * last // div] for k in range(div + 1)]
    size, cost, path = min(frontier, key=lambda z: (z[1], z[0], z[2]))
    reason = ("已找到不改变画面内容的达标方案。" if lo == 100 else
              "已找到达标方案；有重新编码的内容，提交前请放大核对细节。")
    return dict(ok=True, choices=list(path), total=size, reason=reason, optimal=exact)
