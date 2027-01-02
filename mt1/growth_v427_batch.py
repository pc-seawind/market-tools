"""同一可见批次：从前一版取差，先锁所有实绩，再只更新仍未知的季。"""


def apply_batch(path, known, observations):
    changes = []
    for i, actual in sorted(observations.items()):
        revision = i in known
        before = path[i]
        if revision and before == actual:
            continue
        delta = [a - b for a, b in zip(actual, before)]
        changes.append((i, revision, before, actual, delta))
    for i, revision, _, actual, _ in changes:
        path[i] = actual
        if not revision:
            known.append(i)
    for i, _, _, _, delta in changes:
        for t in range(i + 1, len(path)):
            if t not in known:
                weight = 0.5 ** (1 + (t - i - 1) // 4)
                path[t] = [a + weight * d for a, d in zip(path[t], delta)]
    return changes
