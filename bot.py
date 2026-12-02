#!/usr/bin/env python3
"""
Arni - Telegram Workout Bot
Smart progressive overload engine.
"""

import os
import sqlite3
import logging
import csv
import io
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Tuple
from collections import defaultdict

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton, InputFile,
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ConversationHandler, ContextTypes, filters,
)

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("Set BOT_TOKEN environment variable")

DB_PATH = "workout.db"

DEFAULT_PROGRAM = {
    "Вторник": ["Жим лежа", "Разводка", "Брусья", "Бицепс", "Гантели жим"],
    "Четверг": ["Становая тяга", "Тяга к поясу", "Подтягивание за голову",
                "Жим штанги перед собой вверх", "Жим на блоке", "Махи в стороны"],
    "Пятница": ["Узкий хват", "Присед", "Французский жим", "Верхняя грудь"],
}

EXERCISE_META = {
    "Жим лежа": {"type": "compound", "priority": 1},
    "Разводка": {"type": "isolation", "priority": 3},
    "Брусья": {"type": "compound", "priority": 2},
    "Бицепс": {"type": "isolation", "priority": 3},
    "Гантели жим": {"type": "compound", "priority": 2},
    "Становая тяга": {"type": "compound", "priority": 1},
    "Тяга к поясу": {"type": "compound", "priority": 1},
    "Подтягивание за голову": {"type": "compound", "priority": 2},
    "Жим штанги перед собой вверх": {"type": "compound", "priority": 1},
    "Жим на блоке": {"type": "isolation", "priority": 3},
    "Махи в стороны": {"type": "isolation", "priority": 3},
    "Узкий хват": {"type": "compound", "priority": 2},
    "Присед": {"type": "compound", "priority": 1},
    "Французский жим": {"type": "isolation", "priority": 3},
    "Верхняя грудь": {"type": "compound", "priority": 2},
}

(LOG_DAY, LOG_EXERCISE, LOG_WEIGHT, LOG_REPS, LOG_RPE, LOG_TYPE, LOG_NOTES, LOG_CONFIRM) = range(8)

logging.basicConfig(format="%(asctime)s - %(levelname)s - %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

def db():
    return sqlite3.connect(DB_PATH)

def init_db():
    conn = db()
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS sets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            exercise TEXT NOT NULL,
            weight REAL,
            reps INTEGER,
            rpe REAL,
            is_dropset INTEGER DEFAULT 0,
            is_failure INTEGER DEFAULT 0,
            notes TEXT DEFAULT '',
            date TEXT NOT NULL,
            session_id TEXT
        );
        CREATE TABLE IF NOT EXISTS program (
            user_id INTEGER NOT NULL,
            day_name TEXT NOT NULL,
            exercise TEXT NOT NULL,
            position INTEGER DEFAULT 0,
            PRIMARY KEY (user_id, day_name, exercise)
        );
        CREATE TABLE IF NOT EXISTS settings (
            user_id INTEGER PRIMARY KEY,
            week_type TEXT DEFAULT 'heavy',
            plateau_threshold INTEGER DEFAULT 2,
            preferred_reps_min INTEGER DEFAULT 6,
            preferred_reps_max INTEGER DEFAULT 12,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS bodyweight (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            weight REAL NOT NULL,
            date TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS prs (
            user_id INTEGER NOT NULL,
            exercise TEXT NOT NULL,
            weight REAL,
            reps INTEGER,
            estimated_1rm REAL,
            date TEXT,
            PRIMARY KEY (user_id, exercise)
        );
    """)
    conn.commit()
    conn.close()

def ensure_user(uid: int):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT 1 FROM settings WHERE user_id=?", (uid,))
    if not c.fetchone():
        c.execute("INSERT INTO settings (user_id, created_at) VALUES (?,?)", (uid, datetime.now().isoformat()))
        for day, exs in DEFAULT_PROGRAM.items():
            for i, ex in enumerate(exs):
                c.execute("INSERT OR IGNORE INTO program VALUES (?,?,?,?)", (uid, day, ex, i))
        conn.commit()
    conn.close()

def get_settings(uid: int) -> dict:
    ensure_user(uid)
    conn = db()
    c = conn.cursor()
    c.execute("SELECT * FROM settings WHERE user_id=?", (uid,))
    row = c.fetchone()
    cols = [d[0] for d in c.description]
    conn.close()
    return dict(zip(cols, row)) if row else {}

def set_setting(uid: int, key: str, value):
    conn = db()
    c = conn.cursor()
    c.execute(f"UPDATE settings SET {key}=? WHERE user_id=?", (value, uid))
    conn.commit()
    conn.close()

def get_program(uid: int) -> Dict[str, List[str]]:
    ensure_user(uid)
    conn = db()
    c = conn.cursor()
    c.execute("SELECT day_name, exercise FROM program WHERE user_id=? ORDER BY day_name, position", (uid,))
    rows = c.fetchall()
    conn.close()
    prog = defaultdict(list)
    for d, e in rows:
        prog[d].append(e)
    return dict(prog)

def add_to_program(uid: int, day: str, exercise: str):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT MAX(position) FROM program WHERE user_id=? AND day_name=?", (uid, day))
    pos = (c.fetchone()[0] or 0) + 1
    c.execute("INSERT OR IGNORE INTO program VALUES (?,?,?,?)", (uid, day, exercise, pos))
    conn.commit()
    conn.close()

def remove_from_program(uid: int, day: str, exercise: str):
    conn = db()
    c = conn.cursor()
    c.execute("DELETE FROM program WHERE user_id=? AND day_name=? AND exercise=?", (uid, day, exercise))
    conn.commit()
    conn.close()

def save_set(uid: int, exercise: str, weight: float, reps: int,
             rpe: Optional[float] = None, is_dropset: bool = False,
             is_failure: bool = False, notes: str = ""):
    conn = db()
    c = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute("""INSERT INTO sets (user_id, exercise, weight, reps, rpe, is_dropset, is_failure, notes, date)
               VALUES (?,?,?,?,?,?,?,?,?)""",
              (uid, exercise, weight, reps, rpe, int(is_dropset), int(is_failure), notes, now))
    conn.commit()
    conn.close()
    update_pr(uid, exercise, weight, reps)

def get_history(uid: int, exercise: str, limit: int = 20) -> List[dict]:
    conn = db()
    c = conn.cursor()
    c.execute("""SELECT weight, reps, rpe, is_dropset, is_failure, notes, date
                 FROM sets WHERE user_id=? AND exercise=? ORDER BY date DESC LIMIT ?""",
              (uid, exercise, limit))
    rows = c.fetchall()
    conn.close()
    return [{"weight": r[0], "reps": r[1], "rpe": r[2], "is_dropset": bool(r[3]),
             "is_failure": bool(r[4]), "notes": r[5], "date": r[6]} for r in rows]

def estimate_1rm(w: float, r: int) -> float:
    if r <= 1:
        return round(w, 1)
    return round(w * (1 + r / 30.0), 1)

def update_pr(uid: int, exercise: str, weight: float, reps: int):
    e1rm = estimate_1rm(weight, reps)
    conn = db()
    c = conn.cursor()
    c.execute("SELECT estimated_1rm FROM prs WHERE user_id=? AND exercise=?", (uid, exercise))
    row = c.fetchone()
    now = datetime.now().strftime("%Y-%m-%d")
    if not row or e1rm > (row[0] or 0):
        c.execute("""INSERT INTO prs VALUES (?,?,?,?,?,?)
                     ON CONFLICT(user_id, exercise) DO UPDATE SET
                     weight=excluded.weight, reps=excluded.reps,
                     estimated_1rm=excluded.estimated_1rm, date=excluded.date""",
                  (uid, exercise, weight, reps, e1rm, now))
        conn.commit()
    conn.close()

def get_prs(uid: int) -> List[dict]:
    conn = db()
    c = conn.cursor()
    c.execute("SELECT exercise, weight, reps, estimated_1rm, date FROM prs WHERE user_id=? ORDER BY estimated_1rm DESC", (uid,))
    rows = c.fetchall()
    conn.close()
    return [{"exercise": r[0], "weight": r[1], "reps": r[2], "e1rm": r[3], "date": r[4]} for r in rows]

def add_bw(uid: int, weight: float):
    conn = db()
    c = conn.cursor()
    c.execute("INSERT INTO bodyweight (user_id, weight, date) VALUES (?,?,?)",
              (uid, weight, datetime.now().strftime("%Y-%m-%d %H:%M")))
    conn.commit()
    conn.close()

def get_bw_history(uid: int, limit: int = 10):
    conn = db()
    c = conn.cursor()
    c.execute("SELECT weight, date FROM bodyweight WHERE user_id=? ORDER BY date DESC LIMIT ?", (uid, limit))
    rows = c.fetchall()
    conn.close()
    return rows

def weekly_volume(uid: int, weeks: int = 6) -> dict:
    conn = db()
    c = conn.cursor()
    since = (datetime.now() - timedelta(weeks=weeks)).strftime("%Y-%m-%d")
    c.execute("SELECT date, weight, reps FROM sets WHERE user_id=? AND date>=? AND weight IS NOT NULL", (uid, since))
    rows = c.fetchall()
    conn.close()
    res = defaultdict(lambda: {"tonnage": 0.0, "sets": 0})
    for d, w, r in rows:
        try:
            week = datetime.strptime(d[:10], "%Y-%m-%d").strftime("%Y-W%W")
            res[week]["tonnage"] += (w or 0) * (r or 0)
            res[week]["sets"] += 1
        except Exception:
            pass
    return dict(res)

def export_csv(uid: int) -> str:
    conn = db()
    c = conn.cursor()
    c.execute("SELECT exercise, weight, reps, rpe, is_dropset, is_failure, notes, date FROM sets WHERE user_id=? ORDER BY date", (uid,))
    rows = c.fetchall()
    conn.close()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["exercise", "weight", "reps", "rpe", "dropset", "failure", "notes", "date"])
    w.writerows(rows)
    return out.getvalue()

def round_w(w: Optional[float]) -> Optional[float]:
    if w is None:
        return None
    return round(w * 2) / 2

def calculate_plates(weight: float, bar: float = 20.0) -> str:
    if weight is None or weight <= bar:
        return "Только гриф"
    side = (weight - bar) / 2
    plates = [25, 20, 15, 10, 5, 2.5, 1.25]
    parts = []
    rem = side
    for p in plates:
        n = int(rem // p)
        if n:
            parts.append(f"{n}x{p}")
            rem = round(rem - n * p, 2)
    if rem > 0.1:
        parts.append(f"+{rem}")
    return " + ".join(parts) if parts else "Гриф"

def get_warmup(work_weight: float) -> List[str]:
    if not work_weight or work_weight < 30:
        return ["1-2 лёгких подхода по 12-15"]
    return [
        f"1x10 @ {round_w(work_weight * 0.40)} кг",
        f"1x6  @ {round_w(work_weight * 0.60)} кг",
        f"1x3  @ {round_w(work_weight * 0.80)} кг",
        f"Рабочие @ {work_weight} кг",
    ]

def smart_prescription(uid: int, exercise: str) -> dict:
    history = get_history(uid, exercise, 18)
    settings = get_settings(uid)
    meta = EXERCISE_META.get(exercise, {"type": "compound", "priority": 2})
    reps_min = settings.get("preferred_reps_min", 6)
    reps_max = settings.get("preferred_reps_max", 12)
    week = settings.get("week_type", "heavy")
    plat_th = settings.get("plateau_threshold", 2)
    is_compound = meta.get("type") == "compound"
    base_sets = 4 if is_compound and meta.get("priority") == 1 else 3

    if not history:
        return {
            "status": "new", "title": "Старт",
            "weight": None, "sets": base_sets, "reps": f"{reps_min}-{reps_max}",
            "rpe": "7-8", "technique": "Обычные подходы",
            "detail": "Подбери вес на 3 подхода с запасом 2-3 повторения.",
            "reason": "Первая запись — калибровка.",
            "warmup": [], "plates": "—", "e1rm": None, "plateau": 0,
            "history": [], "week": week,
        }

    last = history[0]
    lw = last.get("weight") or 0.0
    lr = last.get("reps") or 0
    lrpe = last.get("rpe")
    plateau = 1
    for h in history[1:]:
        if abs((h.get("weight") or 0) - lw) < 0.6 and h.get("reps") == lr:
            plateau += 1
        else:
            break
    is_plat = plateau >= plat_th
    e1rm = estimate_1rm(lw, lr)

    def pack(status, title, weight, sets, reps, rpe, technique, detail, reason):
        return {
            "status": status, "title": title, "weight": weight, "sets": sets,
            "reps": reps, "rpe": rpe, "technique": technique, "detail": detail,
            "reason": reason, "warmup": get_warmup(weight) if weight else [],
            "plates": calculate_plates(weight) if weight else "—",
            "e1rm": e1rm, "plateau": plateau, "history": history[:6],
            "week": week, "last": last,
        }

    if week == "light":
        return pack("deload", "Лёгкая неделя", round_w(lw * 0.78), 3, "8-10", "6-7",
                    "Обычные подходы", "Вес -22%. Не до отказа.", "Делиод для восстановления.")
    if is_plat:
        s = plateau % 4
        if s == 1:
            return pack("plateau", f"Плато x{plateau} → +вес", round_w(lw + (2.5 if lw >= 40 else 1.25)),
                        base_sets, f"{max(reps_min, lr-3)}-{max(reps_min+1, lr-1)}", "8-9",
                        "Обычные подходы", "Поднимаем вес.", "Новый стимул.")
        if s == 2:
            return pack("plateau", f"Плато x{plateau} → Дроп-сет", round_w(lw), base_sets,
                        f"{lr}-{lr+1}", "9", "Дроп-сет",
                        "2-3 обычных. На последнем -20-25% и ещё 6-10.", "Метаболический стресс.")
        if s == 3:
            return pack("plateau", f"Плато x{plateau} → Rest-pause", round_w(lw), base_sets,
                        str(lr), "9+", "Rest-pause",
                        "До почти отказа → 15-20 сек → ещё 3-5.", "Больше качественных повторений.")
        return pack("plateau", f"Плато x{plateau} → +объём", round_w(lw), base_sets + 1,
                    f"{lr}-{lr+1}", "8-8.5", "Обычные подходы", "+1 подход.", "Объём для гипертрофии.")

    if lrpe is not None and lrpe >= 9.5:
        return pack("protect", "Защита от перегруза", round_w(lw), base_sets,
                    f"{max(reps_min, lr-1)}-{lr}", "7.5-8", "Обычные подходы",
                    "Прошлый RPE был высоким. Работаем с запасом.", "Защита прогресса.")
    if lr >= reps_max or (lrpe is not None and lrpe <= 7.0 and lr >= (reps_min + reps_max) // 2):
        return pack("progress", "Повышение веса", round_w(lw + (2.5 if lw >= 40 else 1.25)),
                    base_sets, f"{reps_min}-{min(reps_max-1, reps_min+3)}", "7-8",
                    "Обычные подходы", f"Сделал {lr} повт. Повышаем вес.", "Линейная прогрессия.")
    return pack("progress", "Добавление повторений", round_w(lw), base_sets,
                f"{min(reps_max, lr+1)}-{min(reps_max, lr+2)}", "8-8.5", "Обычные подходы",
                f"Цель: +1-2 к {lw}x{lr}.", "Double progression.")

def format_prescription(p: dict, exercise: str) -> str:
    lines = [f"◈  *{exercise.upper()}*", "────────────────────", p["title"], ""]
    if p["weight"]:
        lines.append(f"Вес            *{p['weight']} кг*")
        lines.append(f"Блины          {p['plates']}")
    else:
        lines.append("Вес            подбери")
    lines += [
        f"Схема          *{p['sets']} × {p['reps']}*",
        f"Целевой RPE    *{p['rpe']}*",
        f"Техника        {p['technique']}", "", p["detail"], "", f"_{p['reason']}_",
    ]
    if p.get("warmup"):
        lines.append("")
        lines.append("Разминка:")
        for w in p["warmup"]:
            lines.append(f"  › {w}")
    if p.get("last"):
        last = p["last"]
        drop = " · дроп" if last.get("is_dropset") else ""
        rpe = f" · RPE {last['rpe']}" if last.get("rpe") else ""
        lines += ["", "────────────────────", f"Последний: {last['weight']} × {last['reps']}{drop}{rpe}"]
        if p.get("e1rm"):
            lines.append(f"Оценка 1ПМ: *{p['e1rm']} кг*")
        if p.get("plateau", 0) > 1:
            lines.append(f"Плато: {p['plateau']} сессии")
    if p.get("history"):
        lines.append("")
        lines.append("История:")
        for h in p["history"][:4]:
            mark = "▾" if h.get("is_dropset") else "›"
            lines.append(f"  {mark} {h['weight']}×{h['reps']}  ·  {h['date'][:10]}")
    return "\n".join(lines)

def main_kb():
    return ReplyKeyboardMarkup([
        [KeyboardButton("▸ Записать подход"), KeyboardButton("▸ План")],
        [KeyboardButton("▸ Программа"), KeyboardButton("▸ Статистика")],
        [KeyboardButton("▸ Рекорды"), KeyboardButton("▸ Вес тела")],
        [KeyboardButton("▸ Настройки"), KeyboardButton("▸ Помощь")],
    ], resize_keyboard=True)

def days_kb(prefix="day"):
    buttons = [[InlineKeyboardButton(d, callback_data=f"{prefix}_{d}")] for d in DEFAULT_PROGRAM]
    buttons.append([InlineKeyboardButton("« Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(buttons)

def exercises_kb(uid: int, day: str, prefix="ex"):
    prog = get_program(uid)
    buttons = [[InlineKeyboardButton(ex, callback_data=f"{prefix}_{day}|{ex}")] for ex in prog.get(day, [])]
    buttons.append([InlineKeyboardButton("« Назад", callback_data=f"backdays_{prefix}")])
    return InlineKeyboardMarkup(buttons)

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    init_db()
    ensure_user(uid)
    name = update.effective_user.first_name or "атлет"
    text = (
        f"◈  *PERFORMANCE SYSTEM*\n"
        f"────────────────────\n"
        f"Добро пожаловать, *{name}*\n\n"
        f"▸ Автоматический расчёт рабочих весов\n"
        f"▸ Умное пробитие плато\n"
        f"▸ Контроль RPE и объёма\n"
        f"▸ Полная аналитика и рекорды\n\n"
        f"Система готова к работе."
    )
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=main_kb())

async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "*Возможности*\n\n"
        "▸ Записать — логирование с умным планом\n"
        "▸ План — готовый план на упражнение\n"
        "▸ Программа — просмотр и редактирование\n"
        "▸ Статистика — тоннаж и история\n"
        "▸ Рекорды — лучшие результаты + 1ПМ\n"
        "▸ Вес тела — динамика\n"
        "▸ Настройки — тип недели, плато, повторения"
    )
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=main_kb())

async def show_program(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    prog = get_program(uid)
    text = "*Программа:*\n\n"
    for day, exs in prog.items():
        text += f"*{day}:*\n"
        for i, ex in enumerate(exs, 1):
            text += f"  {i}. {ex}\n"
        text += "\n"
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Добавить", callback_data="prog_add")],
        [InlineKeyboardButton("➖ Удалить", callback_data="prog_del")],
        [InlineKeyboardButton("🔄 Сбросить", callback_data="prog_reset")],
    ])
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)

async def program_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = update.effective_user.id
    data = q.data
    if data == "prog_add":
        await q.edit_message_text("Куда добавить?", reply_markup=days_kb("addday"))
    elif data == "prog_del":
        await q.edit_message_text("Откуда удалить?", reply_markup=days_kb("delday"))
    elif data == "prog_reset":
        conn = db()
        c = conn.cursor()
        c.execute("DELETE FROM program WHERE user_id=?", (uid,))
        for day, exs in DEFAULT_PROGRAM.items():
            for i, ex in enumerate(exs):
                c.execute("INSERT INTO program VALUES (?,?,?,?)", (uid, day, ex, i))
        conn.commit()
        conn.close()
        await q.edit_message_text("✅ Программа сброшена.")
    elif data.startswith("addday_"):
        day = data.replace("addday_", "")
        context.user_data["edit_day"] = day
        context.user_data["await"] = "new_exercise"
        await q.edit_message_text(f"День *{day}*.\nВведи название:", parse_mode="Markdown")
    elif data.startswith("delday_"):
        day = data.replace("delday_", "")
        prog = get_program(uid)
        exs = prog.get(day, [])
        if not exs:
            await q.edit_message_text("Пусто.")
            return
        buttons = [[InlineKeyboardButton(f"🗑 {ex}", callback_data=f"dodel_{day}|{ex}")] for ex in exs]
        buttons.append([InlineKeyboardButton("« Отмена", callback_data="cancel")])
        await q.edit_message_text(f"Удалить из *{day}*:", parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(buttons))
    elif data.startswith("dodel_"):
        day, ex = data.replace("dodel_", "").split("|", 1)
        remove_from_program(uid, day, ex)
        await q.edit_message_text(f"✅ «{ex}» удалено.")

async def log_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("Выбери день:", reply_markup=days_kb("logday"))
    return LOG_DAY

async def log_day(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if q.data == "cancel":
        await q.edit_message_text("Отменено.")
        return ConversationHandler.END
    day = q.data.replace("logday_", "")
    context.user_data["day"] = day
    await q.edit_message_text(f"День: *{day}*\nВыбери упражнение:", parse_mode="Markdown",
                              reply_markup=exercises_kb(update.effective_user.id, day, "logex"))
    return LOG_EXERCISE

async def log_exercise(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if q.data.startswith("backdays_"):
        await q.edit_message_text("Выбери день:", reply_markup=days_kb("logday"))
        return LOG_DAY
    _, payload = q.data.split("_", 1)
    day, exercise = payload.split("|", 1)
    context.user_data["exercise"] = exercise
    uid = update.effective_user.id
    p = smart_prescription(uid, exercise)
    context.user_data["recommended_weight"] = p.get("weight")
    text = format_prescription(p, exercise)
    text += "\n\n⬇️ Введи *вес* (кг)"
    if p.get("weight"):
        text += f"\nРекомендуется *{p['weight']}*"
    await q.edit_message_text(text, parse_mode="Markdown")
    return LOG_WEIGHT

async def log_weight(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        w = float(update.message.text.replace(",", "."))
        if not (0 < w <= 600):
            raise ValueError
        context.user_data["weight"] = w
    except ValueError:
        await update.message.reply_text("Введи вес (например 80 или 82.5):")
        return LOG_WEIGHT
    await update.message.reply_text(f"Блины: {calculate_plates(w)}\n\nВведи *повторения*:")
    return LOG_REPS

async def log_reps(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        r = int(update.message.text)
        if not (1 <= r <= 100):
            raise ValueError
        context.user_data["reps"] = r
    except ValueError:
        await update.message.reply_text("Число 1–100:")
        return LOG_REPS
    await update.message.reply_text("RPE (1–10) или «-»:")
    return LOG_RPE

async def log_rpe(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = update.message.text.strip()
    if t in ("-", "—", "нет", "пропустить"):
        context.user_data["rpe"] = None
    else:
        try:
            rpe = float(t.replace(",", "."))
            if not (1 <= rpe <= 10):
                raise ValueError
            context.user_data["rpe"] = rpe
        except ValueError:
            await update.message.reply_text("RPE 1–10 или «-»:")
            return LOG_RPE
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("Обычный", callback_data="stype_normal"),
         InlineKeyboardButton("Дроп-сет", callback_data="stype_drop")],
        [InlineKeyboardButton("До отказа", callback_data="stype_fail"),
         InlineKeyboardButton("Дроп + отказ", callback_data="stype_both")],
    ])
    await update.message.reply_text("Тип подхода:", reply_markup=kb)
    return LOG_TYPE

async def log_type(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    d = q.data
    context.user_data["is_dropset"] = "drop" in d or "both" in d
    context.user_data["is_failure"] = "fail" in d or "both" in d
    await q.edit_message_text("Заметка? (или «-»):")
    return LOG_NOTES

async def log_notes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = update.message.text.strip()
    context.user_data["notes"] = "" if t in ("-", "—") else t
    uid = update.effective_user.id
    save_set(uid, context.user_data["exercise"], context.user_data["weight"],
             context.user_data["reps"], context.user_data.get("rpe"),
             context.user_data.get("is_dropset", False),
             context.user_data.get("is_failure", False),
             context.user_data.get("notes", ""))
    p = smart_prescription(uid, context.user_data["exercise"])
    e1rm = estimate_1rm(context.user_data["weight"], context.user_data["reps"])
    flags = []
    if context.user_data.get("is_dropset"):
        flags.append("дроп")
    if context.user_data.get("is_failure"):
        flags.append("отказ")
    flag_s = f" ({', '.join(flags)})" if flags else ""
    text = (
        f"✅ Записано: *{context.user_data['exercise']}*\n"
        f"{context.user_data['weight']} кг × {context.user_data['reps']}{flag_s}\n"
        f"1ПМ: *{e1rm} кг*\n\n"
        f"{format_prescription(p, context.user_data['exercise'])}"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Ещё этот же", callback_data="more_same")],
        [InlineKeyboardButton("Другое упражнение", callback_data="more_other")],
        [InlineKeyboardButton("Готово", callback_data="log_done")],
    ])
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)
    return LOG_CONFIRM

async def log_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if q.data == "log_done":
        await q.edit_message_text("Отличная работа! 💪")
        return ConversationHandler.END
    if q.data == "more_same":
        await q.edit_message_text(f"Ещё «{context.user_data.get('exercise')}».\nВведи вес:")
        return LOG_WEIGHT
    if q.data == "more_other":
        day = context.user_data.get("day")
        await q.edit_message_text(f"День: *{day}*\nУпражнение:", parse_mode="Markdown",
                                  reply_markup=exercises_kb(update.effective_user.id, day, "logex"))
        return LOG_EXERCISE
    return ConversationHandler.END

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text("Отменено.")
    else:
        await update.message.reply_text("Отменено.", reply_markup=main_kb())
    return ConversationHandler.END

async def plan_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    prog = get_program(uid)
    buttons = []
    for day, exs in prog.items():
        for ex in exs:
            buttons.append([InlineKeyboardButton(ex, callback_data=f"plan_{ex}")])
    buttons.append([InlineKeyboardButton("« Назад", callback_data="cancel")])
    await update.message.reply_text("Выбери упражнение:", reply_markup=InlineKeyboardMarkup(buttons))

async def plan_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if q.data == "cancel":
        await q.edit_message_text("Закрыто.")
        return
    exercise = q.data.replace("plan_", "")
    p = smart_prescription(update.effective_user.id, exercise)
    await q.edit_message_text(format_prescription(p, exercise), parse_mode="Markdown")

async def stats_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    vol = weekly_volume(uid, 6)
    prs = get_prs(uid)
    text = "*Статистика*\n\n"
    if vol:
        text += "*Тоннаж:*\n"
        for week, d in sorted(vol.items(), reverse=True)[:5]:
            text += f"• {week}: {int(d['tonnage'])} кг · {d['sets']} подх.\n"
        text += "\n"
    text += f"Рекордов: {len(prs)}"
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📥 CSV", callback_data="export_csv")],
        [InlineKeyboardButton("📅 История", callback_data="hist_start")],
    ])
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)

async def stats_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = update.effective_user.id
    data = q.data
    if data == "export_csv":
        csv_data = export_csv(uid)
        if csv_data.count("\n") < 2:
            await q.edit_message_text("История пуста.")
            return
        bio = io.BytesIO(csv_data.encode("utf-8"))
        bio.name = f"history_{datetime.now().strftime('%Y%m%d')}.csv"
        await q.message.reply_document(document=InputFile(bio), caption="История")
        await q.edit_message_text("Файл отправлен ↑")
    elif data == "hist_start":
        await q.edit_message_text("День:", reply_markup=days_kb("histday"))
    elif data.startswith("histday_"):
        day = data.replace("histday_", "")
        await q.edit_message_text(f"*{day}*", parse_mode="Markdown",
                                  reply_markup=exercises_kb(uid, day, "histex"))
    elif data.startswith("histex_"):
        _, payload = data.split("_", 1)
        _, exercise = payload.split("|", 1)
        hist = get_history(uid, exercise, 12)
        if not hist:
            text = f"По «{exercise}» пусто."
        else:
            text = f"*{exercise}*\n\n"
            for h in hist:
                flags = []
                if h["is_dropset"]:
                    flags.append("дроп")
                if h["is_failure"]:
                    flags.append("отказ")
                fs = f" [{','.join(flags)}]" if flags else ""
                rpe = f" RPE{h['rpe']}" if h["rpe"] else ""
                text += f"• {h['weight']}×{h['reps']}{fs}{rpe} — {h['date'][:16]}\n"
        await q.edit_message_text(text, parse_mode="Markdown")

async def show_prs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    prs = get_prs(update.effective_user.id)
    if not prs:
        await update.message.reply_text("Рекордов пока нет.", reply_markup=main_kb())
        return
    text = "*Рекорды:*\n\n"
    for i, p in enumerate(prs[:15], 1):
        text += f"{i}. *{p['exercise']}* — {p['weight']}×{p['reps']} ≈ *{p['e1rm']} кг*\n"
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=main_kb())

async def bw_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    hist = get_bw_history(update.effective_user.id, 8)
    text = "*Вес тела*\n\n"
    if hist:
        for w, d in hist:
            text += f"• {w} кг — {d[:10]}\n"
        text += "\n"
    else:
        text += "Записей нет.\n\n"
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("➕ Записать", callback_data="bw_add")]])
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)

async def bw_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if q.data == "bw_add":
        context.user_data["await"] = "bodyweight"
        await q.edit_message_text("Введи вес (кг):")

async def settings_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    s = get_settings(update.effective_user.id)
    text = (
        "*Настройки*\n\n"
        f"Неделя: *{s.get('week_type', 'heavy')}*\n"
        f"Порог плато: *{s.get('plateau_threshold', 2)}*\n"
        f"Повторения: *{s.get('preferred_reps_min', 6)}–{s.get('preferred_reps_max', 12)}*\n"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 Тип недели", callback_data="set_week")],
        [InlineKeyboardButton("Плато: 2", callback_data="set_plat_2"),
         InlineKeyboardButton("Плато: 3", callback_data="set_plat_3")],
        [InlineKeyboardButton("5–8", callback_data="set_reps_5_8"),
         InlineKeyboardButton("6–12", callback_data="set_reps_6_12"),
         InlineKeyboardButton("8–15", callback_data="set_reps_8_15")],
    ])
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)

async def settings_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = update.effective_user.id
    data = q.data
    if data == "set_week":
        s = get_settings(uid)
        new = "light" if s.get("week_type") == "heavy" else "heavy"
        set_setting(uid, "week_type", new)
        await q.edit_message_text(f"Неделя: *{new.upper()}*", parse_mode="Markdown")
    elif data.startswith("set_plat_"):
        val = int(data.split("_")[-1])
        set_setting(uid, "plateau_threshold", val)
        await q.edit_message_text(f"Порог плато: {val}")
    elif data.startswith("set_reps_"):
        parts = data.replace("set_reps_", "").split("_")
        set_setting(uid, "preferred_reps_min", int(parts[0]))
        set_setting(uid, "preferred_reps_max", int(parts[1]))
        await q.edit_message_text(f"Диапазон: {parts[0]}–{parts[1]}")

async def text_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    uid = update.effective_user.id
    await_state = context.user_data.get("await")
    if await_state == "new_exercise":
        day = context.user_data.get("edit_day")
        if day and text.strip():
            add_to_program(uid, day, text.strip())
            context.user_data["await"] = None
            await update.message.reply_text(f"✅ «{text.strip()}» добавлено.", reply_markup=main_kb())
        return
    if await_state == "bodyweight":
        try:
            w = float(text.replace(",", "."))
            if 30 < w < 300:
                add_bw(uid, w)
                context.user_data["await"] = None
                await update.message.reply_text(f"✅ {w} кг записан.", reply_markup=main_kb())
            else:
                await update.message.reply_text("Реальный вес:")
        except ValueError:
            await update.message.reply_text("Число, например 78.5")
        return
    if text in ("✍️ Записать", "▸ Записать подход"):
        return await log_start(update, context)
    elif text in ("🎯 План на упражнение", "▸ План"):
        await plan_start(update, context)
    elif text in ("📋 Программа", "▸ Программа"):
        await show_program(update, context)
    elif text in ("📊 Статистика", "▸ Статистика"):
        await stats_menu(update, context)
    elif text in ("🏆 Рекорды", "▸ Рекорды"):
        await show_prs(update, context)
    elif text in ("⚖️ Вес тела", "▸ Вес тела"):
        await bw_menu(update, context)
    elif text in ("⚙️ Настройки", "▸ Настройки"):
        await settings_menu(update, context)
    elif text in ("ℹ️ Помощь", "▸ Помощь"):
        await cmd_help(update, context)
    else:
        await update.message.reply_text("Используй кнопки ↓", reply_markup=main_kb())

def main():
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()
    log_conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^(✍️ Записать|▸ Записать подход)$"), log_start),
            CommandHandler("log", log_start),
        ],
        states={
            LOG_DAY: [CallbackQueryHandler(log_day)],
            LOG_EXERCISE: [CallbackQueryHandler(log_exercise)],
            LOG_WEIGHT: [MessageHandler(filters.TEXT & ~filters.COMMAND, log_weight)],
            LOG_REPS: [MessageHandler(filters.TEXT & ~filters.COMMAND, log_reps)],
            LOG_RPE: [MessageHandler(filters.TEXT & ~filters.COMMAND, log_rpe)],
            LOG_TYPE: [CallbackQueryHandler(log_type)],
            LOG_NOTES: [MessageHandler(filters.TEXT & ~filters.COMMAND, log_notes)],
            LOG_CONFIRM: [CallbackQueryHandler(log_confirm)],
        },
        fallbacks=[
            CommandHandler("cancel", cancel),
            CallbackQueryHandler(cancel, pattern="^cancel$"),
        ],
        allow_reentry=True,
    )
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(log_conv)
    app.add_handler(CallbackQueryHandler(program_cb, pattern="^(prog_|addday_|delday_|dodel_)"))
    app.add_handler(CallbackQueryHandler(plan_cb, pattern="^(plan_|cancel)"))
    app.add_handler(CallbackQueryHandler(stats_cb, pattern="^(export_csv|hist_start|histday_|histex_)"))
    app.add_handler(CallbackQueryHandler(bw_cb, pattern="^bw_"))
    app.add_handler(CallbackQueryHandler(settings_cb, pattern="^set_"))
    app.add_handler(CallbackQueryHandler(cancel, pattern="^cancel$"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_router))
    logger.info("Bot started")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)

if __name__ == "__main__":
    main()
