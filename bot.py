"""Бот @ved_pay_calc_bot: единая система заявок.

Все заявки и сообщения клиентов попадают в одну рабочую группу Telegram (LEADS_CHAT_ID).
Каждой заявке автоматически назначается ответственный менеджер: менеджеры — это
администраторы группы (кроме ботов). Один и тот же клиент всегда попадает к одному
и тому же менеджеру. Менеджеры меняют статус кнопками под заявкой и отвечают клиенту,
просто ответив (reply) на карточку заявки или на пересланное сообщение клиента.

Запускается GitHub Actions раз в 5 минут. Логи репозитория публичные, поэтому
в них не печатаются ни имена, ни тексты сообщений.
"""
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

TOKEN = os.environ["BOT_TOKEN"]
OWNER = os.environ["OWNER_CHAT_ID"]
LEADS = os.environ.get("LEADS_CHAT_ID", "").strip()
API = f"https://api.telegram.org/bot{TOKEN}/"

GEO = {"CN": "Китай", "HK": "Гонконг", "AE": "ОАЭ", "TR": "Турция", "EU": "Европа",
       "ID": "Индонезия", "JP": "Япония", "KR": "Корея", "XX": "не указана"}
STATUSES = {"new": "Новая", "work": "В работе", "won": "Сделка", "lost": "Отказ"}
ID_RE = re.compile(r"ID клиента: (\d+)")

WELCOME = ("Здравствуйте! Этот бот сравнивает, сколько стоит провести платёж через разных "
           "платёжных агентов: оплатить инвойс поставщику (импорт) или получить выручку от "
           "покупателя (экспорт).\n\nНажмите кнопку «Калькулятор» внизу, выберите направление, "
           "валюту и страну, а затем оставьте заявку. Можно и просто написать сюда вопрос, "
           "его передадут менеджеру.")


class TgError(Exception):
    pass


def call(method, **params):
    data = urllib.parse.urlencode(
        {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
         for k, v in params.items() if v is not None}
    ).encode()
    for attempt in range(4):
        try:
            with urllib.request.urlopen(API + method, data, timeout=30) as r:
                res = json.load(r)
            break
        except urllib.error.HTTPError as e:
            res = json.load(e)
            if e.code == 429 or e.code >= 500:
                time.sleep(res.get("parameters", {}).get("retry_after", 2 * (attempt + 1)))
                continue
            break
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))
    if not res.get("ok"):
        raise TgError(f"{method}: {res.get('description', 'error')}")
    return res["result"]


def who(u):
    name = html.escape(" ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or "Без имени")
    link = f'<a href="tg://user?id={u["id"]}">{name}</a>'
    return f'{link} (@{html.escape(u["username"])})' if u.get("username") else f"{link} (нет username)"


def mention(u):
    name = html.escape(u.get("first_name") or u.get("username") or "менеджер")
    return f'<a href="tg://user?id={u["id"]}">{name}</a>'


class Desk:
    """Рабочая группа заявок, либо личный чат владельца, если группа ещё не подключена."""

    def __init__(self):
        self.chat = None
        self.managers = []
        if LEADS:
            for cand in (LEADS, f"-100{LEADS.lstrip('-')}" if not LEADS.startswith("-100") else None):
                if not cand:
                    continue
                try:
                    self.chat = call("getChat", chat_id=cand)["id"]
                    break
                except TgError as e:
                    print("leads chat:", str(e)[:120])
                    continue
        if self.chat is not None:
            admins = call("getChatAdministrators", chat_id=self.chat)
            self.managers = sorted((a["user"] for a in admins if not a["user"].get("is_bot")),
                                   key=lambda u: u["id"])
        else:
            self.chat = int(OWNER)
        print(f"desk: {'group' if self.chat != int(OWNER) else 'owner'}, managers: {len(self.managers)}")

    def is_group(self):
        return self.chat != int(OWNER)

    def manager_for(self, client_id):
        if not self.managers:
            return None
        return self.managers[client_id % len(self.managers)]

    def is_manager(self, user_id):
        if not self.is_group():
            return str(user_id) == str(OWNER)
        return any(m["id"] == user_id for m in self.managers)


def buttons():
    return {"inline_keyboard": [[
        {"text": "Взять в работу", "callback_data": "st:work"},
        {"text": "Сделка", "callback_data": "st:won"},
        {"text": "Отказ", "callback_data": "st:lost"},
    ]]}


def parse_lead(payload):
    """lead_i_40000_USD_CN (новый формат) или lead_40000_USD_CN (старый, только импорт)."""
    parts = payload.split("_")[1:]
    direction = "imp"
    if parts and parts[0] in ("i", "e"):
        direction = "exp" if parts[0] == "e" else "imp"
        parts = parts[1:]
    amount = parts[0] if len(parts) > 0 and parts[0].isdigit() else None
    cur = parts[1] if len(parts) > 1 and parts[1].isalpha() and len(parts[1]) == 3 else "?"
    geo = GEO.get(parts[2] if len(parts) > 2 else "XX", "не указана")
    amount_txt = f"{int(amount):,}".replace(",", " ") if amount else "?"
    return direction, amount_txt, cur.upper(), geo


def handle_lead(desk, m, payload):
    chat, user = m["chat"]["id"], m["from"]
    direction, amount, cur, geo = parse_lead(payload)
    if direction == "imp":
        what, where = "оплата поставщику", "страна поставщика"
        client_text = (f"Заявка принята: оплата {amount} {cur} поставщику, {where}: {geo}.\n\n"
                       "Менеджер напишет вам здесь и назовёт точную ставку. Если хотите, сразу "
                       "пришлите сюда инвойс или назначение платежа.")
    else:
        what, where = "приём экспортной выручки", "страна покупателя"
        client_text = (f"Заявка принята: приём выручки {amount} {cur}, {where}: {geo}.\n\n"
                       "Менеджер напишет вам здесь и назовёт ставку и сроки. Если хотите, сразу "
                       "пришлите сюда контракт или описание сделки.")
    mgr = desk.manager_for(user["id"])
    when = time.strftime("%d.%m %H:%M", time.gmtime(m["date"] + 3 * 3600))
    card = (f"<b>Заявка: {what}</b>\n"
            f"Клиент: {who(user)}\n"
            f"Сумма: {amount} {html.escape(cur)}\n"
            f"{where.capitalize()}: {geo}\n"
            f"Получена: {when} МСК\n"
            f"Ответственный: {mention(mgr) if mgr else 'не назначен'}\n"
            f"ID клиента: {user['id']}\n"
            f"Статус: {STATUSES['new']}")
    call("sendMessage", chat_id=desk.chat, parse_mode="HTML", text=card,
         reply_markup=buttons() if desk.is_group() else None)
    call("sendMessage", chat_id=chat, text=client_text)


def handle_private(desk, m):
    chat, user, text = m["chat"]["id"], m["from"], m.get("text", "")
    if text.startswith("/start lead_"):
        handle_lead(desk, m, text.split(" ", 1)[1])
    elif text.startswith("/start"):
        call("sendMessage", chat_id=chat, text=WELCOME)
    elif str(chat) == str(OWNER) and not desk.is_group():
        call("sendMessage", chat_id=chat, text="Это ваш бот. Сюда приходят заявки и сообщения клиентов.")
    else:
        mgr = desk.manager_for(user["id"])
        head = (f"<b>Сообщение от клиента</b> {who(user)}\n"
                f"Ответственный: {mention(mgr) if mgr else 'не назначен'}\n"
                f"ID клиента: {user['id']}\n"
                f"Ответьте на это сообщение, чтобы написать клиенту.")
        call("sendMessage", chat_id=desk.chat, parse_mode="HTML", text=head)
        call("forwardMessage", chat_id=desk.chat, from_chat_id=chat, message_id=m["message_id"])
        call("sendMessage", chat_id=chat, text="Спасибо! Сообщение передано менеджеру, он ответит вам здесь.")


def handle_group(desk, m):
    """Ответ менеджера на карточку или на сообщение клиента уходит клиенту от имени бота."""
    if m["chat"]["id"] != desk.chat:
        return
    rep = m.get("reply_to_message")
    if not rep or not desk.is_manager(m["from"]["id"]):
        return
    client = None
    found = ID_RE.search(rep.get("text") or rep.get("caption") or "")
    if found:
        client = int(found.group(1))
    else:
        origin = rep.get("forward_origin") or {}
        if origin.get("type") == "user":
            client = origin["sender_user"]["id"]
    if not client:
        call("sendMessage", chat_id=desk.chat, reply_to_message_id=m["message_id"],
             text="Не вижу, кому ответить: ответьте на карточку заявки или на сообщение с «ID клиента».")
        return
    try:
        call("copyMessage", chat_id=client, from_chat_id=desk.chat, message_id=m["message_id"])
        call("setMessageReaction", chat_id=desk.chat, message_id=m["message_id"],
             reaction=[{"type": "emoji", "emoji": "👍"}])
    except TgError:
        call("sendMessage", chat_id=desk.chat, reply_to_message_id=m["message_id"],
             text="Не удалось доставить: клиент мог заблокировать бота.")


def handle_callback(desk, q):
    data, msg, user = q.get("data", ""), q.get("message"), q["from"]
    if not data.startswith("st:") or not msg or msg["chat"]["id"] != desk.chat:
        call("answerCallbackQuery", callback_query_id=q["id"])
        return
    if not desk.is_manager(user["id"]):
        call("answerCallbackQuery", callback_query_id=q["id"], text="Менять статус могут только менеджеры группы.")
        return
    status = STATUSES.get(data[3:], "?")
    text, entities = msg.get("text", ""), msg.get("entities", [])
    cut = text.rfind("\nСтатус:")
    if cut == -1:
        call("answerCallbackQuery", callback_query_id=q["id"])
        return
    stamp = time.strftime("%d.%m %H:%M", time.gmtime(time.time() + 3 * 3600))
    name = user.get("first_name") or user.get("username") or "менеджер"
    new_text = text[:cut] + f"\nСтатус: {status} — {name}, {stamp} МСК"
    # Сущности (ссылки, жирный) лежат до строки статуса, поэтому их смещения не меняются.
    keep = [e for e in entities if e["offset"] + e["length"] <= len(text[:cut].encode("utf-16-le")) // 2]
    final = data[3:] in ("won", "lost")
    call("editMessageText", chat_id=desk.chat, message_id=msg["message_id"], text=new_text,
         entities=keep, reply_markup=None if final else buttons())
    call("answerCallbackQuery", callback_query_id=q["id"], text=f"Статус: {status}")


def main():
    me = call("getMe")["username"]
    hook = call("getWebhookInfo").get("url")
    print(f"bot: @{me}, webhook: {'yes' if hook else 'no'}")
    desk = Desk()
    updates = call("getUpdates", timeout=0, allowed_updates=["message", "callback_query"])
    errors = 0
    for up in updates:
        try:
            if "callback_query" in up:
                handle_callback(desk, up["callback_query"])
            elif "message" in up:
                m = up["message"]
                if m["chat"]["type"] == "private":
                    handle_private(desk, m)
                elif m["chat"]["type"] in ("group", "supergroup"):
                    if m["chat"]["id"] != desk.chat:
                        print("group seen:", m["chat"]["id"], m["chat"]["type"])
                    handle_group(desk, m)
        except Exception as e:  # одна ошибка не должна блокировать остальные заявки
            errors += 1
            print("error:", type(e).__name__, str(e)[:80].replace(TOKEN, "***"))
        call("getUpdates", offset=up["update_id"] + 1, timeout=0)
    print(f"updates: {len(updates)}, errors: {errors}")


if __name__ == "__main__":
    main()
