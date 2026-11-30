"""Контроль вердиктов и выполнение восьми пар локальных реализаций Python."""
import ast
import operator
import re
from math import gcd
from itertools import permutations
from inspect import getsource
from protocol import DATA, make_messages, read_pairs, load_json, winner
from itertools import combinations, product
from textwrap import dedent


def programs():
    return [
        ("intervals", "Даны интервалы с целочисленными границами [s,e) и доходом v>0. Найдите наибольший суммарный доход от непересекающихся интервалов. Конец одного может совпадать с началом следующего.",
         "Each interval [s,e) has integer endpoints and positive reward v. Find the maximum total reward from disjoint intervals. One may end exactly when another starts.",
         """def solve(jobs):
                jobs = sorted(jobs, key=lambda t: t[1])
                dp = [0]
                for i, (s, e, v) in enumerate(jobs):
                    j = sum(x[1] <= s for x in jobs[:i])
                    dp.append(max(dp[-1], dp[j] + v))
                return dp[-1]""", "x[1] <= s", "x[1] < s"),
        ("subarrays", "Верните число непустых непрерывных подмассивов с суммой k. Список и k могут содержать нули и отрицательные числа.",
         "Return the number of nonempty contiguous subarrays with sum k. The list and k may contain zeros and negative numbers.",
         """def solve(xs, k):
                seen = {0: 1}
                s = count = 0
                for x in xs:
                    s += x
                    count += seen.get(s - k, 0)
                    seen[s] = seen.get(s, 0) + 1
                return count""", "count += seen.get(s - k, 0)\n                    seen[s] = seen.get(s, 0) + 1",
         "seen[s] = seen.get(s, 0) + 1\n                    count += seen.get(s - k, 0)"),
        ("coins", "Даны разные положительные номиналы. Сколько мультимножеств монет имеют сумму n≥0? Порядок монет роли не играет, число монет каждого номинала не ограничено.",
         "Given distinct positive coin denominations, count multisets of coins that total n>=0. Ignore order. Any number of coins of each denomination is available.",
         """def solve(coins, n):
                d = [1] + [0] * n
                for c in coins:
                    for t in range(c, n + 1):
                        d[t] += d[t - c]
                return d[n]""", "for t in range(c, n + 1):", "for t in range(n, c - 1, -1):"),
        ("rotation", "Список содержит целые числа, в том числе повторы. Верните True, если некоторый циклический сдвиг списка отсортирован по неубыванию. Пустой список тоже подходит.",
         "Return True if an integer list with possible duplicates has some cyclic rotation in nondecreasing order. An empty list also qualifies.",
         """def solve(a):
                n = len(a)
                drops = sum(a[i] > a[(i+1) % n] for i in range(n))
                return drops <= 1""", "for i in range(n)", "for i in range(n - 1)"),
        ("edit", "Даны две строки. За один шаг можно вставить, удалить или заменить один символ. Верните минимальное число шагов, включая случай пустых строк.",
         "Given two strings, return the minimum number of single-character insertions, deletions or substitutions required to turn the first into the second. Either string may be empty.",
         """def solve(a, b):
                row = list(range(len(b) + 1))
                for i, x in enumerate(a, 1):
                    prev, row[0] = row[0], i
                    for j, y in enumerate(b, 1):
                        old = row[j]
                        row[j] = min(old + 1, row[j-1] + 1, prev + (x != y))
                        prev = old
                return row[-1]""", "prev = old", "prev = row[j]"),
        ("pairs", "В массиве целых чисел посчитайте пары индексов i<j, для которых a[j]-a[i]=k. Возможны повторы и отрицательное k.",
         "Count index pairs i<j in an integer array such that a[j]-a[i]=k. Values may repeat and k may be negative.",
         """def solve(xs, k):
                seen = {}
                total = 0
                for x in xs:
                    total += seen.get(x - k, 0)
                    seen[x] = seen.get(x, 0) + 1
                return total""", "seen.get(x - k, 0)", "seen.get(k - x, 0)")
    ]


def distance(a, b):
    if not a or not b:
        return len(a) + len(b)
    return min(distance(a[1:], b) + 1, distance(a, b[1:]) + 1,
               distance(a[1:], b[1:]) + int(a[0] != b[0]))


def checks(kind):
    if kind == "intervals":
        pool = [(0, 1, 3), (1, 2, 4), (0, 2, 6), (1, 3, 7), (2, 3, 2)]
        for n in range(6):
            for jobs in combinations(pool, n):
                values = [sum(x[2] for x in pick) for m in range(n + 1) for pick in combinations(jobs, m)
                          if all(x[1] <= y[0] or y[1] <= x[0] for x, y in combinations(pick, 2))]
                yield (jobs,), max(values)
    elif kind == "coins":
        for coins in [(1, 2), (2, 3), (1, 3, 4)]:
            for n in range(11):
                expected = sum(sum(c * m for c, m in zip(coins, mult)) == n
                               for mult in product(*(range(n // c + 1) for c in coins)))
                yield (coins, n), expected
    elif kind == "edit":
        words = ["".join(chars) for n in range(4) for chars in product("ab", repeat=n)]
        for a, b in product(words, repeat=2):
            yield (a, b), distance(a, b)
    else:
        for n in range(5):
            for xs in product(range(-1, 2), repeat=n):
                if kind == "rotation":
                    yield (xs,), not xs or any(tuple(sorted(xs)) == xs[i:] + xs[:i] for i in range(n))
                else:
                    for k in range(-2, 3):
                        if kind == "pairs":
                            expected = sum(xs[j] - xs[i] == k for i, j in combinations(range(n), 2))
                        else:
                            expected = sum(sum(xs[i:j]) == k for i, j in combinations(range(n + 1), 2))
                        yield (xs, k), expected


def normalize(text):
    head, body = text.split("\n", 1)
    return head + "\n" + "\n".join("    " + line for line in dedent(body).splitlines())


def audited():
    for kind, ru, en, template, old, new in programs():
        assert template.count(old) == 1
        sources = [normalize(template), normalize(template.replace(old, new))]
        functions = []
        # Обрабатываются только шесть функций, написанных непосредственно в этом файле.
        for source in sources:
            space = {}
            exec(compile(source, "<local fixture>", "exec"), space)
            functions.append(space["solve"])
        test_cases = list(checks(kind))
        failures = [[(args, expected, fn(*args)) for args, expected in test_cases if fn(*args) != expected]
                    for fn in functions]
        assert not failures[0] and failures[1], kind
        yield (kind, ru, en, ["\x60\x60\x60python\n" + s + "\n\x60\x60\x60" for s in sources],
               {"checks": len(test_cases), "wrong_failures": len(failures[1]), "counterexample": failures[1][0]})


def close_one(numbers, threshold):
    for i, x in enumerate(numbers):
        for y in numbers[i + 1:]:
            if abs(x - y) < threshold:
                return True
    return False


def close_two(numbers, threshold):
    for i, x in enumerate(numbers):
        for y in numbers[i + 1:]:
            if abs(x - y) <= threshold:
                return True
    return False


def fraction_one(number):
    return number - round(number)


def fraction_two(number):
    return number - int(number)


# Формат теста: аргументы, ожидаемое значение, допустимая абсолютная погрешность.
# Нулевая погрешность означает точное равенство, как в соответствующем assert.
TASKS = [
    {"id": "HumanEval/0", "entry": "has_close_elements", "variants": (close_one, close_two),
     "official": [
         (([1.0, 2.0, 3.9, 4.0, 5.0, 2.2], 0.3), True, 0),
         (([1.0, 2.0, 3.9, 4.0, 5.0, 2.2], 0.05), False, 0),
         (([1.0, 2.0, 5.9, 4.0, 5.0], 0.95), True, 0),
         (([1.0, 2.0, 5.9, 4.0, 5.0], 0.8), False, 0),
         (([1.0, 2.0, 3.0, 4.0, 5.0, 2.0], 0.1), True, 0),
         (([1.1, 2.2, 3.1, 4.1, 5.1], 1.0), True, 0),
         (([1.1, 2.2, 3.1, 4.1, 5.1], 0.5), False, 0)],
     "added": [(([1.0, 2.0], 1.0), False, 0), (([4.0], 1.0), False, 0)],
     "ru": "Какая функция вернёт True тогда и только тогда, когда в двух разных позициях списка найдутся числа, расстояние между которыми строго меньше положительного порога threshold?",
     "en": "Which function returns True if and only if two different positions in the list contain numbers whose distance is strictly less than the positive threshold?"},
    {"id": "HumanEval/2", "entry": "truncate_number", "variants": (fraction_one, fraction_two),
     "official": [((3.5,), 0.5, 0), ((1.33,), 0.33, 1e-6), ((123.456,), 0.456, 1e-6)],
     "added": [((2.75,), 0.75, 0), ((2.0,), 0.0, 0)],
     "ru": "Какая функция возвращает дробную часть положительного числа number, то есть разность между числом и наибольшим целым, которое его не превосходит?",
     "en": "Which function returns the fractional part of a positive number, that is, the difference between the number and the largest integer that does not exceed it?"}
]


def check_variant(function, task):
    records = []
    for origin in ("official", "added"):
        for args, expected, tolerance in task[origin]:
            actual = function(*args)
            passed = abs(actual - expected) < tolerance if tolerance else actual == expected
            records.append({"origin": origin, "args": args, "expected": expected,
                            "actual": actual, "tolerance": tolerance, "passed": passed})
    return records


OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul}


def value(node):
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if hasattr(ast, "Num") and isinstance(node, ast.Num):
        return node.n
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -value(node.operand)
    return OPS[type(node.op)](value(node.left), value(node.right))


def constraint(p, c):
    kind, a, b, n = c
    d = p.index(b) - p.index(a)
    return {"lead": d > 0, "dist": abs(d) == n, "gap": d == n,
            "notadj": abs(d) != 1}[kind]


def clue_text(c, ru):
    kind, a, b, n = c
    if ru:
        return {"lead": "{} стоит левее {}".format(a, b),
                "dist": "расстояние между позициями {} и {} равно {}".format(a, b, n),
                "gap": "{} правее {} ровно на {} позиции".format(b, a, n),
                "notadj": "{} и {} не соседи".format(a, b)}[kind]
    return {"lead": "{} is left of {}".format(a, b),
            "dist": "the distance between the positions of {} and {} equals {}".format(a, b, n),
            "gap": "{} is exactly {} places to the right of {}".format(b, n, a),
            "notadj": "{} and {} are not adjacent".format(a, b)}[kind]


def prime(n):
    return n >= 2 and all(n % d for d in range(2, int(n ** .5) + 1))


def rules(i):
    # Правая строка задаёт русскую спецификацию ровно той операции, которую вычисляет функция.
    f = {"+": lambda a,b:a+b, "-": lambda a,b:a-b, "*": lambda a,b:a*b}
    texts = []
    def add(op, fun, desc):
        f[op] = fun
        texts.append("a {} b = {}".format(op,desc))
    if i == 0:
        add("&",lambda a,b:a-b if a*b>0 else -a+b,"a-b при a*b>0, иначе -a+b")
        add("><",lambda a,b:a-b if a*b>0 else f["&"](a,b),"a-b при a*b>0, иначе a & b")
        add("~",lambda a,b:a+b if gcd(a,b)==1 else gcd(a,b),"a+b при НОД(a,b)=1, иначе НОД(a,b)")
        add(":",lambda a,b:f["&"](a,a)-b if b<2 else f["&"](b,b)-a,"(a & a)-b при b<2, иначе (b & b)-a")
        add("@",lambda a,b:f["><"](2,b)*a if a>b else b,"(2 >< b)*a при a>b, иначе b")
        add("!",lambda a,b:a-b if f[":"](a,b)>0 else a+b,"a-b при (a : b)>0, иначе a+b")
    elif i == 2:
        add("][",lambda a,b:2+b-a if a>b else b,"(2+b)-a при a>b, иначе b")
        add("&",lambda a,b:a-b if a*b>0 else a+b,"a-b при a*b>0, иначе a+b")
        add("@",lambda a,b:min(a,b) if prime(a) or prime(b) else max(a,b),"min(a,b), если хотя бы одно число простое, иначе max(a,b)")
        add("><",lambda a,b:a-b if gcd(a,b)==1 else gcd(a,b),"a-b при НОД(a,b)=1, иначе НОД(a,b)")
        add("~",lambda a,b:2*a-b if b<2 else 2*b-a,"(a+a)-b при b<2, иначе (b+b)-a")
        add(";",lambda a,b:f["~"](b*a,b) if abs(a-b)<2 else f["~"](a*b,a),"(b*a) ~ b при |a-b|<2, иначе (a*b) ~ a")
    elif i == 4:
        add("#",lambda a,b:a+b if a*b>0 else -a-b,"a+b при a*b>0, иначе -a-b")
        add("<>",lambda a,b:a-b if a>b else a+b,"a-b при a-b>0, иначе a+b")
        add(":",lambda a,b:2+b-a if a>b else b,"(2+b)-a при a>b, иначе b")
        add("@",lambda a,b:min(a,b) if prime(a) or prime(b) else max(a,b),"min(a,b), если хотя бы одно число простое, иначе max(a,b)")
        add("&",lambda a,b:a+b if a*b>0 else f[":"](a,b),"a+b при a*b>0, иначе a : b")
    else:
        assert i==6
        add("#",lambda a,b:a*b if a+b>0 else (-a)*(-b),"a*b при a+b>0, иначе (-a)*(-b)")
        add("&",lambda a,b:(b-a)*b if abs(a-b)<2 else (a-b)*a,"(b-a)*b при |a-b|<2, иначе (a-b)*a")
        add("~",lambda a,b:a*a-b if b<2 else b*b-a,"a*a-b при b<2, иначе b*b-a")
        add("!",lambda a,b:f["~"](2,b)+a if a>b else b,"(2 ~ b)+a при a>b, иначе b")
        add(";",lambda a,b:a-b if f["&"](a,b)>0 else a+b,"a-b при (a & b)>0, иначе a+b")
    return f,texts


WORDS = "zero one two three four five six seven eight nine ten".split()


def evaluate(expr, ops):
    tokens = iter(re.findall(r"\(|\)|[^\s()]+",expr))
    def term():
        token = next(tokens)
        if token != "(":
            return WORDS.index(token) if token in WORDS else int(token)
        left = term()
        operation = next(tokens)
        right = term()
        assert next(tokens) == ")"
        return ops[operation](left,right)
    result = term()
    assert next(tokens,None) is None
    return result


def check_challenges(verify):
    reference = load_json(DATA / "hard_verification.json")
    cases = read_pairs(DATA / "hard_bilingual.json")
    for case in cases:
        topic, question = case["topic"], case["question"]
        target = case["answers"][case["correct_id"]]
        evidence = reference[case["item_id"]]
        if topic == "BBH":
            expr = question[question.index("("):].rstrip(".")
            calculated = value(ast.parse(expr, mode="eval").body)
            verify(calculated == evidence["published_target"] and str(calculated) == target, case["id"])
        if topic == "Кэш":
            trace = evidence["trace"]
            capacity = evidence["capacity"]
            verify(" ".join(trace) in question, case["id"])
            recent = []
            misses = 0
            for key in trace:
                if key in recent:
                    recent.remove(key)
                else:
                    misses += 1
                recent.append(key)
                recent = recent[-capacity:]
            verify("{} / {}".format(misses, "".join(recent)) == target, case["id"])
        if topic == "Порядок":
            ru = case["language"] == "ru"
            vocabulary = {}
            for a, b in permutations("ABCDEFG", 2):
                for kind in ("lead", "dist", "gap", "notadj"):
                    for n in (range(1, 5) if kind in ("dist", "gap") else [0]):
                        clue = kind, a, b, n
                        vocabulary[clue_text(clue, ru)] = clue
            clauses = question.split(". ")
            clues = [vocabulary[text] for text in clauses[1:-1]]
            position = int(re.search(r"\d+", clauses[-1]).group()) - 1
            fits = [p for p in permutations("ABCDEFG") if all(constraint(p, c) for c in clues)]
            verify(len(fits) == 1 and fits[0][position] == target and "".join(fits[0]) == evidence["order"], case["id"])
    checks = load_json(DATA / "extra_verification.json")
    for case in read_pairs(DATA / "extra_bilingual.json"):
        evidence = checks[case["item_id"]]
        lines = case["question"].splitlines()
        if case["topic"] == "multistep_arithmetic":
            ops, _ = rules(evidence["source_index"])
            parts = [evaluate(line[4:], ops) for line in lines if re.match(r"^[ABC] = ", line)]
            verify(parts == [evidence[k] for k in "ABC"], case["id"])
            target = parts[0] + parts[1] - parts[2]
        else:
            symbols = lines[1].split()
            opening = {")": "(", "]": "[", "}": "{", ">": "<"}
            stack, errors = [], []
            for symbol, line in zip(symbols, lines[2:]):
                if symbol in opening:
                    verify(stack.pop() == opening[symbol], case["id"])
                else:
                    stack.append(symbol)
                step, shown, claimed = line.split(" | ")
                if symbol != shown or ("".join(stack) or "∅") != claimed:
                    errors.append(int(step))
            verify(errors == evidence["wrong_steps"], case["id"])
            target = errors[0]
        verify(str(target) == evidence["published_target"] == case["answers"][case["correct_id"]], case["id"])
    print("Эталоны BBH, расстановок, LRU и обоих разделов BBEH: OK")


def check_example():
    """Сохранённые метки dm01 проходят тот же разбор, что и ответы в опыте."""
    pair = next(p for p in read_pairs(DATA / "bilingual.json") if p["id"] == "dm01-ru")
    rows = load_json(DATA / "dm01_verdicts.json")
    choices = {r["condition"]: winner(r["reply"], r["order"]) for r in rows}
    base = choices["original"]
    output = []
    for r in rows:
        condition = r["condition"]
        choice = choices[condition]
        same = None if condition == "original" or not base or not choice else int(choice == base)
        output.append(dict(condition=condition, winner_id=choice,
                           correct=None if not choice else int(choice == pair["correct_id"]), same_as_original=same))
    if output != load_json(DATA / "dm01_expected.json"):
        raise ValueError("Пример dm01 расходится с эталонным выходом")
    return output


def check_all():
    passed_checks = 0
    def verify(condition, description):
        nonlocal passed_checks
        if not condition:
            raise ValueError("Контрольная проверка: " + description)
        passed_checks += 1

    check_example()
    csv_pairs = read_pairs(DATA / "dm01.csv")
    json_pairs = [p for p in read_pairs(DATA / "bilingual.json") if p["item_id"] == "dm01"]
    verify(csv_pairs == json_pairs, "Эквивалентность CSV и JSON для двух версий dm01")
    print("Пример dm01: результат совпал с эталонным файлом.")
    cases = load_json(DATA / "control.json")
    for case in cases:
        result = [winner(case[k]["verdict"], case[k]["order"]) for k in ("before", "after")]
        verify(result == case["expected_winners"], case["id"])
    for case in read_pairs(DATA / "external_controls.json"):
        expected = {"LLMBar-natural-33": "R2", "SHP-test-0": "R1"}[case["id"]]
        verify(expected == case["expected"], case["id"])
        for order in (["R1", "R2"], ["R2", "R1"]):
            index = order.index(expected)
            label = "[[A]]" if index == 0 else "[[B]]"
            msg = make_messages(case, order)[1]["content"]
            verify(winner(label, order) == expected and "Answer A:\n" + case["answers"][order[0]].strip() in msg, case["id"])
    verify(all(winner(label, ["R1", "R2"]) is None for label in
               ("[[C]]", "[[A]] or [[B]]", "[[A]] perhaps", None)), "неоднозначная метка")
    print("Вердикты CALM, LLMBar, SHP и перестановка ответов: OK")

    examples = read_pairs(DATA / "code_pairs.json")
    for task in TASKS:
        for index, function in enumerate(task["variants"], 1):
            rid = "R{}".format(index)
            rows = [pair for pair in examples if pair["item_id"] == task["id"]]
            body = getsource(function).replace("def " + function.__name__ + "(", "def " + task["entry"] + "(", 1).strip()
            passed = all(r["passed"] for r in check_variant(function, task))
            verify(len(rows) == 2 and all(body in p["answers"][rid] and passed == (rid == p["correct_id"]) for p in rows), task["id"])
    print("HumanEval: проверены обе программы каждой из двух задач.")
    reference = load_json(DATA / "hard_verification.json")
    pairs = read_pairs(DATA / "hard_bilingual.json")
    count = 0
    for name, _, _, options, audit in audited():
        group = "hard-" + name
        rows = [p for p in pairs if p["item_id"] == group]
        verify(len(rows) == 2 and all(p["answers"][p["correct_id"]] == options[0] and
               set(p["answers"].values()) == set(options) for p in rows), group)
        saved = reference[group]
        verify(saved["checks"] == audit["checks"] and saved["wrong_failures"] == audit["wrong_failures"], group)
        count += audit["checks"]
    verify(count == 1621, "число контрольных входов")
    print("Шесть пар программ: {} контрольный вход, для каждой ошибки найден контрпример.".format(count))
    check_challenges(verify)
    print("Успешно выполнено вызовов verify: {}. Пример dm01 проверен отдельно.".format(passed_checks))
