import os
from aiohttp import web

async def handle_ping(request):
    return web.Response(text="Bot 24/7 ishlamoqda!")

async def start_web_server():
    app = web.Application()
    app.router.add_get("/", handle_ping)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

import asyncio
import re
import io
import base64
from datetime import datetime, timedelta
from PIL import Image, ImageDraw, ImageFont
import openpyxl
from groq import Groq
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile
from aiogram.utils.keyboard import ReplyKeyboardBuilder, InlineKeyboardBuilder

import config
import database as db

bot = Bot(token=config.BOT_TOKEN)
dp = Dispatcher()
ai_client = Groq(api_key=config.GROQ_API_KEY)

active_timers = {}

async def schedule_timer_warning(user_id: int, test_id: int, test_title: str, duration_min: int):
    warn_before = 5 if duration_min > 5 else 1
    wait_seconds = (duration_min - warn_before) * 60
    if wait_seconds <= 0:
        return
    await asyncio.sleep(wait_seconds)
    # Agar hali testni topshirmagan bo'lsa va test faol bo'lsa xabar yuboramiz
    if not db.has_user_taken_test(user_id, test_id):
        test = db.get_test_by_id(test_id)
        if test and test[8] == 1:
            try:
                await bot.send_message(
                    user_id,
                    f"⚠️ <b>DIQQAT, VAQT OZ QOLDI!</b>\n\n📝 <b>{test_title}</b> testi tugashiga atigi <b>{warn_before} daqiqa</b> qoldi. Javoblaringizni yuborishga ulguring!",
                    parse_mode="HTML"
                )
            except Exception:
                pass


class RegisterState(StatesGroup):
    full_name = State()

class AddTestState(StatesGroup):
    subject = State()
    title = State()
    file = State()
    answers = State()
    mode = State()
    duration = State()

class SolveTestState(StatesGroup):
    waiting_answer = State()

class AdminManageState(StatesGroup):
    add_admin_id = State()
    del_admin_id = State()
    add_channel = State()
    del_channel = State()

def generate_certificate(full_name: str, subject: str, test_title: str, score: int, total: int, rank: int = 0) -> bytes:
    width, height = 1200, 850
    img = Image.new("RGB", (width, height), color=(248, 250, 252))
    draw = ImageDraw.Draw(img)
    draw.rectangle([25, 25, width - 25, height - 25], outline=(15, 52, 96), width=12)
    draw.rectangle([45, 45, width - 45, height - 45], outline=(212, 175, 55), width=4)
    try:
        font_title = ImageFont.truetype("arialbd.ttf", 64)
        font_sub = ImageFont.truetype("arial.ttf", 32)
        font_name = ImageFont.truetype("arialbd.ttf", 54)
        font_body = ImageFont.truetype("arial.ttf", 30)
        font_score = ImageFont.truetype("arialbd.ttf", 36)
    except IOError:
        font_title = font_sub = font_name = font_body = font_score = ImageFont.load_default()

    def draw_centered(text, y, font, fill):
        bbox = draw.textbbox((0, 0), text, font=font)
        text_w = bbox[2] - bbox[0]
        draw.text(((width - text_w) / 2, y), text, font=font, fill=fill)

    percent = round((score / total) * 100, 1) if total > 0 else 0
    date_str = datetime.now().strftime("%d.%m.%Y")
    draw_centered("SERTIFIKAT", 100, font_title, (15, 52, 96))
    draw_centered(f"{subject.upper()} FANIDAN ONLINE OLIMPIADA / TEST", 185, font_sub, (180, 130, 20))
    draw_centered("Ushbu sertifikat egasi:", 275, font_body, (80, 80, 80))
    draw_centered(full_name.upper(), 340, font_name, (20, 20, 20))
    draw.line([(250, 415), (950, 415)], fill=(212, 175, 55), width=3)
    draw_centered(f"«{test_title}» sinov testida muvaffaqiyatli qatnashib,", 455, font_body, (60, 60, 60))
    rank_text = f" | Egallagan o'rni: {rank}-o'rin" if rank > 0 else ""
    draw_centered(f"Natija: {total} tadan {score} ta ({percent}%){rank_text}", 520, font_score, (0, 128, 85))
    draw.text((120, 690), f"Sana: {date_str}", font=font_body, fill=(80, 80, 80))
    draw.text((800, 690), "Tasdiqlandi: Online Test Bot", font=font_body, fill=(15, 52, 96))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf.read()

def generate_excel_report(test_id: int, test_title: str, subject: str) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Natijalar"
    ws.append([f"Fan: {subject}", f"Test: {test_title}", f"Sana: {datetime.now().strftime('%Y-%m-%d %H:%M')}"])
    ws.append([])
    ws.append(["O'rin", "Ism va Familiya", "Username", "Telegram ID", "To'g'ri javob", "Jami savol", "Foiz (%)", "Topshirgan vaqti"])
    rating = db.get_test_rating(test_id)
    for idx, (name, score, total, sub_at, uname, uid) in enumerate(rating, 1):
        percent = round((score / total) * 100, 1) if total > 0 else 0
        u_str = f"@{uname}" if uname else "-"
        ws.append([idx, name, u_str, uid, score, total, f"{percent}%", sub_at])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.read()

async def broadcast_new_test(test_id: int, subject: str, title: str, is_timed: int, duration: int):
    user_ids = db.get_all_user_ids()
    time_text = f"⏳ Vaqtli ({duration} daqiqa)" if is_timed else "♾ Vaqtsiz"
    text = (
        f"🔔 <b>YANGI TEST QO'SHILDI!</b>\n\n"
        f"📚 <b>Fan:</b> {subject}\n"
        f"📝 <b>Nomi:</b> {title}\n"
        f"⏱ <b>Rejim:</b> {time_text}\n\n"
        f"Hoziroq bilimingizni sinab ko'ring va sertifikatga ega bo'ling!"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="🚀 Testni boshlash", callback_data=f"selecttest_{test_id}")
    for uid in user_ids:
        try:
            await bot.send_message(uid, text, parse_mode="HTML", reply_markup=kb.as_markup())
            await asyncio.sleep(0.05)
        except Exception:
            continue

async def check_subscriptions(user_id: int) -> list:
    channels = db.get_all_channels()
    not_subscribed = []
    for ch_id, title, link in channels:
        try:
            member = await bot.get_chat_member(chat_id=ch_id, user_id=user_id)
            if member.status in ["left", "kicked"]:
                not_subscribed.append((ch_id, title, link))
        except Exception:
            continue
    return not_subscribed

def get_sub_keyboard(not_subscribed: list):
    kb = InlineKeyboardBuilder()
    for _, title, link in not_subscribed:
        kb.button(text=f"📢 {title}", url=link)
    kb.button(text="✅ Obuna bo'ldim", callback_data="check_sub")
    kb.adjust(1)
    return kb.as_markup()

def normalize_answers(raw_text: str) -> dict:
    raw_text = raw_text.lower()
    pairs = re.findall(r'(\d+)\s*[-.:)]*\s*([a-zA-Zа-яА-Я])', raw_text)
    result = {}
    for num, ans in pairs:
        result[int(num)] = ans.lower()
    return result

async def extract_answers_from_image(image_bytes: bytes) -> str:
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    img.thumbnail((1280, 1280))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    base64_img = base64.b64encode(buf.getvalue()).decode("utf-8")

    prompt = (
        "Read the handwritten test answers on this paper (for example: 1 a, 2 b, 3-C, 4 D). "
        "Read both uppercase and lowercase letters carefully. "
        "Return ONLY the question numbers and letters in this exact format: '1-a, 2-b, 3-c'. Do not write any extra words."
    )
    vision_models = [
        "qwen/qwen3.8-27b",
        "qwen/qwen3.6-27b",
        "qwen/qwen2.5-vl-32b-instruct",
        "qwen-2.5-vl-72b-instruct"
    ]
    try:
        available = [m.id for m in ai_client.models.list().data if "vl" in m.id or "vision" in m.id or "qwen3.8" in m.id]
        vision_models = available + vision_models
    except Exception:
        pass
    last_error = None
    for model_name in vision_models:
        try:
            response = await asyncio.to_thread(
                ai_client.chat.completions.create,
                model=model_name,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_img}"}}
                        ]
                    }
                ],
                temperature=0.1
            )
            return response.choices[0].message.content
        except Exception as e:
            last_error = e
            print(f"[{model_name}] ishlamadi: {e}")
            continue
    raise Exception(f"Barcha modellar xato berdi: {last_error}")

def get_main_menu(user_id):
    builder = ReplyKeyboardBuilder()
    builder.button(text="🧪 Faol testlar")
    builder.button(text="🏆 Reyting")
    builder.button(text="📊 Mening natijalarim")
    builder.button(text="👤 Profil")
    if db.is_admin(user_id, config.SUPER_ADMIN_ID):
        builder.button(text="⚙️ Admin panel")
        builder.adjust(2, 2, 1)
    else:
        builder.adjust(2, 2)
    return builder.as_markup(resize_keyboard=True)

def get_admin_menu(user_id):
    builder = ReplyKeyboardBuilder()
    builder.button(text="➕ Test qo'shish")
    builder.button(text="🛑 Testni yakunlash")
    builder.button(text="📥 Excel hisobot")
    builder.button(text="👥 Foydalanuvchilar")
    if user_id == config.SUPER_ADMIN_ID:
        builder.button(text="👑 Adminlar")
        builder.button(text="📢 Majburiy kanallar")
        builder.button(text="🔙 Orqaga")
        builder.adjust(2, 2, 2, 1)
    else:
        builder.button(text="🔙 Orqaga")
        builder.adjust(2, 2, 1)
    return builder.as_markup(resize_keyboard=True)

@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    not_sub = await check_subscriptions(user_id)
    if not_sub:
        return await message.answer(
            f"👋 Assalomu alaykum, <b>{message.from_user.first_name}</b>!\n"
            "🧬 <b>Biologiya</b> va 🧪 <b>Kimyo</b> fanlaridan online test botiga xush kelibsiz.\n\n"
            "Botdan foydalanish uchun quyidagi majburiy kanallarimizga obuna bo'ling va <b>«✅ Obuna bo'ldim»</b> tugmasini bosing:",
            parse_mode="HTML",
            reply_markup=get_sub_keyboard(not_sub)
        )
    user = db.get_user(user_id)
    if not user:
        await state.set_state(RegisterState.full_name)
        return await message.answer(
            f"👋 Assalomu alaykum, <b>{message.from_user.first_name}</b>!\n"
            "🧬 <b>Biologiya</b> va 🧪 <b>Kimyo</b> fanlaridan online test botiga xush kelibsiz.\n\n"
            "✍️ Sertifikat va reytingda ismingiz to'g'ri chiqishi uchun <b>Ism va Familiyangizni</b> kiriting (masalan: <i>Aliyev Vali</i>):",
            parse_mode="HTML"
        )
    await message.answer(
        f"👋 Xush kelibsiz, <b>{user[1]}</b>!\nQuyidagi bo'limlardan birini tanlang:",
        parse_mode="HTML",
        reply_markup=get_main_menu(user_id)
    )

@dp.callback_query(F.data == "check_sub")
async def verify_subscription(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    not_sub = await check_subscriptions(user_id)
    if not_sub:
        return await callback.answer("❌ Siz hali barcha kanallarga obuna bo'lmadingiz!", show_alert=True)
    await callback.message.delete()
    user = db.get_user(user_id)
    if not user:
        await state.set_state(RegisterState.full_name)
        await callback.message.answer(
            "✅ Obuna tasdiqlandi!\n\n"
            "✍️ Endi sertifikat va reytingda ismingiz aniq chiqishi uchun <b>Ism va Familiyangizni</b> kiriting:",
            parse_mode="HTML"
        )
    else:
        await callback.message.answer(
            f"✅ Xush kelibsiz, <b>{user[1]}</b>! Quyidagi bo'limlardan birini tanlang:",
            parse_mode="HTML",
            reply_markup=get_main_menu(user_id)
        )

@dp.message(RegisterState.full_name)
async def save_student_name(message: types.Message, state: FSMContext):
    full_name = message.text.strip()
    if len(full_name) < 4 or len(full_name.split()) < 2:
        return await message.answer("❌ Iltimos, <b>Ism va Familiyangizni</b> to'liq yozing (masalan: <i>Toshmatov Eshmat</i>):", parse_mode="HTML")
    db.save_user(message.from_user.id, full_name, message.from_user.username)
    await state.clear()
    await message.answer(
        f"🎉 Rahmat, <b>{full_name}</b>! Ma'lumotlaringiz saqlandi.\n\n"
        "Quyidagi bo'limlardan birini tanlang:",
        parse_mode="HTML",
        reply_markup=get_main_menu(message.from_user.id)
    )

@dp.message(F.text == "🔙 Orqaga")
async def back_to_main(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("Asosiy menyu:", reply_markup=get_main_menu(message.from_user.id))

@dp.message(F.text == "👤 Profil")
async def show_profile(message: types.Message):
    user = db.get_user(message.from_user.id)
    full_name = user[1] if user else "Kiritilmagan"
    kb = InlineKeyboardBuilder()
    kb.button(text="✏️ Ism-familiyani o'zgartirish", callback_data="edit_fullname")
    await message.answer(
        f"👤 <b>SIZNING PROFILINGIZ:</b>\n\n"
        f"📝 <b>Ism va Familiya:</b> {full_name}\n"
        f"🆔 <b>Telegram ID:</b> <code>{message.from_user.id}</code>\n\n"
        f"<i>Eslatma: Sertifikat va reytingda shu ism-familiya ko'rinadi.</i>",
        parse_mode="HTML",
        reply_markup=kb.as_markup()
    )

@dp.callback_query(F.data == "edit_fullname")
async def ask_new_fullname(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(RegisterState.full_name)
    await callback.message.answer("✍️ Yangi <b>Ism va Familiyangizni</b> kiriting (masalan: <i>Aliyev Vali</i>):", parse_mode="HTML")
    await callback.answer()

@dp.message(F.text == "⚙️ Admin panel")
async def open_admin_panel(message: types.Message):
    if not db.is_admin(message.from_user.id, config.SUPER_ADMIN_ID):
        return await message.answer("❌ Sizda admin huquqi yo'q!")
    await message.answer("⚙️ <b>Admin boshqaruv paneli:</b>", parse_mode="HTML", reply_markup=get_admin_menu(message.from_user.id))

@dp.message(F.text == "📥 Excel hisobot")
async def choose_test_for_excel(message: types.Message):
    if not db.is_admin(message.from_user.id, config.SUPER_ADMIN_ID):
        return
    tests = db.get_all_tests()
    if not tests:
        return await message.answer("Hozircha bazada testlar yo'q.")
    kb = InlineKeyboardBuilder()
    kb.button(text="👑 UMUMIY TOP-20 (Barcha testlar)", callback_data="global_top20")
    for t_id, title, subj, is_act in tests:
        status = "🟢" if is_act else "🔴"
        kb.button(text=f"{status} {subj}: {title}", callback_data=f"excel_{t_id}")
    kb.adjust(1)
    await message.answer("Qaysi testning natijalarini Excel fayl qilib yuklab olmoqchisiz?", reply_markup=kb.as_markup())

@dp.callback_query(F.data.startswith("excel_"))
async def send_excel_file(callback: types.CallbackQuery):
    test_id = int(callback.data.split("_")[1])
    test = db.get_test_by_id(test_id)
    excel_bytes = generate_excel_report(test_id, test[1], test[2])
    file_name = f"{test[2]}_{test[1]}_natijalar.xlsx".replace(" ", "_")
    doc = BufferedInputFile(excel_bytes, filename=file_name)
    await callback.message.answer_document(doc, caption=f"📊 <b>{test[2]} — {test[1]}</b> testi bo'yicha to'liq hisobot.", parse_mode="HTML")
    await callback.answer()

@dp.message(F.text == "📢 Majburiy kanallar")
async def manage_channels(message: types.Message):
    if message.from_user.id != config.SUPER_ADMIN_ID:
        return
    channels = db.get_all_channels()
    ch_text = "\n".join([f"• <b>{title}</b> (<code>{cid}</code>)" for cid, title, _ in channels]) if channels else "Majburiy kanallar ulanmagan."
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Kanal qo'shish", callback_data="add_channel")
    kb.button(text="➖ Kanal o'chirish", callback_data="del_channel")
    await message.answer(
        f"📢 <b>Majburiy kanallar ro'yxati:</b>\n{ch_text}\n\n"
        "<i>Eslatma: Bot obunani tekshira olishi uchun kanalda ADMIN bo'lishi shart!</i>",
        parse_mode="HTML",
        reply_markup=kb.as_markup()
    )

@dp.callback_query(F.data == "add_channel")
async def ask_channel_info(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(AdminManageState.add_channel)
    await callback.message.answer(
        "Kanal ma'lumotlarini quyidagi tartibda bitta xabarda yuboring:\n"
        "<code>@kanal_username | Kanal nomi | https://t.me</code>",
        parse_mode="HTML"
    )
    await callback.answer()

@dp.message(AdminManageState.add_channel)
async def save_new_channel(message: types.Message, state: FSMContext):
    parts = [p.strip() for p in message.text.split("|")]
    if len(parts) != 3:
        return await message.answer("❌ Format noto'g'ri! 3 ta qismni <code>|</code> belgisi bilan ajratib yozing.")
    db.add_channel(parts[0], parts[1], parts[2])
    await state.clear()
    await message.answer(f"✅ <b>{parts[1]}</b> majburiy kanallar ro'yxatiga qo'shildi!", parse_mode="HTML", reply_markup=get_admin_menu(message.from_user.id))

@dp.callback_query(F.data == "del_channel")
async def ask_del_channel(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(AdminManageState.del_channel)
    await callback.message.answer("O'chiriladigan kanalning username (<code>@kanal</code>) yoki ID sini yuboring:", parse_mode="HTML")
    await callback.answer()

@dp.message(AdminManageState.del_channel)
async def delete_old_channel(message: types.Message, state: FSMContext):
    db.remove_channel(message.text.strip())
    await state.clear()
    await message.answer("🗑 Kanal majburiy obunadan olib tashlandi.", reply_markup=get_admin_menu(message.from_user.id))

@dp.message(F.text == "👑 Adminlar")
async def manage_admins(message: types.Message):
    if message.from_user.id != config.SUPER_ADMIN_ID:
        return
    admins = db.get_all_admins()
    admin_list = "\n".join([f"• <code>{a}</code>" for a in admins]) if admins else "Hozircha qo'shimcha adminlar yo'q."
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Admin qo'shish", callback_data="add_new_admin")
    kb.button(text="➖ Admin o'chirish", callback_data="del_old_admin")
    await message.answer(f"👑 <b>Adminlar ro'yxati:</b>\n{admin_list}\n\nAmalni tanlang:", parse_mode="HTML", reply_markup=kb.as_markup())

@dp.callback_query(F.data == "add_new_admin")
async def ask_new_admin_id(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(AdminManageState.add_admin_id)
    await callback.message.answer("Yangi adminning <b>Telegram ID</b> raqamini yuboring:", parse_mode="HTML")
    await callback.answer()

@dp.message(AdminManageState.add_admin_id)
async def save_new_admin(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        return await message.answer("Iltimos, faqat raqamlardan iborat ID yuboring!")
    db.add_admin(int(message.text), message.from_user.id)
    await state.clear()
    await message.answer(f"✅ <code>{message.text}</code> ID egasi admin qilib tayinlandi!", parse_mode="HTML", reply_markup=get_admin_menu(message.from_user.id))

@dp.callback_query(F.data == "del_old_admin")
async def ask_del_admin_id(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(AdminManageState.del_admin_id)
    await callback.message.answer("O'chiriladigan adminning <b>Telegram ID</b> raqamini yuboring:", parse_mode="HTML")
    await callback.answer()

@dp.message(AdminManageState.del_admin_id)
async def delete_old_admin(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        return await message.answer("Iltimos, faqat raqamlardan iborat ID yuboring!")
    db.remove_admin(int(message.text))
    await state.clear()
    await message.answer(f"🗑 <code>{message.text}</code> adminlikdan olindi.", parse_mode="HTML", reply_markup=get_admin_menu(message.from_user.id))

@dp.message(F.text == "👥 Foydalanuvchilar")
async def view_users(message: types.Message):
    if not db.is_admin(message.from_user.id, config.SUPER_ADMIN_ID):
        return
    total = db.get_users_count()
    users = db.get_all_users()
    text = f"📊 <b>Jami ro'yxatdan o'tgan o'quvchilar:</b> {total} ta\n\n<b>Oxirgi 30 ta o'quvchi:</b>\n"
    for idx, (uid, name, uname, joined) in enumerate(users, 1):
        u_str = f"@{uname}" if uname else f"ID: {uid}"
        text += f"{idx}. {name} ({u_str}) — <i>{joined}</i>\n"
    await message.answer(text, parse_mode="HTML")

@dp.message(F.text == "➕ Test qo'shish")
async def start_add_test(message: types.Message, state: FSMContext):
    if not db.is_admin(message.from_user.id, config.SUPER_ADMIN_ID):
        return await message.answer("❌ Oddiy o'quvchilar test yarata olmaydi!")
    kb = InlineKeyboardBuilder()
    kb.button(text="🧬 Biologiya", callback_data="subj_Biologiya")
    kb.button(text="🧪 Kimyo", callback_data="subj_Kimyo")
    await state.set_state(AddTestState.subject)
    await message.answer("Qaysi fan bo'yicha test qo'shmoqchisiz?", reply_markup=kb.as_markup())

@dp.callback_query(AddTestState.subject, F.data.startswith("subj_"))
async def set_test_subject(callback: types.CallbackQuery, state: FSMContext):
    subj = callback.data.split("_")[1]
    await state.update_data(subject=subj)
    await state.set_state(AddTestState.title)
    await callback.message.edit_text(f"Fan: <b>{subj}</b>\n\nEndi test nomini kiriting (masalan: <i>1-sonli blok test</i>):", parse_mode="HTML")

@dp.message(AddTestState.title)
async def set_test_title(message: types.Message, state: FSMContext):
    await state.update_data(title=message.text)
    await state.set_state(AddTestState.file)
    await message.answer("Endi test faylini (<b>PDF, Word hujjat yoki Rasm</b>) yuboring:", parse_mode="HTML")

@dp.message(AddTestState.file)
async def set_test_file(message: types.Message, state: FSMContext):
    if message.document:
        await state.update_data(file_id=message.document.file_id, file_type="document")
    elif message.photo:
        await state.update_data(file_id=message.photo[-1].file_id, file_type="photo")
    else:
        return await message.answer("❌ Iltimos, testni fayl (PDF/Word) yoki rasm ko'rinishida yuboring!")
    await state.set_state(AddTestState.answers)
    await message.answer(
        "Endi to'g'ri javoblarni (kalitlarni) kiriting.\n"
        "Misol: <code>1-a, 2-B, 3-c, 4-D, 5-a</code>",
        parse_mode="HTML"
    )

@dp.message(AddTestState.answers)
async def set_test_answers(message: types.Message, state: FSMContext):
    parsed = normalize_answers(message.text)
    if not parsed:
        return await message.answer("❌ Javoblar formati noto'g'ri! Qaytadan kiriting (masalan: <code>1-a, 2-b, 3-c</code>):", parse_mode="HTML")
    formatted_ans = ",".join([f"{k}:{v}" for k, v in sorted(parsed.items())])
    await state.update_data(answers=formatted_ans, count=len(parsed))
    kb = InlineKeyboardBuilder()
    kb.button(text="⏳ Vaqtli rejim", callback_data="mode_timed")
    kb.button(text="♾ Vaqtsiz rejim", callback_data="mode_untimed")
    await state.set_state(AddTestState.mode)
    await message.answer(f"✅ Jami <b>{len(parsed)} ta</b> kalit qabul qilindi.\n\nTest rejimini tanlang:", parse_mode="HTML", reply_markup=kb.as_markup())

@dp.callback_query(AddTestState.mode, F.data.startswith("mode_"))
async def set_test_mode(callback: types.CallbackQuery, state: FSMContext):
    mode = callback.data.split("_")[1]
    if mode == "timed":
        await state.update_data(is_timed=1)
        await state.set_state(AddTestState.duration)
        await callback.message.edit_text("Test uchun necha <b>daqiqa</b> vaqt beriladi? (Faqat son yozing, masalan: <code>60</code>):", parse_mode="HTML")
    else:
        data = await state.get_data()
        test_id = db.create_test(data['title'], data['subject'], data['file_id'], data['file_type'], data['answers'], 0, 0, callback.from_user.id)
        await state.clear()
        await callback.message.edit_text("🎉 <b>Test yaratildi!</b> Barcha o'quvchilarga xabar yuborilmoqda...", parse_mode="HTML")
        asyncio.create_task(broadcast_new_test(test_id, data['subject'], data['title'], 0, 0))

@dp.message(AddTestState.duration)
async def set_test_duration(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        return await message.answer("Iltimos, daqiqani faqat raqam bilan kiriting (masalan: 45):")
    minutes = int(message.text)
    data = await state.get_data()
    test_id = db.create_test(data['title'], data['subject'], data['file_id'], data['file_type'], data['answers'], 1, minutes, message.from_user.id)
    await state.clear()
    await message.answer(
        f"🎉 <b>Vaqtli test yaratildi!</b> ({minutes} daqiqa)\nBarcha o'quvchilarga bildirishnoma yuborilmoqda...",
        parse_mode="HTML",
        reply_markup=get_admin_menu(message.from_user.id)
    )
    asyncio.create_task(broadcast_new_test(test_id, data['subject'], data['title'], 1, minutes))

@dp.message(F.text == "🛑 Testni yakunlash")
async def list_tests_to_stop(message: types.Message):
    if not db.is_admin(message.from_user.id, config.SUPER_ADMIN_ID):
        return
    tests = db.get_active_tests()
    if not tests:
        return await message.answer("Hozirda faol testlar mavjud emas.")
    kb = InlineKeyboardBuilder()
    for t_id, title, subj, _, _ in tests:
        kb.button(text=f"🛑 {subj}: {title}", callback_data=f"stoptest_{t_id}")
    kb.adjust(1)
    await message.answer("Qaysi testni to'xtatib, yakuniy reytingni e'lon qilmoqchisiz?", reply_markup=kb.as_markup())

@dp.callback_query(F.data.startswith("stoptest_"))
async def confirm_stop_test(callback: types.CallbackQuery):
    test_id = int(callback.data.split("_")[1])
    test = db.get_test_by_id(test_id)
    db.stop_test(test_id)
    rating = db.get_test_rating(test_id)
    wrong_stats, total_st = db.get_test_wrong_stats(test_id)
    stats_text = ""
    if wrong_stats and total_st > 0:
        stats_text = "\n📉 <b>Eng ko'p xato qilingan savollar:</b>\n"
        for q_num, w_cnt in wrong_stats:
            pct = round((w_cnt / total_st) * 100)
            stats_text += f"• <b>{q_num}-savol</b> — {w_cnt} ta o'quvchi xato qildi ({pct}%)\n"
    text = f"🏁 <b>TEST YAKUNLANDI!</b>\n📚 Fan: {test[2]} | 📝 {test[1]}{stats_text}\n🏆 <b>YAKUNIY REYTING:</b>\n"
    if not rating:
        text += "Hech kim bu testni ishlamadi."
    else:
        for idx, (name, score, total, _, _, _) in enumerate(rating, 1):
            medal = "🥇" if idx == 1 else "🥈" if idx == 2 else "🥉" if idx == 3 else f"{idx}."
            text += f"{medal} <b>{name}</b> — {score}/{total} ball\n"
    await callback.message.edit_text(text + "\n⏳ <i>Ishtirokchilarga sertifikatlar yuborilmoqda...</i>", parse_mode="HTML")
    if rating:
        for idx, (name, score, total, _, _, uid) in enumerate(rating, 1):
            try:
                cert_bytes = await asyncio.to_thread(generate_certificate, name, test[2], test[1], score, total, idx)
                cert_file = BufferedInputFile(cert_bytes, filename="Sertifikat.png")
                await bot.send_photo(
                    uid,
                    cert_file,
                    caption=f"🏁 <b>«{test[1]}»</b> testi yakunlandi!\n🏆 Siz <b>{idx}-o'rinni</b> egalladingiz. Tabriklaymiz!",
                    parse_mode="HTML"
                )
                await asyncio.sleep(0.05)
            except Exception:
                continue
    await callback.message.edit_text(text + "\n✅ <b>Barcha ishtirokchilarga sertifikatlar yuborildi!</b>", parse_mode="HTML")

@dp.message(F.text == "📊 Mening natijalarim")
async def my_results(message: types.Message):
    results = db.get_user_results(message.from_user.id)
    if not results:
        return await message.answer("Siz hali birorta ham test ishlamagansiz. «🧪 Faol testlar» bo'limidan boshlang!")
    text = "📊 <b>SIZNING NATIJALARINGIZ TARIXI:</b>\n\n"
    for idx, (subj, title, score, total, sub_at) in enumerate(results, 1):
        percent = round((score / total) * 100, 1) if total > 0 else 0
        text += f"{idx}. <b>{subj}</b> — {title}\n   ✅ Natija: <b>{score}/{total}</b> ({percent}%) | 🕒 <i>{sub_at}</i>\n\n"
    await message.answer(text, parse_mode="HTML")

@dp.message(F.text == "🧪 Faol testlar")
async def show_active_tests(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    not_sub = await check_subscriptions(user_id)
    if not_sub:
        return await message.answer("❗️ Test ishlashdan oldin kanallarimizga obuna bo'ling:", reply_markup=get_sub_keyboard(not_sub))
    if not db.get_user(user_id):
        await state.set_state(RegisterState.full_name)
        return await message.answer("✍️ Avval <b>Ism va Familiyangizni</b> kiriting:", parse_mode="HTML")
    tests = db.get_active_tests()
    if not tests:
        return await message.answer("Hozircha faol testlar yo'q. Tez orada ustozlar yangi test yuklashadi!")
    kb = InlineKeyboardBuilder()
    for t_id, title, subj, is_timed, dur in tests:
        time_info = f"⏳ {dur} daq" if is_timed else "♾ Vaqtsiz"
        kb.button(text=f"{subj} | {title} ({time_info})", callback_data=f"selecttest_{t_id}")
    kb.adjust(1)
    await message.answer("Ishlamoqchi bo'lgan testingizni tanlang:", reply_markup=kb.as_markup())

@dp.callback_query(F.data.startswith("selecttest_"))
async def start_solving_test(callback: types.CallbackQuery, state: FSMContext):
    test_id = int(callback.data.split("_")[1])
    user_id = callback.from_user.id
    not_sub = await check_subscriptions(user_id)
    if not_sub:
        return await callback.message.answer("❗️ Avval kanallarimizga obuna bo'ling:", reply_markup=get_sub_keyboard(not_sub))
    if not db.get_user(user_id):
        await state.set_state(RegisterState.full_name)
        return await callback.message.answer("✍️ Avval <b>Ism va Familiyangizni</b> kiriting:", parse_mode="HTML")
    if db.has_user_taken_test(user_id, test_id):
        return await callback.answer("Siz bu testni allaqachon ishlagansiz!", show_alert=True)
    test = db.get_test_by_id(test_id)
    if not test or test[8] == 0:
        return await callback.answer("Bu test yakunlangan!", show_alert=True)
    caption = f"📚 <b>Fan:</b> {test[2]}\n📝 <b>Test:</b> {test[1]}\n"
    if test[6] == 1:
        active_timers[(user_id, test_id)] = datetime.now()
        asyncio.create_task(schedule_timer_warning(user_id, test_id, test[1], test[7]))
        caption += f"⏳ <b>Diqqat! Vaqt ketdi:</b> {test[7]} daqiqa ichida javoblarni yuboring!\n\n"
    else:
        caption += "♾ <b>Rejim:</b> Vaqtsiz (shoshilmasdan ishlashingiz mumkin).\n\n"
    caption += (
        "✍️ <b>Javob yuborish yo'riqnomasi:</b>\n"
   "1️⃣ Javoblarni shu yerga yozib yuboring (masalan: <code>1-a, 2-b, 3-c</code>)\n"
        "2️⃣ <b>YOKI</b> varaqqa <code>1 a, 2 b</code> qilib qo'lda yozing va <b>rasmga olib</b> shu yerga tashlang!"
    )
    if test[4] == "document":
        await callback.message.answer_document(test[3], caption=caption, parse_mode="HTML")
    else:
        await callback.message.answer_photo(test[3], caption=caption, parse_mode="HTML")
    await state.set_state(SolveTestState.waiting_answer)
    await state.update_data(test_id=test_id)
    await callback.answer()

@dp.message(SolveTestState.waiting_answer)
async def process_student_answer(message: types.Message, state: FSMContext):
    data = await state.get_data()
    test_id = data['test_id']
    user_id = message.from_user.id
    test = db.get_test_by_id(test_id)
    if not test or test[8] == 0:
        await state.clear()
        return await message.answer("❌ Kechirasiz, admin bu testni yakunladi. Javob qabul qilinmadi.")
    if test[6] == 1:
        start_time = active_timers.get((user_id, test_id))
        if start_time and datetime.now() > start_time + timedelta(minutes=test[7]):
            await state.clear()
            return await message.answer(f"⏰ <b>Vaqt tugadi!</b> Sizga berilgan {test[7]} daqiqa o'tib ketdi.", parse_mode="HTML")
    raw_student_text = ""
    if message.photo:
        wait_msg = await message.answer("🔍 Rasmdagi qo'lyozma javoblar o'qilmoqda, biroz kuting...")
        file = await bot.get_file(message.photo[-1].file_id)
        photo_bytes = await bot.download_file(file.file_path)
        try:
            raw_student_text = await extract_answers_from_image(photo_bytes.read())
            await wait_msg.edit_text(f"📄 <b>Rasmdan o'qilgan javoblaringiz:</b>\n<code>{raw_student_text}</code>", parse_mode="HTML")
        except Exception as e:
            print("RASM O'QISHDA XATO:", e)
            await wait_msg.delete()
            return await message.answer("❌ Rasmni o'qishda xatolik yuz berdi. Iltimos, yorug'roq va aniqroq rasmga olib qayta tashlang!")
    elif message.text:
        raw_student_text = message.text
    else:
        return await message.answer("❌ Iltimos, javoblarni matn ko'rinishida yozing yoki varaqni rasmga olib tashlang!")
    student_answers = normalize_answers(raw_student_text)
    if not student_answers:
        return await message.answer("❌ Javoblar topilmadi! Namuna: <code>1-a, 2-b, 3-c</code> shaklida yuboring.", parse_mode="HTML")
    correct_dict = dict(item.split(":") for item in test[5].split(","))
    correct_dict = {int(k): v.lower() for k, v in correct_dict.items()}
    score = 0
    total = len(correct_dict)
    details = []
    wrong_list = []
    for q_num, right_ans in correct_dict.items():
        user_ans = student_answers.get(q_num, "-")
        if user_ans == right_ans:
            score += 1
            details.append(f"{q_num}-{user_ans.upper()} ✅")
        else:
            wrong_list.append(str(q_num))
            details.append(f"{q_num}-{user_ans.upper()} ❌ (To'g'risi: {right_ans.upper()})")
    db.save_result(user_id, test_id, score, total, ",".join(wrong_list))
    await state.clear()
    report = (
        f"📊 <b>TEST NATIJANGIZ:</b>\n"
        f"📚 Fan: {test[2]} | 📝 {test[1]}\n"
        f"✅ To'g'ri javoblar: <b>{score} ta</b> (jami {total} tadan)\n\n"
        f"<b>Batafsil tahlil:</b>\n" + "\n".join(details)
    )
    await message.answer(report, parse_mode="HTML", reply_markup=get_main_menu(user_id))
    kb_live = InlineKeyboardBuilder()
    kb_live.button(text="🏆 Jonli reytingni ko'rish", callback_data=f"rating_{test_id}")
    await message.answer(
        "⏳ <i>Test davom etmoqda. Yakunlangach, umumiy reytingga qarab shaxsiy sertifikatingiz yuboriladi!</i>",
        parse_mode="HTML",
        reply_markup=kb_live.as_markup()
    )

@dp.message(F.text == "🏆 Reyting")
async def choose_test_rating(message: types.Message):
    tests = db.get_active_tests()
    if not tests:
        return await message.answer("Hozircha faol testlar reytingi mavjud emas.")
    kb = InlineKeyboardBuilder()
    for t_id, title, subj, _, _ in tests:
        kb.button(text=f"🏆 {subj}: {title}", callback_data=f"rating_{t_id}")
    kb.adjust(1)
    await message.answer("Qaysi test reytingini ko'rmoqchisiz?", reply_markup=kb.as_markup())

@dp.callback_query(F.data.startswith("rating_"))
async def show_rating(callback: types.CallbackQuery):
    test_id = int(callback.data.split("_")[1])
    test = db.get_test_by_id(test_id)
    rating = db.get_test_rating(test_id)
    text = f"🏆 <b>JORIY REYTING</b>\n📚 {test[2]} — {test[1]}\n\n"
    if not rating:
        text += "Hali hech kim bu testni ishlamadi."
    else:
        for idx, (name, score, total, _, _, _) in enumerate(rating, 1):
            medal = "🥇" if idx == 1 else "🥈" if idx == 2 else "🥉" if idx == 3 else f"{idx}."
            text += f"{medal} <b>{name}</b> — {score}/{total}\n"
    await callback.message.edit_text(text + "\n⏳ <i>Ishtirokchilarga sertifikatlar yuborilmoqda...</i>", parse_mode="HTML")
    if rating:
        for idx, (name, score, total, _, _, uid) in enumerate(rating, 1):
            try:
                cert_bytes = await asyncio.to_thread(generate_certificate, name, test[2], test[1], score, total, idx)
                cert_file = BufferedInputFile(cert_bytes, filename="Sertifikat.png")
                await bot.send_photo(
                    uid,
                    cert_file,
                    caption=f"🏁 <b>«{test[1]}»</b> testi yakunlandi!\n🏆 Siz <b>{idx}-o'rinni</b> egalladingiz. Tabriklaymiz!",
                    parse_mode="HTML"
                )
                await asyncio.sleep(0.05)
            except Exception:
                continue
    await callback.message.edit_text(text + "\n✅ <b>Barcha ishtirokchilarga sertifikatlar yuborildi!</b>", parse_mode="HTML")

async def main():
    db.init_db()
    await start_web_server()
    print("Bot va Web-server ishga tushdi...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
