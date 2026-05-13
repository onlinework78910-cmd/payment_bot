import os
import re
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, filters, ContextTypes
)

load_dotenv()
TOKEN = os.getenv("TOKEN")
TEAM_CHAT_ID = int(os.getenv("TEAM_CHAT_ID"))
OWNER_ID = int(os.getenv("OWNER_ID"))

# كلمات دالة على إن الرسالة تحويل فعلي
TRANSFER_KEYWORDS = [
    "تم استلام مبلغ", "تم تحويل مبلغ", "تم إرسال مبلغ",
    "تم الاستلام", "تم التحويل",
    "VF-Cash", "e& money", "Etisalat", "InstaPay",
    "فودافون كاش", "اتصالات كاش", "انستا باي",
    "EGP", "جنيه"
]

# كلمات تحديد نوع المحفظة من محتوى الرسالة
WALLET_PATTERNS = {
    "VF-Cash":   ["VF-Cash", "vf-cash", "فودافون كاش", "vodafone cash"],
    "e& money":  ["e& money", "e&money", "اتصالات كاش", "etisalat"],
    "InstaPay":  ["InstaPay", "instapay", "انستا باي", "insta pay"],
}

# SMS بيتخزن هنا في الميموري
received_sms = []


def detect_wallet(text):
    """تحديد نوع المحفظة من محتوى الرسالة"""
    text_lower = text.lower()
    for wallet_key, patterns in WALLET_PATTERNS.items():
        for pattern in patterns:
            if pattern.lower() in text_lower:
                return wallet_key
    return None


def is_transfer_sms(text):
    """تحقق إن الرسالة دي SMS تحويل فعلي"""
    return any(kw in text for kw in TRANSFER_KEYWORDS)


def parse_sms(text):
    """استخراج المبلغ ورقم المُحوِّل من نص الـ SMS"""

    # استخراج المبلغ
    amount = re.search(r'مبلغ\s+(\d+(?:\.\d+)?)\s*جنيه', text)
    if not amount:
        amount = re.search(r'(\d+(?:\.\d+)?)\s*جنيه', text)
    if not amount:
        amount = re.search(r'EGP\s*(\d+(?:\.\d+)?)', text)
    if not amount:
        amount = re.search(r'(\d+(?:\.\d+)?)\s*EGP', text)
    amount = amount.group(1) if amount else "غير محدد"

    # استخراج رقم المُحوِّل
    # صيغة فودافون: "من رقم 01XXXXXXXXX"
    sender_num = re.search(r'من رقم\s+(01\d{9})', text)
    if not sender_num:
        # صيغة انستا باي / اتصالات
        sender_num = re.search(r'from\s+(01\d{9})', text, re.IGNORECASE)
    if not sender_num:
        # أي رقم 11 خانة يبدأ بـ 01 في النص
        all_numbers = re.findall(r'(01\d{9})', text)
        # خد أول رقم (المُحوِّل عادةً بييجي قبل رقم المحفظة)
        sender_num_val = all_numbers[0] if all_numbers else "غير محدد"
        return amount, sender_num_val

    sender_num = sender_num.group(1) if sender_num else "غير محدد"
    return amount, sender_num


def find_matching_sms(sender_key, client_number):
    """البحث عن SMS مطابق للمحفظة ورقم العميل"""
    clean_number = re.sub(r'\D', '', client_number)

    for sms in reversed(received_sms):
        # لو sender_key محدد، تحقق من المحفظة
        if sender_key:
            detected = detect_wallet(sms)
            if detected != sender_key:
                continue
        # تحقق إن رقم العميل موجود في الـ SMS
        if clean_number in sms:
            return sms

    return None


# ====== /check ======
async def check(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.chat_id != TEAM_CHAT_ID:
        return

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📱 فودافون كاش", callback_data="choose_vodafone")],
        [InlineKeyboardButton("📲 اتصالات كاش", callback_data="choose_etisalat")],
        [InlineKeyboardButton("💳 انستا باي",   callback_data="choose_instapay")],
    ])
    await update.message.reply_text(
        "اختار المحفظة اللي التحويل جاي منها:",
        reply_markup=keyboard
    )


# ====== اختيار المحفظة ======
async def choose_wallet(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    wallet_key = query.data.replace("choose_", "")

    wallet_map = {
        "vodafone": ("فودافون كاش 📱", "VF-Cash"),
        "etisalat": ("اتصالات كاش 📲", "e& money"),
        "instapay": ("انستا باي 💳",   "InstaPay"),
    }

    wallet_name, sender_key = wallet_map.get(wallet_key, ("غير محدد", ""))

    context.chat_data["wallet_name"] = wallet_name
    context.chat_data["sender_key"] = sender_key
    context.chat_data["waiting_number"] = True
    context.chat_data["waiting_screenshot"] = False

    await query.edit_message_text(
        f"✅ اخترت {wallet_name}\n\n"
        f"دلوقتي ابعت رقم موبايل العميل اللي حول منه 👇\n"
        f"مثال: 01012345678"
    )


# ====== استقبال الرسائل من جروب الفريق ======
async def handle_team_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # الـ handler دا شغال بس في جروب الفريق
    if update.message.chat_id != TEAM_CHAT_ID:
        return

    # ====== استقبال رقم العميل ======
    if context.chat_data.get("waiting_number") and update.message.text:
        client_number = update.message.text.strip()
        client_number_clean = re.sub(r'\D', '', client_number)

        if len(client_number_clean) != 11 or not client_number_clean.startswith("01"):
            await update.message.reply_text(
                "⚠️ الرقم مش صح، ابعت رقم موبايل صحيح (11 رقم يبدأ بـ 01)"
            )
            return

        context.chat_data["client_number"] = client_number_clean
        context.chat_data["waiting_number"] = False
        context.chat_data["waiting_screenshot"] = True

        await update.message.reply_text(
            f"✅ تم حفظ الرقم: `{client_number_clean}`\n\n"
            f"دلوقتي ابعت سكرين شوت الإيصال 👇",
            parse_mode="Markdown"
        )
        return

    # ====== استقبال السكرين شوت ======
    if context.chat_data.get("waiting_screenshot") and update.message.photo:
        wallet_name = context.chat_data.get("wallet_name", "غير محدد")
        sender_key  = context.chat_data.get("sender_key", "")
        client_number = context.chat_data.get("client_number", "")

        matching_sms = find_matching_sms(sender_key, client_number)

        if matching_sms:
            amount, sender_num = parse_sms(matching_sms)
            await update.message.reply_text(
                f"✅ *تم تأكيد التحويل!*\n\n"
                f"💳 المحفظة: {wallet_name}\n"
                f"💰 المبلغ: {amount} جنيه\n"
                f"📱 رقم المُحوِّل: `{sender_num}`",
                parse_mode="Markdown"
            )
        else:
            await update.message.reply_text(
                f"❌ *مفيش تحويل مؤكد!*\n\n"
                f"📋 المحفظة: {wallet_name}\n"
                f"📱 الرقم المبعوت: `{client_number}`\n\n"
                f"تأكد إن الـ SMS وصل للأونر أولاً ✋",
                parse_mode="Markdown"
            )

        # reset
        context.chat_data["waiting_screenshot"] = False
        context.chat_data["wallet_name"] = ""
        context.chat_data["sender_key"] = ""
        context.chat_data["client_number"] = ""
        return


# ====== استقبال SMS من شات الأونر ======
async def handle_owner_sms(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # مش بنتحقق من الـ OWNER_ID لأن الرسالة بتيجي من الـ Forwarder عبر البوت نفسه
    text = update.message.text or ""
    if not text:
        return

    if not is_transfer_sms(text):
        return  # مش رسالة تحويل، اتجاهلها بصمت

    received_sms.append(text)

    amount, sender_num = parse_sms(text)
    wallet = detect_wallet(text) or "غير محدد"
    wallet_names = {
        "VF-Cash":  "فودافون كاش 📱",
        "e& money": "اتصالات كاش 📲",
        "InstaPay": "انستا باي 💳",
    }

    await update.message.reply_text(
        f"✅ *SMS اتسجل بنجاح*\n\n"
        f"💳 المحفظة: {wallet_names.get(wallet, wallet)}\n"
        f"💰 المبلغ: {amount} جنيه\n"
        f"📱 رقم المُحوِّل: `{sender_num}`",
        parse_mode="Markdown"
    )


# ====== عرض كل الـ SMS المسجلة (للأونر بس) ======
async def list_sms(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.id != OWNER_ID:
        return

    if not received_sms:
        await update.message.reply_text("📭 مفيش SMS مسجلة دلوقتي.")
        return

    msg = f"📋 *SMS المسجلة ({len(received_sms)}):*\n\n"
    for i, sms in enumerate(received_sms[-10:], 1):  # آخر 10 رسائل بس
        amount, num = parse_sms(sms)
        msg += f"{i}. {num} ← {amount} جنيه\n"

    await update.message.reply_text(msg, parse_mode="Markdown")


# ====== مسح الـ SMS القديمة (للأونر بس) ======
async def clear_sms(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.id != OWNER_ID:
        return

    count = len(received_sms)
    received_sms.clear()
    await update.message.reply_text(f"🗑️ تم مسح {count} رسالة SMS.")


def main():
    app = Application.builder().token(TOKEN).build()

    # أوامر
    app.add_handler(CommandHandler("check", check))
    app.add_handler(CommandHandler("list", list_sms))
    app.add_handler(CommandHandler("clear", clear_sms))

    # Callback للأزرار
    app.add_handler(CallbackQueryHandler(choose_wallet, pattern="^choose_"))

    # رسائل الجروب (نصوص وصور)
    app.add_handler(MessageHandler(
        (filters.TEXT | filters.PHOTO) & ~filters.COMMAND & filters.Chat(TEAM_CHAT_ID),
        handle_team_message
    ))

    # رسائل الأونر / الـ Forwarder (SMS) - من أي chat
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        handle_owner_sms
    ))

    print("✅ البوت شغال...")
    app.run_polling()


main()