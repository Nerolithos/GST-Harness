import random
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

        # Preserve input bundle string verbatim — the judge does not
        # canonicalize task ordering, so neither do we.
        bundle = parts[0].strip()
        courier = parts[1].strip()
        if not bundle or not courier:
            continue

        try:
            score = float(parts[2])
            willingness = float(parts[3])
        except ValueError:
            continue

        willingness = min(1.0, max(0.0, willingness))
        _seen: set = set()
        _tasks: list = []
        for _t in (x.strip() for x in bundle.split(",")):
            if _t and _t not in _seen:
                _seen.add(_t); _tasks.append(_t)
        if not _tasks:
            continue
        tasks = tuple(_tasks)

        n = len(tasks)
        # Exact expected cost of this candidate used as a lone (primary-only) chain.
        e1 = willingness * score + (1.0 - willingness) * P_UNCOV * n
        key = (bundle, courier)

        prev = best.get(key)
        if prev is None or e1 < prev[0]:
            best[key] = (e1, bundle, tasks, courier, score, willingness)
        all_tasks.update(tasks)

    return list(best.values()), all_tasks


MAX_CHAIN = 6  # 每行最多的 courier 数（primary + backups）


def _chain_cost(nodes, n: int) -> float:
    """一行输出行的期望成本：T_k = w_k*s_k + (1-w_k)*T_(k+1)，
    末尾为每任务 100 的未覆盖惩罚；judge 对 willingness 升序/降序两种排列取平均。"""
    base = P_UNCOV * n
    if not nodes:
        return base

    def run(order):
        acc = base
        for _c, s, w in reversed(order):
            acc = w * s + (1.0 - w) * acc
        return acc

    asc = sorted(nodes, key=lambda x: (x[2], x[1]))
    return 0.5 * (run(asc) + run(asc[::-1]))


def _sol_cost(sol, all_tasks) -> float:
    covered = set()
    total = 0.0
    for _bundle, tasks, nodes in sol:
        total += _chain_cost(nodes, len(tasks))
        covered.update(tasks)
    total += P_UNCOV * len(all_tasks - covered)
    return total


def _build(cands, key_fn, deadline, saving=None):
    used_c, used_t = set(), set()
    sol = []
    if saving is None:
        saving = {}
    for e1, bundle, tasks, courier, s, w in sorted(cands, key=key_fn):
        if time.monotonic() > deadline:
            break
        if courier in used_c:
            continue
        if any(t in used_t for t in tasks):
            continue
        if saving.get((bundle, courier), P_UNCOV * len(tasks) - e1) <= 0.0:
            continue
        used_c.add(courier)
        used_t.update(tasks)
        sol.append([bundle, tasks, [(courier, s, w)]])
    return sol, used_c, used_t


def _refill(ordered, sol, used_c, used_t, deadline, saving=None):
    present = set(row[0] for row in sol)
    if saving is None:
        saving = {}
    for e1, bundle, tasks, courier, s, w in ordered:
        if time.monotonic() > deadline:
            break
        if bundle in present or courier in used_c:
            continue
        if any(t in used_t for t in tasks):
            continue
        if saving.get((bundle, courier), P_UNCOV * len(tasks) - e1) <= 0.0:
            continue
        used_c.add(courier)
        used_t.update(tasks)
        present.add(bundle)
        sol.append([bundle, tasks, [(courier, s, w)]])
    return sol, used_c, used_t


def _add_backups(sol, by_bundle, used_c, deadline, max_chain=MAX_CHAIN):
    """全局贪心追加备份：每轮挑「该行期望成本下降最多」的 (行, courier) 对，
    让稀缺 courier 优先补给残余未覆盖质量最大的行。只在严格降低该行成本时
    追加，因此不会出现「备份吸铁石」。nodes 列表原地扩展，直接写回 sol。"""
    rows = []
    for bundle, tasks, nodes in sol:
        rows.append((nodes, len(tasks), bundle, _chain_cost(nodes, len(tasks))))
    while time.monotonic() < deadline:
        bi, bg, bc = -1, 1e-9, None
        for i, (nodes, n, bundle, base) in enumerate(rows):
            if len(nodes) >= max_chain:
                continue
            for courier, s, w in by_bundle.get(bundle, ()):
                if courier in used_c:
                    continue
                c2 = _chain_cost(nodes + [(courier, s, w)], n)
                gain = base - c2
                if gain > bg:
                    bg, bi, bc = gain, i, (courier, s, w, c2)
            if time.monotonic() > deadline:
                break
        if bi < 0:
            break
        nodes, n, bundle, _base = rows[bi]
        courier, s, w, c2 = bc
        nodes.append((courier, s, w))
        rows[bi] = (nodes, n, bundle, c2)
        used_c.add(courier)
    return sol


def _key_saving(r):
    return (r[0] - P_UNCOV * len(r[2]), -len(r[2]), r[1], r[3])


def _key_density(r):
    return (r[0] / len(r[2]), r[0], r[1], r[3])


def _key_coverage(r):
    return (-len(r[2]), r[0] - P_UNCOV * len(r[2]), r[1], r[3])


def _local_search(sol, all_tasks, bmap, deadline):
    """courier 级局部搜索：插入 / 同位替换 / 跨行搬迁。
    行成本只取决于链上 (score, willingness) 的集合，覆盖集合又不变，
    所以每步只重算被触及的行，总成本变化就是这些行的成本差。
    只有总成本严格下降才接受；插入/替换前用 owner 检查跨行唯一性。"""
    cur = [[b, t, list(n)] for b, t, n in sol]
    rc = [_chain_cost(row[2], len(row[1])) for row in cur]
    covered = set()
    for row in cur:
        covered.update(row[1])
    cost = sum(rc) + P_UNCOV * len(all_tasks - covered)

    while time.monotonic() < deadline:
        owner = {}
        for ri, row in enumerate(cur):
            for c, _s, _w in row[2]:
                owner[c] = ri
        hit = False

        # (1) 把仍空闲的 courier 插进已有行
        for ri, row in enumerate(cur):
            nodes, n = row[2], len(row[1])
            if len(nodes) >= MAX_CHAIN:
                continue
            for c, (s, w) in bmap.get(row[0], {}).items():
                if c in owner:
                    continue
                if time.monotonic() > deadline:
                    return cur, cost
                nc = _chain_cost(nodes + [(c, s, w)], n)
                if nc < rc[ri] - 1e-9:
                    cost += nc - rc[ri]
                    rc[ri] = nc
                    row[2] = nodes + [(c, s, w)]
                    hit = True
                    break
            if hit:
                break
        if hit:
            continue

        # (2) 用同 bundle 的空闲 courier 原位替换链上某个节点
        for ri, row in enumerate(cur):
            nodes, n = row[2], len(row[1])
            for j in range(len(nodes)):
                for c, (s, w) in bmap.get(row[0], {}).items():
                    if c in owner:
                        continue
                    if time.monotonic() > deadline:
                        return cur, cost
                    nc = _chain_cost(nodes[:j] + [(c, s, w)] + nodes[j + 1:], n)
                    if nc < rc[ri] - 1e-9:
                        cost += nc - rc[ri]
                        rc[ri] = nc
                        row[2] = nodes[:j] + [(c, s, w)] + nodes[j + 1:]
                        hit = True
                        break
                if hit:
                    break
            if hit:
                break
        if hit:
            continue

        # (3) 把一个 courier 从一行搬到另一行（它能服务的 bundle）
        for ri, row in enumerate(cur):
            nodes = row[2]
            if len(nodes) < 2:
                continue
            for j in range(len(nodes)):
                mv = nodes[j]
                for rk, other in enumerate(cur):
                    if rk == ri or len(other[2]) >= MAX_CHAIN:
                        continue
                    info = bmap.get(other[0], {}).get(mv[0])
                    if info is None:
                        continue
                    if time.monotonic() > deadline:
                        return cur, cost
                    src = _chain_cost(nodes[:j] + nodes[j + 1:], len(row[1]))
                    dst = _chain_cost(other[2] + [(mv[0], info[0], info[1])], len(other[1]))
                    delta = (src - rc[ri]) + (dst - rc[rk])
                    if delta < -1e-9:
                        cost += delta
                        rc[ri] = src
                        rc[rk] = dst
                        row[2] = nodes[:j] + nodes[j + 1:]
                        other[2] = other[2] + [(mv[0], info[0], info[1])]
                        hit = True
                        break
                if hit:
                    break
            if hit:
                break
        if hit:
            continue

        # (4) 跨行交换节点：两个 courier 各自能服务对方的 bundle。
        # 交换保持覆盖和唯一性不变，只重算这两行。
        for ri in range(len(cur)):
            row = cur[ri]
            nodes = row[2]
            n = len(row[1])
            for rk in range(ri + 1, len(cur)):
                other = cur[rk]
                onodes = other[2]
                on = len(other[1])
                for j in range(len(nodes)):
                    cj, _sj, _wj = nodes[j]
                    info_j = bmap.get(other[0], {}).get(cj)
                    if info_j is None:
                        continue
                    for l in range(len(onodes)):
                        cl, _sl, _wl = onodes[l]
                        info_l = bmap.get(row[0], {}).get(cl)
                        if info_l is None:
                            continue
                        if time.monotonic() > deadline:
                            return cur, cost
                        na = nodes[:j] + [(cl, info_l[0], info_l[1])] + nodes[j + 1:]
                        nb = onodes[:l] + [(cj, info_j[0], info_j[1])] + onodes[l + 1:]
                        ca = _chain_cost(na, n)
                        cb = _chain_cost(nb, on)
                        delta = (ca - rc[ri]) + (cb - rc[rk])
                        if delta < -1e-9:
                            cost += delta
                            rc[ri] = ca
                            rc[rk] = cb
                            row[2] = na
                            other[2] = nb
                            hit = True
                            break
                    if hit:
                        break
                if hit:
                    break
            if hit:
                break
        if hit:
            continue

        # (5) 删除行内节点：若某节点现在反而抬高该行成本，就释放它。
        for ri, row in enumerate(cur):
            nodes = row[2]
            n = len(row[1])
            if len(nodes) < 2:
                continue
            for j in range(len(nodes)):
                if time.monotonic() > deadline:
                    return cur, cost
                nc = _chain_cost(nodes[:j] + nodes[j + 1:], n)
                if nc < rc[ri] - 1e-9:
                    cost += nc - rc[ri]
                    rc[ri] = nc
                    row[2] = nodes[:j] + nodes[j + 1:]
                    hit = True
                    break
            if hit:
                break
        if hit:
            continue
        break
    return cur, cost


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


def _rebuild_rows(sol, bmap, used_c, deadline, max_chain=MAX_CHAIN):
    """逐行推倒重建链：把该行自己的 courier 放回可用池，从空链开始每步挑
    「降本最多」的 courier（只允许未被他行占用的）。只有该行期望成本严格
    下降才替换，所以总成本单调不升，覆盖与 courier 唯一性都不变。"""
    for row in sol:
        if time.monotonic() > deadline:
            break
        bundle, tasks, nodes = row[0], row[1], row[2]
        n = len(tasks)
        own = set(c for c, _s, _w in nodes)
        avail = []
        for c, sw in bmap.get(bundle, {}).items():
            if c in used_c and c not in own:
                continue
            avail.append((c, sw[0], sw[1]))
        if not avail:
            continue
        cur_cost = _chain_cost(nodes, n)
        new_nodes = []
        best_cost = P_UNCOV * n
        while len(new_nodes) < max_chain:
            pick = None
            for c, s, w in avail:
                if any(c == x[0] for x in new_nodes):
                    continue
                if time.monotonic() > deadline:
                    break
                cc = _chain_cost(new_nodes + [(c, s, w)], n)
                if cc < best_cost - 1e-9 and (pick is None or cc < pick[0]):
                    pick = (cc, c, s, w)
            if pick is None:
                break
            best_cost = pick[0]
            new_nodes.append((pick[1], pick[2], pick[3]))
        if new_nodes and best_cost < cur_cost - 1e-9:
            for c in own:
                used_c.discard(c)
            for c, _s, _w in new_nodes:
                used_c.add(c)
            row[2] = new_nodes
    return sol


def _polish(sol, all_tasks, bmap, by_bundle, cands, saving, deadline, rng, stall_limit=250, chain_cap=MAX_CHAIN):
    """Ruin & recreate 精修：随机丢掉 1~2 行（或整解重来），用带噪声的
    saving 顺序贪心重建（_refill 只补覆盖），再全局补备份、逐行重建链、
    最后做 courier 级局部搜索。仅当精确总成本严格下降才替换 incumbent，
    所以随机性只可能加速收敛，不可能让结果变差。"""
    order = sorted(cands, key=_key_saving)
    best = [[b, t, list(n)] for b, t, n in sol]
    best_cost = _sol_cost(best, all_tasks)
    stall = 0
    while time.monotonic() < deadline and stall < stall_limit:
        if rng.random() < 0.25:
            trial = []
        else:
            trial = [[b, t, list(n)] for b, t, n in best]
            k = 1 if (len(trial) < 3 or rng.random() < 0.6) else 2
            for _ in range(k):
                if len(trial) <= 1:
                    break
                trial.pop(rng.randrange(len(trial)))
        used_c, used_t = set(), set()
        for _b, tasks, nodes in trial:
            used_t.update(tasks)
            for c, _s, _w in nodes:
                used_c.add(c)
        seq = sorted(order, key=lambda r: -saving.get((r[1], r[3]), 0.0) * (1.0 + 0.4 * rng.random()))
        trial, used_c, used_t = _refill(seq, trial, used_c, used_t, deadline, saving)
        if time.monotonic() > deadline:
            break
        _add_backups(trial, by_bundle, used_c, deadline, max_chain=chain_cap)
        _rebuild_rows(trial, bmap, used_c, deadline, max_chain=chain_cap)
        _add_backups(trial, by_bundle, used_c, deadline, max_chain=chain_cap)
        cost = _sol_cost(trial, all_tasks)
        if cost < best_cost - 1e-9:
            ls_end = time.monotonic() + 0.4
            if ls_end > deadline:
                ls_end = deadline
            trial, cost = _local_search(trial, all_tasks, bmap, ls_end)
            used_c = set()
            for _b, _t, _n in trial:
                for c, _s, _w in _n:
                    used_c.add(c)
            _rebuild_rows(trial, bmap, used_c, deadline, max_chain=chain_cap)
            cost = _sol_cost(trial, all_tasks)
        if cost < best_cost - 1e-9:
            best_cost = cost
            best = [[b, t, list(n)] for b, t, n in trial]
            stall = 0
        else:
            stall += 1
    return best, best_cost


def solve(input_text: str) -> list:
    deadline = time.monotonic() + BUDGET_SEC - 0.5  # 软超时；超过即返回当前最优
    cands, all_tasks = _parse_candidates(input_text)
    if not cands:
        return []

    by_bundle = {}
    for _e1, bundle, _tasks, courier, s, w in cands:
        by_bundle.setdefault(bundle, []).append((courier, s, w))

    # 链感知的乐观 saving 估计：锚 courier 再加上最多两个同 bundle 备份的
    # 精确 T_1。低意愿度 bundle 的价值几乎全部来自链条，用单 courier 的 e1
    # 排序/过滤会系统性低估它们。
    saving = {}
    for _e1, bundle, tasks, courier, s, w in cands:
        n = len(tasks)
        nodes = [(courier, s, w)]
        est = _chain_cost(nodes, n)
        taken = set([courier])
        while len(nodes) < 3:
            pick = None
            for c2, s2, w2 in by_bundle.get(bundle, ()):
                if c2 in taken:
                    continue
                cc = _chain_cost(nodes + [(c2, s2, w2)], n)
                if cc < est - 1e-9 and (pick is None or cc < pick[0]):
                    pick = (cc, c2, s2, w2)
            if pick is None:
                break
            est = pick[0]
            taken.add(pick[1])
            nodes.append((pick[1], pick[2], pick[3]))
        saving[(bundle, courier)] = P_UNCOV * n - est

    def _key_chain(r):
        return (-saving[(r[1], r[3])], -len(r[2]), r[1], r[3])

    bmap = {}
    for _e1, bundle, _tasks, courier, s, w in cands:
        bmap.setdefault(bundle, {})[courier] = (s, w)

    best_sol = [None]
    best_cost = [float("inf")]

    def consider(sol):
        cost = _sol_cost(sol, all_tasks)
        if cost < best_cost[0] - 1e-9:
            best_cost[0] = cost
            best_sol[0] = [[b, t, list(nodes)] for b, t, nodes in sol]

    for key_fn in (_key_saving, _key_density, _key_coverage, _key_chain):
        if time.monotonic() > deadline:
            break
        sol, used_c, _used_t = _build(cands, key_fn, deadline, saving)
        consider(sol)
        if time.monotonic() > deadline:
            continue
        back = [[b, t, list(n)] for b, t, n in sol]
        _add_backups(back, by_bundle, set(used_c), deadline)
        consider(back)
        if time.monotonic() < deadline:
            ls_end = time.monotonic() + 1.2
            if ls_end > deadline:
                ls_end = deadline
            trial, _trial_cost = _local_search(back, all_tasks, bmap, ls_end)
            consider(trial)

    # Drop-one / refill：预排序一次，循环里不再重复 sorted()。
    # 预留 1.5s 给最后的 courier 级局部搜索。
    ordered = sorted(cands, key=_key_saving)
    ls_deadline = deadline - 1.5
    if ls_deadline < time.monotonic():
        ls_deadline = time.monotonic()
    improved = True
    while improved and time.monotonic() < ls_deadline:
        improved = False
        base = best_sol[0]
        if not base:
            break
        for i in range(len(base)):
            if time.monotonic() > ls_deadline:
                break
            trial = [[b, t, list(n)] for j, (b, t, n) in enumerate(base) if j != i]
            used_c, used_t = set(), set()
            for _b, tasks, nodes in trial:
                used_t.update(tasks)
                for c, _s, _w in nodes:
                    used_c.add(c)
            trial, used_c, used_t = _refill(ordered, trial, used_c, used_t, ls_deadline, saving)
            _add_backups(trial, by_bundle, used_c, ls_deadline)
            cost = _sol_cost(trial, all_tasks)
            if cost < best_cost[0] - 1e-9:
                best_cost[0] = cost
                best_sol[0] = trial
                improved = True
                break

    if best_sol[0] is None:
        return []

    trial, cost = _local_search(best_sol[0], all_tasks, bmap, deadline)
    if cost < best_cost[0] - 1e-9:
        best_cost[0] = cost
        best_sol[0] = [[b, t, list(n)] for b, t, n in trial]

    if time.monotonic() < deadline:
        extra = [[b, t, list(n)] for b, t, n in best_sol[0]]
        used_c = set()
        for _b, _t, nodes in extra:
            for c, _s, _w in nodes:
                used_c.add(c)
        _add_backups(extra, by_bundle, used_c, deadline, max_chain=32)
        extra_cost = _sol_cost(extra, all_tasks)
        if extra_cost < best_cost[0] - 1e-9:
            trial2, cost2 = _local_search(extra, all_tasks, bmap, deadline)
            if cost2 < extra_cost - 1e-9:
                extra_cost = cost2
                extra = [[b, t, list(n)] for b, t, n in trial2]
            if extra_cost < best_cost[0] - 1e-9:
                best_cost[0] = extra_cost
                best_sol[0] = extra

    if best_sol[0] is not None and time.monotonic() < deadline:
        polish_end = deadline - 0.35
        if polish_end < time.monotonic():
            polish_end = deadline
        p_sol, p_cost = _polish(best_sol[0], all_tasks, bmap, by_bundle, cands,
                                saving, polish_end, random.Random(12345))
        if p_cost < best_cost[0] - 1e-9:
            best_cost[0] = p_cost
            best_sol[0] = p_sol
        if time.monotonic() < deadline:
            trial = [[b, t, list(n)] for b, t, n in best_sol[0]]
            uc = set()
            for _b, _t, _n in trial:
                for c, _s, _w in _n:
                    uc.add(c)
            _add_backups(trial, by_bundle, uc, deadline, max_chain=32)
            _rebuild_rows(trial, bmap, uc, deadline, max_chain=32)
            trial, tc = _local_search(trial, all_tasks, bmap, deadline)
            if tc < best_cost[0] - 1e-9:
                best_cost[0] = tc
                best_sol[0] = trial

    # Extra multi-start polish passes: leverage any remaining budget.  Each
    # pass starts from the exact incumbent, and only a strict exact-cost
    # decrease replaces it, so the final answer can never become worse.
    seed = 54321
    no_gain = 0
    extra_end = deadline - 0.05
    while (best_sol[0] is not None and no_gain < 40
           and time.monotonic() < extra_end):
        p_sol, p_cost = _polish(best_sol[0], all_tasks, bmap, by_bundle, cands,
                                saving, extra_end, random.Random(seed),
                                stall_limit=1200, chain_cap=32)
        seed += 1
        if p_cost < best_cost[0] - 1e-9:
            best_cost[0] = p_cost
            best_sol[0] = p_sol
            no_gain = 0
        else:
            no_gain += 1

    # Final high-cap deterministic sweep on the incumbent.  This catches
    # beneficial backups/rebuilds that became available after the last polish
    # pass reallocated couriers.
    if best_sol[0] is not None and time.monotonic() < deadline:
        trial = [[b, t, list(n)] for b, t, n in best_sol[0]]
        uc = set()
        for _b, _t, _n in trial:
            for c, _s, _w in _n:
                uc.add(c)
        _add_backups(trial, by_bundle, uc, deadline, max_chain=32)
        _rebuild_rows(trial, bmap, uc, deadline, max_chain=32)
        trial, tc = _local_search(trial, all_tasks, bmap, deadline)
        if tc < best_cost[0] - 1e-9:
            best_cost[0] = tc
            best_sol[0] = trial

    return _finalize([(b, [c for c, _s, _w in nodes]) for b, _t, nodes in best_sol[0]])
