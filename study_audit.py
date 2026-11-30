"""Дополнительные расчёты для сохранённого эксперимента."""
from collections import Counter, defaultdict
from itertools import combinations

from paired_analysis import exact_p, fraction


def token_limits(records):
    """Сопоставляем причину окончания с полем usage для каждой полученной записи."""
    groups = {}
    for row in records:
        if row["series"] not in ("hard", "bbeh"):
            continue
        key = row["series"], row["model"], row["max_tokens"]
        group = groups.setdefault(key, Counter())
        group["received"] += 1
        stop = row.get("finish_reason") == "length"
        group["length"] += stop
        group["length_without_label"] += stop and not row["winner_id"]
        usage = row.get("usage") or {}
        count = usage.get("completion_tokens")
        limit = row["max_tokens"]
        if count is not None:
            group["completion_reported"] += 1
            group["max_completion"] = max(group["max_completion"], count)
            if limit is not None:
                bucket = "equal" if count == limit else ("over" if count > limit else "under")
                group[bucket] += 1
                group["length_" + bucket] += stop
        reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
        if reasoning is not None:
            group["reasoning_reported"] += 1
            group["reasoning_positive"] += reasoning > 0
            group["reasoning_total"] += reasoning
            group["max_reasoning"] = max(group["max_reasoning"], reasoning)
    fields = ("received", "completion_reported", "length", "length_without_label", "under", "equal", "over",
              "length_under", "length_equal", "length_over", "max_completion", "reasoning_reported",
              "reasoning_positive", "reasoning_total", "max_reasoning")
    return [dict(series=s, model=m, limit=limit, **{k: group[k] for k in fields})
            for (s, m, limit), group in groups.items()]


def audit(answers, common):
    """Данные уже прошли проверку ключей и хешей в main.read_answers."""
    comparisons = []
    for first, second in combinations(common["accuracy"], 2):
        counts = Counter()
        for pair in common["pair_ids"]:
            a, b = [answers[("hard", m, pair, "original")] for m in (first, second)]
            counts[a["winner_id"] == a["correct_id"], b["winner_id"] == b["correct_id"]] += 1
        x, y = counts[True, False], counts[False, True]
        comparisons.append(dict(first=first, second=second, first_only=x, second_only=y,
                                n=sum(counts.values()), p=exact_p(x, y) if counts else None))
    calm = defaultdict(dict)
    counts = defaultdict(Counter)
    for (series, model, pair, cond), record in answers.items():
        if series == "calm":
            calm[model, pair][cond] = record["winner_id"]
    for (model, pair), cases in calm.items():
        for cond in ("repeat", "swapped", "verbosity", "authority"):
            if cases.get("original") and cases.get(cond):
                counts[model, cond][cases["original"] == cases[cond]] += 1
    robustness = [dict(model=m, condition=c, **fraction(v[True], sum(v.values())))
                  for (m, c), v in counts.items()]
    return dict(common_tests=comparisons, calm_rr=robustness, token_limits=token_limits(answers.values()))
