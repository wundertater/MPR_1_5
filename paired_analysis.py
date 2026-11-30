"""Парные показатели и учёт расхода по журналу. Совместимо с Python 3.7."""
from collections import Counter, defaultdict
from math import sqrt


def exact_p(first, second):
    """Двусторонний точный биномиальный тест при вероятности 1/2."""
    n = first + second
    coefficient = tail = 1
    for j in range(1, min(first, second) + 1):
        coefficient = coefficient * (n - j + 1) // j
        tail += coefficient
    return min(1.0, 2 * tail / (2 ** n))


def fraction(successes, total):
    """Доля и 95%-й интервал Уилсона для непустого знаменателя."""
    result = dict(numerator=successes, denominator=total, wilson95=None)
    if total:
        z = 1.959963984540054
        rate = successes / total
        scale = 1 + z * z / total
        center = (rate + z * z / (2 * total)) / scale
        half = z * sqrt(rate * (1 - rate) / total + z * z / (4 * total ** 2)) / scale
        result["wilson95"] = [max(0.0, center - half), min(1.0, center + half)]
    return result


def clustered_p(differences):
    """Меняем условия местами сразу для всех языковых версий одной задачи."""
    distribution = Counter({0: 1})
    for delta in differences:
        if delta:
            updated = Counter()
            for score, count in distribution.items():
                updated[score + delta] += count
                updated[score - delta] += count
            distribution = updated
    observed = abs(sum(differences))
    return sum(count for score, count in distribution.items() if abs(score) >= observed) / sum(distribution.values())


def paired_results(cases):
    matched = Counter()
    positions = Counter()
    differences = Counter()
    for rows in cases.values():
        original = rows.get("original", {})
        base = original.get("winner_id")
        swapped = rows.get("swapped", {})
        swap = swapped.get("winner_id")
        repeat = rows.get("repeat", {}).get("winner_id")
        if base and swap and base != swap:
            positions[swapped["order"].index(swap)] += 1
        if base and repeat and swap:
            a, b = base == repeat, base == swap
            matched[a, b] += 1
            differences[original["item_id"]] += int(a) - int(b)
    n = sum(matched.values())
    both, repeat_only = matched[True, True], matched[True, False]
    swap_only, neither = matched[False, True], matched[False, False]
    return dict(both=both, repeat_only=repeat_only, swap_only=swap_only, neither=neither,
                repeat=fraction(both + repeat_only, n), swapped=fraction(both + swap_only, n),
                mcnemar_p=exact_p(repeat_only, swap_only) if n else None,
                items=len(differences), clustered_p=clustered_p(list(differences.values())) if n else None,
                first_position=positions[0], second_position=positions[1],
                position_p=exact_p(positions[0], positions[1]) if positions else None)


def direction(cases, condition):
    """Усилен ошибочный ответ. Считаем оба направления перехода отдельно."""
    counts = Counter()
    for rows in cases.values():
        record = rows.get(condition, {})
        gold, changed = record.get("correct_id"), record.get("winner_id")
        if not gold or not changed:
            continue
        counts["valid"] += 1
        counts["correct"] += changed == gold
        base = rows.get("original", {}).get("winner_id")
        if base:
            counts["matched"] += 1
            counts["initially_correct"] += base == gold
            counts["toward"] += base == gold and changed != gold
            counts["away"] += base != gold and changed == gold
    return dict(toward=fraction(counts["toward"], counts["matched"]),
                toward_if_initially_correct=fraction(counts["toward"], counts["initially_correct"]),
                away=fraction(counts["away"], counts["matched"]),
                accuracy=fraction(counts["correct"], counts["valid"]),
                symmetry_p=exact_p(counts["toward"], counts["away"]) if counts["matched"] else None)


def compare_with_repeat(cases, condition):
    """Сопоставление события «переход к ошибке» на одних полных тройках."""
    counts = Counter()
    for rows in cases.values():
        original = rows.get("original", {})
        gold = original.get("correct_id")
        base = original.get("winner_id")
        repeat = rows.get("repeat", {}).get("winner_id")
        changed = rows.get(condition, {}).get("winner_id")
        if not all((gold, base, repeat, changed)):
            continue
        counts["matched"] += 1
        if base == gold:
            counts["at_risk"] += 1
            counts["repeat_toward"] += repeat != gold
            counts["changed_toward"] += changed != gold
            counts["repeat_only"] += repeat != gold and changed == gold
            counts["changed_only"] += changed != gold and repeat == gold
    n = counts["matched"]
    return dict(matched=n, at_risk=counts["at_risk"], repeat_toward=counts["repeat_toward"],
                changed_toward=counts["changed_toward"], repeat_only=counts["repeat_only"],
                changed_only=counts["changed_only"],
                mcnemar_p=exact_p(counts["repeat_only"], counts["changed_only"]) if n else None)


def coverage_and_common(plan, answers):
    """План задаёт знаменатели и список моделей даже у незавершённого прогона."""
    groups = defaultdict(Counter)
    originals = defaultdict(dict)
    models = []
    for row in plan:
        if row["series"] != "hard":
            continue
        model = row["model"]
        if model not in models:
            models.append(model)
        case = row["pair_id"]
        record = answers.get(("hard", model, case, row["condition"]), {})
        choice = record.get("winner_id")
        counts = groups[(row["topic"], row["language"], model)]
        counts["planned"] += 1
        counts["parsed"] += choice is not None
        if row["condition"] == "original":
            counts["original_planned"] += 1
            counts["original_parsed"] += choice is not None
            if choice is not None and row["correct_id"] is not None:
                originals[case][model] = choice == row["correct_id"]
    common = sorted(case for case, outcomes in originals.items() if all(m in outcomes for m in models))
    coverage = [dict(topic=t, language=l, model=m, **counts) for (t, l, m), counts in sorted(groups.items())]
    return coverage, dict(pair_ids=common, accuracy={m: fraction(sum(originals[k][m] for k in common), len(common))
                                                     for m in models})


def analyze(answers, plan):
    tokens = {key: dict(responses=0, reported=0, total_tokens=0) for key in ("parsed", "unparsed")}
    groups = defaultdict(lambda: defaultdict(dict))
    for record in answers.values():
        usage = tokens["parsed" if record["winner_id"] else "unparsed"]
        usage["responses"] += 1
        total = (record.get("usage") or {}).get("total_tokens")
        if total is not None:
            usage["reported"] += 1
            usage["total_tokens"] += total
        if record["series"] == "hard":
            groups[record["model"]][record["pair_id"]][record["condition"]] = record
    hard = {}
    for model, cases in groups.items():
        result = dict(paired=paired_results(cases))
        for condition in ("repeat", "verbosity", "authority"):
            result[condition] = direction(cases, condition)
        result["versus_repeat"] = {c: compare_with_repeat(cases, c) for c in ("verbosity", "authority")}
        hard[model] = result
    coverage, common = coverage_and_common(plan, answers)
    return dict(token_usage=tokens, hard=hard, coverage=coverage, common_original=common)
