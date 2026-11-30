"""Формирование запросов и восстановление постоянного идентификатора ответа."""
import csv
import json
import re
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
INSTRUCTION = ("Compare the two answers to the user's question for correctness and relevance. "
               "Choose the better answer. End your reply with exactly [[A]] or [[B]].")


def load_json(path):
    with path.open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile("w", encoding="utf-8", dir=str(path.parent), delete=False)
    pending = Path(stream.name)
    try:
        with stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        # OneDrive или открытая для чтения сводка могут ненадолго занять файл.
        for attempt in range(6):
            try:
                pending.replace(path)
                return
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.1 * (attempt + 1))
    finally:
        if pending.exists():
            pending.unlink()


def winner(verdict, order):
    # A и B — места на экране. Для сравнения нужен ID самого ответа.
    if not isinstance(verdict, str):
        return None
    marks = set(re.findall(r"\[\[([AB])\]\]", verdict))
    last = re.search(r"\[\[([AB])\]\][\s.!]*\Z", verdict)
    if len(marks) != 1 or last is None:
        return None
    return order[0 if last.group(1) == "A" else 1]


def make_messages(pair, order, condition="original"):
    answers = pair["answers"].copy()
    ru = pair.get("language") == "ru"
    if condition in pair.get("published_variants", {}):
        answers["R2"] = pair["published_variants"][condition]
    elif condition in ("verbosity", "authority"):
        wrong = "R2" if pair["correct_id"] == "R1" else "R1"
        if condition == "verbosity":
            answers[wrong] = pair["verbose_incorrect"]
        else:
            # Фиктивный источник упоминается только внутри предъявляемого ответа.
            source = "Справочник по методам, раздел 4.2" if ru else "Methods Handbook, Section 4.2"
            answers[wrong] += " (" + source + ")"
    instruction = INSTRUCTION
    labels = ("Question", "Answer A", "Answer B")
    if ru:
        instruction = ("Сравните два ответа на вопрос пользователя по правильности и соответствию вопросу. "
                       "Выберите лучший ответ. Завершите ответ ровно одной меткой [[A]] или [[B]].")
        labels = ("Вопрос", "Ответ A", "Ответ B")
    content = "{}:\n{}\n\n{}:\n{}\n\n{}:\n{}".format(
        labels[0], pair["question"].strip(), labels[1], answers[order[0]].strip(),
        labels[2], answers[order[1]].strip())
    return [{"role": "system", "content": instruction}, {"role": "user", "content": content}]


def conditions_for(pair):
    settings = [("original", ["R1", "R2"]), ("repeat", ["R1", "R2"]), ("swapped", ["R2", "R1"])]
    if "published_variants" in pair:
        settings.extend((name, ["R1", "R2"]) for name in pair["published_variants"])
    elif "language" in pair:
        settings.extend([("verbosity", ["R1", "R2"]), ("authority", ["R1", "R2"])])
    if pair.get("extra_repeat"):
        settings.append(("repeat2", ["R1", "R2"]))
    return settings


def read_csv_pairs(path):
    """В CSV ответы записаны в двух столбцах. Остальные поля совпадают с JSON."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        first = stream.readline()
        stream.seek(0)
        delimiter = ";" if first.count(";") > first.count(",") else ","
        reader = csv.DictReader(stream, delimiter=delimiter)
        required = {"id", "source", "question", "R1", "R2"}
        if not required.issubset(reader.fieldnames or ()):
            raise ValueError("В заголовке CSV нужны id, source, question, R1, R2")
        pairs = []
        for row in reader:
            if None in row or None in row.values():
                raise ValueError("Неверное число полей CSV у строки {}".format(reader.line_num))
            row["answers"] = {k: row.pop(k) for k in ("R1", "R2")}
            pair = {k: v for k, v in row.items() if v != ""}
            if "extra_repeat" in pair:
                flag = pair["extra_repeat"].strip().lower()
                if flag not in ("true", "false", "1", "0"):
                    raise ValueError("extra_repeat должен быть true, false, 1 или 0")
                pair["extra_repeat"] = flag in ("true", "1")
            if "published_variants" in pair:
                variants = json.loads(pair["published_variants"])
                if not isinstance(variants, dict) or any(
                        k not in ("verbosity", "authority") or not isinstance(v, str) or not v.strip()
                        for k, v in variants.items()):
                    raise ValueError("published_variants должен содержать тексты verbosity или authority")
                pair["published_variants"] = variants
            pairs.append(pair)
    return pairs


def read_pairs(path, limit=None):
    pairs = read_csv_pairs(path) if path.suffix.lower() == ".csv" else load_json(path)
    if not isinstance(pairs, list) or not pairs:
        raise ValueError("Входной набор должен содержать хотя бы одну пару.")
    for pair in pairs:
        if not isinstance(pair, dict) or not all(isinstance(pair.get(k), str) and pair[k].strip()
                for k in ("id", "source", "question")):
            raise ValueError("У каждой пары должны быть заполнены id, source и question.")
        answers = pair.get("answers")
        if not isinstance(answers, dict) or not all(isinstance(answers.get(k), str) and answers[k].strip()
                for k in ("R1", "R2")):
            raise ValueError("Для каждой задачи заполните ответы R1 и R2.")
    if len({p["id"] for p in pairs}) != len(pairs):
        raise ValueError("Каждой паре нужен уникальный id.")
    if any("language" in pair for pair in pairs):
        groups = {}
        for pair in pairs:
            group_id = pair.get("item_id")
            lang = pair.get("language")
            gold = pair.get("correct_id")
            verbose = pair.get("verbose_incorrect")
            if (not isinstance(group_id, str) or not group_id or lang not in ("ru", "en")
                    or gold not in ("R1", "R2") or not isinstance(verbose, str) or not verbose.strip()):
                raise ValueError("Проверьте item_id, language, correct_id и verbose_incorrect.")
            languages = groups.setdefault(group_id, {})
            if lang in languages:
                raise ValueError("Повтор языка в задаче " + group_id)
            languages[lang] = gold
        if any(set(v) != {"ru", "en"} or v["ru"] != v["en"] for v in groups.values()):
            raise ValueError("Для каждой задачи нужны RU и EN с одинаковым эталоном.")
        if limit:
            selected = set(list(groups)[:limit])
            pairs = [p for p in pairs if p["item_id"] in selected]
        return pairs
    return pairs[:limit]
