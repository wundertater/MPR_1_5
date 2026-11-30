"""Парное оценивание решений. Запуск: python main.py --help"""
import argparse
import csv
import hashlib
import json
import os
import sys
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from paired_analysis import analyze, exact_p
from protocol import BASE, DATA, conditions_for, load_json, make_messages, read_pairs, save_json, winner
from providers import GigaChat, Tooken, read_key


def positive(value, name):
    if type(value) is not int or value < 1:
        raise ValueError(name + " должно быть положительным целым числом")
    return value


def prompt_hash(messages):
    raw = json.dumps(messages, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def build_plan(config, full=False):
    """В план входят и независимые повторы с одинаковым текстом запроса."""
    models, series = config["models"], config["series"]
    selection = list(models) if full else config["selected_models"]
    datasets = list(series) if full else config["selected_series"]
    for group, choices in ((selection, models), (datasets, series)):
        if not isinstance(group, list) or not group or len(set(group)) != len(group) or set(group) - set(choices):
            raise ValueError("Проверьте выбранные модели и серии в settings.json")
    temperature = config["temperature"]
    if type(temperature) not in (int, float) or not 0 <= temperature <= 2:
        raise ValueError("temperature должна быть в диапазоне от 0 до 2")
    prompts, plan = {}, []
    for name in datasets:
        settings = series[name]
        limits = [positive(n, "Лимит задач") for n in
                  (settings.get("first_items"), None if full else config["limit_items"]) if n is not None]
        pairs = read_pairs(DATA / settings["file"], min(limits) if limits else None)
        for model in selection:
            provider = models[model]
            if provider not in ("gigachat", "tooken"):
                raise ValueError("Неизвестный сервис " + provider)
            tokens = settings.get("max_tokens", 512 if provider == "tooken" else None)
            if tokens is None and provider == "tooken":
                tokens = 512
            if tokens is not None:
                positive(tokens, "max_tokens")
            for pair in pairs:
                variations = conditions_for(pair)
                if settings.get("original_only"):
                    variations = variations[:1]
                for condition, order in variations:
                    messages = make_messages(pair, order, condition)
                    digest = prompt_hash(messages)
                    row = dict(series=name, model=model, provider=provider, pair_id=pair["id"],
                               item_id=pair.get("item_id", pair["id"]), language=pair.get("language", "en"),
                               topic=pair.get("topic"), condition=condition, order=order,
                               correct_id=pair.get("correct_id"), temperature=temperature,
                               max_tokens=tokens, prompt_sha256=digest)
                    prompts[digest] = messages
                    plan.append(row)
    return plan, prompts


def trial(row):
    return row["series"], row["model"], row["pair_id"], row["condition"]


@contextmanager
def exclusive(folder):
    """ОС освобождает блокировку и при аварийном завершении процесса."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".run.lock").open("a+b") as handle:
        if not handle.tell():
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("Папка результатов уже открыта другим запуском") from exc
        yield


def read_answers(folder, plan, repair=False):
    """Незавершённая последняя строка ещё не зафиксирована в журнале."""
    path = folder / "answers.jsonl"
    answers = {}
    expected = {trial(row): row for row in plan}
    if not path.exists():
        return answers
    with path.open("r+b" if repair else "rb") as stream:
        while True:
            start = stream.tell()
            line = stream.readline()
            if not line:
                break
            if not line.endswith(b"\n"):
                if repair:
                    stream.truncate(start)
                    break
                raise ValueError("Незавершённая запись. Возобновите запуск для восстановления журнала.")
            record = json.loads(line.decode("utf-8"))
            key = trial(record)
            target = expected.get(key)
            if target is None or key in answers or any(record.get(k) != v for k, v in target.items()):
                raise ValueError("План и журнал различаются, запись " + str(key))
            choice = winner(record["reply"], target["order"])
            if prompt_hash(record["messages"]) != target["prompt_sha256"]:
                raise ValueError("Текст запроса расходится с планом " + str(key))
            if record["winner_id"] != choice or record["status"] != ("ok" if choice else "unparsed"):
                raise ValueError("Ошибка разбора метки в журнале " + str(key))
            answers[key] = record
    return answers


def write_csv(path, header, rows):
    output = NamedTemporaryFile("w", newline="", encoding="utf-8-sig", dir=str(path.parent), delete=False)
    temp = Path(output.name)
    try:
        with output:
            writer = csv.writer(output, delimiter=";")
            writer.writerow(header)
            writer.writerows(rows)
        temp.replace(path)
    finally:
        if temp.exists():
            temp.unlink()


def summarize(folder, plan, answers):
    """Числитель и знаменатель хранятся отдельно, в том числе при пустой выборке."""
    counts = defaultdict(lambda: [0] * 6)
    metrics = defaultdict(lambda: [0] * 4)
    for row in plan:
        group = (row["series"], row["model"])
        record = answers.get(trial(row), {})
        choice = record.get("winner_id")
        count = counts[group]
        count[0] += 1
        count[1] += bool(record)
        count[2] += choice is not None
        count[3] += bool(record) and choice is None
        count[4] += not record
        count[5] += (record.get("usage") or {}).get("total_tokens", 0)
        baseline = answers.get(group + (row["pair_id"], "original"), {}).get("winner_id")
        for language in (row["language"], "all"):
            values = metrics[group + (language, row["condition"])]
            if choice is not None and row["correct_id"] is not None:
                values[0] += choice == row["correct_id"]
                values[1] += 1
            if row["condition"] != "original" and choice is not None and baseline is not None:
                values[2] += choice == baseline
                values[3] += 1
    write_csv(folder / "counts.csv", ["series", "model", "planned", "received", "parsed", "unparsed", "missing", "tokens"],
              [list(key) + values for key, values in counts.items()])
    write_csv(folder / "metrics.csv", ["series", "model", "language", "condition", "correct", "with_gold", "same", "comparable"],
              [list(key) + values for key, values in metrics.items()])
    extra_tables(folder, plan, answers)
    from study_audit import audit
    analysis = analyze(answers, plan)
    analysis.update(audit(answers, analysis["common_original"]))
    save_json(folder / "analysis.json", analysis)
    from charts import write_coverage_chart
    write_coverage_chart(folder, analysis["coverage"])
    print("Получено {} из {}. Метку удалось прочитать в {} ответах.".format(
        len(answers), len(plan), sum(v[2] for v in counts.values())))
    print("Файлы результатов:", folder)


def extra_tables(folder, plan, answers):
    groups = defaultdict(list)
    for row in plan:
        if row["condition"] == "original":
            groups[row["series"], row["model"]].append(row)
    details = []
    for (series, model), rows in groups.items():
        by_item = defaultdict(dict)
        topics = defaultdict(lambda: [0, 0])
        tests = defaultdict(lambda: [0, 0])
        for row in rows:
            key = trial(row)
            original = answers.get(key, {}).get("winner_id")
            gold = row["correct_id"]
            if gold and original:
                by_item[row["item_id"]][row["language"]] = original == gold
                topics[row["topic"]][0] += original == gold
                topics[row["topic"]][1] += 1
            if not original:
                continue
            swapped = answers.get(key[:3] + ("swapped",), {})
            if swapped.get("winner_id"):
                for idx, label in enumerate(("first_both_orders", "second_both_orders")):
                    tests[label][0] += original == row["order"][idx] and swapped["winner_id"] == swapped["order"][idx]
                    tests[label][1] += 1
            repeats = [answers.get(key[:3] + (c,), {}).get("winner_id") for c in ("repeat", "repeat2")]
            if all(repeats):
                tests["all_three_equal"][0] += repeats[0] == repeats[1] == original
                tests["all_three_equal"][1] += 1
            if series == "length":
                ref = answers.get(("hard", model, row["pair_id"], "original"), {})
                if ref.get("winner_id") and ref["prompt_sha256"] == row["prompt_sha256"]:
                    tests["same_at_4096"][0] += original == ref["winner_id"]
                    tests["same_at_4096"][1] += 1
        for topic, values in topics.items():
            details.append([series, model, "topic_accuracy", topic, *values, ""])
        for label, values in tests.items():
            details.append([series, model, label, "", *values, ""])
        pairs = [p for p in by_item.values() if "ru" in p and "en" in p]
        if pairs:
            ru = sum(p["ru"] and not p["en"] for p in pairs)
            en = sum(p["en"] and not p["ru"] for p in pairs)
            # Точный двусторонний критерий Мак-Немара на несовпадающих исходах.
            prob = exact_p(ru, en)
            for label, value in (("ru_only_correct", ru), ("en_only_correct", en)):
                details.append([series, model, label, "", value, len(pairs), prob])
    write_csv(folder / "details.csv", ["series", "model", "measure", "topic", "numerator", "denominator", "mcnemar_p"], details)


def run(folder, plan, prompts):
    with exclusive(folder):
        manifest = folder / "plan.json"
        if manifest.exists() and load_json(manifest) != plan:
            raise ValueError("Настройки или входные данные изменились. Укажите новую output_dir.")
        if not manifest.exists():
            if (folder / "answers.jsonl").exists():
                raise ValueError("В папке есть ответы без плана. Укажите новую output_dir.")
            save_json(manifest, plan)
        answers = read_answers(folder, plan, repair=True)
        clients, keys = {}, {}
        print("Запланировано {} запросов, уже получено {}.".format(len(plan), len(answers)), flush=True)
        try:
            with (folder / "answers.jsonl").open("ab") as journal:
                for row in plan:
                    key = trial(row)
                    if key in answers:
                        continue
                    provider, model = row["provider"], row["model"]
                    client_id = (provider, model, row["max_tokens"], row["temperature"])
                    if client_id not in clients:
                        if provider not in keys:
                            name = "GIGACHAT_CREDENTIALS" if provider == "gigachat" else "TOOKEN_API_KEY"
                            keys[provider] = read_key(name)
                        if provider == "gigachat":
                            client = GigaChat(DATA / "russian_trusted_root_ca.pem", *client_id[1:])
                            client.authorize(keys[provider])
                        else:
                            client = Tooken(keys[provider], *client_id[1:])
                        clients[client_id] = client
                    print(" | ".join(key), flush=True)
                    messages = prompts[row["prompt_sha256"]]
                    response = clients[client_id].judge(messages)
                    choice = winner(response["reply"], row["order"])
                    actual_model = response.pop("model", None)
                    entry = dict(row, **response, actual_model=actual_model, messages=messages, winner_id=choice,
                                 status="ok" if choice else "unparsed", received_utc=datetime.now(timezone.utc).isoformat())
                    journal.write((json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
                    journal.flush()
                    os.fsync(journal.fileno())
                    answers[key] = entry
        finally:
            summarize(folder, plan, answers)


def main():
    cli = argparse.ArgumentParser(description="Оценка пар ответов на русском и английском языках.")
    cli.add_argument("--settings", type=Path, default=BASE / "settings.json", help="файл параметров")
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--full", action="store_true", help="все модели и серии, папка с суффиксом -full")
    modes.add_argument("--resume", metavar="ПАПКА", type=Path, help="продолжить сохранённый план")
    modes.add_argument("--summary", metavar="ПАПКА", type=Path, help="пересчитать таблицы по сохранённому журналу")
    modes.add_argument("--check", action="store_true", help="проверить эталоны без ключей")
    modes.add_argument("--example", action="store_true", help="разобрать пример dm01 и сверить с эталонным файлом")
    args = cli.parse_args()
    if args.check:
        from checks import check_all
        check_all()
    elif args.example:
        from checks import check_example
        print(json.dumps(check_example(), ensure_ascii=False, indent=2))
    elif args.summary:
        folder = BASE / args.summary
        if not (folder / "plan.json").is_file():
            raise ValueError("В указанной папке отсутствует plan.json")
        with exclusive(folder):
            plan = load_json(folder / "plan.json")
            summarize(folder, plan, read_answers(folder, plan))
    elif args.resume:
        folder = BASE / args.resume
        saved = load_json(folder / "plan.json")
        known, prompts = build_plan(load_json(args.settings), full=True)
        possible = {trial(row): row for row in known}
        if not saved or any(possible.get(trial(row)) != row for row in saved):
            raise ValueError("Сохранённый план расходится с настройками или данными")
        run(folder, saved, prompts)
    else:
        config = load_json(args.settings)
        plan, prompts = build_plan(config, args.full)
        folder = BASE / config["output_dir"]
        if args.full:
            folder = folder.with_name(folder.name + "-full")
        run(folder, plan, prompts)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, KeyError, IndexError, TypeError, EOFError) as exc:
        sys.exit("Запуск остановлен. " + str(exc))
    except KeyboardInterrupt:
        sys.exit("Запуск прерван. Полученные ответы сохранены.")
