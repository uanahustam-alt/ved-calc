"""Еженедельная проверка тарифов: открывает сайты агентов и ищет на них опубликованные ставки.

Если ставка с сайта пропала или сайт не открылся, бот пишет владельцу, что тариф нужно
перепроверить. Если всё на месте, в tariffs.json обновляется дата проверки.
"""
import datetime
import html
import json
import os
import re
import urllib.parse
import urllib.request

TOKEN = os.environ.get("BOT_TOKEN")
OWNER = os.environ.get("OWNER_CHAT_ID")


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (tariff check)"})
    with urllib.request.urlopen(req, timeout=40) as r:
        text = r.read().decode("utf-8", "ignore")
    return squash(html.unescape(text))


def squash(s):
    return re.sub(r"[\s\u00a0\u202f\u2009]+", "", s)


def notify(text):
    if not (TOKEN and OWNER):
        return
    data = urllib.parse.urlencode({"chat_id": OWNER, "text": text, "disable_web_page_preview": "true"}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/sendMessage", data, timeout=30)


def main():
    with open("tariffs.json", encoding="utf-8") as f:
        data = json.load(f)
    problems = []
    for a in data["agents"]:
        marker = a.get("marker")
        if not marker:
            continue
        try:
            page = fetch(a["url"])
            if squash(marker) not in page:
                problems.append(f"• {a['n']}: на сайте больше не видно «{marker}» — {a['url']}")
        except Exception as e:
            problems.append(f"• {a['n']}: сайт не открылся ({type(e).__name__}) — {a['url']}")
    if problems:
        notify("Проверка тарифов в калькуляторе: часть ставок нужно перепроверить вручную.\n\n" + "\n".join(problems))
        print(f"problems: {len(problems)}")
    else:
        data["checked"] = datetime.date.today().isoformat()
        with open("tariffs.json", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print("all markers found")


if __name__ == "__main__":
    main()
