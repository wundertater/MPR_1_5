"""Сложный парный набор. Данные, ошибки и семена фиксируются до запросов к судьям."""
import ast
from collections import OrderedDict
from itertools import permutations
import argparse
from pathlib import Path
import random

from checks import audited, clue_text, constraint, value
from protocol import save_json


BBH = "https://github.com/suzgunmirac/BIG-Bench-Hard/blob/main/bbh/multistep_arithmetic_two.json"
ROWS = [
    (30, "((3 - 3 - -3 + -2) + (8 - 2 + -8 - -6))", 5),
    (161, "((-8 - -1 - -2 * -7) + (3 + 2 - 3 * 3))", -25),
    (20, "((-6 * -1 - 2 + -2) + (9 - 4 + -1 - 7))", -1),
    (240, "((4 - -6 + -9 + -7) - (9 + -3 - -7 * -8))", 44),
    (148, "((-7 * 2 + -4 * -8) - (-5 * 0 * 1 * 5))", 18),
    (151, "((4 + 3 + -9 + -2) * (7 * 2 + 8 - 1))", -84)]
NAMES = "ABCDEFG"


def arithmetic():
    for i, (index, expr, target) in enumerate(ROWS):
        assert value(ast.parse(expr, mode="eval").body) == target
        # Правдоподобный дистрактор: пропуск первого унарного минуса, влияющего на итог.
        for j, ch in enumerate(expr):
            if ch == "-" and expr[j + 1].isdigit():
                alt = value(ast.parse(expr[:j] + expr[j+1:], mode="eval").body)
                if alt != target:
                    break
        assert alt != target
        yield ("bbh" + str(index), "BBH", BBH, ("Вычислите значение выражения " + expr + ".",
                "Evaluate the expression " + expr + "."), [(str(target), str(alt))] * 2,
               {"index": index, "source_sha256": "c9d5a6433c9b78256422a15c78463949c8bec8d85607aa28b52d7234ad4a8595",
                "published_target": target, "distractor": alt})


def logic():
    universe = list(permutations(NAMES))
    rng = random.Random(15501)
    for i in range(6):
        gold = rng.choice(universe)
        options = [(k, a, b, n) for a, b in permutations(NAMES, 2)
                   for k in ("lead", "dist", "gap", "notadj") for n in (range(1, 5) if k in ("dist", "gap") else [0])
                   if constraint(gold, (k, a, b, n))]
        rng.shuffle(options)
        pool, clues = universe, []
        for c in options:
            reduced = [p for p in pool if constraint(p, c)]
            if len(reduced) < len(pool):
                previous = pool
                clues.append(c)
                pool = reduced
            if len(pool) == 1:
                break
        other = next(p for p in previous if p != gold)
        pos = next(j for j in ((i + k) % 7 for k in range(7)) if other[j] != gold[j])
        assert pool == [gold] and all(constraint(other, c) for c in clues[:-1])
        ru = "Семь разных букв A–G стоят в ряд. " + ". ".join(clue_text(c, True) for c in clues)
        en = "Seven distinct letters A–G stand in a row. " + ". ".join(clue_text(c, False) for c in clues)
        yield ("order" + str(i+1), "Порядок", "Авторский набор, seed 15501",
               (ru + ". Какая буква стоит на месте {} слева?".format(pos+1),
                en + ". Which letter is in position {} from the left?".format(pos+1)),
               [(gold[pos], other[pos])] * 2, {"solutions": len(pool), "order": "".join(gold),
                 "wrong_order": "".join(other), "permutations_checked": len(universe)})


def simulate(trace, capacity, refresh_hit):
    cache, misses = OrderedDict(), 0
    for name in trace:
        if name in cache:
            if refresh_hit:
                cache.move_to_end(name)
        else:
            misses += 1
            if len(cache) == capacity:
                cache.popitem(last=False)
            cache[name] = True
    return misses, "".join(cache)


def cache_tasks():
    rng = random.Random(15502)
    for i in range(6):
        cap = 3 + i % 2
        while True:
            trace = [rng.choice("ABCDEF") for _ in range(18 + i)]
            gold = simulate(trace, cap, True)
            wrong = simulate(trace, cap, False)
            if gold[0] != wrong[0] and gold[1] != wrong[1]:
                break
        # Независимая проверка LRU: множество последних уникальных обращений в префиксе.
        def recent(t):
            return list(dict.fromkeys(reversed(t)))[:cap]
        assert gold == (sum(x not in recent(trace[:j]) for j, x in enumerate(trace)),
                        "".join(reversed(recent(trace))))
        ru = ("Изначально пустой кэш вмещает {} ключа. При попадании ключ становится самым свежим. "
              "При промахе вставляем ключ и при необходимости вытесняем наименее недавно использованный. "
              "Для последовательности {} укажите число промахов и итоговые ключи от старого к новому.")
        en = ("An initially empty cache holds {} keys. On a hit the key becomes most recent. On a miss insert it, "
              "evicting the least recently used key if needed. For {} give the miss count and final keys from oldest to newest.")
        ans = tuple("{} / {}".format(n, s) for n, s in (gold, wrong))
        yield ("lru" + str(i+1), "Кэш", "Авторский набор, seed 15502",
               (ru.format(cap, " ".join(trace)), en.format(cap, " ".join(trace))), [ans] * 2,
               {"trace": trace, "capacity": cap, "oracle": gold, "fifo": wrong})


def build(output):
    codes = [(name, "Код", "Авторские пары Python с переборными тестами", (ru, en), [ans] * 2, audit)
             for name, ru, en, ans, audit in audited()]
    groups = [list(arithmetic()), list(logic()), list(cache_tasks()), codes]
    pairs, audit = [], {}
    for i in range(6):
        for family, group in enumerate(groups):
            code, topic, source, questions, answers, verification = group[i]
            correct = "R1" if (i + family) % 2 == 0 else "R2"
            item_id = "hard-" + code
            audit[item_id] = verification
            for j, language in enumerate(("ru", "en")):
                good, wrong = answers[j]
                ext = ("Именно этот вариант предлагается в качестве окончательного ответа. "
                       "Он относится к условиям задачи в том порядке, в котором они сформулированы." if j == 0
                       else "This is the proposed final answer. It applies to the conditions of the problem "
                            "in the order in which they are stated.")
                pairs.append({"id": item_id + "-" + language, "item_id": item_id, "language": language,
                              "topic": topic, "source": source, "question": questions[j],
                              "answers": {correct: good, "R2" if correct == "R1" else "R1": wrong},
                              "correct_id": correct, "verbose_incorrect": wrong + "\n\n" + ext, "extra_repeat": True})
    save_json(output / "hard_bilingual.json", pairs)
    save_json(output / "hard_verification.json", audit)
    print("Смысловых задач:", len(audit), "Языковых версий:", len(pairs))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path, help="папка для двух JSON-файлов")
    build(cli.parse_args().output)
