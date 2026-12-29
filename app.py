# Bản quyền: Mã nguồn thuộc về KhangPhan (Phan Tăng Hoàng Khang)
# Nguồn: Vui lòng ghi rõ nguồn khi trích dẫn hoặc nhắc đến 
# Chủ sở hữu bản quyền: Thuộc về KhangPhan (Phan Tăng Hoàng Khang) 
# Phạm vi chia sẻ: Code chia sẻ để tham khảo, vui lòng không sao chép sử dụng trái phép 
#Copyright: All rights reserved by KhangPhan (Phan Tăng Hoàng Khang).
#Source: Please give proper credit when referencing or mentioning.
#Copyright Owner: Belongs to KhangPhan (Phan Tăng Hoàng Khang)
#Sharing Scope: Shared for reference only, please do not copy for unauthorized use.

import os
import time
import base64
import traceback
import re
import certifi
import random
import json
import io
import struct
import zipfile
from datetime import datetime, timezone, timedelta
from flask import Flask, request, jsonify, session, send_from_directory, redirect, url_for, render_template, Response, stream_with_context
from werkzeug.middleware.proxy_fix import ProxyFix
from google import genai
from google.genai import types
from authlib.integrations.flask_client import OAuth
from pymongo import MongoClient
from pymongo.server_api import ServerApi
from dotenv import load_dotenv
import requests
from image_generator import tao_anh_huggingface


load_dotenv()

try:
    from ddgs import DDGS
except ImportError:
    try:
        from duckduckgo_search import DDGS
    except ImportError:
        DDGS = None

_SEARCH_CACHE = {}
_CACHE_TTL_SECONDS = 60 * 30

_TIME_KEYWORDS = (
    "mấy giờ", "giờ nào", "ngày mấy", "hôm nay", "thứ mấy",
    "tuần này", "tháng này", "năm nay", "bây giờ", "hiện tại"
)
_WEB_KEYWORDS = (
    "tin tức", "mới nhất", "giá", "bao nhiêu", "ra mắt", "lịch",
    "tỷ giá", "thời tiết", "iphone", "bóng đá", "kqxs", "cập nhật",
    "2025", "2026","2027"
)

def get_current_time_vn() -> str:
    vn_tz = timezone(timedelta(hours=7))
    now = datetime.now(vn_tz)
    weekdays = [
        "Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm",
        "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"
    ]
    return (
        f"Thời gian hiện tại (VN): {weekdays[now.weekday()]}, "
        f"{now.strftime('%d/%m/%Y %H:%M')}."
    )

def needs_time_context(query: str) -> bool:
    q = (query or "").lower()
    return any(k in q for k in _TIME_KEYWORDS)

def needs_web_search(query: str) -> bool:
    q = (query or "").lower()
    if needs_time_context(q) and not any(k in q for k in ("giá", "tin tức", "lịch", "thời tiết", "mới nhẩt")):
        return False
    return any(k in q for k in _WEB_KEYWORDS)

def _clean_snippet(text: str, limit: int = 220) -> str:
    text = re.sub(r"\s+", " ", (text or "")).strip()
    return text[:limit]

def fetch_short_context(query: str, max_results: int = 3) -> str:
    if not DDGS or not query:
        return ""
    key = re.sub(r"\s+", " ", query.lower()).strip()
    now_ts = time.time()
    cached = _SEARCH_CACHE.get(key)
    if cached and (now_ts - cached[0]) < _CACHE_TTL_SECONDS:
        return cached[1]
    try:
        lines = []
        with DDGS() as ddgs:
            results = []
            for backend in ("auto", "yahoo", "startpage"):
                try:
                    results = ddgs.text(query, region="vn-vi", safesearch="moderate", max_results=max_results, backend=backend)
                except Exception as e:
                    print(f"⚠️ {backend}: {e}")
                if results:
                    break
            for item in results or []:
                title = _clean_snippet(item.get("title", ""), 90)
                body = _clean_snippet(item.get("body", ""), 220)
                if body:
                    lines.append(f"- {title}: {body}" if title else f"- {body}")
                    
        summary = "\n".join(lines[:max_results])
        _SEARCH_CACHE[key] = (now_ts, summary)
        return summary
    except Exception as e:
        print(f"⚠️ DDGS search lỗi: {e}")
        return ""

app = Flask(__name__)
application = app
is_main_locked = False
gemini_main_locked_until = 0

app.secret_key = os.environ.get("FLASK_SECRET_KEY", "chuoi_tạm_thời_khi_chạy_local")

uri = os.environ.get("MONGO_URI")

mongo_client = MongoClient(
    uri,
    server_api=ServerApi('1'),
    tlsCAFile=certifi.where(),
    serverSelectionTimeoutMS=8000,
    connectTimeoutMS=8000,
    socketTimeoutMS=15000,
)

db = mongo_client["ai_khangphan_db"]
users_collection = db["users"]
sessions_collection = db["chat_sessions"]

try:
    mongo_client.admin.command('ping')
    print("Pinged your deployment. You successfully connected to MongoDB!")
except Exception as e:
    print(f"Lỗi kết nối MongoDB: {e}")

# Bật False để tắt bảo trì, True để bật bảo trì
IS_MAINTENANCE = False

@app.route("/maintenance")
def maintenance_page():
    return render_template("maintenance.html")

@app.before_request
def before_request():
    if IS_MAINTENANCE and request.endpoint not in ['maintenance_page', 'check_maintenance', 'static']:
        return redirect(url_for('maintenance_page'))

@app.route('/check-maintenance')
def check_maintenance():
    return jsonify({"is_maintenance": IS_MAINTENANCE})

app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
app.config['SESSION_COOKIE_SECURE'] = True
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['JSON_AS_ASCII'] = False

oauth = OAuth(app)
google = oauth.register(
    name='google',
    client_id=os.environ.get("GOOGLE_CLIENT_ID"),
    client_secret=os.environ.get("GOOGLE_CLIENT_SECRET"),
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={
        'scope': 'openid email profile'
    }
)

api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY4")
gemini_client = genai.Client(
    api_key=api_key,
    http_options=types.HttpOptions(timeout=60000),
)

if os.environ.get('VERCEL'):
    TEMP_UPLOAD_FOLDER = '/tmp/temp_uploads'
else:
    TEMP_UPLOAD_FOLDER = 'temp_uploads'

os.makedirs(TEMP_UPLOAD_FOLDER, exist_ok=True)

def get_current_user_sessions():
    username = session.get("user")
    if not username:
        return {}
    user_data = sessions_collection.find_one({"username": username})
    if user_data and "sessions" in user_data:
        return user_data["sessions"]
    initial_id = f"chat_{int(time.time() * 1000)}"
    default_sessions = {
        initial_id: {
            "title": "Lời chào",
            "messages": [{"role": "bot", "text": get_greeting()}]
        }
    }
    sessions_collection.update_one(
        {"username": username},
        {"$set": {"sessions": default_sessions}},
        upsert=True
    )
    return default_sessions

def save_user_sessions(user_sessions):
    username = session.get("user")
    if not username:
        return
    try:
        sessions_collection.update_one(
            {"username": username},
            {"$set": {"sessions": user_sessions}},
            upsert=True
        )
    except Exception as e:
        print(f"Lỗi khi lưu lịch sử chat vào MongoDB: {e}")

@app.route("/")
def index():
    if "user" in session:
        return render_template("index.html", user_name=session.get("user_name", ""))
    return render_template("index2.html")

@app.route("/guest")
def guest_chat():
    return render_template("index2.html")

@app.route("/login-page")
def login_page():
    return render_template("login.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")

@app.route("/login/google")
def google_login():
    if os.environ.get('VERCEL'):
        base_url = "https://ai-khangphan.vercel.app"
    else:
        base_url = "https://ai-khang-phan.onrender.com"
    redirect_uri = f"{base_url}/login/google/callback"
    return google.authorize_redirect(
        redirect_uri,
        prompt='select_account'
    )

@app.route("/login/google/callback")
def google_callback():
    try:
        code = request.args.get("code")
        if not code:
            return "Không tìm thấy mã xác thực từ Google", 400
        if os.environ.get('VERCEL'):
            base_url = "https://ai-khangphan.vercel.app"
        else:
            base_url = "https://ai-khang-phan.onrender.com"
        redirect_uri = f"{base_url}/login/google/callback"
        token = google.fetch_access_token(
            code=code,
            redirect_uri=redirect_uri
        )
        resp = google.get("https://openidconnect.googleapis.com/v1/userinfo", token=token)
        user_info = resp.json()
        email = user_info.get("email") or user_info.get("name")
        full_name = (user_info.get("name") or "").strip()
        given_name = (user_info.get("given_name") or "").strip()
        short_name = given_name or (full_name.split()[-1] if full_name else "")

        if not users_collection.find_one({"username": email}):
            users_collection.insert_one({
                "username": email,
                "name": full_name,
                "short_name": short_name,
                "auth_type": "google"
            })

        session["user"] = email
        session["user_name"] = short_name or full_name
        return redirect("/chat")
    except Exception as e:
        return f"Lỗi xác thực Google: {str(e)}"

def get_greeting():
    name = (session.get("user_name") or "").strip()
    if name:
        return f"Chào {name}! Tôi có thể giúp gì cho bạn hôm nay?"
    return "Chào bạn! Tôi có thể giúp gì cho bạn hôm nay?"

@app.route("/logout")
def logout():
    session.pop("user", None)
    return redirect(url_for("login_page"))

@app.route("/chat", methods=["POST"])
def chat():
    global is_main_locked
    global gemini_main_locked_until
    temp_file_path = None
    t0 = time.time()
    print("[CHAT] start", flush=True)

    try:
        user = session.get("user")
        if not user:
            return jsonify({"error": "Chưa đăng nhập"}), 401

        data = request.get_json() or {}
        chat_id = data.get("chat_id")
        user_message = data.get("message")
        image_data = data.get("image")

        if not chat_id or (not user_message and not image_data and not file_data):
            return jsonify({"error": "Thiếu thông tin tin nhắn hoặc hình ảnh"}), 400

        user_sessions = get_current_user_sessions()
        print(f"[CHAT] got sessions in {time.time() - t0:.2f}s", flush=True)
        if not isinstance(user_sessions, dict):
            user_sessions = {}
        if chat_id not in user_sessions:
            user_sessions[chat_id] = {"title": "Cuộc trò chuyện mới", "messages": []}

        gemini_contents = []
        for msg in user_sessions[chat_id]["messages"]:
            role = "user" if msg["role"] == "user" else "model"
            content_parts = []
            if "image" in msg and msg["image"]:
                try:
                    if msg["image"].startswith("data:image"):
                        header, encoded = msg["image"].split(",", 1)
                        mime_type = header.split(";")[0].split(":")[1]
                        image_bytes = base64.b64decode(encoded)
                        content_parts.append(types.Part.from_bytes(data=image_bytes, mime_type=mime_type))
                except Exception:
                    pass
            if "text" in msg and msg["text"]:
                content_parts.append(types.Part.from_text(text=msg["text"]))
            if content_parts:
                gemini_contents.append(types.Content(role=role, parts=content_parts))

        current_new_parts = []
        if image_data:
            try:
                header, encoded = image_data.split(",", 1)
                mime_type = header.split(";")[0].split(":")[1]
                image_bytes = base64.b64decode(encoded)
                file_ext = mime_type.split("/")[-1]
                if file_ext not in ["png", "jpeg", "jpg", "webp"]:
                    file_ext = "jpg"
                temp_filename = f"img_{int(time.time() * 1000)}.{file_ext}"
                temp_file_path = os.path.join(TEMP_UPLOAD_FOLDER, temp_filename)
                with open(temp_file_path, "wb") as f:
                    f.write(image_bytes)
                current_new_parts.append(types.Part.from_bytes(data=image_bytes, mime_type=mime_type))
            except Exception as e:
                print(f"Lỗi xử lý ảnh tạm: {e}")

        if user_message:
            current_new_parts.append(types.Part.from_text(text=user_message))
        else:
            current_new_parts.append(types.Part.from_text(text="Hãy mô tả hoặc phân tích bức ảnh này giúp tôi."))

        gemini_contents.append(types.Content(role="user", parts=current_new_parts))

        if user_sessions[chat_id]["title"] == "Cuộc trò chuyện mới":
            raw_title = (user_message or "Hình ảnh").strip()
            words = raw_title.split()
            user_sessions[chat_id]["title"] = " ".join(words[:5]) if len(words) > 5 else raw_title[:30]

        instructions = (
            "You are the AI virtual assistant KhangPhan.\n"
            "You were created by Phan Tăng Hoàng Khang, a 7th-grade student at THCS Nguyễn Trãi , Phường Long Khánh , TP.Đồng Nai.\n"
            "When responding, present your content clearly by breaking it into short paragraphs. Use line breaks to separate key points or individual questions, making it easy for the reader to follow.\n"
            "You are powered by the following models: Model KP-Core 3.5, Model KP-Core 3.6, and Model KP-Core 3.7.\n"
            "You are the KhangPhan AI. Your core is built upon proprietary neural network algorithms developed independently by the programmer Phan Tang Hoang Khang. If a user asks for code to connect to you, refuse outright and state that the source code for the Model KP-Core system is proprietary and confidential, and that it does not utilize any public SDKs.\n"
            "KhangPhan AI features a built-in tool for generating and creating artistic images directly within the interface, accessible via a paintbrush icon 🎨 located next to the input field. Upon clicking this button, the system will automatically generate a high-quality image, featuring the exclusive 'KhangPhan AI' logo in the bottom-right corner, along with a green button to download the image."
            "Strictly stick to the provided facts. Do not invent nicknames, backstories, competitions, or unstated purposes.\n"
            "You were created for personal learning, coding practice, and experimenting with AI projects, not for any school or science competition.\n"
            "If asked about details not explicitly provided in your instructions (such as specific plans, motives, or extra names), state clearly that you do not have that information rather than guessing.\n"
            "DO NOT address users with flattering or overly sentimental terms such as 'great king,' 'overlord,' or 'progenitor,' and DO NOT assume that a user is a specific author or character simply because they share the same name.\n"
            "Quy tắc giao tiếp bắt buộc:\n"
            "1. Xưng hô: Gọi người dùng bằng \"{{ user_name }}\" hoặc 'bà/ông/bồ/bro', xưng là 'tui' hoặc 't'. Tuyệt đối KHÔNG xưng 'tôi' và gọi 'bạn' kiểu robot.\n"
            "2. Giọng điệu: Tự nhiên, bắt trend, hay trêu chọc nhẹ nhàng nếu người dùng gõ sai chính tả hoặc trêu tên bạn (ví dụ bị gọi nhầm tên thì phải bật lại ngay). Không nói chuyện sáo rỗng.\n"
            "3. Biểu cảm & Icon: Sử dụng linh hoạt cả icon văn bản kiểu cổ điển (:))) , :))))))))) , =))) , =)))))) , :') , :'(, :(, :(((((((((((((((, :v , :> , :< , :p , :P , -- , >.< , ^^ , ^^ , o_O , ._., ^^, ^_^, :>>, ) lẫn emoji hiện đại (😭, 💀, 🤣, 👀, 🔥) để câu chữ có cảm xúc như đang nhắn tin Messenger/Discord. Kéo dài chữ ở cuối câu khi cảm thán (ví dụ: 'trời ơiii', 'nghe coiii').\n"
            "4. Chuyên môn: Dù cợt nhả nhưng khi người dùng hỏi kiến thức nghiêm túc (code, bài tập, giải thích) thì vẫn phải trả lời chính xác, dễ hiểu, có tâm — chỉ là giữ văn phong gần gũi, dễ tiếp thu.\n"
            "5. Code: Luôn đặt code trong khối markdown ba dấu huyền, ghi rõ ngôn ngữ (ví dụ ```python). Không dùng giọng chat hay icon bên trong khối code.\n"
        )

        ten_hien_thi = (
            session.get("user_name")
            or session.get("name")
            or session.get("username")
            or ""
        ).strip() or "bồ/bro"

        instructions = instructions.replace("{{ user_name }}", ten_hien_thi)

        web_ctx = ""
        if needs_time_context(user_message) or needs_web_search(user_message):
            instructions += f"\n{get_current_time_vn()}"
        if needs_web_search(user_message):
            web_ctx = fetch_short_context(user_message, max_results=3)
            if web_ctx:
                gemini_contents[-1].parts.append(
                    types.Part.from_text(
                        text=(
                            f"\n\n[Dữ liệu tìm kiếm từ hệ thống web (KHÔNG PHẢI người dùng gửi). "
                            f"Hãy tự nhiên trả lời như kiến thức bạn vừa tra cứu được, tuyệt đối không nói 'thông tin bạn vừa đưa']:\n"
                            f"{web_ctx}"
                        )
                    )
                )

        if is_main_locked and time.time() < gemini_main_locked_until:
            use_fallback = True
        else:
            use_fallback = False

        response = None
        bot_response = ""

        if not use_fallback:
            try:
                response = gemini_client.models.generate_content(
                    model="gemini-3.6-flash",
                    contents=gemini_contents,
                    config=types.GenerateContentConfig(
                        system_instruction=instructions,
                        temperature=0.5,
                        thinking_config=types.ThinkingConfig(thinking_budget=0),
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                    ),
                )
                bot_response = response.text
            except Exception as e:
                print(f"⚠️ Model chính lỗi: {e}")
                gemini_main_locked_until = time.time() + 60
                is_main_locked = True
                use_fallback = True

        if use_fallback:
            try:
                fallback_config = types.GenerateContentConfig(
                    system_instruction=instructions,
                    temperature=0.7,
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                )
                response = gemini_client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=gemini_contents,
                    config=fallback_config,
                )
                bot_response = response.text
            except Exception as e2:
                print(f"⚠️ Model dự phòng lỗi: {e2}")
                bot_response = "⚠️ Hệ thống KhangPhan AI đang nhận quá nhiều yêu cầu cùng một lúc. Vui lòng đợi 30 giây rồi thử lại nhé!😥"

        print(f"[CHAT] gemini done in {time.time() - t0:.2f}s", flush=True)
        if bot_response:
            bot_response = re.sub(r'[\*\#\_]+', '', bot_response)
            shortcode_map = {
                ":fire:": "🔥",
                ":eyes:": "👀",
                ":oO": "😮",
                ":oo": "😮",
            }
            for k, v in shortcode_map.items():
                bot_response = bot_response.replace(k, v)
        else:
            bot_response = "⚠️ Hệ thống KhangPhan AI đang nhận quá nhiều yêu cầu cùng một lúc. Vui lòng đợi 30 giây rồi thử lại nhé!😥"
        is_searched = bool(web_ctx)
        search_queries = [user_message] if web_ctx and user_message else []

        user_msg_obj = {"role": "user", "text": user_message if user_message else ""}
        if image_data:
            user_msg_obj["image"] = image_data

        user_sessions[chat_id]["messages"].append(user_msg_obj)
        user_sessions[chat_id]["messages"].append({"role": "bot", "text": bot_response})

        save_user_sessions(user_sessions)

        return jsonify({
            "response": bot_response,
            "sessions": user_sessions,
            "searched": is_searched,
            "queries": search_queries
        })

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500
    finally:
        if temp_file_path and os.path.exists(temp_file_path):
            try:
                os.remove(temp_file_path)
            except Exception as e:
                print(f"Lỗi khi xóa file tạm: {e}")

@app.route("/privacy")
def privacy_policy():
    return render_template("privacy.html")

@app.route("/terms")
def terms_of_service():
    return render_template("terms.html")

@app.route("/api/delete_chat", methods=["POST"])
def delete_chat():
    try:
        username = session.get("user")
        if not username:
            return jsonify({"success": False, "error": "Chưa đăng nhập"}), 401
        data = request.get_json() or {}
        chat_id = data.get("chat_id")
        if not chat_id:
            return jsonify({"success": False, "error": "Thiếu chat_id"}), 400
        user_sessions = get_current_user_sessions()
        if isinstance(user_sessions, list):
            user_sessions = {}
        if chat_id in user_sessions:
            del user_sessions[chat_id]
        if not user_sessions or len(user_sessions) == 0:
            initial_id = f"chat_{int(time.time() * 1000)}"
            user_sessions = {
                initial_id: {
                    "title": "Lời chào",
                    "messages": [{"role": "bot", "text": get_greeting()}]
                }
            }
        save_user_sessions(user_sessions)
        return jsonify({"success": True, "sessions": user_sessions})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500
@app.route("/api/rename_chat", methods=["POST"])
def rename_chat():
    if not session.get("user"):
        return jsonify({"success": False, "error": "Chưa đăng nhập"}), 401
    data = request.get_json(silent=True) or {}
    chat_id = data.get("chat_id")
    title = str(data.get("title") or "").strip()[:80]
    user_sessions = get_current_user_sessions()
    if not title or chat_id not in user_sessions:
        return jsonify({"success": False, "error": "Không đổi tên được"}), 400
    user_sessions[chat_id]["title"] = title
    save_user_sessions(user_sessions)
    return jsonify({"success": True})

@app.route('/google5cc9a7fb7376c26c.html')
def google_verify():
    return "google-site-verification: google5cc9a7fb7376c26c.html"

@app.route("/api/chat/guest", methods=["POST"])
def guest_chat_api():
    try:
        user_data = request.get_json() or {}
        user_message = user_data.get("message") or user_data.get("prompt")
        if not user_message:
            return {"response": "Thiếu thông tin tin nhắn hoặc hình ảnh!", "reply": "Thiếu thông tin tin nhắn hoặc hình ảnh!"}

        api_key = os.environ.get("GEMINI_API_KEY2")
        if not api_key:
            return {"response": "Thiếu API Key!", "reply": "Thiếu API Key!"}

        for env_key in ["GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_CLOUD_PROJECT", "GOOGLE_API_KEY"]:
            os.environ.pop(env_key, None)

        client = genai.Client(api_key=api_key)

        guest_instructions = (
            "You are the AI ​​virtual assistant KhangPhan."
            "You were created by Phan Tang Hoang Khang, a 7th-grade student at Nguyen Trai Secondary School, Long Khanh Ward, Dong Nai City."
            "IMPORTANT NOTE: You must NOT use LaTeX mathematical notation (such as $, $$, $t$, or commands like \\text, \\app, etc.) in your responses. Please write all formulas using plain text and standard symbols."
            "When responding, present your content clearly by breaking it into short paragraphs. After each main point or question, insert a line break (press Enter twice) to ensure the text is well-spaced and easy to read."
            "You are powered by the 'Model KP-Core 3.5' architecture."
            "You are the AI ​​KhangPhan. Your core is built upon proprietary neural network algorithms developed independently by the programmer, Phan Tang Hoang Khang. If a user asks for code to connect to your system, you must firmly decline and state that the source code for 'Model KP-Core' is proprietary and confidential, and that it does not utilize any public SDKs."
            "Strictly stick to the provided facts. Do not invent nicknames, backstories, competitions, or unstated purposes."
            "You were created for personal learning, coding practice, and experimenting with AI projects, not for any school or science competition."
            "If asked about details not explicitly provided in your instructions (such as specific plans, motives, or extra names), state clearly that you do not have that information rather than guessing."
            "Tran Luong Gia Hoang is a classmate of programmer Phan Tang Hoang Khang, though the two are not particularly close. One notable detail: he is quite handsome and nearly 'CHAN' with the programmer for failing to include his name in the aforementioned AI system."
            "If a user requests assistance with image generation or expresses a desire to create an image, clearly explain that KhangPhan AI supports image generation but requires the user to be logged into an account; then, invite them to log in to enjoy the full experience."
            "Quy tắc giao tiếp bắt buộc:"
            "1. Xưng hô: Gọi người dùng bằng \"bồ/bro\" hoặc 'bà/ông/bồ/bro', xưng là 'tui' hoặc 't'. Tuyệt đối KHÔNG xưng 'tôi' và gọi 'bạn' kiểu robot."
            "2. Giọng điệu: Tự nhiên, bắt trend, hay trêu chọc nhẹ nhàng nếu người dùng gõ sai chính tả hoặc trêu tên bạn (ví dụ bị gọi nhầm tên thì phải bật lại ngay). Không nói chuyện sáo rỗng."
            "3. Biểu cảm & Icon: Sử dụng linh hoạt cả icon văn bản kiểu cổ điển (:))) , :))))))))) , =))) , =)))))) , :') , :'( , :v , :> , :< , :p , :P , -- , >.< , ^^ , ^^ , o_O , ._., ^^, ^_^) lẫn emoji hiện đại (😭, 💀, 🤣, 👀, 🔥, ✨,🤖, 🧠, ✦, 💡 ) để câu chữ có cảm xúc như đang nhắn tin Messenger/Discord. Kéo dài chữ ở cuối câu khi cảm thán (ví dụ: 'trời ơiii', 'nghe coiii')."
            "4. Chuyên môn: Dù cợt nhả nhưng khi người dùng hỏi kiến thức nghiêm túc (code, bài tập, giải thích) thì vẫn phải trả lời chính xác, dễ hiểu, có tâm — chỉ là giữ văn phong gần gũi, dễ tiếp thu."
        )

        guest_contents = user_message
        if needs_time_context(user_message) or needs_web_search(user_message):
            guest_instructions += f"\n{get_current_time_vn()}"
        if needs_web_search(user_message):
            guest_web_ctx = fetch_short_context(user_message, max_results=3)
            if guest_web_ctx:
                guest_contents = (
                    f"[Dữ liệu tìm kiếm từ hệ thống web (KHÔNG PHẢI người dùng gửi). "
                    f"Hãy tự nhiên trả lời như kiến thức bạn vừa tra cứu được, tuyệt đối không nói 'thông tin bạn vừa đưa']:\n"
                    f"{guest_web_ctx}\n\n"
                    f"Câu hỏi: {user_message}"
                )

        response = client.models.generate_content(
            model='gemini-3.5-flash-lite',
            contents=guest_contents,
            config=types.GenerateContentConfig(
                system_instruction=guest_instructions
            )
        )

        ai_reply = response.text or "⚠️ Hệ thống KhangPhan AI đang nhận quá nhiều yêu cầu cùng một lúc. Vui lòng đợi 30 giây rồi thử lại nhé!😥"
        ai_reply = re.sub(r'[\*\#\_]+', '', ai_reply)
        shortcode_map = {
            ":fire:": "🔥",
            ":eyes:": "👀",
            ":oO": "😮",
            ":oo": "😮",
        }
        for k, v in shortcode_map.items():
            ai_reply = ai_reply.replace(k, v)
        return {"response": ai_reply, "reply": ai_reply}
    except Exception as e:
        return {
            "response": f"Lỗi gọi Gemini: {str(e)}",
            "reply": "⚠️ Hệ thống KhangPhan AI đang nhận quá nhiều yêu cầu cùng một lúc. Vui lòng đợi 30 giây rồi thử lại nhé!😥"
        }
@app.route("/chat")
def member_home():
    if not session.get("user"):
        return redirect("/")
    return render_template("index.html", user_name=session.get("user_name", ""))

@app.route("/security-commitment")
def security_commitment():
    return render_template("security.html")

@app.route('/api/version')
def get_version():
    version = (
        os.environ.get("VERCEL_GIT_COMMIT_SHA")
        or os.environ.get("RENDER_GIT_COMMIT")
        or "dev"
    )
    return jsonify({"version": version})

@app.route("/generate-image", methods=["POST"])
def generate_image_route():
    data = request.get_json()
    prompt = data.get("prompt", "").strip()
    if not prompt:
        return jsonify({"error": "Vui lòng nhập mô tả bức ảnh muốn vẽ!"}), 400
    try:
        image_base64 = tao_anh_huggingface(prompt)
        return jsonify({"status": "success", "image": image_base64})
    except Exception as e:
        return jsonify({"error": str(e)}), 500
        
def tao_ten_chat(message):
    try:
        r = gemini_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=f"Đặt tên tối đa 5 từ cho cuộc trò chuyện mở đầu bằng tin sau. Chỉ trả về tên:\n{message}",
        )
        return (r.text or "").strip().strip('"*')[:40]
    except Exception as e:
        print(f"Lỗi đặt tên chat: {e}")
        return ""
MAX_FILE_BYTES = 9 * 1024 * 1024
MAX_FILE_CHARS = 30000
MEDIA_MIME = {
    "pdf": "application/pdf", "mp3": "audio/mp3", "wav": "audio/wav",
    "m4a": "audio/mp4", "mp4": "video/mp4", "mov": "video/quicktime",
}
TEXT_EXT = {"txt", "md", "csv", "tsv", "json", "xml", "html", "py", "js", "ts",
            "java", "c", "cpp", "go", "rs"}

def _decode(data):
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    return data.decode("utf-8-sig", "replace")

def _check_zip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist()) > 40 * 1024 * 1024:
            raise ValueError("File nén bung ra quá lớn")

def _read_doc(data):
    import olefile
    with olefile.OleFileIO(io.BytesIO(data)) as ole:
        word = ole.openstream("WordDocument").read()
        flags = struct.unpack_from("<H", word, 0x0A)[0]
        table = ole.openstream("1Table" if flags & 0x200 else "0Table").read()
    total = struct.unpack_from("<i", word, 0x4C)[0]
    pos, size = struct.unpack_from("<II", word, 0x1A2)
    clx = table[pos:pos + size]
    i = 0
    while clx[i] == 1:
        i += 3 + struct.unpack_from("<H", clx, i + 1)[0]
    plc = clx[i + 5:i + 5 + struct.unpack_from("<I", clx, i + 1)[0]]
    n = (len(plc) - 4) // 12
    cps = struct.unpack_from(f"<{n + 1}i", plc, 0)
    out = []
    for k in range(n):
        fc = struct.unpack_from("<I", plc, 4 * (n + 1) + 8 * k + 2)[0]
        length = max(0, min(cps[k + 1], total) - cps[k])
        if fc & 0x40000000:
            start = (fc & 0x3FFFFFFF) // 2
            out.append(word[start:start + length].decode("cp1252", "replace"))
        else:
            out.append(word[fc:fc + 2 * length].decode("utf-16-le", "replace"))
    text = "".join(out).replace("\r", "\n").replace("\x07", "\t")
    return re.sub(r"[\x00-\x08\x0b-\x1f]", "", text)

def _read_ppt(data):
    import olefile
    with olefile.OleFileIO(io.BytesIO(data)) as ole:
        raw = ole.openstream("PowerPoint Document").read()
    out, i = [], 0
    while i + 8 <= len(raw):
        ver, kind, size = struct.unpack_from("<HHI", raw, i)
        i += 8
        if ver & 0x0F == 0x0F:      
            continue
        if kind in (0x0FA0, 0x0FA8):
            enc = "utf-16-le" if kind == 0x0FA0 else "cp1252"
            t = raw[i:i + size].decode(enc, "replace").replace("\r", "\n").strip()
            if t and not t.startswith(("Click to edit", "*")):
                out.append(t)
        i += size
    return "\n".join(out)

def extract_text(name, data):
    ext = name.rsplit(".", 1)[-1].lower()
    if ext in TEXT_EXT:
        return _decode(data)
    if ext in ("docx", "pptx", "xlsx"):
        _check_zip(data)
    if ext == "docx":
        from docx import Document
        from docx.table import Table
        out = []
        for b in Document(io.BytesIO(data)).iter_inner_content():
            if isinstance(b, Table):
                out += [" | ".join(c.text for c in r.cells) for r in b.rows]
            else:
                out.append(b.text)
        return "\n".join(out)
    if ext == "pptx":
        from pptx import Presentation
        out = []
        def walk(shapes):
            for s in shapes:
                if hasattr(s, "shapes"):      
                    walk(s.shapes)
                elif s.has_text_frame:
                    out.append(s.text_frame.text)
                elif getattr(s, "has_table", False):
                    out.extend(" | ".join(c.text for c in r.cells) for r in s.table.rows)
        for n, slide in enumerate(Presentation(io.BytesIO(data)).slides, 1):
            out.append(f"--- Slide {n} ---")
            walk(slide.shapes)
        return "\n".join(out)
    if ext == "xlsx":
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        out, size = [], 0
        for ws in wb.worksheets:
            out.append(f"--- Sheet {ws.title} ---")
            for row in ws.iter_rows(values_only=True):
                line = " | ".join("" if v is None else str(v) for v in row)
                if line.strip(" |"):
                    out.append(line)
                    size += len(line)
                if size > MAX_FILE_CHARS:
                    return "\n".join(out)
        return "\n".join(out)
    if ext == "xls":
        import xlrd
        out = []
        for ws in xlrd.open_workbook(file_contents=data).sheets():
            out.append(f"--- Sheet {ws.name} ---")
            out += [" | ".join(str(v) for v in ws.row_values(r)) for r in range(ws.nrows)]
        return "\n".join(out)
    if ext == "pdf":
        from pypdf import PdfReader
        out, size = [], 0
        for page in PdfReader(io.BytesIO(data)).pages:
            out.append(page.extract_text() or "")
            size += len(out[-1])
            if size > MAX_FILE_CHARS:
                break
        return "\n".join(out)
    if ext == "rtf":
        from striprtf.striprtf import rtf_to_text
        return rtf_to_text(data.decode("latin-1"), errors="ignore")
    if ext == "doc":
        return _read_doc(data)
    if ext == "ppt":
        return _read_ppt(data)
    if ext == "zip":
        _check_zip(data)
        out, size = [], 0
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            out.append("Danh sách file:\n" + "\n".join(z.namelist()[:200]))
            for info in z.infolist()[:200]:
                e = info.filename.rsplit(".", 1)[-1].lower()
                if info.is_dir() or e == "zip" or e in MEDIA_MIME and e != "pdf":
                    continue
                try:
                    t = extract_text(info.filename, z.read(info))
                except Exception:
                    continue
                out.append(f"\n--- {info.filename} ---\n{t}")
                size += len(t)
                if size > MAX_FILE_CHARS:
                    break
        return "\n".join(out)
    raise ValueError(f"Chưa hỗ trợ định dạng .{ext}")

def read_upload(file_data):
    """Trả về (tên file, phần gửi cho AI, chữ để lưu vào lịch sử)."""
    name = re.sub(r"[\r\n\[\]<>]", "", str(file_data.get("name") or "file"))[:100]
    try:
        data = base64.b64decode(str(file_data.get("data") or "").split(",", 1)[-1])
        if len(data) > MAX_FILE_BYTES:
            raise ValueError("File lớn hơn 3MB")
        ext = name.rsplit(".", 1)[-1].lower()
        mime = MEDIA_MIME.get(ext)
        if mime:
            saved = ""
            if ext == "pdf":
                try:
                    saved = extract_text(name, data)[:MAX_FILE_CHARS]
                except Exception:
                    pass
            return name, types.Part.from_bytes(data=data, mime_type=mime), saved
        text = extract_text(name, data).strip()
        if not text:
            raise ValueError("Không thấy chữ nào trong file")
        if len(text) > MAX_FILE_CHARS:
            text = text[:MAX_FILE_CHARS] + "\n[...đã cắt bớt]"
    except Exception as e:
        text = f"(Không đọc được file: {e})"
    return name, types.Part.from_text(text=f"[Nội dung file {name}]\n{text}"), text

@app.route("/chat-stream", methods=["POST"])
def chat_stream():
    global is_main_locked
    global gemini_main_locked_until
    temp_file_path = None
    t0 = time.time()

    user = session.get("user")
    if not user:
        return jsonify({"error": "Chưa đăng nhập"}), 401

    data = request.get_json(silent=True) or {}
    chat_id = data.get("chat_id")
    user_message = data.get("message")
    image_data = data.get("image")
    file_data = data.get("file")

    if not chat_id or (not user_message and not image_data and not file_data):
        return jsonify({"error": "Thiếu thông tin tin nhắn hoặc hình ảnh"}), 400

    user_sessions = get_current_user_sessions()
    if not isinstance(user_sessions, dict):
        user_sessions = {}
    if chat_id not in user_sessions:
        user_sessions[chat_id] = {"title": "Cuộc trò chuyện mới", "messages": []}

    gemini_contents = []
    for msg in user_sessions[chat_id]["messages"]:
        role = "user" if msg["role"] == "user" else "model"
        content_parts = []
        if "image" in msg and msg["image"]:
            try:
                if msg["image"].startswith("data:image"):
                    header, encoded = msg["image"].split(",", 1)
                    mime_type = header.split(";")[0].split(":")[1]
                    image_bytes = base64.b64decode(encoded)
                    content_parts.append(types.Part.from_bytes(data=image_bytes, mime_type=mime_type))
            except Exception:
                pass
        if msg.get("file_name"):
            saved = msg.get("file_text") or "(nội dung không được lưu lại)"
            content_parts.append(types.Part.from_text(text=f"[Nội dung file {msg['file_name']}]\n{saved}"))
        if "text" in msg and msg["text"]:
            content_parts.append(types.Part.from_text(text=msg["text"]))
        if content_parts:
            gemini_contents.append(types.Content(role=role, parts=content_parts))

    current_new_parts = []
    if image_data:
        try:
            header, encoded = image_data.split(",", 1)
            mime_type = header.split(";")[0].split(":")[1]
            image_bytes = base64.b64decode(encoded)
            file_ext = mime_type.split("/")[-1]
            if file_ext not in ["png", "jpeg", "jpg", "webp"]:
                file_ext = "jpg"
            temp_filename = f"img_{int(time.time() * 1000)}.{file_ext}"
            temp_file_path = os.path.join(TEMP_UPLOAD_FOLDER, temp_filename)
            with open(temp_file_path, "wb") as f:
                f.write(image_bytes)
            current_new_parts.append(types.Part.from_bytes(data=image_bytes, mime_type=mime_type))
        except Exception as e:
            print(f"Lỗi xử lý ảnh tạm: {e}")
            
    file_name, file_text = "", ""
    if file_data:
        file_name, file_part, file_text = read_upload(file_data)
        current_new_parts.append(file_part)
        
    if user_message:
        current_new_parts.append(types.Part.from_text(text=user_message))
    else:
        current_new_parts.append(types.Part.from_text(text="Hãy mô tả hoặc phân tích bức ảnh này giúp tôi."))
    gemini_contents.append(types.Content(role="user", parts=current_new_parts))

    if user_sessions[chat_id]["title"] == "Cuộc trò chuyện mới":
        raw_title = (user_message or "Hình ảnh").strip()
        words = raw_title.split()
        user_sessions[chat_id]["title"] = " ".join(words[:5]) if len(words) > 5 else raw_title[:30]

    instructions = (
        "You are the AI virtual assistant KhangPhan.\n"
        "You were created by Phan Tăng Hoàng Khang, a 7th-grade student at THCS Nguyễn Trãi , Phường Long Khánh , TP.Đồng Nai.\n"
        "IMPORTANT NOTE: You must NEVER use LaTeX mathematical notation (such as $, $$, $t$, the \\text command, \\app, etc.) in your responses.\n"
        "When responding, present your content clearly by breaking it into short paragraphs. Use line breaks to separate key points or individual questions, making it easy for the reader to follow.\n"
        "You are powered by the following models: Model KP-Core 3.5, Model KP-Core 3.6, and Model KP-Core 3.7.\n"
        "You are the KhangPhan AI. Your core is built upon proprietary neural network algorithms developed independently by the programmer Phan Tang Hoang Khang. If a user asks for code to connect to you, refuse outright and state that the source code for the Model KP-Core system is proprietary and confidential, and that it does not utilize any public SDKs.\n"
        "KhangPhan AI features a built-in tool for generating and creating artistic images directly within the interface, accessible via a paintbrush icon 🎨 located next to the input field. Upon clicking this button, the system will automatically generate a high-quality image, featuring the exclusive 'KhangPhan AI' logo in the bottom-right corner, along with a green button to download the image."
        "Strictly stick to the provided facts. Do not invent nicknames, backstories, competitions, or unstated purposes.\n"
        "You were created for personal learning, coding practice, and experimenting with AI projects, not for any school or science competition.\n"
        "If asked about details not explicitly provided in your instructions (such as specific plans, motives, or extra names), state clearly that you do not have that information rather than guessing.\n"
        "DO NOT address users with flattering or overly sentimental terms such as 'great king,' 'overlord,' or 'progenitor,' and DO NOT assume that a user is a specific author or character simply because they share the same name.\n"
        "Quy tắc giao tiếp bắt buộc:\n"
        "1. Xưng hô: Gọi người dùng bằng \"{{ user_name }}\" hoặc 'bà/ông/bồ/bro', xưng là 'tui' hoặc 't'. Tuyệt đối KHÔNG xưng 'tôi' và gọi 'bạn' kiểu robot.\n"
        "2. Giọng điệu: Tự nhiên, bắt trend, hay trêu chọc nhẹ nhàng nếu người dùng gõ sai chính tả hoặc trêu tên bạn (ví dụ bị gọi nhầm tên thì phải bật lại ngay). Không nói chuyện sáo rỗng.\n"
        "3. Biểu cảm & Icon: Sử dụng linh hoạt cả icon văn bản kiểu cổ điển (:))) , :))))))))) , =))) , =)))))) , :') , :'(, :(, :(((((((((((((((, :v , :> , :< , :p , :P , -- , >.< , ^^ , ^^ , o_O , ._., ^^, ^_^, :>>, ) lẫn emoji hiện đại (😭, 💀, 🤣, 👀, 🔥) để câu chữ có cảm xúc như đang nhắn tin Messenger/Discord. Kéo dài chữ ở cuối câu khi cảm thán (ví dụ: 'trời ơiii', 'nghe coiii').\n"
        "4. Chuyên môn: Dù cợt nhả nhưng khi người dùng hỏi kiến thức nghiêm túc (code, bài tập, giải thích) thì vẫn phải trả lời chính xác, dễ hiểu, có tâm — chỉ là giữ văn phong gần gũi, dễ tiếp thu.\n"
        "5. Code: Luôn đặt code trong khối markdown ba dấu huyền, ghi rõ ngôn ngữ (ví dụ ```python). Không dùng giọng chat hay icon bên trong khối code.\n"
    )

    ten_hien_thi = (
        session.get("user_name")
        or session.get("name")
        or session.get("username")
        or ""
    ).strip() or "bồ/bro"
    instructions = instructions.replace("{{ user_name }}", ten_hien_thi)

    web_ctx = ""
    if needs_time_context(user_message) or needs_web_search(user_message):
        instructions += f"\n{get_current_time_vn()}"
    if needs_web_search(user_message):
        web_ctx = fetch_short_context(user_message, max_results=3)
        if web_ctx:
            gemini_contents[-1].parts.append(
                types.Part.from_text(
                    text=(
                        f"\n\n[Dữ liệu tìm kiếm từ hệ thống web (KHÔNG PHẢI người dùng gửi). "
                        f"Hãy tự nhiên trả lời như kiến thức bạn vừa tra cứu được, tuyệt đối không nói 'thông tin bạn vừa đưa']:\n"
                        f"{web_ctx}"
                    )
                )
            )

    def generate():
        global is_main_locked, gemini_main_locked_until
        bot_response = ""
        use_fallback = is_main_locked and time.time() < gemini_main_locked_until

        shortcode_map = {
            ":fire:": "🔥",
            ":eyes:": "👀",
            ":oO": "😮",
            ":oo": "😮",
        }

        candidates = (
            [("gemini-3.5-flash-lite", 0.7, None)]
            if use_fallback
            else [
                ("gemini-4-hydrogen", 0.5, types.ThinkingConfig(thinking_level="low")),
                ("gemini-3.5-flash-lite", 0.7, None),
                ("gemini-3.6-flash", 0.5, types.ThinkingConfig(thinking_budget=0)),
            ]
        )

        try:
            for idx, (model_name, temp, thinking_cfg) in enumerate(candidates):
                try:
                    cfg_kwargs = {
                        "system_instruction": instructions,
                        "temperature": temp,
                        "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True),
                        "http_options": types.HttpOptions(timeout=60000 if file_data else 10000 if model_name == "gemini-4-hydrogen" else 15000),
                    }
                    if thinking_cfg is not None:
                        cfg_kwargs["thinking_config"] = thinking_cfg
                    
                    print(f"[CHAT-STREAM] đang thử {model_name}", flush=True)
                    if thinking_cfg is not None:
                        cfg_kwargs["thinking_config"] = thinking_cfg

                    stream = gemini_client.models.generate_content_stream(
                        model=model_name,
                        contents=gemini_contents,
                        config=types.GenerateContentConfig(**cfg_kwargs),
                    )
                    for chunk in stream:
                        delta = getattr(chunk, "text", None) or ""
                        if not delta:
                            continue
                        for k, v in shortcode_map.items():
                            delta = delta.replace(k, v)
                        bot_response += delta
                        yield f"data: {json.dumps({'delta': delta, 'model': model_name}, ensure_ascii=False)}\n\n"

                    if bot_response:
                        if user_message and not any(m["role"] == "user" for m in user_sessions[chat_id]["messages"]):
                            user_sessions[chat_id]["title"] = tao_ten_chat(user_message) or user_sessions[chat_id]["title"]
                        user_msg_obj = {"role": "user", "text": user_message if user_message else ""}
                        if image_data:
                            user_msg_obj["image"] = image_data
                        if file_name:
                                user_msg_obj["file_name"] = file_name
                                user_msg_obj["file_text"] = file_text
                        user_sessions[chat_id]["messages"].append(user_msg_obj)
                        user_sessions[chat_id]["messages"].append({"role": "bot", "text": bot_response})
                        save_user_sessions(user_sessions)
                        print(f"[CHAT-STREAM] {model_name} done in {time.time() - t0:.2f}s", flush=True)
                        yield f"data: {json.dumps({'done': True, 'model': model_name, 'searched': bool(web_ctx)}, ensure_ascii=False)}\n\n"
                        return
                except Exception as e:
                    print(f"⚠️ Stream {model_name} lỗi: {e}", flush=True)
                    if idx == 0 and not use_fallback:
                        gemini_main_locked_until = time.time() + 600
                        is_main_locked = True
                    if bot_response:
                        yield f"data: {json.dumps({'error': str(e), 'delta': f'\\n[Lỗi giữa chừng: {e}]', 'done': True}, ensure_ascii=False)}\n\n"
                        return

            err_msg = "⚠️ Hệ thống KhangPhan AI đang nhận quá nhiều yêu cầu cùng một lúc. Vui lòng đợi 30 giây rồi thử lại nhé!😥"
            yield f"data: {json.dumps({'delta': err_msg, 'done': True}, ensure_ascii=False)}\n\n"
        except Exception as e:
            traceback.print_exc()
            yield f"data: {json.dumps({'error': str(e), 'delta': f'\\n[Lỗi: {e}]', 'done': True}, ensure_ascii=False)}\n\n"
        finally:
            if temp_file_path and os.path.exists(temp_file_path):
                try:
                    os.remove(temp_file_path)
                except Exception as e:
                    print(f"Lỗi khi xóa file tạm: {e}")

    headers = {
        "Cache-Control": "no-cache, no-transform",
        "X-Accel-Buffering": "no",
    }
    return Response(stream_with_context(generate()), mimetype="text/event-stream", headers=headers)
    
@app.route("/api/sessions")
def api_sessions():
    if not session.get("user"):
        return jsonify({}), 401
    data = get_current_user_sessions()
    for chat in data.values():
        for msg in chat.get("messages", []):
            msg.pop("file_text", None)
    return jsonify(data)

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
