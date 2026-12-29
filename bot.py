import logging
import sqlite3
import json
import asyncio
import os
import sys
from functools import lru_cache
from typing import Dict, List, Optional, Tuple
from dotenv import load_dotenv
import httpx

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler,
    CallbackQueryHandler, ConversationHandler, ContextTypes, filters,
)

import local_model
import prompts

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    print("ERROR: задайте BOT_TOKEN в .env", file=sys.stderr)
    sys.exit(1)

STICKER_HELLO     = "CAACAgIAAxkBAAEQ3sdp0bQFU9KNCLmp7M1OyvyhtqzLAwAC5ZMAArpliErEJ5Cwp7RHCDsE"
STICKER_PROFILE   = "CAACAgIAAxkBAAEQ3stp0bQT6AABnMN2_7x3WIIEUx3dGtoAAveQAAK8K5BKwXyE59EIk-o7BA"
STICKER_VACANCIES = "CAACAgIAAxkBAAEQ3sVp0bNTt3eL_U5tHbATTL6sh2HLRQACSZwAApsXkEq-cfDRJztTPzsE"
STICKER_CAREER    = "CAACAgIAAxkBAAEQ3s1p0bQbe4BTCCp2X8bP6phZjcY3DgAC9pkAAmJJiEoR8nMq-1S6vjsE"

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO,
)
log = logging.getLogger(__name__)


async def send_sticker_safe(chat_id, bot, sticker_id: str) -> None:
    try:
        await bot.send_sticker(chat_id=chat_id, sticker=sticker_id)
    except Exception as e:
        log.warning(f"Не удалось отправить стикер: {e}")


async def send_thinking(chat_id, bot) -> int:
    msg = await bot.send_message(chat_id=chat_id, text="🧠 Думаю... подожди немного")
    return msg.message_id


async def delete_message_safe(chat_id, bot, message_id: int) -> None:
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        pass


DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "users.db")

def db_init():
    with sqlite3.connect(DB) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                profile TEXT DEFAULT '{}'
            )
        """)
        cols = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
        if "profile" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN profile TEXT DEFAULT '{}'")
        conn.commit()

def db_get(uid: int) -> dict:
    with sqlite3.connect(DB) as conn:
        row = conn.execute("SELECT profile FROM users WHERE user_id=?", (uid,)).fetchone()
    return json.loads(row[0]) if row else {}

def db_set(uid: int, profile: dict):
    with sqlite3.connect(DB) as conn:
        conn.execute(
            "INSERT INTO users(user_id,profile) VALUES(?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET profile=excluded.profile",
            (uid, json.dumps(profile, ensure_ascii=False)),
        )

def db_update(uid: int, **kwargs) -> dict:
    p = db_get(uid)
    p.update(kwargs)
    db_set(uid, p)
    return p

def db_clear(uid: int):
    with sqlite3.connect(DB) as conn:
        conn.execute("DELETE FROM users WHERE user_id=?", (uid,))


MATRIX = {
    "Стажёр — Продажи и развитие": {
        "entry": True, "edu": ["школа", "спо", "вуз"],
        "tags": ["продажи"], "hh_queries": ["стажер продажи"],
        "title_keywords": ["продаж", "менеджер", "стажер", "стажёр", "sales", "клиент"],
        "requirements": ["Базовые техники продаж", "Умение аргументировать"],
        "duties": ["Звонить клиентам", "Участвовать в презентациях"],
        "grow": ["SPIN продажи", "CRM"],
        "path": "Стажёр → Менеджер → Руководитель",
        "courses": [
            "Stepik: основы продаж и переговоров",
            "YouTube-разборы CRM (Битрикс24 / amo)",
            "Книга: Нил Рэкхем — SPIN-продажи",
        ],
    },
    "Стажёр HR": {
        "entry": True, "edu": ["спо", "вуз"],
        "tags": ["hr"], "hh_queries": ["HR стажер"],
        "title_keywords": ["hr", "рекрутер", "рекрутинг", "кадр", "персонал", "стажер", "стажёр"],
        "requirements": ["Интерес к HR", "Ответственность"],
        "duties": ["Анализировать резюме", "Проводить интервью"],
        "grow": ["Рекрутинг", "Трудовое право"],
        "path": "Стажёр → HR → HR BP",
        "courses": [
            "Coursera / Stepik: основы рекрутинга",
            "Материалы КонсультантПлюс: трудовой договор (обзор)",
            "YouTube: интервью по компетенциям STAR",
        ],
    },
    "Стажёр-инженер": {
        "entry": True, "edu": ["спо", "вуз"],
        "tags": ["it"], "hh_queries": ["инженер стажер"],
        "title_keywords": ["инженер", "техник", "it", "сеть", "сети", "стажер", "стажёр", "разработчик"],
        "requirements": ["Студент технического направления", "Любознательность"],
        "duties": ["Работать с базами данных", "Анализировать документацию"],
        "grow": ["TCP/IP", "Схемы СКС"],
        "path": "Стажёр → Инженер → Ведущий инженер",
        "courses": [
            "Stepik: сети для самых маленьких",
            "Официальная документация Cisco / HP по СКС (обзор)",
            "YouTube: прокладка и обжим витой пары",
        ],
    },
    "Аналитик данных": {
        "entry": False, "edu": ["вуз"],
        "tags": ["аналитика"], "hh_queries": ["аналитик данных"],
        "title_keywords": ["аналитик", "analyst", "data", "bi", "sql", "python"],
        "requirements": ["Высшее IT образование", "Python, SQL"],
        "duties": ["Анализировать данные", "Строить дашборды"],
        "grow": ["Python", "SQL", "Power BI"],
        "path": "Аналитик → Старший → Lead",
        "courses": [
            "Stepik: Python для анализа данных",
            "Kaggle Learn: SQL и Pandas",
            "Microsoft Learn: Power BI для начинающих",
        ],
    },
}

INTERESTS_MAP = {
    "Продажи": ["Стажёр — Продажи и развитие"],
    "IT": ["Стажёр-инженер"],
    "HR": ["Стажёр HR"],
    "Аналитика": ["Аналитик данных"],
}
INTERESTS_LIST = list(INTERESTS_MAP.keys())
SKILLS_LIST = ["Excel", "Python", "Общение", "Аналитика", "Клиенты", "Ничего"]

WORK_FMT_MAP = {
    "wr_remote": "Удалённо",
    "wr_office": "Офис",
    "wr_hybrid": "Гибрид",
    "wr_any": "Не важно",
}
LANG_LABEL = {"lng_ru": "Русский", "lng_en": "Английский", "lng_multi": "Несколько языков"}


@lru_cache(maxsize=128)
def match_roles_cached(edu: str, age: int, interests_tuple: tuple) -> List[str]:
    scores: Dict[str, int] = {}
    for interest in interests_tuple:
        for role in INTERESTS_MAP.get(interest, []):
            scores[role] = scores.get(role, 0) + 2

    result = []
    for role, score in scores.items():
        matrix = MATRIX.get(role, {})
        if age >= 18 or matrix.get("entry", False):
            if edu in matrix.get("edu", []):
                result.append((role, score))

    if not result:
        for role, data in MATRIX.items():
            if data.get("entry") and edu in data.get("edu", []):
                result.append((role, 1))

    return [r for r, _ in sorted(result, key=lambda x: x[1], reverse=True)]


def match_roles(profile: dict) -> List[str]:
    interests = profile.get("interests", [])
    return match_roles_cached(
        profile.get("education", "вуз"),
        profile.get("age", 18),
        tuple(interests)
    )


def is_vacancy_relevant(title: str, roles: List[str]) -> bool:
    title_lower = title.lower()
    for role in roles:
        keywords = MATRIX.get(role, {}).get("title_keywords", [])
        for kw in keywords:
            if kw.lower() in title_lower:
                return True
    return False


def _norm_city_name(s: str) -> str:
    return (s or "").strip().lower().replace("ё", "е")


def vacancy_in_user_city(v: dict, area_id: Optional[int], user_city: str = "") -> bool:
    if area_id is None:
        return True
    a = v.get("area") or {}
    vid = a.get("id")
    aname = _norm_city_name(a.get("name") or "")
    uc = _norm_city_name(user_city)
    if vid is not None:
        try:
            if int(str(vid).strip()) == int(area_id):
                return True
        except (TypeError, ValueError):
            pass
    if uc and aname and (uc == aname or uc in aname or aname in uc):
        return True
    return False


def role_card(role: str) -> str:
    d = MATRIX.get(role, {})
    req = d.get("requirements", [])[:2]
    req_text = "\n".join(f"  • {r}" for r in req) if req else "  • Не указаны"
    duties = d.get("duties", [])[:2]
    duties_text = "\n".join(f"  • {dd}" for dd in duties) if duties else "  • Не указаны"
    return (
        f"📌 *{role}*\n\n"
        f"📋 Требования:\n{req_text}\n\n"
        f"💼 Обязанности:\n{duties_text}\n\n"
        f"📈 Путь: {d.get('path', 'Не указан')}"
    )


def career_fit_card(profile: dict, role: str) -> str:
    d = MATRIX.get(role, {})
    skills = profile.get("skills") or []
    grow = d.get("grow") or []
    have = " ".join(skills).lower()
    matched: List[str] = []
    for g in grow:
        gl = g.lower()
        if gl in have or any(gl in (s or "").lower() for s in skills):
            matched.append(g)
    score = 38 + min(50, len(matched) * 16)
    cd = (profile.get("courses_done") or "").strip().lower()
    if cd and cd not in ("нет", "-", "не", "неа"):
        score += 12
    score = min(97, score)
    gaps = [g for g in grow if g not in matched]

    lines = [
        f"🎯 *Совпадение с «{role}»:* ~{score}%",
        "",
        "*Сильные стороны (по анкете):*",
    ]
    if matched:
        lines.extend(f"  • {m}" for m in matched[:5])
    else:
        lines.append("  • Пока мало пересечений по навыкам — типично для старта")
    lines.extend(["", "*Что усилить в первую очередь:*"])
    for g in (gaps[:5] if gaps else grow[:3]):
        lines.append(f"  • {g}")
    wf = profile.get("work_format") or "не указано"
    langs = profile.get("languages") or []
    lang_txt = ", ".join(langs) if langs else "—"
    lines.extend(["", f"🏷 Формат: `{wf}` | Языки: {lang_txt}"])
    return "\n".join(lines)


def format_profile_export(profile: dict) -> str:
    roles = profile.get("matched_roles") or []
    city = profile.get("city", "не задан")
    extra = f" (hh area id: {profile['city_area_id']})" if profile.get("city_area_id") else ""
    cd = profile.get("courses_done") or "—"
    return (
        "📋 *Твоя анкета*\n\n"
        f"• Возраст: {profile.get('age', '—')}\n"
        f"• Обучение: {profile.get('education', '—')}\n"
        f"• Интересы: {', '.join(profile.get('interests') or ['—'])}\n"
        f"• Навыки: {', '.join(profile.get('skills') or ['—'])}\n"
        f"• Формат работы: {profile.get('work_format', '—')}\n"
        f"• Языки: {', '.join(profile.get('languages') or ['—'])}\n"
        f"• Курсы / повышение квалификации: {cd}\n"
        f"• Город поиска: {city}{extra}\n"
        f"• Подобранные роли: {', '.join(roles) or '—'}\n"
    )


async def ai_recommend(profile: dict, roles: List[str]) -> str:
    prompt = prompts.prompt_recommend(
        age=profile.get("age", 18),
        education=profile.get("education", ""),
        interests=profile.get("interests", []),
        skills=profile.get("skills", []),
        roles=roles[:2],
        work_format=profile.get("work_format", ""),
        languages=profile.get("languages", []),
        courses_done=profile.get("courses_done", ""),
    )
    try:
        result = await asyncio.wait_for(
            asyncio.get_event_loop().run_in_executor(
                None, lambda: local_model.generate(prompt, max_new_tokens=150, temperature=0.7)
            ),
            timeout=15.0
        )
        return result or "Рекомендую рассмотреть указанные направления."
    except asyncio.TimeoutError:
        log.warning("AI рекомендация превысила таймаут")
        return "На основе твоего профиля рекомендую рассмотреть предложенные профессии."
    except Exception as e:
        log.error(f"Ошибка AI: {e}")
        return "Рекомендую изучить предложенные профессии подробнее."


async def ai_plan(profile: dict, role: str) -> str:
    d = MATRIX.get(role, {})
    prompt = prompts.prompt_career_plan(
        age=profile.get("age", 18),
        education=profile.get("education", ""),
        skills=profile.get("skills", []),
        role=role,
        grow=d.get("grow", [])[:3],
        path=d.get("path", ""),
        courses_suggest=d.get("courses", [])[:5],
        courses_done=profile.get("courses_done", ""),
    )
    try:
        result = await asyncio.wait_for(
            asyncio.get_event_loop().run_in_executor(
                None, lambda: local_model.generate(prompt, max_new_tokens=250, temperature=0.7)
            ),
            timeout=15.0
        )
        if result and not result.startswith("Месяц"):
            result = "Месяц 1: " + result
        return result or "Начни с изучения базовых навыков по выбранной профессии."
    except asyncio.TimeoutError:
        log.warning("AI план превысил таймаут")
        return "Фокусируйся на развитии ключевых навыков: " + ", ".join(d.get("grow", [])[:3])
    except Exception as e:
        log.error(f"Ошибка AI план: {e}")
        return "Развивай навыки из карточки профессии."


HH_HEADERS = {"User-Agent": "career-bot/2.0", "Accept": "application/json"}

CITIES = {
    "Москва": 1, "Санкт-Петербург": 2, "Новосибирск": 4, "Екатеринбург": 3,
    "Казань": 88, "Нижний Новгород": 66, "Челябинск": 56, "Самара": 78,
    "Омск": 66, "Ростов-на-Дону": 76, "Уфа": 99, "Красноярск": 62,
    "Пермь": 68, "Воронеж": 75, "Волгоград": 84, "Краснодар": 53,
    "Саратов": 79, "Тюмень": 89, "Тольятти": 117, "Ижевск": 98,
    "Барнаул": 80, "Ульяновск": 91, "Иркутск": 63, "Хабаровск": 65,
    "Ярославль": 88, "Владивосток": 22, "Махачкала": 38, "Томск": 86,
    "Оренбург": 73, "Кемерово": 57, "Новокузнецк": 58, "Рязань": 85,
    "Астрахань": 82, "Пенза": 83, "Липецк": 74, "Калининград": 22,
    "Киров": 67, "Сочи": 53, "Курск": 73, "Улан-Удэ": 64, "Ставрополь": 53,
    "Севастополь": 51, "Магнитогорск": 56, "Тверь": 87, "Иваново": 87,
    "Брянск": 73, "Белгород": 75, "Владимир": 86, "Симферополь": 51,
}

QUICK_CITIES = ["Москва", "Санкт-Петербург", "Новосибирск", "Екатеринбург", "Казань", "Вся Россия"]


async def hh_resolve_area(raw: str) -> Tuple[Optional[int], str]:
    t = (raw or "").strip()
    if not t:
        return None, "Вся Россия"
    tl = t.lower()
    if tl in ("вся россия", "россия", "рф", "all"):
        return None, "Вся Россия"
    if t in CITIES:
        return CITIES[t], t
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            r = await client.get(
                "https://api.hh.ru/suggests/areas",
                params={"text": t},
                headers=HH_HEADERS,
            )
            if r.status_code != 200:
                return None, t
            data = r.json()
            items = data.get("items") or data.get("areas")
            if items is None and isinstance(data, list):
                items = data
            if not items:
                return None, t
            first = items[0]
            aid = first.get("id")
            name = first.get("text") or first.get("name") or t
            if aid is not None:
                return int(str(aid).strip()), str(name)
    except Exception as e:
        log.warning("hh_resolve_area: %s", e)
    return None, t


async def fetch_vacancies(
    profile: dict,
    roles: List[str],
    city: Optional[str] = None,
    uid: Optional[int] = None,
) -> str:
    edu = profile.get("education", "вуз")
    user_city = city or profile.get("city", "Вся Россия")

    area_id: Optional[int] = None
    unresolved_note = ""

    if user_city == "Вся Россия":
        area_id = None
    else:
        area_id = profile.get("city_area_id")
        if area_id is None:
            area_id = CITIES.get(user_city)
        if area_id is None:
            aid, resolved_name = await hh_resolve_area(user_city)
            if aid is not None:
                area_id = aid
                if uid is not None:
                    db_update(uid, city_area_id=aid, city=resolved_name)
                    profile["city_area_id"] = aid
                    profile["city"] = resolved_name
                    user_city = resolved_name
            else:
                unresolved_note = (
                    "\n\n⚠️ Город не сопоставлен со справочником hh — показаны вакансии *по всей РФ*. "
                    "Уточни название или выбери город из списка /city."
                )

    queries = []
    for role in roles[:2]:
        queries.extend(MATRIX.get(role, {}).get("hh_queries", [])[:1])
    if not queries:
        queries = ["стажер IT", "младший специалист"]

    async def fetch_one(query: str) -> List[dict]:
        params = {"text": query, "per_page": 10, "order_by": "publication_time"}
        if area_id:
            params["area"] = area_id
        if edu == "школа":
            params["experience"] = "noExperience"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.get("https://api.hh.ru/vacancies", params=params, headers=HH_HEADERS)
                if r.status_code != 200:
                    return []
                data = r.json()
                items = data.get("items", [])
                result = []
                for v in items:
                    if not vacancy_in_user_city(v, area_id, user_city):
                        log.debug(
                            "Пропуск: вакансия не в городе пользователя: %r area=%r",
                            v.get("name"),
                            (v.get("area") or {}).get("name"),
                        )
                        continue
                    title = v.get("name", "")
                    if roles and not is_vacancy_relevant(title, roles):
                        log.debug(f"Отфильтрована вакансия: {title!r}")
                        continue
                    sal = v.get("salary")
                    salary = "не указана"
                    if sal:
                        lo = sal.get("from") or ""
                        hi = sal.get("to") or ""
                        cur = sal.get("currency", "RUR")
                        parts = [str(x) for x in [lo, hi] if x]
                        salary = "–".join(parts) + f" {cur}" if parts else "не указана"
                    result.append({
                        "title": title,
                        "company": v.get("employer", {}).get("name", ""),
                        "city": v.get("area", {}).get("name", ""),
                        "salary": salary,
                        "url": v.get("alternate_url", ""),
                    })
                return result
        except Exception as e:
            log.error(f"Ошибка hh.ru: {e}")
            return []

    tasks = [fetch_one(q) for q in queries[:3]]
    results = await asyncio.gather(*tasks)

    all_vacancies = []
    seen_urls = set()
    for items in results:
        for v in items:
            if v["url"] not in seen_urls:
                seen_urls.add(v["url"])
                all_vacancies.append(v)

    if not all_vacancies:
        prof_line = ""
        if roles:
            prof_line = ", ".join(roles[:2])
        if user_city != "Вся Россия":
            prof_hint = f" по направлению «{prof_line}»" if prof_line else ""
            return (
                f"❌ В городе *{user_city}* сейчас нет подходящих вакансий{prof_hint} "
                f"(в том числе после отсечения позиций из других регионов).\n\n"
                f"Что можно сделать:\n"
                f"• Выбрать *Вся Россия* или другой город — /city\n"
                f"• Поискать вручную на hh.ru с другими формулировками\n\n"
                f"https://hh.ru"
                f"{unresolved_note}"
            )
        city_text = " по всей России"
        prof_hint = f" по твоему профилю ({prof_line})" if prof_line else ""
        return (
            f"❌ Вакансии{city_text}{prof_hint} не найдены.\n\n"
            f"Попробуй:\n"
            f"• Сменить город поиска — /city\n"
            f"• Поискать вручную: https://hh.ru"
            f"{unresolved_note}"
        )

    city_header = f"📍 *{user_city}*" if user_city != "Вся Россия" else "📍 *Вся Россия*"
    lines = [f"🔍 Вакансии по твоему профилю\n{city_header}\n"]
    for v in all_vacancies[:8]:
        lines.append(
            f"• *{v['title'][:50]}*\n"
            f"  🏢 {v['company'][:30] or 'Не указана'}\n"
            f"  💰 {v['salary']}\n"
            f"  🔗 [Подробнее]({v['url']})\n"
        )
    lines.append("\nДанные с hh.ru | /city — сменить город")
    lines.append(unresolved_note)
    return "\n".join(lines)


def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📈 Карьерный путь", callback_data="show_career"),
            InlineKeyboardButton("💼 Вакансии", callback_data="show_vac"),
        ],
        [
            InlineKeyboardButton("🎯 Совпадение", callback_data="show_fit"),
            InlineKeyboardButton("📋 Анкета", callback_data="show_profile"),
        ],
        [InlineKeyboardButton("🔄 Начать заново", callback_data="restart")],
    ])


def back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ Назад", callback_data="back_main")]
    ])


def vacancies_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔄 Обновить", callback_data="show_vac"),
            InlineKeyboardButton("🏙 Сменить город", callback_data="change_city"),
        ],
        [InlineKeyboardButton("⬅️ Назад", callback_data="back_main")],
    ])


def interests_keyboard(selected: List[str]) -> InlineKeyboardMarkup:
    buttons = []
    for opt in INTERESTS_LIST:
        icon = "✅" if opt in selected else "◻️"
        buttons.append([InlineKeyboardButton(f"{icon} {opt}", callback_data=f"int_{opt}")])
    buttons.append([InlineKeyboardButton("➡️ Готово", callback_data="int_done")])
    return InlineKeyboardMarkup(buttons)


def skills_keyboard(selected: List[str]) -> InlineKeyboardMarkup:
    buttons = []
    for opt in SKILLS_LIST:
        icon = "✅" if opt in selected else "◻️"
        buttons.append([InlineKeyboardButton(f"{icon} {opt}", callback_data=f"skl_{opt}")])
    buttons.append([InlineKeyboardButton("➡️ Далее", callback_data="skl_done")])
    return InlineKeyboardMarkup(buttons)


def city_keyboard() -> InlineKeyboardMarkup:
    buttons = []
    row = []
    for city in QUICK_CITIES:
        row.append(InlineKeyboardButton(city[:20], callback_data=f"city_{city}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([InlineKeyboardButton("✏️ Ввести другой город", callback_data="city_other")])
    return InlineKeyboardMarkup(buttons)


def work_format_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🏠 Удалённо", callback_data="wr_remote"),
            InlineKeyboardButton("🏢 Офис", callback_data="wr_office"),
        ],
        [
            InlineKeyboardButton("🔀 Гибрид", callback_data="wr_hybrid"),
            InlineKeyboardButton("✨ Не важно", callback_data="wr_any"),
        ],
    ])


def lang_keyboard(selected: List[str]) -> InlineKeyboardMarkup:
    buttons = []
    for code, label in LANG_LABEL.items():
        icon = "✅" if label in selected else "◻️"
        buttons.append([InlineKeyboardButton(f"{icon} {label}", callback_data=code)])
    buttons.append([InlineKeyboardButton("➡️ Далее", callback_data="lng_done")])
    return InlineKeyboardMarkup(buttons)


S_AGE, S_EDU, S_INTERESTS, S_SKILLS, S_WORK, S_LANG, S_COURSES = range(7)


async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    name = update.effective_user.first_name or "друг"
    await send_sticker_safe(update.effective_chat.id, ctx.bot, STICKER_HELLO)
    await update.message.reply_text(
        f"Привет, {name}! 👋\n\n"
        "Я — Карьерный AI помощник 🚀\n"
        "Помогу найти профессию и вакансии.\n\n"
        "Сколько тебе лет? (14–30)"
    )
    return S_AGE


async def step_age(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    if not text.isdigit() or not (14 <= int(text) <= 30):
        await update.message.reply_text("Напиши возраст числом (14–30)")
        return S_AGE
    db_update(update.effective_user.id, age=int(text))
    buttons = [
        [InlineKeyboardButton("🎓 Школьник", callback_data="edu_школа")],
        [InlineKeyboardButton("📚 Студент колледжа", callback_data="edu_спо")],
        [InlineKeyboardButton("🏛 Студент вуза", callback_data="edu_вуз")],
    ]
    await update.message.reply_text("Где учишься?", reply_markup=InlineKeyboardMarkup(buttons))
    return S_EDU


async def step_edu(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    q = update.callback_query
    await q.answer()
    db_update(
        q.from_user.id,
        education=q.data.replace("edu_", ""),
        interests=[], skills=[], languages=[], work_format="", courses_done="",
    )
    await q.edit_message_text(
        "Что тебе интересно? Выбери сферы:",
        reply_markup=interests_keyboard([])
    )
    return S_INTERESTS


async def step_interests(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    profile = db_get(uid)
    interests = profile.get("interests", [])

    if q.data == "int_done":
        if not interests:
            await q.answer("Выбери хотя бы одну сферу!", show_alert=True)
            return S_INTERESTS
        db_update(uid, skills=[])
        await q.edit_message_text("Какие навыки у тебя есть?", reply_markup=skills_keyboard([]))
        return S_SKILLS

    opt = q.data.replace("int_", "")
    if opt in interests:
        interests.remove(opt)
    else:
        interests.append(opt)
    db_update(uid, interests=interests)
    await q.edit_message_reply_markup(reply_markup=interests_keyboard(interests))
    return S_INTERESTS


async def step_skills(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    profile = db_get(uid)
    skills = profile.get("skills", [])

    if q.data == "skl_done":
        if not skills:
            await q.answer("Отметь навыки или выбери «Ничего»!", show_alert=True)
            return S_SKILLS
        await q.message.delete()
        await ctx.bot.send_message(
            chat_id=q.message.chat_id,
            text="🏷 Какой формат работы тебе ближе?",
            reply_markup=work_format_keyboard(),
        )
        return S_WORK

    opt = q.data.replace("skl_", "")
    if opt in skills:
        skills.remove(opt)
    else:
        skills.append(opt)
    db_update(uid, skills=skills)
    await q.edit_message_reply_markup(reply_markup=skills_keyboard(skills))
    return S_SKILLS


async def step_work(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    wf = WORK_FMT_MAP.get(q.data, "Не важно")
    db_update(uid, work_format=wf, languages=[])
    await q.edit_message_text(
        "🌐 Какие языки можешь использовать на работе?\n(можно несколько)",
        reply_markup=lang_keyboard([]),
    )
    return S_LANG


async def step_lang(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    profile = db_get(uid)
    langs = list(profile.get("languages") or [])

    if q.data == "lng_done":
        if not langs:
            await q.answer("Выбери хотя бы один вариант!", show_alert=True)
            return S_LANG
        await q.edit_message_text(
            "📚 Какие курсы, школы или сертификаты у тебя уже есть?\n"
            "Напиши одним сообщением или «нет»."
        )
        return S_COURSES

    label = LANG_LABEL.get(q.data)
    if not label:
        return S_LANG
    if label in langs:
        langs.remove(label)
    else:
        langs.append(label)
    db_update(uid, languages=langs)
    await q.edit_message_reply_markup(reply_markup=lang_keyboard(langs))
    return S_LANG


async def step_courses(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    text = (update.message.text or "").strip()
    if len(text) > 500:
        await update.message.reply_text("Слишком длинно — максимум 500 символов.")
        return S_COURSES

    uid = update.effective_user.id
    db_update(uid, courses_done=text)

    thinking_id = await send_thinking(update.effective_chat.id, ctx.bot)
    profile = db_get(uid)
    roles = match_roles(profile)
    db_update(uid, matched_roles=roles)

    ai_text = await ai_recommend(profile, roles)
    card = role_card(roles[0]) if roles else "Профессии не найдены"
    fit = career_fit_card(profile, roles[0]) if roles else ""

    parts = ["✨ *Твой профиль готов!*\n", ai_text, "", card]
    if fit:
        parts.extend(["", fit])

    await delete_message_safe(update.effective_chat.id, ctx.bot, thinking_id)
    await send_sticker_safe(update.effective_chat.id, ctx.bot, STICKER_PROFILE)
    await update.message.reply_text(
        "\n".join(parts),
        reply_markup=main_menu_keyboard(),
        parse_mode="Markdown",
    )
    return ConversationHandler.END


async def cmd_city(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🏙 *Выбери город для поиска вакансий*",
        reply_markup=city_keyboard(),
        parse_mode="Markdown"
    )


async def city_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id

    if q.data == "city_other":
        await q.edit_message_text(
            "✏️ Напиши название города (например: Челябинск, Владивосток, Сочи)\n"
            "Или 'Вся Россия' для поиска по всей стране."
        )
        ctx.user_data["awaiting_city"] = True
        return

    city = q.data.replace("city_", "", 1)
    if city == "Вся Россия":
        db_update(uid, city=city, city_area_id=None)
    else:
        aid = CITIES.get(city)
        db_update(uid, city=city, city_area_id=aid)
    await q.edit_message_text(f"✅ Город изменён на *{city}*", parse_mode="Markdown")
    await show_vacancies_for_user(q.message.chat_id, ctx, uid, q.from_user.id)


async def handle_city_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.user_data.get("awaiting_city"):
        return

    ctx.user_data["awaiting_city"] = False
    city_raw = update.message.text.strip()
    if len(city_raw) > 80:
        await update.message.reply_text("Название города слишком длинное!")
        return

    uid = update.effective_user.id
    aid, resolved = await hh_resolve_area(city_raw)
    if resolved == "Вся Россия" or city_raw.lower() in ("вся россия", "россия"):
        db_update(uid, city="Вся Россия", city_area_id=None)
        disp = "Вся Россия"
    elif aid is not None:
        db_update(uid, city=resolved, city_area_id=aid)
        disp = resolved
    else:
        db_update(uid, city=city_raw, city_area_id=None)
        disp = city_raw

    await update.message.reply_text(f"✅ Город поиска: *{disp}*", parse_mode="Markdown")
    await show_vacancies_for_user(update.effective_chat.id, ctx, uid, update.effective_user.id)


async def show_vacancies_for_user(chat_id, ctx, uid: int, user_id: int):
    profile = db_get(uid)
    roles = profile.get("matched_roles", [])
    city = profile.get("city", "Вся Россия")

    thinking_id = await send_thinking(chat_id, ctx.bot)
    text = await fetch_vacancies(profile, roles, city, uid=uid)
    await delete_message_safe(chat_id, ctx.bot, thinking_id)

    if "не найдены" not in text and "❌" not in text:
        await send_sticker_safe(chat_id, ctx.bot, STICKER_VACANCIES)

    await ctx.bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=vacancies_keyboard(),
        disable_web_page_preview=True,
        parse_mode="Markdown"
    )


async def btn_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id

    if q.data == "back_main":
        profile = db_get(uid)
        if not profile.get("age"):
            await q.edit_message_text("Сначала пройди диагностику: /start")
            return
        roles = profile.get("matched_roles", [])
        card = role_card(roles[0]) if roles else "Профессии не найдены"
        fit = career_fit_card(profile, roles[0]) if roles else ""
        parts = ["✨ *Твой профиль*\n", card]
        if fit:
            parts.extend(["", fit])
        try:
            await q.edit_message_text(
                "\n".join(parts),
                reply_markup=main_menu_keyboard(),
                parse_mode="Markdown",
            )
        except Exception:
            await ctx.bot.send_message(
                chat_id=q.message.chat_id,
                text="\n".join(parts),
                reply_markup=main_menu_keyboard(),
                parse_mode="Markdown",
            )
        return

    if q.data == "restart":
        db_clear(uid)
        await q.edit_message_text("🔄 Начнём заново! Введи /start")
        return

    profile = db_get(uid)
    roles = profile.get("matched_roles", [])

    if q.data == "show_career":
        if not roles:
            await q.edit_message_text("Сначала пройди диагностику: /start")
            return
        await q.message.delete()
        thinking_id = await send_thinking(q.message.chat_id, ctx.bot)
        plan = await ai_plan(profile, roles[0])
        d = MATRIX.get(roles[0], {})
        courses_lines = "\n".join(f"• {c}" for c in d.get("courses", [])[:5]) or "• Онлайн-курсы по выбранному направлению"
        done = profile.get("courses_done") or "—"
        if len(done) > 280:
            done = done[:277] + "…"
        text = (
            f"📌 *{roles[0]}*\n\n"
            f"📈 *Трек роста:*\n{d.get('path', 'Не указан')}\n\n"
            f"📚 *Что освоить (навыки):*\n"
            + "\n".join(f"• {s}" for s in d.get("grow", [])[:4])
            + f"\n\n🎓 *Где учиться — идеи:*\n{courses_lines}\n\n"
            f"📜 *Твоё обучение и сертификаты:*\n{done}\n\n"
            f"🎯 *План на 3 месяца:*\n{plan}"
        )
        await delete_message_safe(q.message.chat_id, ctx.bot, thinking_id)
        await send_sticker_safe(q.message.chat_id, ctx.bot, STICKER_CAREER)
        await ctx.bot.send_message(
            chat_id=q.message.chat_id,
            text=text,
            parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )

    elif q.data == "show_fit":
        if not roles:
            await q.edit_message_text("Сначала пройди диагностику: /start")
            return
        await ctx.bot.send_message(
            chat_id=q.message.chat_id,
            text=career_fit_card(profile, roles[0]),
            parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )

    elif q.data == "show_profile":
        if not profile.get("age"):
            await q.edit_message_text("Сначала пройди диагностику: /start")
            return
        await ctx.bot.send_message(
            chat_id=q.message.chat_id,
            text=format_profile_export(profile),
            parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )

    elif q.data == "show_vac":
        city = profile.get("city", "Вся Россия")
        await q.edit_message_text(f"🔍 Ищу вакансии в *{city}*...", parse_mode="Markdown")
        text = await fetch_vacancies(profile, roles, city, uid=uid)
        if "не найдены" not in text and "❌" not in text:
            await send_sticker_safe(q.message.chat_id, ctx.bot, STICKER_VACANCIES)
        await q.edit_message_text(
            text,
            reply_markup=vacancies_keyboard(),
            disable_web_page_preview=True,
            parse_mode="Markdown"
        )

    elif q.data == "change_city":
        await q.edit_message_text("🏙 Выбери город:", reply_markup=city_keyboard())


async def cmd_profile(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    profile = db_get(update.effective_user.id)
    if not profile.get("age"):
        await update.message.reply_text("Сначала пройди анкету: /start")
        return
    await update.message.reply_text(
        format_profile_export(profile),
        parse_mode="Markdown",
        reply_markup=back_keyboard(),
    )


async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    db_clear(update.effective_user.id)
    await update.message.reply_text("❌ Диалог отменён. Начни заново: /start")
    return ConversationHandler.END


def main():
    db_init()

    log.info("=" * 50)
    log.info("Загрузка AI модели...")
    local_model.load_model()
    log.info("Модель загружена!")
    log.info("=" * 50)

    app = ApplicationBuilder().token(BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[CommandHandler("start", cmd_start)],
        states={
            S_AGE:       [MessageHandler(filters.TEXT & ~filters.COMMAND, step_age)],
            S_EDU:       [CallbackQueryHandler(step_edu, pattern="^edu_")],
            S_INTERESTS: [CallbackQueryHandler(step_interests, pattern="^int_")],
            S_SKILLS:    [CallbackQueryHandler(step_skills, pattern="^skl_")],
            S_WORK:      [CallbackQueryHandler(step_work, pattern="^wr_(remote|office|hybrid|any)$")],
            S_LANG:      [CallbackQueryHandler(step_lang, pattern="^(lng_ru|lng_en|lng_multi|lng_done)$")],
            S_COURSES:   [MessageHandler(filters.TEXT & ~filters.COMMAND, step_courses)],
        },
        fallbacks=[CommandHandler("cancel", cmd_cancel)],
    )

    app.add_handler(conv)
    app.add_handler(CommandHandler("profile", cmd_profile))
    app.add_handler(CommandHandler("city", cmd_city))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(
        CallbackQueryHandler(
            btn_handler,
            pattern="^(restart|back_main|show_career|show_vac|change_city|show_fit|show_profile)$",
        )
    )
    app.add_handler(CallbackQueryHandler(city_handler, pattern="^city_"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_city_text))

    log.info("🤖 Бот запущен! Нажми Ctrl+C для остановки.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()