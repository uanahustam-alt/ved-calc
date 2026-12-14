"""Бот @ved_pay_calc_bot: принимает заявки из калькулятора и пересылает их владельцу.

Запускается GitHub Actions раз в 5 минут, забирает новые сообщения через getUpdates
и отвечает на них. Логи репозитория публичные, поэтому в них не печатаются
ни имена, ни тексты сообщений.
"""
import html
import json
import os
import urllib.parse
import urllib.request

TOKEN = os.environ["BOT_TOKEN"]
OWNER = os.environ["OWNER_CHAT_ID"]
API = f"https://api.telegram.org/bot{TOKEN}/"

GEO = {"CN": "Китай", "HK": "Гонконг", "AE": "ОАЭ", "TR": "Турция", "EU": "Европа",
       "ID": "Индонезия", "JP": "Япония", "KR": "Корея", "XX": "не указана"}

WELCOME = ("Здравствуйте! Этот бот сравнивает, сколько стоит оплатить инвойс поставщику "
           "через разных платёжных агентов.\n\nНажмите кнопку «Калькулятор» внизу, введите сумму "
           "и валюту, а затем «Оставить заявку на точную ставку». Можно и просто написать сюда "
           "свой вопрос, его передадут менеджеру.")


def call(method, **params):
    data = urllib.parse.urlencode(
        {k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in params.items()}
    ).encode()
    with urllib.request.urlopen(API + method, data, timeout=30) as r:
        return json.load(r)


def who(u):
    name = html.escape(" ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or "Без имени")
    link = f'<a href="tg://user?id={u["id"]}">{name}</a>'
    return f'{link} (@{html.escape(u["username"])})' if u.get("username") else f"{link} (нет username)"


def handle(m):
    if m["chat"]["type"] != "private":
        return
    chat, user, text = m["chat"]["id"], m["from"], m.get("text", "")
    if text.startswith("/start lead_"):
        parts = text.split(" ", 1)[1].split("_")
        amount = parts[1] if len(parts) > 1 and parts[1].isdigit() else "?"
        cur = parts[2] if len(parts) > 2 and parts[2].isalpha() else "?"
        geo = GEO.get(parts[3] if len(parts) > 3 else "XX", "не указана")
        amount_txt = f"{int(amount):,}".replace(",", " ") if amount.isdigit() else amount
        call("sendMessage", chat_id=chat, text=(
            f"Заявка принята: оплата {amount_txt} {cur}, страна получателя: {geo}.\n\n"
            "Менеджер напишет вам в Telegram и назовёт точную ставку. "
            "Если хотите, сразу пришлите сюда инвойс или назначение платежа."))
        call("sendMessage", chat_id=OWNER, parse_mode="HTML", text=(
            f"<b>Новая заявка из калькулятора</b>\nКлиент: {who(user)}\n"
            f"Сумма: {amount_txt} {html.escape(cur)}\nСтрана: {geo}"))
    elif text.startswith("/start"):
        call("sendMessage", chat_id=chat, text=WELCOME)
    elif str(chat) == str(OWNER):
        call("sendMessage", chat_id=chat, text="Это ваш бот. Сюда приходят заявки и сообщения клиентов.")
    else:
        call("sendMessage", chat_id=OWNER, parse_mode="HTML", text=f"<b>Сообщение в боте</b> от {who(user)}:")
        call("forwardMessage", chat_id=OWNER, from_chat_id=chat, message_id=m["message_id"])
        call("sendMessage", chat_id=chat, text="Спасибо! Сообщение передано менеджеру, он ответит вам в Telegram.")


def main():
    me = call("getMe")["result"]["username"]
    hook = call("getWebhookInfo")["result"].get("url")
    print(f"bot: @{me}, webhook: {'yes' if hook else 'no'}")
    updates = call("getUpdates", timeout=0, allowed_updates=["message"])["result"]
    errors = 0
    for up in updates:
        try:
            if "message" in up:
                handle(up["message"])
        except Exception as e:  # одна ошибка не должна блокировать остальные заявки
            errors += 1
            print("error:", type(e).__name__)
        call("getUpdates", offset=up["update_id"] + 1, timeout=0)
    print(f"updates: {len(updates)}, errors: {errors}")


if __name__ == "__main__":
    main()
