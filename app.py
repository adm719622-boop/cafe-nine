"""كافي ناين — بوت طلبات قهوة ومشروبات.

تصميم يخدم على خطة مجانية: SQLite بملف، Webhook اختياري، بلا خدمات خارجية.
"""

import asyncio
import html
import os
import re

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

import db

TOKEN = os.getenv("CAFE_BOT_TOKEN") or os.getenv("BOT_TOKEN", "")
WEBHOOK_URL = (
    os.getenv("WEBHOOK_URL") or os.getenv("RENDER_EXTERNAL_URL") or ""
).rstrip("/")
PORT = int(os.getenv("PORT", "8080"))
ADMIN_IDS = {
    int(x) for x in re.split(r"[;,]", os.getenv("ADMIN_IDS", "")) if x.strip().isdigit()
}

bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()
db.init()

BRAND = "كافي ناين"
CUPS = "☕"

WELCOME = (
    f"{CUPS} <b>أهلًا {{name}}، هذه {BRAND}</b>\n\n"
    "قهوة ومشروبات وحلويات، نُحضّرها ونوصلها لبابك.\n\n"
    "<b>كيف تطلب؟</b>\n"
    "1. افتح «القائمة» واختر القسم.\n"
    "2. اضغط المنتج ثم «أضف للسلة».\n"
    "3. من «سلتي» أكمل الطلب واكتب العنوان والهاتف.\n"
    "4. تابع طلبك من «طلباتي» حتى يوصل.\n\n"
    "الدفع نقدًا عند التوصيل.\n\n"
    "استخدم الأزرار بالأسفل — أي وقت ترجع للقائمة الرئيسية من زر «رجوع»."
)

HOWTO = (
    "<b>طريقة الاستخدام</b>\n\n"
    "• <b>القائمة</b> — الأقسام: قهوة ساخنة، باردة، شاي، حلويات.\n"
    "• <b>العروض</b> — وجبات وأسعار مجمّعة أوفر.\n"
    "• <b>سلتي</b> — تزيد أو تنقص الكمية قبل الإتمام.\n"
    "• <b>التوصيل</b> — رسوم وشروط التوصيل المعتمدة.\n"
    "• <b>طلباتي</b> — حالة كل طلب خطوة بخطوة.\n\n"
    "الحد الأدنى للطلب ورسوم التوصيل تظهر في السلة قبل التأكيد، ولا يُخصم شيء إلا بعد تأكيدك."
)


def money(value: int) -> str:
    return f"{value:,}"


def is_admin(uid: int) -> bool:
    return uid in ADMIN_IDS


# ------------------------------------------------------------------ keyboards
def home_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="🛒 القائمة", callback_data="cats"),
         InlineKeyboardButton(text="🎁 العروض", callback_data="offers")],
        [InlineKeyboardButton(text="🧺 سلتي", callback_data="cart"),
         InlineKeyboardButton(text="📦 طلباتي", callback_data="track")],
        [InlineKeyboardButton(text="🚚 التوصيل", callback_data="delivery"),
         InlineKeyboardButton(text="❓ كيف أطلب", callback_data="howto")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def cats_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=cat, callback_data=f"cat:{i}")]
        for i, cat in enumerate(db.categories())
    ]
    rows.append([InlineKeyboardButton(text="🏠 رجوع", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def products_kb(category: str) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(
            text=f"{p['name']} — {money(p['price'])}", callback_data=f"prod:{p['id']}")]
        for p in db.products_in(category)
    ]
    rows.append([InlineKeyboardButton(text="⬅️ الأقسام", callback_data="cats")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def product_kb(pid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ أضف للسلة", callback_data=f"add:{pid}")],
        [InlineKeyboardButton(text="🧺 سلتي", callback_data="cart"),
         InlineKeyboardButton(text="🏠 القائمة", callback_data="home")],
    ])


def cart_kb(items) -> InlineKeyboardMarkup:
    rows = []
    for it in items:
        rows.append([
            InlineKeyboardButton(text="−", callback_data=f"cdec:{it['pid']}"),
            InlineKeyboardButton(text=f"{it['name']} × {it['qty']}", callback_data="noop"),
            InlineKeyboardButton(text="+", callback_data=f"cinc:{it['pid']}"),
            InlineKeyboardButton(text="🗑", callback_data=f"crm:{it['pid']}"),
        ])
    if items:
        rows.append([InlineKeyboardButton(text="✅ إتمام الطلب", callback_data="checkout")])
        rows.append([InlineKeyboardButton(text="🗑 تفريغ السلة", callback_data="cclear")])
    rows.append([InlineKeyboardButton(text="🛒 القائمة", callback_data="cats"),
                 InlineKeyboardButton(text="🏠 رجوع", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def orders_kb(orders) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(
            text=f"#{o['id']} — {db.STATUS_LABELS.get(o['status'], o['status'])} — {money(o['total'])}",
            callback_data=f"order:{o['id']}")]
        for o in orders
    ]
    rows.append([InlineKeyboardButton(text="🏠 رجوع", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="➕ إضافة منتج", callback_data="adm:add")],
        [InlineKeyboardButton(text="✏️ تعديل الأسعار", callback_data="adm:price")],
        [InlineKeyboardButton(text="📋 المنتجات", callback_data="adm:prod")],
        [InlineKeyboardButton(text="🧾 الطلبات الجارية", callback_data="adm:orders")],
        [InlineKeyboardButton(text="🚚 إعدادات التوصيل", callback_data="adm:delivery")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


STATUS_ORDER = ["new", "preparing", "delivering", "done", "canceled"]


def status_kb(oid: int) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(
        text=db.STATUS_LABELS[s], callback_data=f"st:{oid}:{s}")] for s in STATUS_ORDER]
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ------------------------------------------------------------------ FSM
class Checkout(StatesGroup):
    address = State()
    phone = State()
    note = State()
    confirm = State()


class AddProduct(StatesGroup):
    category = State()
    name = State()
    price = State()
    description = State()


class EditPrice(StatesGroup):
    value = State()


class Delivery(StatesGroup):
    fee = State()
    text = State()


# ------------------------------------------------------------------ helpers
def welcome_text(name: str) -> str:
    return WELCOME.format(name=f"<b>{html.escape(name)}</b>")


def cart_text(uid: int) -> str:
    items = db.cart_items(uid)
    if not items:
        return "🧺 <b>سلتك فاضية</b>\n\nاختَر من القائمة وابدأ الطلب."
    lines = "\n".join(f"• {html.escape(i['name'])} × {i['qty']} — {money(i['sum'])}" for i in items)
    total = db.cart_total(uid)
    fee = int(db.get_setting("delivery_fee", "0"))
    minimum = int(db.get_setting("min_order", "0"))
    tail = (
        f"\n\nالمجموع: <b>{money(total)}</b>\n"
        f"التوصيل: {money(fee)}\n"
        f"الإجمالي: <b>{money(total + fee)}</b>"
    )
    if minimum and total < minimum:
        tail += f"\n\n⚠️ الحد الأدنى للطلب {money(minimum)}."
    return "🧺 <b>سلتك</b>\n\n" + lines + tail


def order_text(o) -> str:
    status = db.STATUS_LABELS.get(o["status"], o["status"])
    return (
        f"🧾 <b>طلب #{o['id']}</b>\n"
        f"الحالة: {status}\n\n"
        f"{db.items_text(o['items'])}\n\n"
        f"الإجمالي: <b>{money(o['total'])}</b>\n"
        f"العنوان: {html.escape(o['address'])}\n"
        f"الهاتف: {html.escape(o['phone'])}"
        + (f"\nملاحظة: {html.escape(o['note'])}" if o["note"] else "")
    )


async def notify_admins(o) -> None:
    if not ADMIN_IDS:
        return
    text = (
        f"🔔 <b>طلب جديد #{o['id']}</b>\n"
        f"من: {html.escape(o['username'] or str(o['user_id']))}\n\n"
        f"{db.items_text(o['items'])}\n\n"
        f"الإجمالي: <b>{money(o['total'])}</b>\n"
        f"العنوان: {html.escape(o['address'])}\n"
        f"الهاتف: {html.escape(o['phone'])}"
        + (f"\nملاحظة: {html.escape(o['note'])}" if o["note"] else "")
    )
    for admin in ADMIN_IDS:
        try:
            await bot.send_message(admin, text, reply_markup=status_kb(o["id"]))
        except Exception:
            pass


# ------------------------------------------------------------------ user: start & browsing
@dp.message(CommandStart())
async def start(msg: Message, state: FSMContext):
    await state.clear()
    name = msg.from_user.first_name or msg.from_user.username or "صاحبنا"
    await msg.answer(welcome_text(name), reply_markup=home_kb())


@dp.callback_query(F.data == "home")
async def cb_home(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    name = cb.from_user.first_name or "صاحبنا"
    await cb.message.edit_text(welcome_text(name), reply_markup=home_kb())
    await cb.answer()


@dp.callback_query(F.data == "cats")
async def cb_cats(cb: CallbackQuery):
    await cb.message.edit_text("🛒 <b>القائمة</b>\n\nاختر القسم:", reply_markup=cats_kb())
    await cb.answer()


@dp.callback_query(F.data == "offers")
async def cb_offers(cb: CallbackQuery):
    products = db.products_in("عروض")
    if not products:
        await cb.message.edit_text("ما في عروض حاليًا — تابعنا قريبًا.", reply_markup=home_kb())
    else:
        await cb.message.edit_text(
            "🎁 <b>قائمة العروض</b>\n\nالكمية محدودة يوميًا:",
            reply_markup=products_kb("عروض"),
        )
    await cb.answer()


@dp.callback_query(F.data.startswith("cat:"))
async def cb_category(cb: CallbackQuery):
    try:
        category = db.categories()[int(cb.data.split(":")[1])]
    except (IndexError, ValueError):
        await cb.answer("القسم غير متاح", show_alert=True)
        return
    await cb.message.edit_text(f"<b>{html.escape(category)}</b>\n\nاختر منتجًا:",
                               reply_markup=products_kb(category))
    await cb.answer()


@dp.callback_query(F.data.startswith("prod:"))
async def cb_product(cb: CallbackQuery):
    pid = int(cb.data.split(":")[1])
    p = db.product(pid)
    if not p or not p["active"]:
        await cb.answer("المنتج غير متاح حاليًا", show_alert=True)
        return
    text = (
        f"<b>{html.escape(p['name'])}</b>\n"
        f"{html.escape(p['description'])}\n\n"
        f"السعر: <b>{money(p['price'])}</b>"
    )
    await cb.message.edit_text(text, reply_markup=product_kb(pid))
    await cb.answer()


@dp.callback_query(F.data == "noop")
async def cb_noop(cb: CallbackQuery):
    await cb.answer()


@dp.callback_query(F.data.startswith("add:"))
async def cb_add(cb: CallbackQuery):
    pid = int(cb.data.split(":")[1])
    db.cart_add(cb.from_user.id, pid)
    await cb.answer("أُضيف للسلة ✅")


@dp.callback_query(F.data == "cart")
async def cb_cart(cb: CallbackQuery):
    uid = cb.from_user.id
    await cb.message.edit_text(cart_text(uid), reply_markup=cart_kb(db.cart_items(uid)))
    await cb.answer()


@dp.callback_query(F.data.startswith("cinc:"))
async def cb_cart_inc(cb: CallbackQuery):
    uid = cb.from_user.id
    pid = int(cb.data.split(":")[1])
    items = {i["pid"]: i for i in db.cart_items(uid)}
    db.cart_set(uid, pid, items.get(pid, {"qty": 0})["qty"] + 1)
    await cb.message.edit_text(cart_text(uid), reply_markup=cart_kb(db.cart_items(uid)))
    await cb.answer()


@dp.callback_query(F.data.startswith("cdec:"))
async def cb_cart_dec(cb: CallbackQuery):
    uid = cb.from_user.id
    pid = int(cb.data.split(":")[1])
    items = {i["pid"]: i for i in db.cart_items(uid)}
    db.cart_set(uid, pid, items.get(pid, {"qty": 0})["qty"] - 1)
    await cb.message.edit_text(cart_text(uid), reply_markup=cart_kb(db.cart_items(uid)))
    await cb.answer()


@dp.callback_query(F.data.startswith("crm:"))
async def cb_cart_remove(cb: CallbackQuery):
    uid = cb.from_user.id
    db.cart_remove(uid, int(cb.data.split(":")[1]))
    await cb.message.edit_text(cart_text(uid), reply_markup=cart_kb(db.cart_items(uid)))
    await cb.answer()


@dp.callback_query(F.data == "cclear")
async def cb_cart_clear(cb: CallbackQuery):
    db.cart_clear(cb.from_user.id)
    await cb.message.edit_text(cart_text(cb.from_user.id),
                               reply_markup=cart_kb(db.cart_items(cb.from_user.id)))
    await cb.answer("فُرّغت السلة")


@dp.callback_query(F.data == "delivery")
async def cb_delivery(cb: CallbackQuery):
    await cb.message.edit_text(
        "🚚 <b>التوصيل</b>\n\n" + html.escape(db.get_setting("delivery_text")),
        reply_markup=home_kb(),
    )
    await cb.answer()


@dp.callback_query(F.data == "howto")
async def cb_howto(cb: CallbackQuery):
    await cb.message.edit_text(HOWTO, reply_markup=home_kb())
    await cb.answer()


# ------------------------------------------------------------------ user: orders
@dp.callback_query(F.data == "track")
async def cb_track(cb: CallbackQuery):
    orders = db.user_orders(cb.from_user.id)
    if not orders:
        await cb.message.edit_text("📦 ما عندك طلبات بعد. ابدأ من القائمة.",
                                   reply_markup=home_kb())
    else:
        await cb.message.edit_text("📦 <b>طلباتي</b>\n\nاختر طلبًا لتفاصيله:",
                                   reply_markup=orders_kb(orders))
    await cb.answer()


@dp.callback_query(F.data.startswith("order:"))
async def cb_order(cb: CallbackQuery):
    o = db.order(int(cb.data.split(":")[1]))
    if not o or o["user_id"] != cb.from_user.id:
        await cb.answer("الطلب غير موجود", show_alert=True)
        return
    await cb.message.edit_text(order_text(o),
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                                   InlineKeyboardButton(text="⬅️ طلباتي", callback_data="track"),
                                   InlineKeyboardButton(text="🏠 رجوع", callback_data="home"),
                               ]]))
    await cb.answer()


# ------------------------------------------------------------------ checkout
@dp.callback_query(F.data == "checkout")
async def cb_checkout(cb: CallbackQuery, state: FSMContext):
    uid = cb.from_user.id
    total = db.cart_total(uid)
    if not db.cart_items(uid):
        await cb.answer("السلة فاضية", show_alert=True)
        return
    minimum = int(db.get_setting("min_order", "0"))
    if minimum and total < minimum:
        await cb.answer(f"الحد الأدنى للطلب {money(minimum)}", show_alert=True)
        return
    await state.set_state(Checkout.address)
    await cb.message.edit_text(
        "📍 اكتب عنوان التوصيل (الحي، أقرب علامة، رقم المنزل):"
    )
    await cb.answer()


@dp.message(StateFilter(Checkout.address))
async def checkout_address(msg: Message, state: FSMContext):
    text = (msg.text or "").strip()
    if len(text) < 5:
        await msg.answer("اكتب عنوانًا أوضح من فضلك — الحي وعلامة قريبة.")
        return
    await state.update_data(address=text[:300])
    await state.set_state(Checkout.phone)
    await msg.answer("📱 اكتب رقم هاتفك للتواصل عند التوصيل:")


@dp.message(StateFilter(Checkout.phone))
async def checkout_phone(msg: Message, state: FSMContext):
    text = re.sub(r"[\s\-]", "", msg.text or "")
    if not re.fullmatch(r"\+?\d{7,15}", text):
        await msg.answer("الرقم غير صحيح — اكتب من 7 إلى 15 رقمًا فقط.")
        return
    await state.update_data(phone=text)
    await state.set_state(Checkout.note)
    await msg.answer(
        "📝 أي ملاحظة على الطلب؟ (سكر زيادة، بدون ثلج…) أو اضغط تخطي.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="تخطي", callback_data="skip_note")
        ]]),
    )


async def go_confirm(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    await state.set_state(Checkout.confirm)
    uid = message.chat.id
    items = db.cart_items(uid)
    total = db.cart_total(uid)
    fee = int(db.get_setting("delivery_fee", "0"))
    lines = "\n".join(f"• {html.escape(i['name'])} × {i['qty']} — {money(i['sum'])}" for i in items)
    text = (
        "🧾 <b>تأكيد الطلب</b>\n\n" + lines +
        f"\n\nالمجموع: {money(total)}\nالتوصيل: {money(fee)}\n"
        f"الإجمالي: <b>{money(total + fee)}</b>\n\n"
        f"📍 {html.escape(data.get('address', ''))}\n"
        f"📱 {html.escape(data.get('phone', ''))}\n"
        + (f"📝 {html.escape(data.get('note', ''))}" if data.get("note") else "")
    )
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ تأكيد الطلب", callback_data="confirm_order")],
        [InlineKeyboardButton(text="❌ إلغاء", callback_data="home")],
    ]))


@dp.callback_query(F.data == "skip_note", StateFilter(Checkout.note))
async def checkout_skip_note(cb: CallbackQuery, state: FSMContext):
    await state.update_data(note="")
    await go_confirm(cb.message, state)
    await cb.answer()


@dp.message(StateFilter(Checkout.note))
async def checkout_note(msg: Message, state: FSMContext):
    await state.update_data(note=(msg.text or "").strip()[:300])
    await go_confirm(msg, state)


@dp.callback_query(F.data == "confirm_order", StateFilter(Checkout.confirm))
async def checkout_confirm(cb: CallbackQuery, state: FSMContext):
    uid = cb.from_user.id
    items = db.cart_items(uid)
    if not items:
        await cb.answer("السلة فاضية", show_alert=True)
        await state.clear()
        return
    data = await state.get_data()
    fee = int(db.get_setting("delivery_fee", "0"))
    total = db.cart_total(uid) + fee
    username = cb.from_user.username or cb.from_user.full_name
    oid = db.create_order(
        uid, username, items, total,
        data.get("address", ""), data.get("phone", ""), data.get("note", ""),
    )
    db.cart_clear(uid)
    await state.clear()
    o = db.order(oid)
    await cb.message.edit_text(
        f"✅ <b>تم استلام طلبك #{oid}</b>\n\n"
        f"سنبدأ التحضير حالًا، والدفع نقدًا عند التوصيل — {money(total)}.\n"
        "تابع الحالة من «طلباتي».",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📦 طلباتي", callback_data="track")],
            [InlineKeyboardButton(text="🏠 القائمة", callback_data="home")],
        ]),
    )
    await notify_admins(o)
    await cb.answer("تم الطلب ✅")


@dp.message(Command("cancel"))
async def cancel(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer("أُلغي الإجراء. رجعناك للقائمة.", reply_markup=home_kb())


# ------------------------------------------------------------------ admin
@dp.message(Command("admin"))
async def admin(msg: Message):
    if not is_admin(msg.from_user.id):
        return
    await msg.answer("⚙️ <b>لوحة الإدارة</b>", reply_markup=admin_kb())


@dp.callback_query(F.data == "adm:prod")
async def adm_products(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("للمشرف فقط", show_alert=True)
        return
    rows = []
    for p in db.all_products():
        mark = "🟢" if p["active"] else "🔴"
        rows.append([
            InlineKeyboardButton(
                text=f"{mark} {p['name']} — {money(p['price'])}",
                callback_data=f"adm:one:{p['id']}"),
        ])
    rows.append([InlineKeyboardButton(text="🏠 رجوع", callback_data="home")])
    await cb.message.edit_text("📋 <b>المنتجات</b>\n🟢 متاح · 🔴 موقوف",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@dp.callback_query(F.data == "adm:price")
async def adm_price_list(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("للمشرف فقط", show_alert=True)
        return
    rows = [
        [InlineKeyboardButton(text=f"{p['name']} — {money(p['price'])}",
                              callback_data=f"adm:setprice:{p['id']}")]
        for p in db.all_products()
    ]
    rows.append([InlineKeyboardButton(text="🏠 رجوع", callback_data="home")])
    await cb.message.edit_text("✏️ <b>تعديل الأسعار</b>\n\nاختر المنتج:",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@dp.callback_query(F.data.startswith("adm:one:"))
async def adm_one(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("للمشرف فقط", show_alert=True)
        return
    pid = int(cb.data.split(":")[2])
    p = db.product(pid)
    if not p:
        await cb.answer("غير موجود", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ تعديل السعر", callback_data=f"adm:setprice:{pid}")],
        [InlineKeyboardButton(
            text="⏸ إيقاف" if p["active"] else "▶️ تفعيل",
            callback_data=f"adm:tog:{pid}")],
        [InlineKeyboardButton(text="⬅️ المنتجات", callback_data="adm:prod")],
    ])
    await cb.message.edit_text(
        f"<b>{html.escape(p['name'])}</b> — {html.escape(p['category'])}\n"
        f"{html.escape(p['description'])}\n\n"
        f"السعر: <b>{money(p['price'])}</b>\n"
        f"الحالة: {'متاح' if p['active'] else 'موقوف'}",
        reply_markup=kb,
    )
    await cb.answer()


@dp.callback_query(F.data.startswith("adm:tog:"))
async def adm_toggle(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("للمشرف فقط", show_alert=True)
        return
    pid = int(cb.data.split(":")[2])
    p = db.product(pid)
    db.set_active(pid, not p["active"])
    await cb.answer("تم التحديث")
    await adm_one(cb)


@dp.callback_query(F.data.startswith("adm:setprice:"))
async def adm_price_start(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("للمشرف فقط", show_alert=True)
        return
    pid = int(cb.data.split(":")[2])
    await state.set_state(EditPrice.value)
    await state.update_data(pid=pid)
    p = db.product(pid)
    await cb.message.edit_text(
        f"✏️ السعر الحالي لـ «{html.escape(p['name'])}»: {money(p['price'])}\n\n"
        "اكتب السعر الجديد بالأرقام:"
    )
    await cb.answer()


@dp.message(StateFilter(EditPrice.value))
async def adm_price_set(msg: Message, state: FSMContext):
    if not is_admin(msg.from_user.id):
        return
    digits = re.sub(r"[^\d]", "", msg.text or "")
    if not digits:
        await msg.answer("اكتب رقمًا صحيحًا.")
        return
    data = await state.get_data()
    pid = data.get("pid")
    db.set_price(pid, int(digits))
    await state.clear()
    p = db.product(pid)
    await msg.answer(f"✅ صار سعر «{html.escape(p['name'])}» {money(p['price'])}.",
                     reply_markup=admin_kb())


@dp.callback_query(F.data == "adm:add")
async def adm_add(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("للمشرف فقط", show_alert=True)
        return
    await state.set_state(AddProduct.category)
    rows = [[InlineKeyboardButton(text=c, callback_data=f"admcat:{i}")]
            for i, c in enumerate(db.CATEGORIES)]
    await cb.message.edit_text("➕ <b>منتج جديد</b>\n\nاختر القسم:",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@dp.callback_query(F.data.startswith("admcat:"), StateFilter(AddProduct.category))
async def adm_add_cat(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("للمشرف فقط", show_alert=True)
        return
    category = db.CATEGORIES[int(cb.data.split(":")[1])]
    await state.update_data(category=category)
    await state.set_state(AddProduct.name)
    await cb.message.edit_text(f"القسم: {category}\n\nاكتب اسم المنتج:")
    await cb.answer()


@dp.message(StateFilter(AddProduct.name))
async def adm_add_name(msg: Message, state: FSMContext):
    name = (msg.text or "").strip()
    if len(name) < 2:
        await msg.answer("اسم المنتج قصير — اكتبه من جديد.")
        return
    await state.update_data(name=name[:80])
    await state.set_state(AddProduct.price)
    await msg.answer("اكتب السعر بالأرقام (مثال: 2500):")


@dp.message(StateFilter(AddProduct.price))
async def adm_add_price(msg: Message, state: FSMContext):
    digits = re.sub(r"[^\d]", "", msg.text or "")
    if not digits:
        await msg.answer("السعر لازم رقم.")
        return
    await state.update_data(price=int(digits))
    await state.set_state(AddProduct.description)
    await msg.answer("وصف قصير للمنتج (أو «-» إذا ما تحب وصف):")


@dp.message(StateFilter(AddProduct.description))
async def adm_add_desc(msg: Message, state: FSMContext):
    desc = (msg.text or "").strip()
    if desc == "-":
        desc = ""
    data = await state.get_data()
    pid = db.add_product(data["category"], data["name"], desc[:200], data["price"])
    await state.clear()
    p = db.product(pid)
    await msg.answer(
        f"✅ أُضيف «{html.escape(p['name'])}» في {html.escape(p['category'])} بسعر {money(p['price'])}.",
        reply_markup=admin_kb(),
    )


@dp.callback_query(F.data == "adm:orders")
async def adm_orders(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("للمشرف فقط", show_alert=True)
        return
    orders = db.pending_orders()
    if not orders:
        await cb.message.edit_text("🧾 ما في طلبات جارية الآن.", reply_markup=admin_kb())
        await cb.answer()
        return
    rows = [
        [InlineKeyboardButton(
            text=f"#{o['id']} — {db.STATUS_LABELS.get(o['status'], o['status'])} — {money(o['total'])}",
            callback_data=f"adm:ord:{o['id']}")]
        for o in orders
    ]
    rows.append([InlineKeyboardButton(text="🏠 رجوع", callback_data="home")])
    await cb.message.edit_text("🧾 <b>الطلبات الجارية</b>",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@dp.callback_query(F.data.startswith("adm:ord:"))
async def adm_order(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("للمشرف فقط", show_alert=True)
        return
    o = db.order(int(cb.data.split(":")[2]))
    if not o:
        await cb.answer("غير موجود", show_alert=True)
        return
    await cb.message.edit_text(
        order_text(o) + f"\n\nالعميل: {html.escape(o['username'])}",
        reply_markup=status_kb(o["id"]),
    )
    await cb.answer()


@dp.callback_query(F.data.startswith("st:"))
async def set_status(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("للمشرف فقط", show_alert=True)
        return
    _, raw_id, status = cb.data.split(":")
    oid = int(raw_id)
    if status not in db.STATUS_LABELS:
        await cb.answer("حالة غير معروفة")
        return
    db.set_status(oid, status)
    o = db.order(oid)
    await cb.answer(f"#{oid}: {db.STATUS_LABELS[status]}")
    try:
        await bot.send_message(
            o["user_id"],
            f"🔔 <b>تحديث طلب #{oid}</b>\nالحالة الآن: {db.STATUS_LABELS[status]}",
        )
    except Exception:
        pass


@dp.callback_query(F.data == "adm:delivery")
async def adm_delivery(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("للمشرف فقط", show_alert=True)
        return
    await state.set_state(Delivery.fee)
    await cb.message.edit_text(
        f"🚚 رسوم التوصيل الحالية: {money(int(db.get_setting('delivery_fee', '0')))}\n\n"
        "اكتب الرسوم الجديدة بالأرقام:"
    )
    await cb.answer()


@dp.message(StateFilter(Delivery.fee))
async def adm_delivery_fee(msg: Message, state: FSMContext):
    if not is_admin(msg.from_user.id):
        return
    digits = re.sub(r"[^\d]", "", msg.text or "")
    if not digits:
        await msg.answer("اكتب رقمًا.")
        return
    db.set_setting("delivery_fee", digits)
    await state.set_state(Delivery.text)
    await msg.answer("الآن اكتب نص التوصيل الذي يظهر للعملاء (المناطق والأوقات):")


@dp.message(StateFilter(Delivery.text))
async def adm_delivery_text(msg: Message, state: FSMContext):
    if not is_admin(msg.from_user.id):
        return
    db.set_setting("delivery_text", (msg.text or "").strip()[:500])
    await state.clear()
    await msg.answer("✅ تحدّثت إعدادات التوصيل.", reply_markup=admin_kb())


# ------------------------------------------------------------------ fallback
@dp.message()
async def fallback(msg: Message):
    await msg.answer("استخدم الأزرار للتنقل، أو /start للبداية.", reply_markup=home_kb())


# ------------------------------------------------------------------ runtime
async def _run_polling() -> None:
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


async def _run_webhook() -> None:
    from aiohttp import web
    from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

    app = web.Application()
    app.router.add_get("/", lambda _r: web.Response(text="ok"))
    SimpleRequestHandler(dispatcher=dp, bot=bot).register(app, path="/webhook")
    setup_application(app, dp, bot=bot)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()

    await bot.set_webhook(f"{WEBHOOK_URL}/webhook", drop_pending_updates=True)
    print(f"webhook set: {WEBHOOK_URL}/webhook on :{PORT}", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("CAFE_BOT_TOKEN is not set")
    asyncio.run(_run_webhook() if WEBHOOK_URL else _run_polling())
