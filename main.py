from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
import os
import time
import httpx
import re
import uvicorn  # 👈 uvicorn ကို import လုပ်လိုက်ပါပြီ
from contextlib import asynccontextmanager
from telegram import Bot, InputMediaPhoto, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, CallbackQueryHandler
from telegram import Update

# 🔑 CONFIGURATION (Render ရဲ့ Environment Variables ကနေ ဖတ်ပါမယ်)
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "8286574137:AAHV-XobNNYDL7gl7eahaMhe4Hwx0PnA56U") 
ADMIN_ID = int(os.getenv("ADMIN_ID", 1727614426))       
DOWNLOAD_DIR = "tiktok_downloads"
USERS_FILE = "registered_users.txt"

if not os.path.exists(DOWNLOAD_DIR):
    os.makedirs(DOWNLOAD_DIR)

user_cooldowns = {}
COOLDOWN_TIME = 10  

def remove_file(path: str):
    if os.path.exists(path):
        try: os.remove(path)
        except Exception: pass

async def fetch_tiktok_data(tiktok_url: str):
    async with httpx.AsyncClient(timeout=20.0) as client:
        try:
            response = await client.get(f"https://www.tikwm.com/api/?url={tiktok_url}")
            if response.status_code == 200:
                return response.json().get("data", {})
        except Exception: pass
    return None

# ----------------------------------------------------------------
# 🤖 TELEGRAM BOT LOGIC
# ----------------------------------------------------------------

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.message.from_user.id)
    if os.path.exists(USERS_FILE):
        with open(USERS_FILE, "r") as f: users = f.read().splitlines()
    else: users = []

    if user_id not in users:
        with open(USERS_FILE, "a") as f: f.write(user_id + "\n")

    await update.message.reply_text(
        "👋 မင်္ဂလာပါဗျာ! TikGo Downloader မှ ကြိုဆိုပါတယ်။\n\n"
        "🤖 ကျွန်တော်က TikTok ဗီဒီယိုများနှင့် ဓာတ်ပုံများကို Watermark မပါဘဲ လုံးဝ အခမဲ့ ဒေါင်းလုဒ်ဆွဲပေးနိုင်ပါသည်။\n"
        "📥 TikTok Link ကို ပို့ပေးလိုက်ပါဗျာ।"
    )

async def count_users_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.from_user.id != ADMIN_ID: return 
    total = len(open(USERS_FILE).read().splitlines()) if os.path.exists(USERS_FILE) else 0
    await update.message.reply_text(f"📊 စုစုပေါင်း အသုံးပြုသူ: {total} ယောက် ရှိပါပြီ။")

async def handle_telegram_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    url = update.message.text.strip()

    current_time = time.time()
    if user_id in user_cooldowns and (current_time - user_cooldowns[user_id]) < COOLDOWN_TIME:
        await update.message.reply_text("🛑 Spam ကာကွယ်ရန် ၁၀ စက္ကန့် စောင့်ပြီးမှ ထပ်ပို့ပေးပါဗျာ။")
        return

    if not re.match(r"^https?:\/\/(www\.|vm\.|vt\.)?tiktok\.com\/.*", url):
        await update.message.reply_text("❌ font_color=red[မှားယွင်းနေပါသည်။] TikTok Link အစစ်ကိုသာ ပို့ပေးပါ။")
        return

    user_cooldowns[user_id] = current_time
    status_message = await update.message.reply_text("⚡ Tiktok Link ကို စစ်ဆေးနေပါပြီ...")

    try:
        res_data = await fetch_tiktok_data(url)
        if not res_data:
            await status_message.edit_text("❌ မင်းပို့တာကို ရှာမတွေ့ဘူး။")
            return

        title = res_data.get("title", "TikTok Media")
        images = res_data.get("images", [])

        # 📸 Case 1: Photo Slide
        if images and len(images) > 0:
            await status_message.edit_text("📸 TikTok ပုံများကို Watermark မပါဘဲ Album ပြင်ဆင်နေပါပြီ...")
            media_group = [InputMediaPhoto(media=img_url, caption=title[:100] if i==0 else "") for i, img_url in enumerate(images[:10])]
            await update.message.reply_media_group(media=media_group)
            await status_message.delete()
            return

        # 🎥 Case 2: Video
        video_url = res_data.get("play") or res_data.get("wmplay")
        audio_url = res_data.get("music_info", {}).get("play") 

        if video_url:
            safe_title = "".join([c for c in title if c.isalnum() or c==' ']).replace(' ', '_')[:20]
            actual_filename = os.path.join(DOWNLOAD_DIR, f"tg_{user_id}_{safe_title}.mp4")

            async with httpx.AsyncClient() as client:
                async with client.stream("GET", video_url) as r:
                    with open(actual_filename, "wb") as f:
                        async for chunk in r.aiter_bytes(): f.write(chunk)

            if os.path.exists(actual_filename):
                await status_message.edit_text("📤 Video ကို ပို့ပေးနေပါပြီ...")
                
                # 💎 Inline Buttons များ ပြင်ဆင်ခြင်း
                keyboard = [
                    [
                        InlineKeyboardButton("❤️ Original TikTok", url=url),
                        InlineKeyboardButton("📲 Share Link", url=f"https://t.me/share/url?url={url}")
                    ]
                ]
                
                if audio_url:
                    keyboard.append([InlineKeyboardButton("🎵 Get Sound", callback_data=f"get_audio_{safe_title[:10]}")])
                    context.bot_data[f"audio_{safe_title[:10]}"] = audio_url

                reply_markup = InlineKeyboardMarkup(keyboard)

                with open(actual_filename, 'rb') as video_file:
                    await update.message.reply_video(
                        video=video_file, 
                        caption=f"📝 {title[:100]}\n\n⚡ Powered by @{context.bot.username}",
                        reply_markup=reply_markup
                    )
                
                await status_message.delete()
                remove_file(actual_filename)
            else:
                await status_message.edit_text("❌ Download ဆွဲရန် ပျက်ကွက်ပါသည်။")
        else:
            await status_message.edit_text("❌ Download လုပ်ရန် ဗီဒီယို Format ရှာမတွေ့ပါ။")
    except Exception as e:
        await status_message.edit_text(f"❌ ချို့ယွင်းချက် ရှိသွားပါသည်: {str(e)}")

async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer() 

    if query.data.startswith("get_audio_"):
        audio_key = query.data.replace("get_audio_", "audio_")
        audio_url = context.bot_data.get(audio_key)

        if not audio_url:
            await query.message.reply_text("❌ ဒီ Audio File သက်တမ်းကုန်သွားပါပြီ။")
            return

        status = await query.message.reply_text("🎵 သီချင်းဖိုင် (MP3) ကို ပြင်ဆင်နေပါပြီ...")
        
        try:
            audio_filename = os.path.join(DOWNLOAD_DIR, f"sound_{query.from_user.id}_{int(time.time())}.mp3")
            async with httpx.AsyncClient() as client:
                r = await client.get(audio_url)
                with open(audio_filename, "wb") as f: f.write(r.content)

            with open(audio_filename, 'rb') as audio_file:
                await query.message.reply_audio(audio=audio_file, caption="🎵 TikTok Background Audio MP3")
            
            await status.delete()
            remove_file(audio_filename)
        except Exception:
            await status.edit_text("❌ သီချင်းဖိုင် ပို့ပေးရန် ပျက်ကွက်သွားပါသည်။")

# 🚀 FastAPI Lifespan
@asynccontextmanager
async def lifespan(app: FastAPI):
    print("🚀 Starting Secure Server and Telegram Bot...")
    bot_app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    
    bot_app.add_handler(CommandHandler("start", start_command))
    bot_app.add_handler(CommandHandler("users", count_users_command))
    bot_app.add_handler(CallbackQueryHandler(handle_callback_query)) 
    bot_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_telegram_message))
    
    await bot_app.initialize()
    await bot_app.start()
    await bot_app.updater.start_polling()
    print("🤖 Telegram Bot is running safely in background...")
    
    app.state.bot_app = bot_app
    yield  
    await app.state.bot_app.updater.stop()
    await app.state.bot_app.stop()
    await app.state.bot_app.shutdown()

app = FastAPI(title="Secure TikTok Downloader API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"]
)

# 🌐 WEB APP ENDPOINTS 
@app.get("/")
async def root():
    return {"status": "running", "message": "TikTok Downloader Bot API is Live!"}

class DownloadRequest(BaseModel):
    url: str

@app.post("/api/tiktok/download")
async def download_tiktok(request: DownloadRequest, background_tasks: BackgroundTasks):
    tiktok_regex = r"^https?:\/\/(www\.|vm\.|vt\.)?tiktok\.com\/.*"
    if not re.match(tiktok_regex, request.url.strip()):
        raise HTTPException(status_code=400, detail="Invalid TikTok URL format")

    try:
        res_data = await fetch_tiktok_data(request.url.strip())
        if not res_data:
            raise HTTPException(status_code=400, detail="Failed to fetch data from TikTok.")

        images = res_data.get("images", [])
        if images and len(images) > 0:
            return {"type": "photos", "title": res_data.get("title"), "data": images[:10]}

        video_url = res_data.get("play") or res_data.get("wmplay")
        if not video_url:
            raise HTTPException(status_code=400, detail="No downloadable format found.")

        safe_title = "".join([c for c in res_data.get("title", "video") if c.isalnum() or c==' ']).replace(' ', '_')[:20]
        actual_filename = os.path.join(DOWNLOAD_DIR, f"web_{safe_title}.mp4")

        async with httpx.AsyncClient() as client:
            async with client.stream("GET", video_url) as r:
                with open(actual_filename, "wb") as f:
                    async for chunk in r.aiter_bytes(): f.write(chunk)

        if os.path.exists(actual_filename):
            background_tasks.add_task(remove_file, actual_filename)
            return FileResponse(path=actual_filename, filename=f"{safe_title}.mp4", media_type='video/mp4')
        else:
            raise HTTPException(status_code=500, detail="File process failed on server.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# 👈 Render ပေါ်မှာ Port ပွင့်ပြီး Run ဖို့အတွက် ဖြည့်စွက်ချက်
if __name__ == "__main__":
    port = int(os.getenv("PORT", 8000))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)