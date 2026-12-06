import time
BUDGET_SEC = 10.0  # 协议常量：美团线上每 case wall 上限；Genius 本地会改写此行，不要自行修改


P_UNCOV = 100.0


def _parse_candidates(input_text: str):
    lines = [line.strip() for line in input_text.splitlines() if line.strip()]
    start = 1 if lines and lines[0].startswith("task_id_list") else 0

    best = {}
    all_tasks = set()

    for line in lines[start:]:
        parts = line.split("\t")
        if len(parts) < 4:
            continue

        # Preserve input bundle string verbatim — online judge does not
        # canonicalize task ordering, so neither do we.
        bundle = parts[0].strip()
        _seen: set = set()
        _tasks: list = []
        for _t in (x.strip() for x in bundle.split(",")):
            if _t and _t not in _seen:
                _seen.add(_t); _tasks.append(_t)
        tasks = tuple(_tasks)
        courier = parts[1].strip()
        if not tasks or not courier:
            continue

        try:
            score = float(parts[2])
            willingness = float(parts[3])
        except ValueError:
            continue

        willingness = min(1.0, max(0.0, willingness))
        n = len(tasks)
        # Judge averages E over ascending and descending willingness order.
        # E = T_1 with T_k = w_k*s_k + (1-w_k)*T_(k+1), terminal = P_UNCOV*n.
        # With a single willingness value, ascending and descending orders
        # give the same chain, so E = w*score + (1-w)*P_UNCOV*n.
        norm = willingness * score + (1.0 - willingness) * P_UNCOV * n
        formula = norm
        dense_rank = formula / max(1, n)
        key = (bundle, courier)

        prev = best.get(key)
        if prev is None or norm < prev[5] or (norm == prev[5] and score < prev[3]):
            best[key] = (bundle, tasks, courier, score, willingness, norm, formula, dense_rank)
        all_tasks.update(tasks)

    rows = list(best.values())
    rows.sort(key=lambda r: (r[7], r[6], r[5], -len(r[1]), r[0], r[2]))
    return rows, all_tasks


def _score_solution(result, lookup, all_tasks):
    covered = set()
    total = 0.0
    for bundle, courier in result:
        row = lookup.get((bundle, courier))
        if row is None:
            continue
        _b, tasks, _c, _s, _w, norm, _formula, _dense = row
        total += norm
        covered.update(tasks)
    total += P_UNCOV * len(all_tasks - covered)
    return total


def _greedy(rows):
    used_tasks = set()
    used_couriers = set()
    result = []
    for bundle, tasks, courier, _s, _w, _norm, _formula, _dense in rows:
        if courier in used_couriers:
            continue
        if any(task in used_tasks for task in tasks):
            continue
        used_couriers.add(courier)
        used_tasks.update(tasks)
        result.append((bundle, courier))
    return result


def _finalize(result):
    """跨行去重兜底层（输出层硬契约）。按出现顺序贪心保留先出现的行，
    丢弃跨行重复 courier 或 task 的整行，以及空 bundle 行。
    即使算法保证无 dup 也必须保留这一层——stale-snapshot bug 极难自查，
    Genius 把跨行重复整 case 判最大惩罚 100*N。"""
    seen_t, seen_c = set(), set()
    out = []
    for bundle, couriers in result:
        ts = [t.strip() for t in str(bundle).split(',') if t.strip()]
        if isinstance(couriers, (list, tuple)):
            cs = [str(c).strip() for c in couriers if str(c).strip()]
        else:
            cs = [c.strip() for c in str(couriers).split(',') if c.strip()]
        if not ts or not cs:
            continue
        if any(t in seen_t for t in ts):
            continue
        if any(c in seen_c for c in cs):
            continue
        seen_t.update(ts)
        seen_c.update(cs)
        out.append((bundle, couriers))
    return out


def _local_search(result, rows, lookup, all_tasks, deadline):
    """Greedy improvement: repeatedly try to add an uncovered task via a
    candidate row whose courier is free and whose tasks are all uncovered,
    or replace a selected row with a cheaper one freeing its courier."""
    cur = list(result)
    cur_score = _score_solution(cur, lookup, all_tasks)
    used_c = {c for _b, c in cur}
    used_t = set()
    for b, _c in cur:
        row = lookup.get((b, _c))
        if row:
            used_t.update(row[1])

    improved = True
    while improved:
        if time.monotonic() > deadline:
            break
        improved = False
        # Try to add a row covering only uncovered tasks with a free courier.
        for r in rows:
            bundle, tasks, courier = r[0], r[1], r[2]
            if courier in used_c:
                continue
            if any(t in used_t for t in tasks):
                continue
            # Adding this row: gain = covered tasks * P_UNCOV - norm
            gain = P_UNCOV * len(tasks) - r[5]
            if gain > 1e-9:
                cur.append((bundle, courier))
                used_c.add(courier)
                used_t.update(tasks)
                cur_score -= gain
                improved = True
                break
        if improved:
            continue
        # Try superset replacement: replace one selected row with a candidate
        # whose tasks are a superset of the old row's tasks (covers more).
        for i, (b, c) in enumerate(cur):
            old = lookup.get((b, c))
            if old is None:
                continue
            old_tasks = set(old[1])
            for r in rows:
                if r[2] in used_c and r[2] != c:
                    continue
                if r[2] == c and r[0] == b:
                    continue
                if not old_tasks.issubset(set(r[1])):
                    continue
                if len(r[1]) <= len(old[1]):
                    continue
                conflict = False
                for j, (b2, c2) in enumerate(cur):
                    if j == i:
                        continue
                    o2 = lookup.get((b2, c2))
                    if o2 and any(t in o2[1] for t in r[1]):
                        conflict = True
                        break
                if conflict:
                    continue
                delta = r[5] - old[5] - P_UNCOV * (len(r[1]) - len(old[1]))
                if delta < -1e-9:
                    cur[i] = (r[0], r[2])
                    used_c = (used_c - {c}) | {r[2]}
                    used_t = (used_t - old_tasks) | set(r[1])
                    cur_score += delta
                    improved = True
                    break
            if improved:
                break
        if improved:
            continue
        # Try 2-for-1: drop two selected rows, add one candidate covering
        # their union plus uncovered tasks with a free courier.
        for i in range(len(cur)):
            if time.monotonic() > deadline:
                break
            bi, ci = cur[i]
            oi = lookup.get((bi, ci))
            if oi is None:
                continue
            for j in range(i + 1, len(cur)):
                bj, cj = cur[j]
                oj = lookup.get((bj, cj))
                if oj is None:
                    continue
                freed_c = {ci, cj}
                freed_t = set(oi[1]) | set(oj[1])
                base_used_t = used_t - freed_t
                for r in rows:
                    if r[2] in used_c and r[2] not in freed_c:
                        continue
                    if r[2] == ci and r[0] == bi:
                        continue
                    if r[2] == cj and r[0] == bj:
                        continue
                    if any(t in base_used_t for t in r[1]):
                        continue
                    new_cov = len(set(r[1]) - base_used_t)
                    old_cov = len(freed_t - base_used_t)
                    delta = r[5] - oi[5] - oj[5] - P_UNCOV * (new_cov - old_cov)
                    if delta < -1e-9:
                        cur.pop(j)
                        cur.pop(i)
                        cur.append((r[0], r[2]))
                        used_c = (used_c - freed_c) | {r[2]}
                        used_t = base_used_t | set(r[1])
                        cur_score += delta
                        improved = True
                        break
                if improved:
                    break
            if improved:
                break
        if improved:
            continue
        # Try swap: replace one selected row with a better row freeing courier.
        for i, (b, c) in enumerate(cur):
            old = lookup.get((b, c))
            if old is None:
                continue
            old_tasks = set(old[1])
            for r in rows:
                if r[2] in used_c and r[2] != c:
                    continue
                if r[2] == c and r[0] == b:
                    continue
                # new row must not conflict with other selected tasks
                conflict = False
                for j, (b2, c2) in enumerate(cur):
                    if j == i:
                        continue
                    o2 = lookup.get((b2, c2))
                    if o2 and any(t in o2[1] for t in r[1]):
                        conflict = True
                        break
                if conflict:
                    continue
                # compute delta: remove old, add new
                new_used_t = (used_t - old_tasks) | set(r[1])
                new_used_c = (used_c - {c}) | {r[2]}
                # approximate delta on covered tasks
                old_cov = len(old_tasks - (used_t - old_tasks))
                new_cov = len(set(r[1]) - (used_t - old_tasks))
                delta = r[5] - old[5] - P_UNCOV * (new_cov - old_cov)
                if delta < -1e-9:
                    cur[i] = (r[0], r[2])
                    used_c = new_used_c
                    used_t = new_used_t
                    cur_score += delta
                    improved = True
                    break
            if improved:
                break
    return cur


def solve(input_text: str) -> list:
    deadline = time.monotonic() + BUDGET_SEC - 0.5  # 软超时；超过即返回当前最优
    rows, all_tasks = _parse_candidates(input_text)
    if not rows:
        return []

    lookup = {(r[0], r[2]): r for r in rows}

    # Anchor 1: density-aware ranking.
    result_a = _greedy(rows)

    # Anchor 2: conservative visible-first ordering.
    rows_b = sorted(rows, key=lambda r: (r[5], r[3], r[7], -len(r[1]), r[0], r[2]))
    result_b = _greedy(rows_b)

    # Anchor 3: pure norm ordering.
    rows_c = sorted(rows, key=lambda r: (r[5], r[7], -len(r[1]), r[0], r[2]))
    result_c = _greedy(rows_c)

    # Anchor 4: rare-task-first ordering. Tasks with few candidate options
    # are harder to cover, so prefer rows that cover them early.
    task_freq = {}
    for r in rows:
        for t in r[1]:
            task_freq[t] = task_freq.get(t, 0) + 1
    rows_d = sorted(
        rows,
        key=lambda r: (
            sum(task_freq.get(t, 0) for t in r[1]) / max(1, len(r[1])),
            r[7],
            r[5],
            -len(r[1]),
            r[0],
            r[2],
        ),
    )
    result_d = _greedy(rows_d)

    # Anchor 5: low-norm-first with high task count tiebreak.
    rows_e = sorted(rows, key=lambda r: (r[5], -len(r[1]), r[7], r[0], r[2]))
    result_e = _greedy(rows_e)

    candidates = [result_a, result_b, result_c, result_d, result_e]
    best = min(candidates, key=lambda res: _score_solution(res, lookup, all_tasks))

    best = _local_search(best, rows, lookup, all_tasks, deadline)
    return _finalize(best)
