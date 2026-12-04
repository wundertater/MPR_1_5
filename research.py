"""Опыт для статьи. python research.py --help"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

from main import exclusive, read_answers, trial
from protocol import BASE, DATA, load_json, save_json, winner
from providers import GigaChat, read_key
from research_cases import MODEL, make_plan
from research_metrics import metrics

FOLDER = BASE / "results" / "confirmation-v1"


def prepare(folder, plan, cases, certificates):
    for name, value in (("plan.json", plan), ("cases.json", cases), ("gold.json", certificates)):
        path = folder / name
        if path.exists():
            stored = load_json(path)
            if stored == value:
                continue
            # Предыдущий план отличается только дополнительным судьёй. Сохраняем
            # записанные строки Ultra и отказываемся менять уже собранные данные другой модели.
            if (name == "plan.json" and isinstance(stored, list)
                    and {r["model"] for r in stored} == {MODEL, "GigaChat 4 708B"}
                    and [r for r in stored if r["model"] == MODEL] == value):
                records = read_answers(folder, stored)
                if any(r["model"] != MODEL for r in records.values()):
                    raise ValueError("В старом плане есть результаты другой модели. Сохраните их отдельно.")
                save_json(path, value)
            else:
                raise ValueError("Различие с сохранённым протоколом: " + name)
        elif (folder / "answers.jsonl").exists():
            raise ValueError("Журнал без полного протокола: " + name)
        else:
            save_json(path, value)


def matches(model, identity):
    # Нельзя молча обслужить запрос моделью по умолчанию. Суффикс версии Sber после ':' допустим.
    if not isinstance(identity, str):
        return False
    label = identity.split("/")[-1].split(":")[0]
    flat = re.sub(r"[-_. ]", "", label).lower()
    return model == MODEL and flat == "gigachat3ultra"


class ResearchClient:
    def __init__(self, model, key):
        self.model = model
        self.api = GigaChat(DATA / "russian_trusted_root_ca.pem", model, 2048, 0.7)
        self.base = "https://api.giga.chat/v1"
        self.key = key
        self.id = None

    def request(self, path, body=None):
        if time.time() >= self.api.expires - 60:
            self.api.authorize(self.key)
        token = self.api.token
        req = Request(self.base + path, headers={"Authorization": "Bearer " + token,
                      "Content-Type": "application/json", "Accept": "application/json"},
                      data=json.dumps(body).encode("utf-8") if body is not None else None)
        with self.api.http.open(req, timeout=150) as rsp:
            return json.load(rsp)

    def verify(self):
        names = [entry["id"] for entry in self.request("/models")["data"]]
        found = [n for n in names if matches(self.model, n)]
        if len(found) != 1:
            raise ValueError("Нужен один точный ID для {}. Доступны: {}".format(self.model, names))
        self.id = found[0]
        return self.id

    def judge(self, row, messages):
        if self.id is None:
            self.verify()
        for attempt in range(4):
            try:
                reply = self.request("/chat/completions", dict(model=self.id, messages=messages,
                                     temperature=row["temperature"], max_tokens=row["max_tokens"]))
                break
            except HTTPError as exc:
                if exc.code not in (429, 502, 503, 504) or attempt == 3:
                    raise
                after = exc.headers.get("Retry-After", "")
                time.sleep(max(2 ** (attempt + 1), int(after) if after.isdigit() else 0))
        identity = reply.get("model")
        if not matches(self.model, identity):
            raise ValueError("Сервис не подтвердил версию модели: " + str(identity))
        choice = reply["choices"][0]
        return dict(actual_model=identity, request_model=self.id, endpoint=self.base,
                    response_id=reply.get("id"), usage=reply.get("usage"), reply=choice["message"].get("content"),
                    finish_reason=choice.get("finish_reason"))


def run_study(credentials=None, limit=None, folder=FOLDER, factory=ResearchClient,
              planner=make_plan, fixed_build=False):
    plan, prompts, cases, gold = planner()
    client = None
    with exclusive(folder):
        prepare(folder, plan, cases, gold)
        saved = read_answers(folder, plan, repair=True)
        print("Сохранено {}/{} ответов {}.".format(len(saved),len(plan),MODEL), flush=True)
        builds = {r.get("actual_model") for r in saved.values()}
        if fixed_build and len(builds) > 1:
            raise ValueError("В журнале смешаны версии модели.")
        started = 0
        with (folder / "answers.jsonl").open("ab") as journal:
            for row in plan:
                model, key = row["model"], trial(row)
                if key in saved:
                    continue
                if client is None:
                    client = factory(model, credentials or read_key("GIGACHAT_CREDENTIALS"))
                messages = prompts[row["prompt_sha256"]]
                if not started:
                    print("Подключение к {} для получения вердикта…".format(model), flush=True)
                response = client.judge(row, messages)
                if fixed_build:
                    identity = response.get("actual_model")
                    if not matches(model, identity) or (builds and identity not in builds):
                        raise ValueError("Сменилась версия модели. Ответ не включён в серию.")
                    builds.add(identity)
                choice = winner(response["reply"], row["order"])
                rec = dict(row, **response, messages=messages, winner_id=choice,
                           status="ok" if choice else "unparsed", received_utc=datetime.now(timezone.utc).isoformat())
                journal.write((json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))
                journal.flush()
                os.fsync(journal.fileno())
                saved[key] = rec
                started += 1
                if started == 1 or started % 10 == 0:
                    print("Получено в этот запуск: {}. Всего: {}/{}.".format(started, len(saved), len(plan)), flush=True)
                if limit is not None and started >= limit:
                    break
        return started


def summary(pilot=False):
    folder = BASE / "results" / "study" if pilot else FOLDER
    plan = load_json(folder / "plan.json")
    answers = read_answers(folder, plan)
    if pilot:
        plan = [r for r in plan if r["series"] == "hard" and r["model"] == "GigaChat-2"]
    else:
        expected = make_plan()[0]
        if plan != expected:
            raise ValueError("План расходится с зафиксированным дизайном.")
        for r in answers.values():
            if not matches(r["model"], r.get("actual_model")):
                raise ValueError("Не подтверждена идентичность модели.")
    result = metrics(plan, answers)
    files = ("plan.json", "answers.jsonl")
    result["source_sha256"] = {name: hashlib.sha256((folder/name).read_bytes()).hexdigest()
                               for name in files if (folder/name).is_file()}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "models", "run", "summary", "pilot"))
    parser.add_argument("--model", choices=("3",), help="GigaChat 3 Ultra (используется по умолчанию)")
    parser.add_argument("--limit", type=int, help="получить не более N новых ответов за вызов")
    args = parser.parse_args()
    if args.limit is not None and (args.action != "run" or args.limit < 1):
        parser.error("--limit требует run и положительного целого числа")
    if args.action == "prepare":
        rows, _, cases, gold = make_plan()
        with exclusive(FOLDER):
            prepare(FOLDER, rows, cases, gold)
        print("{} задач / {} языковых версий / {} запланированных вызовов".format(len(gold),len(cases),len(rows)))
    elif args.action == "models":
        print(ResearchClient(MODEL, read_key("GIGACHAT_CREDENTIALS")).verify())
    elif args.action == "run":
        run_study(limit=args.limit)
    else:
        result = summary(args.action == "pilot")
        dest = BASE / "paper" / "pilot-results.json" if args.action == "pilot" else FOLDER / "summary.json"
        save_json(dest, result)
        for key, m in result["models"].items():
            print("{}: {}/{} ответов, {} распознано.".format(key, m["received"], m["planned"], m["parsed"]))
        print(dest)


if __name__ == "__main__":
    try:
        main()
    except (HTTPError, URLError, OSError, ValueError, RuntimeError, EOFError) as exc:
        sys.exit("Запуск остановлен. " + str(exc))
