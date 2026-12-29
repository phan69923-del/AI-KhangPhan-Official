#Bản quyền: Mã nguồn thuộc về KhangPhan (Phan Tăng Hoàng Khang)
#Nguồn: Vui lòng ghi rõ nguồn khi trích dẫn hoặc nhắc đến
#Chủ sở hữu bản quyền: Thuộc về KhangPhan (Phan Tăng Hoàng Khang)
#Phạm vi chia sẻ: Code chia sẻ để tham khảo, vui lòng không sao chép sử dụng trái phép
#Nếu có nhu cầu xin code vui lòng liên hệ: khangphanai.contact@gmail.com

#Copyright: All rights reserved by KhangPhan (Phan Tăng Hoàng Khang).
#Source: Please give proper credit when referencing or mentioning.
#Copyright Owner: Belongs to KhangPhan (Phan Tăng Hoàng Khang)
#Sharing Scope: Shared for reference only, please do not copy for unauthorized use.
import os
import io
import json
import time
import base64
import textwrap
import requests
from PIL import Image, ImageDraw, ImageFont
from google import genai

def tra_cuu_wikipedia(tu_khoa):
    """Tra cứu kiến trúc, hình dáng, bối cảnh thực tế qua Wikipedia tiếng Việt (Miễn phí 100%, không tốn Google CX)"""
    try:
        tu_khoa_sach = tu_khoa.lower()
        for tu_thua in ["vẽ ảnh", "tạo ảnh", "vẽ cho tôi", "vẽ", "tạo hình", "hình ảnh", "trong phim"]:
            tu_khoa_sach = tu_khoa_sach.replace(tu_thua, "")
        tu_khoa_sach = tu_khoa_sach.strip()
        if not tu_khoa_sach:
            return ""

        wiki_url = "https://wikipedia.org"
        params = {
            "action": "query",
            "list": "search",
            "srsearch": tu_khoa_sach,
            "format": "json",
            "srlimit": 2
        }
        res = requests.get(wiki_url, params=params, headers={"User-Agent": "AIKhangPhan/1.0"}, timeout=4)
        if res.status_code == 200:
            results = res.json().get("query", {}).get("search", [])
            snippets = []
            for r in results:
                doan_trich = r.get("snippet", "").replace('<span class="searchmatch">', "").replace("</span>", "")
                snippets.append(doan_trich)
            return " | ".join(snippets)[:700]
    except Exception:
        pass
    return ""

def phan_tich_yeu_cau_ve(prompt_tieng_viet):
    """Dùng Gemini kết hợp dữ liệu Wikipedia để mở rộng ý tưởng ngắn thành mô tả chi tiết như ChatGPT/Gemini"""
    try:
        api_key = os.environ.get("GEMINI_API_KEY2") or os.environ.get("GEMINI_API_KEY")
        client = genai.Client(api_key=api_key) if api_key else genai.Client()

        du_lieu_wiki = tra_cuu_wikipedia(prompt_tieng_viet)
        ngu_canh_wiki = f"\nWIKIPEDIA REAL-WORLD REFERENCE:\n{du_lieu_wiki}\n" if du_lieu_wiki else ""

        yeu_cau = f"""
        You are an expert AI Art Director like DALL-E 3 and Imagen 3.
        Analyze this Vietnamese user request: "{prompt_tieng_viet}"
        {ngu_canh_wiki}
        Expand even a very short, vague Vietnamese prompt into a rich, vivid, self-contained English visual description ("bg_prompt") so the image generator renders it accurately without guessing.

        RULES FOR "bg_prompt":
        1. EXPAND & VISUALIZE: Never translate word-for-word. Expand short prompts into a 50-80 word visual scene describing: exact subject appearance, colors, materials, background setting, lighting, camera angle, and art style (e.g., photorealistic 8k photography, 2D Japanese anime style, 3D Pixar render).
        2. ANIME / CARTOON / FICTIONAL SCENES (e.g., Doraemon, Nobita's house, Conan, Ghibli): Explicitly describe the iconic 2D anime art style, colors, and architecture in detail. (For Nobita's house in Doraemon: "A classic 1990s Japanese 2D anime illustration of the iconic Nobi family two-story suburban house in Tokyo, cream-yellow exterior walls, sloped blue-gray tiled roofs, an upper-floor sliding glass window overlooking a lower porch roof, a low gray concrete perimeter wall with a small brown wooden front gate and a tiny garden tree, sunny blue sky with fluffy white clouds, authentic hand-drawn anime background art style").
        3. VIETNAMESE FLAGS & MONUMENTS:
           - Whenever a Vietnamese flag appears (such as on Hanoi Flag Tower / Cột cờ Hà Nội), strictly describe it as: "a vibrant red rectangular flag featuring strictly ONE single large centered five-pointed yellow star (no extra stars)".
           - Use the Wikipedia reference above to describe Vietnamese landmarks (Ho Chi Minh Mausoleum, Hanoi Flag Tower, Landmark 81, Hoi An) with exact architectural shapes, colors, and materials.
        4. CREATOR OF AI KHANGPHAN: If asked about the creator/founder of "AI KhangPhan" (e.g., "người tạo ra AI KhangPhan"), describe a smart, clean-shaven 13-year-old Vietnamese male middle-school student wearing modern casual clothes in a sleek futuristic coding studio.
        5. NO UNWANTED TEXT: Do NOT include random words, signs, or brand names inside "bg_prompt" unless the user specifically asks for a sign.

        RULES FOR "overlay_text":
        - STRICTLY return an empty string "" UNLESS the user explicitly uses Vietnamese command words like "có chữ", "viết chữ", "in chữ", "ghi chữ", "dòng chữ" followed by the text to print. Never extract brand names or character names as overlay text.

        Return ONLY valid JSON: {{"bg_prompt": "...", "overlay_text": "...", "text_color": "#FFFFFF"}}
        """
        res = client.models.generate_content(model="gemini-3.5-flash-lite", contents=yeu_cau)
        raw_json = res.text.strip().replace("```json", "").replace("```", "").strip()
        return json.loads(raw_json)
    except Exception:
        return {
            "bg_prompt": "vibrant studio aesthetic background, soft lighting, minimalist",
            "overlay_text": "",
            "text_color": "#FFFFFF"
        }

def chen_chu_va_logo_khangphan(image_bytes, overlay_text="", text_color="#FFFFFF"):
    anh_goc = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    
    thu_muc_goc = os.path.dirname(os.path.abspath(__file__))
    duong_dan_font = os.path.join(thu_muc_goc, "static", "font.ttf")
    duong_dan_logo = os.path.join(thu_muc_goc, "static", "logo.png")

    if overlay_text and overlay_text.strip():
        draw = ImageDraw.Draw(anh_goc)
        noi_dung = overlay_text.strip()
        
        co_chu = int(anh_goc.width * 0.09)
        font = ImageFont.truetype(duong_dan_font, co_chu) if os.path.exists(duong_dan_font) else ImageFont.load_default()
            
        cac_dong = textwrap.wrap(noi_dung, width=16)
        khoang_cach_dong = int(co_chu * 1.25)
        tong_chieu_cao = len(cac_dong) * khoang_cach_dong
        y_bat_dau = (anh_goc.height - tong_chieu_cao) // 2
        
        for i, dong in enumerate(cac_dong):
            chieu_rong_dong = draw.textlength(dong, font=font)
            x = (anh_goc.width - chieu_rong_dong) // 2
            y = y_bat_dau + i * khoang_cach_dong
            
            draw.text((x + 5, y + 6), dong, font=font, fill=(0, 0, 0, 180))
            draw.text((x, y), dong, font=font, fill=text_color, stroke_width=3, stroke_fill="#111111")

    draw_watermark = ImageDraw.Draw(anh_goc)
    
    co_chu_duoi = int(anh_goc.width * 0.016)
    co_chu_tren = int(anh_goc.width * 0.022)
    
    font_duoi = ImageFont.truetype(duong_dan_font, co_chu_duoi) if os.path.exists(duong_dan_font) else ImageFont.load_default()
    font_tren = ImageFont.truetype(duong_dan_font, co_chu_tren) if os.path.exists(duong_dan_font) else ImageFont.load_default()

    chu_duoi = "KhangPhan"
    rong_duoi = draw_watermark.textlength(chu_duoi, font=font_duoi)
    cao_duoi = co_chu_duoi

    x_duoi = anh_goc.width - rong_duoi - 16
    y_duoi = anh_goc.height - cao_duoi - 16

    draw_watermark.text(
        (x_duoi, y_duoi),
        chu_duoi,
        font=font_duoi,
        fill=(255, 255, 255, 240),
        stroke_width=1,
        stroke_fill=(0, 0, 0, 200)
    )

    chu_tren = "AI"
    rong_tren = draw_watermark.textlength(chu_tren, font=font_tren)
    cao_tren = co_chu_tren

    if os.path.exists(duong_dan_logo):
        logo = Image.open(duong_dan_logo).convert("RGBA")
        chieu_rong_logo = int(anh_goc.width * 0.048)
        ty_le = chieu_rong_logo / float(logo.width)
        chieu_cao_logo = int(float(logo.height) * ty_le)
        logo = logo.resize((chieu_rong_logo, chieu_cao_logo), Image.Resampling.LANCZOS)

        khoang_cach_ngang = int(anh_goc.width * 0.008)
        tong_rong_tren = rong_tren + khoang_cach_ngang + logo.width

        x_bat_dau_tren = x_duoi + (rong_duoi - tong_rong_tren) // 2
        
        x_logo = x_bat_dau_tren + rong_tren + khoang_cach_ngang
        y_logo = y_duoi - logo.height - 4
        anh_goc.paste(logo, (int(x_logo), int(y_logo)), logo)

        x_ai = x_bat_dau_tren
        y_ai = y_logo + (logo.height - cao_tren) // 2 - 2
        draw_watermark.text(
            (x_ai, y_ai),
            chu_tren,
            font=font_tren,
            fill=(255, 255, 255, 240),
            stroke_width=1,
            stroke_fill=(0, 0, 0, 200)
        )
        
    buffer = io.BytesIO()
    anh_goc.convert("RGB").save(buffer, format="JPEG", quality=92)
    base64_str = base64.b64encode(buffer.getvalue()).decode("utf-8")
    return f"data:image/jpeg;base64,{base64_str}"

def tao_anh_huggingface(prompt_nguoi_dung):
    danh_sach_tai_khoan = []
    
    acc_1 = os.environ.get("CF_ACCOUNT_ID", "").strip()
    tok_1 = os.environ.get("CF_API_TOKEN", "").strip()
    if acc_1 and tok_1:
        danh_sach_tai_khoan.append((acc_1, tok_1))
        
    acc_2 = os.environ.get("CF_ACCOUNT_ID_2", "").strip()
    tok_2 = os.environ.get("CF_API_TOKEN_2", "").strip()
    if acc_2 and tok_2:
        danh_sach_tai_khoan.append((acc_2, tok_2))

    if not danh_sach_tai_khoan:
        raise ValueError("Chưa cấu hình biến môi trường Cloudflare AI!")

    phan_tich = phan_tich_yeu_cau_ve(prompt_nguoi_dung)
    bg_prompt = phan_tich.get("bg_prompt", "clean aesthetic background")
    overlay_text = phan_tich.get("overlay_text", "")
    text_color = phan_tich.get("text_color", "#FFFFFF")

    giao_thuc = "https:" + "//"
    ten_mien = "api." + "cloudflare." + "com"
    loi_cuoi_cung = ""

    for account_id, api_token in danh_sach_tai_khoan:
        duong_dan = f"/client/v4/accounts/{account_id}/ai/run/@cf/black-forest-labs/flux-1-schnell"
        url = giao_thuc + ten_mien + duong_dan
        headers = {"Authorization": f"Bearer {api_token}"}

        response = requests.post(url, headers=headers, json={"prompt": bg_prompt}, timeout=60)
        
        if response.status_code == 429:
            time.sleep(1.5)
            response = requests.post(url, headers=headers, json={"prompt": bg_prompt}, timeout=60)

        if response.status_code != 200 and ("NSFW" in response.text or "8007" in response.text):
            fallback_prompt = "minimalist abstract gradient studio background, soft lighting, 4k digital art"
            response = requests.post(url, headers=headers, json={"prompt": fallback_prompt}, timeout=60)
            
        if response.status_code == 200:
            ket_qua_json = response.json()
            anh_raw_base64 = ket_qua_json["result"]["image"]
            image_bytes = base64.b64decode(anh_raw_base64)
            return chen_chu_va_logo_khangphan(image_bytes, overlay_text, text_color)
        else:
            loi_cuoi_cung = f"({response.status_code}) {response.text[:100]}"

    if "429" in loi_cuoi_cung or "neurons" in loi_cuoi_cung.lower() or "quota" in loi_cuoi_cung.lower():
        raise Exception("Hôm nay toàn bộ máy chủ vẽ ảnh đều đã chạm giới hạn, vui lòng quay lại vào ngày mai nhé!")
    raise Exception(f"Máy chủ vẽ ảnh đang tạm bận, vui lòng thử lại sau vài giây! {loi_cuoi_cung}")
