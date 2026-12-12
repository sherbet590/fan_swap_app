import io
import streamlit as st
from supabase import create_client, Client
from datetime import datetime, timedelta, timezone
import pandas as pd
import matplotlib.pyplot as plt
from PIL import Image, ImageOps
import os
from pathlib import Path
from dotenv import load_dotenv

st.set_page_config(
    page_title="漫展无料交换平台",
    layout="wide",
    initial_sidebar_state="auto"
)

st.markdown("""
<style>
.block-container {
    padding-top: 1.2rem;
    max-width: 1300px;
}
.card-wrap{
    border-radius:14px;
    background:#ffffff;
    box-shadow:0 2px 8px rgba(0,0,0,0.07);
    overflow:hidden;
    margin-bottom:14px;
}
.card-img-box img{
    width:100%;
    height:200px;
    object-fit:cover;
}
.card-body{
    padding:12px;
}
div.stButton > button:first-child {
    width:100%;
    border-radius: 14px;
    border:none;
    transition: 0.22s ease;
    background-color: #7c68b8;
    color:#ffffff;
    font-weight:500;
}
div.stButton > button:first-child:hover {
    transform: translateY(-2px);
    box-shadow:0 4px 12px rgba(124, 104, 184, 0.25);
    background-color:#6a57a3;
}
div[data-testid="stImage"] img {
    border-radius:8px;
}
.stMarkdown h1,.stMarkdown h2,.stMarkdown h3 {
    margin-top:0.4rem;
    color:#42346b;
}
section[data-testid="stSidebar"] {
    background-color:#f7f5fc;
}
@media (max-width:768px) {
    .block-container {
        padding-left: 0.4rem !important;
        padding-right: 0.4rem !important;
        padding-top:0.7rem;
    }
    .card-img-box img{
        height:170px;
    }
}
</style>
""", unsafe_allow_html=True)

base_path = Path(__file__).parent
env_file = base_path / ".env"
if env_file.exists():
    load_dotenv(dotenv_path=env_file)

SUPABASE_URL = st.secrets.get("SUPABASE_URL") or os.getenv("SUPABASE_URL")
SUPABASE_ANON_KEY = st.secrets.get("SUPABASE_ANON_KEY") or os.getenv("SUPABASE_ANON_KEY")
SUPABASE_SERVICE_ROLE_KEY = st.secrets.get("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY")

# 每个访客独立客户端，不会串号
if "supabase" not in st.session_state:
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        st.error("环境变量读取失败，请检查配置")
        st.stop()
    st.session_state["supabase"] = create_client(SUPABASE_URL, SUPABASE_ANON_KEY)

supabase = st.session_state["supabase"]


@st.cache_resource(show_spinner=False)
def get_admin_supabase() -> Client:
    return create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)

COST_TIER = {
    1: {"name": "普通纸制品", "base": 2},
    2: {"name": "特殊印刷", "base": 4},
    3: {"name": "亚克力/金属", "base": 7},
    4: {"name": "手工高成本", "base": 10},
}
MAX_PREMIUM_RATIO = 1.8
MAX_TEXT_LEN_SHORT = 200
MAX_TEXT_LEN_LONG = 1200
MAX_IMAGE_SIZE_MB = 5

@st.cache_data(ttl=45)
def get_want_counts_cached():
    rows = supabase.table("want_votes").select("good_id").execute().data or []
    cnt = {}
    for r in rows:
        gid = r["good_id"]
        cnt[gid] = cnt.get(gid, 0) + 1
    return cnt

@st.cache_data(ttl=40)
def get_goods_cached():
    res = supabase.table("goods").select("*").eq("is_public", True).order("created_at", desc=True).execute()
    return res.data or []

@st.cache_data(ttl=30)
def get_user_cached(user_id: str):
    try:
        r = supabase.table("users").select("*").eq("id", user_id).execute()
        return r.data[0] if r.data else None
    except Exception:
        return None

@st.cache_data(ttl=35)
def get_comments_good(good_id):
    res = supabase.table("comment").select("*,users(nickname)").eq("goods_id", good_id).order("created_at", desc=True).execute()
    return res.data or []

@st.cache_data(ttl=20)
def get_my_blocked_uids(uid):
    res = supabase.table("block_list").select("*").eq("blocker_id", str(uid)).execute()
    block_records = res.data or []
    if not block_records:
        return []
    blocked_ids = [r["blocked_id"] for r in block_records]
    profile_res = supabase.table("users").select("id, nickname").in_("id", blocked_ids).execute()
    profile_map = {p["id"]: p for p in profile_res.data or []}
    for item in block_records:
        item["blocked"] = profile_map.get(item["blocked_id"])
    return block_records

def get_current_supabase_user():
    try:
        session = supabase.auth.get_session()
        if session and session.user:
            return session.user
        return None
    except Exception:
        return None

def toggle_block_user(blocker_uid: str, blocked_uid: str):
    exist = supabase.table("block_list").select("id").eq("blocker_id", str(blocker_uid)).eq("blocked_id", str(blocked_uid)).execute().data
    if exist:
        supabase.table("block_list").delete().eq("id", exist[0]["id"]).execute()
        get_my_blocked_uids.clear()
        return False
    else:
        supabase.table("block_list").insert({"blocker_id": str(blocker_uid), "blocked_id": str(blocked_uid)}).execute()
        get_my_blocked_uids.clear()
        return True

def user_has_wanted(user_id: str, good_id: str) -> bool:
    resp = supabase.table("want_votes").select("id").eq("user_id", user_id).eq("good_id", good_id).execute()
    return len(resp.data) > 0

def fetch_my_votes(uid):
    if not uid:
        return set()
    res = supabase.table("want_votes").select("good_id").eq("user_id", str(uid)).execute()
    voted = {r["good_id"] for r in res.data or []}
    return voted

def toggle_vote(good_id, uid):
    voted = fetch_my_votes(uid)
    if good_id in voted:
        supabase.table("want_votes").delete().eq("good_id", good_id).eq("user_id", str(uid)).execute()
        return False
    else:
        supabase.table("want_votes").insert({"good_id": good_id, "user_id": str(uid)}).execute()
        return True

def delete_good(good_id):
    supabase.table("goods").delete().eq("id", good_id).execute()

def get_my_goods(user_uid):
    res = supabase.table("goods").select("*").eq("owner_id", str(user_uid)).execute()
    return res.data or []

def _file_to_bytes(file) -> bytes:
    if isinstance(file, (bytes, bytearray)):
        return bytes(file)
    if hasattr(file, "getvalue"):
        return file.getvalue()
    if hasattr(file, "read"):
        data = file.read()
        try:
            file.seek(0)
        except Exception:
            pass
        return data
    with open(file, "rb") as f:
        return f.read()

def _auto_compress(data: bytes, max_mb: float):
    limit = max_mb * 1024 * 1024
    if len(data) <= limit:
        return data, False
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
    except Exception:
        raise ValueError("无法识别的图片格式，请换 jpg / png，手机HEIC请转格式后上传")
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        img = bg
    else:
        img = img.convert("RGB")
    for max_side in (2000, 1600, 1280, 1024, 800, 640):
        im = img.copy()
        if max(im.size) > max_side:
            r = max_side / max(im.size)
            im = im.resize((max(1, int(im.size[0] * r)), max(1, int(im.size[1] * r))), Image.Resampling.LANCZOS)
        for q in (85, 80, 75, 70, 65, 60, 55, 50):
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=q, optimize=True)
            out = buf.getvalue()
            if len(out) <= limit:
                return out, True
    raise ValueError(f"压缩后仍超过 {max_mb}MB，请换一张更小的图")

def upload_image_to_storage(file):
    import uuid
    import os
    raw = _file_to_bytes(file)
    if not raw:
        raise ValueError("图片内容为空，请重新选择")
    data, compressed = _auto_compress(raw, MAX_IMAGE_SIZE_MB)
    name = getattr(file, "name", "") or "upload.jpg"
    ext = ".jpg" if compressed else os.path.splitext(name)[1].lower()
    if ext == ".jpeg":
        ext = ".jpg"
    if ext not in (".jpg", ".png"):
        ext = ".jpg"
    mime = "image/jpeg" if ext == ".jpg" else "image/png"
    path = f"{uuid.uuid4().hex}{ext}"
    supabase.storage.from_("wuliao_images").upload(
        path, data, file_options={"content-type": mime, "upsert": "true"}
    )
    return supabase.storage.from_("wuliao_images").get_public_url(path)

def add_want(user_id, good_id):
    supabase.table("want_votes").insert({"good_id": good_id, "user_id": user_id}).execute()

def update_user_reputation(user_id, delta):
    u = get_user_cached(user_id)
    if not u:
        return
    new_rep = max(0.0, float(u["reputation"]) + delta)
    supabase.table("users").update({"reputation": new_rep}).eq("id", user_id).execute()
    get_user_cached.clear()

def update_user_credit(user_id, new_credit):
    supabase.table("users").update({"credit": new_credit}).eq("id", user_id).execute()

def get_swap_requests():
    return supabase.table("swap_requests").select("*").execute().data or []

def insert_swap_req(req):
    supabase.table("swap_requests").insert(req).execute()

def update_swap_req(req_id, payload):
    supabase.table("swap_requests").update(payload).eq("id", req_id).execute()

def insert_swap_log(log):
    base_log = {
        "swap_id": log.get("swap_id"),
        "channel": log.get("channel"),
        "gap": log.get("gap"),
        "me_uid": log.get("me_uid"),
        "other_uid": log.get("other_uid"),
        "confirm_me": False,
        "confirm_other": False,
        "reward_given": False,
        "dispute_note": None
    }
    supabase.table("swap_logs").insert(base_log).execute()

def get_swap_logs_my(uid):
    res = supabase.table("swap_logs").select("*").or_(f"me_uid.eq.{uid},other_uid.eq.{uid}").execute()
    return res.data or []

def insert_report(report):
    supabase.table("reports").insert(report).execute()

def get_free_intents():
    return supabase.table("free_intents").select("*").execute().data or []

def insert_free_intent(intent):
    supabase.table("free_intents").insert(intent).execute()

def get_location_broadcasts():
    now = datetime.now(timezone.utc)
    rows = supabase.table("location_broadcast").select("*").execute().data or []
    valid = []
    for x in rows:
        dt = datetime.fromisoformat(x["expire_at"].replace("Z", "+00:00"))
        if dt > now:
            valid.append(x)
    return valid

def set_location_broadcast(user_id, area, expire: datetime):
    supabase.table("location_broadcast").upsert({
        "user_id": user_id,
        "area": area,
        "expire_at": expire.isoformat()
    }).execute()

def get_rouza_codes():
    return supabase.table("rouza_codes").select("*").execute().data or []

def insert_rouza_code(rc):
    supabase.table("rouza_codes").insert(rc).execute()

def get_item_effective_point(item):
    custom_unit_cost = item.get("custom_unit_cost")
    if custom_unit_cost is not None and float(custom_unit_cost) > 0:
        base = float(custom_unit_cost)
    else:
        tid = item["tier"]
        base = COST_TIER[tid]["base"]
    want_cnt = get_want_counts_cached().get(item["id"], 0)
    supply = max(1, item["stock"])
    ratio = want_cnt / supply
    multiplier = min(1 + ratio * 0.3, MAX_PREMIUM_RATIO)
    return round(base * multiplier, 2)

def get_item_sort_score(item):
    want_cnt = get_want_counts_cached().get(item["id"], 0)
    supply = max(1, item["stock"])
    scarcity = want_cnt / supply
    owner = get_user_cached(item["owner_id"])
    rep = float(owner["reputation"]) if owner else 0
    return round(scarcity * 0.6 + rep * 0.008, 3)

def utc_to_local_str(iso_str):
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        local = dt.astimezone()
        return local.strftime("%Y‑%m‑%d %H:%M")
    except Exception:
        return iso_str

def process_img_files(files):
    preview_list = []
    if not files:
        return preview_list
    try:
        for f in files:
            size_mb = f.size / (1024 * 1024)
            if size_mb > MAX_IMAGE_SIZE_MB:
                st.warning(f"跳过图片 {f.name}，超过{MAX_IMAGE_SIZE_MB}MB限制")
                continue
            raw_bytes = f.read()
            f.seek(0)
            data, compressed = _auto_compress(raw_bytes, MAX_IMAGE_SIZE_MB)
            preview_list.append(data)
    except Exception as e:
        st.error(f"图片预处理失败:{e}")
    return preview_list

if "preview_img_list" not in st.session_state:
    st.session_state["preview_img_list"] = []
if "comment_img_bytes" not in st.session_state:
    st.session_state["comment_img_bytes"] = None
if "rouza_preview_bytes" not in st.session_state:
    st.session_state["rouza_preview_bytes"] = None
if "user" not in st.session_state:
    st.session_state.user = None

real_user = get_current_supabase_user()
st.session_state.user = real_user

if st.session_state.user is None:
    st.title("漫展无料交换平台")
    st.divider()
    col_wrap1, col_wrap2, col_wrap3 = st.columns([1, 0.55, 1])
    with col_wrap2:
        with st.container(border=True):
            tab_login, tab_reg = st.tabs(["登录", "注册"])
            with tab_login:
                login_email = st.text_input("邮箱", key="login_email", max_chars=120)
                login_pw = st.text_input("密码", type="password", key="login_pw", max_chars=128)
                if st.button("登录", use_container_width=True):
                    if login_email and login_pw:
                        try:
                            supabase.auth.sign_in_with_password({"email": login_email, "password": login_pw})
                            st.rerun()
                        except Exception as e:
                            err_msg = str(e)
                            if "email_not_confirmed" in err_msg:
                                st.warning("⚠️ 邮箱尚未验证！请到注册邮箱点开验证链接，完成验证后再登录。")
                            elif "invalid_credentials" in err_msg:
                                st.error("邮箱或密码不正确，请检查")
                            else:
                                st.error(f"登录失败：{err_msg}")
            with tab_reg:
                reg_email = st.text_input("邮箱", key="reg_email", max_chars=120)
                reg_nick = st.text_input("对外昵称(CN)", max_chars=20, key="reg_nick")
                reg_pw = st.text_input("设置密码", type="password", key="reg_pw", max_chars=128)
                if st.button("完成注册", use_container_width=True):
                    if not (reg_email and reg_pw and reg_nick.strip()):
                        st.error("邮箱、昵称、密码均为必填项")
                    elif len(reg_pw) < 8:
                        st.error("密码至少8位字符")
                    else:
                        try:
                            supabase.auth.sign_in_with_password({"email": reg_email, "password": reg_pw})
                            st.warning("该邮箱已经注册过，请直接前往登录")
                        except Exception:
                            try:
                                res = supabase.auth.sign_up({
                                    "email": reg_email,
                                    "password": reg_pw,
                                    "options": {"data": {"nickname": reg_nick.strip()}}
                                })
                                st.success("注册完成！请前往邮箱点击验证码完成确认，再切换到登录标签页登录")
                            except Exception as e2:
                                err_text = str(e2).lower()
                                if "already registered" in err_text or "email_exists" in err_text:
                                    st.warning("该邮箱已经注册过，请直接登录")
                                elif "email_address_invalid" in err_text:
                                    st.error("邮箱格式校验失败，请确认邮箱")
                                elif "email_address_not_authorized" in err_text:
                                    st.error("Supabase 默认发信限制外部邮箱，请关闭「Confirm email」或者配置自定义 SMTP")
                                else:
                                    st.error(f"注册失败：{e2}")
    st.stop()

current_auth_user = st.session_state.user
uid = str(current_auth_user.id)
profile_resp = supabase.table("users").select("*").eq("id", uid).execute()
data = profile_resp.data or []

# 创建登录用户尚未建立的资料；同时兼容 auth metadata 缺失或为空的情况。
if not data:
    user_metadata = getattr(current_auth_user, "user_metadata", None) or {}
    meta_nick = str(user_metadata.get("nickname", "")).strip() or "匿名"
    try:
        supabase.table("users").upsert(
            {"id": uid, "nickname": meta_nick, "bio": ""},
            on_conflict="id"
        ).execute()
        profile_resp = supabase.table("users").select("*").eq("id", uid).execute()
        data = profile_resp.data or []
    except Exception:
        profile_resp = supabase.table("users").select("*").eq("id", uid).execute()
        data = profile_resp.data or []

if not data:
    st.error("无法读取用户资料，请重新注册")
    supabase.auth.sign_out()
    st.session_state.user = None
    st.rerun()
profile = data[0]
nickname = profile.get("nickname")
bio = profile.get("bio", "")
if not nickname:
    st.title("漫展无料交换平台")
    st.warning("请先设置你的对外昵称(CN)，才能正常使用平台")
    new_nick = st.text_input("输入你的昵称，最多20字符", max_chars=20)
    if st.button("保存昵称") and new_nick.strip():
        supabase.table("users").update({"nickname": new_nick.strip()}).eq("id", uid).execute()
        get_user_cached.clear()
        st.rerun()
    st.stop()
is_fair_admin = profile.get("is_fair_admin", False)

with st.sidebar:
    st.subheader(nickname)
    st.metric("本场积分", profile.get("credit", 0))
    st.metric("永久信誉分", profile.get("reputation", 0))
    st.caption(f"漫展管理员: {is_fair_admin}")
    st.divider()
    if st.button("退出登录", use_container_width=True):
        supabase.auth.sign_out()
        st.session_state.user = None
        st.rerun()

st.title("漫展无料交换平台")
st.divider()
tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
    "发布无料", "交换广场", "自由交换区", "柔造码区", "现场附近", "统计可视化", "个人中心"
])

with tab1:
    st.subheader("发布你的无料物料")
    with st.container(border=True):
        name = st.text_input("无料名称", max_chars=80)
        ip_tag = st.text_input("IP / 作品标签", max_chars=100)
        use_custom_cost = st.checkbox("启用自定义成本计算（填写总花费&份数自动算出每份成本）")
        custom_unit_cost_val = None
        if not use_custom_cost:
            tier_sel = st.selectbox("成本档位", list(COST_TIER.keys()), format_func=lambda x: COST_TIER[x]["name"])
        else:
            tier_sel = 1
            total_cost = st.number_input("总制作花费(元)", min_value=0.0, step=0.1)
            stock_input = st.number_input("制作总份数", min_value=1, value=10)
            if stock_input > 0 and total_cost > 0:
                custom_unit_cost_val = round(total_cost / stock_input,2)
                st.info(f"✅自动计算每份成本：{custom_unit_cost_val} 元")
            stock = stock_input
        if not use_custom_cost:
            stock = st.number_input("准备数量", min_value=1, value=10)
        descr = st.text_area("简单介绍", max_chars=MAX_TEXT_LEN_LONG)
        is_traveler = st.checkbox("游场（无固定摊位）")
        files = st.file_uploader(f"上传图片，单图最大{MAX_IMAGE_SIZE_MB}MB，支持png/jpg", type=["png", "jpg", "jpeg"], accept_multiple_files=True)
        if files:
            st.session_state["preview_img_list"] = process_img_files(files)
        if st.session_state["preview_img_list"]:
            st.write("预览")
            for b in st.session_state["preview_img_list"]:
                st.image(b)
        if st.button("发布"):
            if not name.strip():
                st.toast("无料名称不能为空", icon="⚠️")
            else:
                payload = {
                    "owner_id": uid,
                    "name": name.strip(),
                    "ip": ip_tag.strip(),
                    "tier": tier_sel,
                    "stock": stock,
                    "descr": descr.strip(),
                    "is_traveler": is_traveler,
                    "image_urls": [],
                    "is_public": True
                }
                if use_custom_cost and custom_unit_cost_val is not None:
                    payload["custom_unit_cost"] = custom_unit_cost_val
                img_urls = []
                upload_ok = True
                if files:
                    with st.spinner("图片上传中..."):
                        for f in files:
                            try:
                                url = upload_image_to_storage(f)
                                img_urls.append(url)
                            except Exception as e:
                                st.warning(f"{f.name} 上传失败：{e}")
                                upload_ok = False
                    payload["image_urls"] = img_urls
                if upload_ok:
                    supabase.table("goods").insert(payload).execute()
                    get_goods_cached.clear()
                    st.toast("发布成功，可以前往个人中心查看你的无料", icon="✅")
                    st.session_state["preview_img_list"] = []
                    st.rerun()

with tab2:
    st.subheader("交换广场｜筛选 + 加权排序")
    col_f1, col_f2, col_f3, col_f4 = st.columns(4)
    with col_f1:
        ip_filter = st.text_input("IP 模糊筛选", "", max_chars=80)
    with col_f2:
        tier_list = ["全部"] + [COST_TIER[k]["name"] for k in COST_TIER]
        tier_filter = st.selectbox("成本档位", tier_list)
    with col_f3:
        sort_opt = st.selectbox("排序", [
            "综合加权",
            "稀缺度优先",
            "信誉优先",
            "预估积分升序",
            "预估积分降序"
        ])
    with col_f4:
        area_filter = st.selectbox("位置", ["全部", "仅同区域"])

    goods = get_goods_cached()
    block_list_data = get_my_blocked_uids(uid)
    blocked_uids = {x["blocked_id"] for x in block_list_data}
    goods = [g for g in goods if g["owner_id"] not in blocked_uids]

    if ip_filter.strip():
        goods = [g for g in goods if ip_filter.lower() in g.get("ip", "").lower()]
    if tier_filter != "全部":
        map_name_id = {COST_TIER[k]["name"]: k for k in COST_TIER}
        goods = [g for g in goods if g["tier"] == map_name_id[tier_filter]]
    if area_filter == "仅同区域":
        broadcasts = get_location_broadcasts()
        my_broadcast = next((b for b in broadcasts if b["user_id"] == uid), None)
        if my_broadcast:
            my_area = my_broadcast["area"]
            area_users = [b["user_id"] for b in broadcasts if b["area"] == my_area]
            goods = [g for g in goods if g["owner_id"] in area_users]
        else:
            goods = []
            st.warning("你还没有开启附近广播")

    def get_scarcity(it):
        cnt = get_want_counts_cached().get(it["id"], 0)
        return cnt / max(1, it["stock"])
    def get_owner_rep(it):
        u = get_user_cached(it["owner_id"])
        return float(u["reputation"]) if u else 0
    def get_price(it):
        return get_item_effective_point(it)

    if sort_opt == "综合加权":
        goods = sorted(goods, key=get_item_sort_score, reverse=True)
    elif sort_opt == "稀缺度优先":
        goods = sorted(goods, key=get_scarcity, reverse=True)
    elif sort_opt == "信誉优先":
        goods = sorted(goods, key=get_owner_rep, reverse=True)
    elif sort_opt == "预估积分升序":
        goods = sorted(goods, key=get_price, reverse=False)
    elif sort_opt == "预估积分降序":
        goods = sorted(goods, key=get_price, reverse=True)

    want_count_map = get_want_counts_cached()
    report_reason_options = [
        "恶意抬高无料交换积分牟利",
        "不诚信交换（跑单/虚假描述）",
        "违规内容",
        "骚扰言语",
        "其他"
    ]

    @st.dialog("发起交换意向卡", width="medium")
    def dialog_create_swap_intent(target_owner_uid: str, target_good_id: str):
        my_own_goods = get_my_goods(uid)
        if not my_own_goods:
            st.warning("你还没有发布任何无料，无法发起交换，请先发布无料")
            return
        target_good_data = next((g for g in get_goods_cached() if g["id"] == target_good_id), None)
        st.markdown(f"你想要交换对方物料：**{target_good_data.get('name','') if target_good_data else ''}**")
        my_good_id_sel = st.selectbox("选择我方拿出的无料",
            options=[g["id"] for g in my_own_goods],
            format_func=lambda x: next(g["name"] for g in my_own_goods if g["id"] == x)
        )
        accept_diff = st.checkbox("接受成本补差")
        diff_val = 0.0
        if accept_diff:
            diff_val = st.number_input("补差金额(元)", min_value=0.0, step=0.1, value=0.0)
        note_text = st.text_area("附加留言（可选）", max_chars=MAX_TEXT_LEN_SHORT)
        if st.button("✅提交交换意向卡"):
            my_item_obj = next(g for g in my_own_goods if g["id"] == my_good_id_sel)
            gap_calc = get_item_effective_point(target_good_data) - get_item_effective_point(my_item_obj)
            insert_swap_req({
                "from_uid": uid,
                "to_uid": target_owner_uid,
                "my_item": my_good_id_sel,
                "target_item": target_good_id,
                "gap": gap_calc,
                "cash_diff": diff_val if accept_diff else 0.0,
                "accept_cash_diff": accept_diff,
                "note": note_text.strip(),
                "channel": "意向卡",
                "status": "pending",
                "confirm_from": False,
                "confirm_to": False
            })
            st.toast("交换意向卡已经发送给对方，等待对方处理", icon="✅")
            st.rerun()

    @st.dialog("用户公开资料", width="large")
    def show_user_dialog(owner_uid):
        owner_u = get_user_cached(owner_uid)
        owner_cn = owner_u.get("nickname", "匿名")
        bio_text = owner_u.get("bio","") or "该用户暂未填写简介"
        st.markdown(f"**昵称：{owner_cn}**")
        st.markdown(f"信誉分：{owner_u.get('reputation',0)}")
        is_blocked = owner_uid in blocked_uids
        if owner_uid != uid:
            if st.button("🚫解除拉黑" if is_blocked else "🚫拉黑该用户"):
                res = toggle_block_user(uid, owner_uid)
                st.toast("已解除拉黑" if not res else "已拉黑该用户，广场将不再看到对方物料")
                st.rerun()
        st.divider()
        st.markdown(f"简介：{bio_text}")
        st.divider()
        st.subheader("该用户发布过的物料")
        user_published = supabase.table("goods").select("*").eq("owner_id", owner_uid).eq("is_public",True).order("created_at",desc=True).execute().data or []
        if not user_published:
            st.info("该用户暂无发布物料")
        for pub_good in user_published:
            with st.container(border=True):
                pu_img = pub_good.get("image_urls",[])
                if pu_img:
                    st.image(pu_img[0], width=240)
                st.markdown(f"**{pub_good.get('name','未命名')}**｜库存 {pub_good.get('stock',0)}")
                if owner_uid != uid:
                    if st.button("📩发起交换意向卡", key=f"dialog_swap_{pub_good['id']}"):
                        dialog_create_swap_intent(target_owner_uid=owner_uid, target_good_id=pub_good["id"])
            st.divider()

    @st.dialog("物料完整详情", width="large")
    def show_good_dialog(it):
        imgs = it.get("image_urls",[])
        for img_u in imgs:
            st.image(img_u)
        st.subheader(it.get("name","无标题"))
        st.markdown(f"IP：{it.get('ip','')}")
        st.markdown(f"档位：{COST_TIER[it['tier']]['name']}｜库存：{it.get('stock',0)}｜想要：{want_count_map.get(it['id'],0)}")
        st.divider()
        st.markdown(f"**完整介绍**：{it.get('descr','无')}")
        st.divider()
        st.markdown("全部评论")
        cmts = get_comments_good(it["id"])
        for com in cmts:
            cn_com = com.get("users",{}).get("nickname","匿名")
            st.markdown(f"**{cn_com}**: {com['content']}")
            if com.get("img_url"):
                st.image(com["img_url"])

    if not goods:
        st.info("暂无符合条件的无料（可能被全部拉黑/筛选无结果）")
    else:
        cols = st.columns(2)
        for idx, it in enumerate(goods):
            with cols[idx % 2]:
                owner_u = get_user_cached(it["owner_id"])
                owner_cn = owner_u.get("nickname", "匿名")
                owner_uid = it["owner_id"]
                urls = it.get("image_urls") or []
                img_html = f'<div class="card-img-box"><img src="{urls[0]}" /></div>' if urls else '<div style="height:180px;background:#eee;display:flex;align-items:center;justify-content:center;">无图片</div>'
                st.markdown(f'<div class="card-wrap">{img_html}<div class="card-body">',unsafe_allow_html=True)
                if st.button(f"👤 {owner_cn}", key=f"usr_btn_{it['id']}"):
                    show_user_dialog(owner_uid)
                if st.button(f"📄 {it.get('name','无标题')}", key=f"detail_btn_{it['id']}"):
                    show_good_dialog(it)
                st.caption(f"{COST_TIER[it['tier']]['name']}｜库存 {it.get('stock', 0)}｜想要 {want_count_map.get(it['id'], 0)}｜预估积分:{get_item_effective_point(it)}")
                c_a,c_b,c_c = st.columns([1,1,1])
                with c_a:
                    has_want = user_has_wanted(uid, it["id"])
                    if not has_want:
                        if st.button("❤️ 想要", key=f"want_{it['id']}"):
                            toggle_vote(it["id"], uid)
                            st.rerun()
                    else:
                        if st.button("💔 取消想要", key=f"unwant_{it['id']}"):
                            toggle_vote(it["id"], uid)
                            st.rerun()
                with c_b:
                    if st.button("📩交换意向", key=f"swapbtn_{it['id']}"):
                        dialog_create_swap_intent(owner_uid, it["id"])
                with c_c:
                    rep_open = st.checkbox("举报", key=f"repbox_{it['id']}")
                if rep_open:
                    sel_reason = st.selectbox("选择举报理由", report_reason_options, key=f"reason_{it['id']}")
                    rep_text = st.text_area("补充描述（选填）", key=f"reptext_{it['id']}", max_chars=MAX_TEXT_LEN_LONG)
                    if st.button("提交举报", key=f"submitrep_{it['id']}"):
                        insert_report({
                            "reporter": uid,
                            "target_good": it["id"],
                            "report_reason": sel_reason,
                            "report_desc": rep_text.strip(),
                            "status": "pending",
                            "report_source":"goods"
                        })
                        st.toast("举报已提交，等待管理员审核",icon="⚠️")
                        st.rerun()
                st.markdown("</div></div>",unsafe_allow_html=True)
                with st.expander("留言评论"):
                    comment_file = st.file_uploader("评论附图(可选)", type=["png", "jpg", "jpeg"], key=f"comfu_{it['id']}")
                    comment_bytes = None
                    if comment_file:
                        blist = process_img_files([comment_file])
                        if blist:
                            comment_bytes = blist[0]
                            st.image(comment_bytes)
                    comment_input = st.text_area("写下你的留言", key=f"comtext_{it['id']}", max_chars=MAX_TEXT_LEN_SHORT)
                    if st.button("提交评论", key=f"comsubmit_{it['id']}") and comment_input.strip():
                        with st.spinner("提交评论..."):
                            img_url = None
                            if comment_bytes:
                                class FakeFile:
                                    def __init__(self, b_bytes, name):
                                        self._buf = b_bytes
                                        self.name = name
                                    def getvalue(self):
                                        return self._buf
                                    @property
                                    def type(self):
                                        return "image/jpeg"
                                fakef = FakeFile(comment_bytes, "comment.jpg")
                                img_url = upload_image_to_storage(fakef)
                            supabase.table("comment").insert({
                                "goods_id": it["id"],
                                "sender_uid": uid,
                                "content": comment_input.strip(),
                                "img_url": img_url
                            }).execute()
                        st.toast("评论发布成功", icon="✅")
                        st.rerun()
    st.divider()
    st.subheader("发起交换意向（渠道：意向卡）")
    goods_all = get_goods_cached()
    my_goods = [g for g in goods_all if g["owner_id"] == uid]
    other_goods = [g for g in goods_all if g["owner_id"] != uid and g["owner_id"] not in blocked_uids]
    sel_my = st.selectbox("我方拿出", [g["id"] for g in my_goods], format_func=lambda x: next(g["name"] for g in my_goods if g["id"] == x)) if my_goods else None
    sel_target = st.selectbox("想要对方", [g["id"] for g in other_goods], format_func=lambda x: next(g["name"] for g in other_goods if g["id"] == x)) if other_goods else None
    if sel_my and sel_target and st.button("发起交换意向"):
        g_my = next(g for g in goods_all if g["id"] == sel_my)
        g_tar = next(g for g in goods_all if g["id"] == sel_target)
        gap = get_item_effective_point(g_tar) - get_item_effective_point(g_my)
        insert_swap_req({
            "from_uid": uid,
            "to_uid": g_tar["owner_id"],
            "my_item": sel_my,
            "target_item": sel_target,
            "gap": gap,
            "cash_diff":0.0,
            "accept_cash_diff":False,
            "note":"",
            "channel": "意向卡",
            "status": "pending",
            "confirm_from": False,
            "confirm_to": False
        })
        st.toast("交换意向已发送",icon="✅")
    st.subheader("我发起出去待确认交换")
    reqs = get_swap_requests()
    my_outgoing = [r for r in reqs if r["status"] == "pending" and r["from_uid"] == uid]
    if not my_outgoing:
        st.info("暂无你发出待确认交换意向")
    for r in my_outgoing:
        st.write(f"渠道:{r['channel']}｜补差:{r['gap']} 现金补差:{r.get('cash_diff',0)}")
        if st.button("我方确认完成", key=f"cf_{r['id']}"):
            update_swap_req(r["id"], {"confirm_from":True})
            st.rerun()
        fresh_req = supabase.table("swap_requests").select("*").eq("id",r["id"]).execute().data[0]
        if fresh_req.get("confirm_from") and fresh_req.get("confirm_to") and fresh_req["status"]=="pending":
            update_swap_req(fresh_req["id"], {"status":"done"})
            insert_swap_log({
                "swap_id": fresh_req["id"],
                "channel": fresh_req["channel"],
                "gap": fresh_req["gap"],
                "me_uid": fresh_req["from_uid"],
                "other_uid": fresh_req["to_uid"]
            })
            st.success("交换意向已达成，请前往个人中心交换历史手动确认交换属实")

with tab3:
    st.subheader("自由交换区")
    free_text = st.text_area("写你的意向卡", max_chars=MAX_TEXT_LEN_LONG)
    if st.button("发布自由意向") and free_text.strip():
        insert_free_intent({"owner_id": uid, "content": free_text.strip()})
        st.toast("发布成功",icon="✅")
        st.rerun()
    intent_list = get_free_intents()
    if not intent_list:
        st.info("暂无自由交换意向")
    for intent in intent_list:
        with st.container(border=True):
            st.write(intent["content"])
            if st.button("记录自由交换完成", key=f"free_{intent['id']}"):
                insert_swap_log({
                    "swap_id": intent["id"],
                    "channel": "自由区",
                    "gap": 0,
                    "me_uid": uid,
                    "other_uid": None
                })
                st.toast("交换记录已保存",icon="✅")
                st.rerun()

with tab4:
    st.subheader("柔造码专区")
    with st.container(border=True):
        code = st.text_input("柔造码", max_chars=120)
        ctype = st.radio("类型", ["分享码", "互换码"])
        ip_tag = st.text_input("IP", max_chars=100)
        rz_file = st.file_uploader("上传预览图(可选)", type=["png", "jpg", "jpeg"])
        rz_preview_bytes = None
        if rz_file:
            plist = process_img_files([rz_file])
            if plist:
                rz_preview_bytes = plist[0]
                st.image(rz_preview_bytes)
        if st.button("上架柔造码"):
            preview_img_url = None
            if rz_preview_bytes:
                class FakeFile:
                    def __init__(self, b_bytes, name):
                        self._buf = b_bytes
                        self.name = name
                    def getvalue(self):
                        return self._buf
                    @property
                    def type(self):
                        return "image/jpeg"
                ff = FakeFile(rz_preview_bytes, "rouza.jpg")
                preview_img_url = upload_image_to_storage(ff)
            insert_rouza_code({
                "owner_id": uid,
                "code": code.strip(),
                "code_type": ctype,
                "ip_tag": ip_tag.strip(),
                "preview_img_url": preview_img_url
            })
            st.toast("上架成功",icon="✅")
            st.rerun()
    st.divider()
    rc_list = get_rouza_codes()
    if not rc_list:
        st.info("暂无柔造码")
    for rc in rc_list:
        with st.container(border=True):
            st.code(rc["code"])
            if rc.get("preview_img_url"):
                st.image(rc["preview_img_url"])
            if st.button("确认互换完成", key=f"rc_{rc['id']}"):
                insert_swap_log({
                    "swap_id": rc["id"],
                    "channel": "柔造码",
                    "gap": 0,
                    "me_uid": uid,
                    "other_uid": rc["owner_id"]
                })
                st.toast("交换记录已保存",icon="✅")
                st.rerun()

with tab5:
    st.subheader("附近广播")
    area_list = ["A馆", "B馆", "休息区", "场外"]
    my_area = st.selectbox("我在", area_list)
    dur = st.radio("广播时长(分钟)", [15, 30, 60])
    if st.button("开启广播"):
        expire = datetime.now(timezone.utc) + timedelta(minutes=dur)
        set_location_broadcast(uid, my_area, expire)
        st.toast("广播已开启",icon="✅")
        st.rerun()
    st.divider()
    broadcasts = get_location_broadcasts()
    if not broadcasts:
        st.info("暂无用户开启附近广播")
    for b in broadcasts:
        u = get_user_cached(b["user_id"])
        disp_cn = u.get("nickname", "匿名")
        with st.container(border=True):
            st.write(f"{disp_cn}｜{b['area']}")
            if b["user_id"] != uid and st.button("记录附近交换", key=f"near_{b['user_id']}"):
                insert_swap_log({
                    "swap_id": None,
                    "channel": "附近",
                    "gap": 0,
                    "me_uid": uid,
                    "other_uid": b["user_id"]
                })
                st.toast("交换记录已保存",icon="✅")
                st.rerun()

with tab6:
    st.subheader("指标统计")
    logs = supabase.table("swap_logs").select("*").execute().data or []
    if not logs:
        st.info("暂无交换记录")
    else:
        df = pd.DataFrame(logs)
        st.dataframe(df, use_container_width=True)
        channel_counts = df["channel"].value_counts()
        st.metric("总交换对数", len(df))
        st.write("渠道分布：", channel_counts)
        fig, axes = plt.subplots(1, 3, figsize=(15, 4))
        channel_counts.plot(kind="bar", ax=axes[0])
        axes[0].set_title("交换渠道分布")
        axes[1].hist(df["gap"], bins=10)
        axes[1].set_title("补差频次")
        want_counts = list(get_want_counts_cached().values())
        axes[2].hist(want_counts, bins=8)
        axes[2].set_title("想要热度分布")
        plt.tight_layout()
        st.pyplot(fig)

with tab7:
    st.subheader("个人中心")
    pc_tab1, pc_tab2, pc_tab_new_in, pc_tab_blacklist, pc_tab3, pc_tab4 = st.tabs([
        "我的无料", "交换历史", "收到的互换意向卡", "黑名单管理", "活动场次", "账号设置"
    ])
    with pc_tab1:
        sub_pub, sub_wish = st.tabs(["我发布的", "我想要的"])
        with sub_pub:
            st.markdown("### 我发布的全部无料")
            try:
                my_goods = supabase.table("goods").select("*").eq("owner_id", uid).order("created_at", desc=True).execute().data or []
            except Exception as e:
                st.warning(f"加载失败：{e}")
                my_goods = []
            if not my_goods:
                st.info("你还没有发布任何无料，请前往【发布无料】tab")
            else:
                for idx, g in enumerate(my_goods):
                    with st.container(border=True):
                        c_img, c_info, c_operate = st.columns([1.2, 2, 1])
                        with c_img:
                            img_list = g.get("image_urls") or []
                            if len(img_list) > 0:
                                st.image(img_list[0])
                            else:
                                st.caption("无图片")
                        with c_info:
                            st.markdown(f"**{g.get('name', '未命名')}**")
                            st.caption(f"IP标签：{g.get('ip', '无')}")
                            st.caption(f"剩余库存：{g.get('stock', 0)}")
                            st.caption(f"档位：{COST_TIER.get(g.get('tier', {}), {}).get('name', '未知')}")
                        with c_operate:
                            del_key = f"mygood_del_{g['id']}_{idx}"
                            if st.button("删除本条", key=del_key):
                                @st.dialog("确认删除", width="small")
                                def confirm_del():
                                    st.markdown("确定要删除这条无料吗？删除不可恢复。")
                                    if st.button("✅确认删除"):
                                        delete_good(g["id"])
                                        get_goods_cached.clear()
                                        st.rerun()
                                confirm_del()
                    st.divider()
        with sub_wish:
            st.markdown("### 我标记想要的无料")
            try:
                wish_raw = supabase.table("want_votes").select("goods(*)").eq("user_id", uid).execute().data or []
                wish_goods = [item["goods"] for item in wish_raw if item.get("goods")]
            except Exception as e:
                st.warning(f"加载想要清单失败：{e}")
                wish_goods = []
            if not wish_goods:
                st.info("你还没有标记想要的无料，可以去交换广场浏览添加")
            else:
                for idx, g in enumerate(wish_goods):
                    with st.container(border=True):
                        c_img, c_info, c_operate = st.columns([1.2, 2, 1])
                        with c_img:
                            img_list = g.get("image_urls") or []
                            if len(img_list) > 0:
                                st.image(img_list[0])
                            else:
                                st.caption("无图片")
                        with c_info:
                            st.markdown(f"**{g.get('name', '未命名')}**")
                            st.caption(f"IP标签：{g.get('ip', '无')}")
                            st.caption(f"剩余库存：{g.get('stock', 0)}")
                            st.caption(f"档位：{COST_TIER.get(g.get('tier', {}), {}).get('name', '未知')}")
                        with c_operate:
                            unwish_key = f"unwish_{g['id']}_{idx}"
                            if st.button("取消想要", key=unwish_key):
                                supabase.table("want_votes").delete().eq("user_id", uid).eq("good_id", g["id"]).execute()
                                st.toast("已取消想要",icon="💔")
                                st.rerun()
                    st.divider()
    with pc_tab2:
        st.markdown("### 我的交换历史记录")
        my_logs = get_swap_logs_my(uid)
        if not my_logs:
            st.info("暂无交换记录")
        else:
            for log in my_logs:
                log_id = log.get("id")
                channel = log.get("channel")
                gap = log.get("gap",0)
                me_uid_log = log.get("me_uid")
                other_uid_log = log.get("other_uid")
                confirm_me = log.get("confirm_me", False)
                confirm_other = log.get("confirm_other", False)
                reward_given = log.get("reward_given", False)
                with st.container(border=True):
                    st.markdown(f"- 渠道：`{channel}`｜补差：{gap}")
                    if other_uid_log is not None and me_uid_log is not None:
                        st.caption(f"我方已确认：{'✅是' if confirm_me else '❌否'}｜对方已确认：{'✅是' if confirm_other else '❌否'}｜奖励已发放：{'✅是' if reward_given else '❌否'}")
                        col_btn1, col_btn2 = st.columns(2)
                        with col_btn1:
                            if not confirm_me:
                                if st.button("✅确认本次交换属实完成", key=f"conf_log_{log_id}"):
                                    if me_uid_log == uid:
                                        supabase.table("swap_logs").update({"confirm_me":True}).eq("id",log_id).execute()
                                    elif other_uid_log == uid:
                                        supabase.table("swap_logs").update({"confirm_other":True}).eq("id",log_id).execute()
                                    updated = supabase.table("swap_logs").select("*").eq("id",log_id).execute().data[0]
                                    cm = updated.get("confirm_me")
                                    co = updated.get("confirm_other")
                                    rg = updated.get("reward_given")
                                    if cm and co and not rg:
                                        update_user_reputation(me_uid_log,1)
                                        update_user_reputation(other_uid_log,1)
                                        supabase.table("swap_logs").update({"reward_given":True}).eq("id",log_id).execute()
                                        st.toast("双方确认完毕，双方信誉+1",icon="🎉")
                                    st.rerun()
                        with col_btn2:
                            if st.button("❌本次交换未成功/描述不符", key=f"dispute_log_{log_id}"):
                                with st.expander("填写纠纷原因，可提交举报给管理员审核"):
                                    dispute_text = st.text_area("描述纠纷情况",key=f"disp_text_{log_id}",max_chars=MAX_TEXT_LEN_LONG)
                                    if st.button("提交交换纠纷举报",key=f"submit_disp_{log_id}"):
                                        insert_report({
                                            "reporter":uid,
                                            "report_reason":"交换纠纷（跑单/实物与描述不符）",
                                            "report_desc":dispute_text.strip(),
                                            "status":"pending",
                                            "report_source":"swap_dispute",
                                            "target_swap_log":log_id
                                        })
                                        supabase.table("swap_logs").update({"dispute_note":dispute_text.strip()}).eq("id",log_id).execute()
                                        st.toast("纠纷举报已提交，等待管理员审核",icon="⚠️")
                                        st.rerun()
                    else:
                        st.caption("该记录无对应对方用户，不支持确认与纠纷举报")
                st.divider()
    with pc_tab_new_in:
        st.markdown("### 📩收到别人发来的交换意向卡")
        all_req = get_swap_requests()
        incoming = [r for r in all_req if r["to_uid"] == uid and r["status"] == "pending"]
        if not incoming:
            st.info("目前没有收到交换意向卡")
        for req in incoming:
            from_user = get_user_cached(req["from_uid"])
            from_cn = from_user.get("nickname","匿名") if from_user else "匿名用户"
            my_item_data = next((g for g in get_goods_cached() if g["id"] == req["my_item"]), None)
            target_item_data = next((g for g in get_goods_cached() if g["id"] == req["target_item"]), None)
            with st.container(border=True):
                st.markdown(f"**发起方：{from_cn}**")
                st.markdown(f"对方拿出物料：{my_item_data.get('name','未知') if my_item_data else '已删除'}")
                st.markdown(f"想要你的物料：{target_item_data.get('name','未知') if target_item_data else '已删除'}")
                st.markdown(f"预估积分差：{req.get('gap',0)}｜接受现金补差：{req.get('accept_cash_diff',False)} 补差 {req.get('cash_diff',0)}元")
                note_content = req.get("note","无留言")
                st.markdown(f"附加留言：{note_content}")
                col_acc, col_rej = st.columns(2)
                with col_acc:
                    if st.button("✅同意本次交换意向", key=f"in_accept_{req['id']}"):
                        update_swap_req(req["id"], {"confirm_to":True})
                        st.rerun()
                with col_rej:
                    if st.button("❌婉拒交换意向", key=f"in_reject_{req['id']}"):
                        update_swap_req(req["id"], {"status":"rejected"})
                        st.toast("已婉拒该交换意向",icon="💔")
                        st.rerun()
                fresh_req = supabase.table("swap_requests").select("*").eq("id",req["id"]).execute().data[0]
                if fresh_req.get("confirm_from") and fresh_req.get("confirm_to") and fresh_req["status"] == "pending":
                    update_swap_req(fresh_req["id"], {"status":"done"})
                    insert_swap_log({
                        "swap_id": fresh_req["id"],
                        "channel": fresh_req["channel"],
                        "gap": fresh_req["gap"],
                        "me_uid": fresh_req["from_uid"],
                        "other_uid": fresh_req["to_uid"]
                    })
                    st.success("✅交换意向达成！请到交换历史确认交换完成，获取信誉分")
            st.divider()
    with pc_tab_blacklist:
        st.markdown("### 🚫我的黑名单（被拉黑用户的物料不会出现在交换广场）")
        bl_resp = supabase.table("block_list").select("*").eq("blocker_id",str(uid)).order("created_at",desc=True).execute()
        bl_rows = bl_resp.data or []
        if not bl_rows:
            st.info("你的黑名单为空")
        else:
            bid_list = [x["blocked_id"] for x in bl_rows]
            prof_resp = supabase.table("users").select("id,nickname").in_("id", bid_list).execute()
            prof_map = {p["id"]:p["nickname"] for p in prof_resp.data or []}
            for bl in bl_rows:
                bid = bl["blocked_id"]
                b_nick = prof_map.get(bid,"未知用户")
                with st.container(border=True):
                    st.write(f"被拉黑用户：**{b_nick}** (`{bid}`)")
                    if st.button("解除拉黑",key=f"unblock_{bl['id']}"):
                        supabase.table("block_list").delete().eq("id",bl["id"]).execute()
                        get_my_blocked_uids.clear()
                        st.rerun()
    with pc_tab3:
        st.markdown("### 参加漫展场次历史")
        event_rows = supabase.table("user_event_record").select("*,fair(fair_name,hall_name)").eq("uid", uid).order("join_at", desc=True).execute().data or []
        if not event_rows:
            st.info("暂无参与场次记录")
        else:
            for ev in event_rows:
                fair_info = ev.get("fair", {}) or {}
                st.markdown(f"- {fair_info.get('fair_name', '未知漫展')} {fair_info.get('hall_name', '')} | {utc_to_local_str(ev.get('join_at',''))}")
        st.divider()
        st.subheader("漫展管理员申请")
        apply_text = st.text_area("填写申请说明，写明你的身份证明",max_chars=MAX_TEXT_LEN_LONG)
        apply_img_file = st.file_uploader("上传证明材料图片（可选）", type=["png", "jpg", "jpeg"])
        apply_img_url = None
        if apply_img_file:
            plist = process_img_files([apply_img_file])
            if plist:
                class FakeFile:
                    def __init__(self, b_bytes, name):
                        self._buf = b_bytes
                        self.name = name
                    def getvalue(self):
                        return self._buf
                    @property
                    def type(self):
                        return "image/jpeg"
                ff = FakeFile(plist[0], "apply.jpg")
                apply_img_url = upload_image_to_storage(ff)
        if st.button("提交管理员申请") and apply_text.strip():
            supabase.table("admin_apply").insert({
                "apply_uid": uid,
                "apply_text": apply_text.strip(),
                "proof_img_url": apply_img_url
            }).execute()
            st.toast("申请已提交，等待审核",icon="✅")
            st.rerun()
    with pc_tab4:
        st.subheader("账号设置")
        new_edit_nick = st.text_input("修改昵称(CN)", value=nickname, max_chars=20)
        new_bio = st.text_area("个人公开简介（其他用户可以看到）", value=bio, max_chars=MAX_TEXT_LEN_LONG)
        if st.button("保存账号设置"):
            supabase.table("users").update({"nickname":new_edit_nick.strip(),"bio":new_bio.strip()}).eq("id",uid).execute()
            get_user_cached.clear()
            st.toast("账号设置已保存",icon="✅")
            st.rerun()

    if is_fair_admin:
        st.divider()
        st.subheader("漫展管理员后台面板")
        adm_tab1, adm_tab2, adm_tab3, adm_tab4 = st.tabs(["举报工单", "管理员申请审核", "漫展厅管理", "物料总管理"])
        with adm_tab1:
            try:
                reports_all = supabase.table("reports").select("*").eq("status", "pending").execute().data or []
            except Exception as err:
                st.warning(f"举报工单加载失败：{err}")
                reports_all = []
            if not reports_all:
                st.info("暂无待处理举报工单")
            else:
                for rep in reports_all:
                    with st.container(border=True):
                        st.markdown(f"**举报来源**：{rep.get('report_source','goods')}")
                        st.markdown(f"**举报理由**：{rep.get('report_reason')}")
                        st.markdown(f"**补充描述**：{rep.get('report_desc', '无')}")
                        target_good_id = rep.get("target_good")
                        target_swap_log_id = rep.get("target_swap_log")
                        if target_good_id:
                            st.divider()
                            st.markdown("🔍被举报物料详情")
                            g_res = supabase.table("goods").select("*").eq("id", target_good_id).execute()
                            if g_res.data:
                                target_good = g_res.data[0]
                                st.markdown(f"物料名称：{target_good.get('name','')}")
                                img_urls = target_good.get("image_urls",[])
                                if img_urls:
                                    st.image(img_urls[0], width=220)
                        if target_swap_log_id:
                            st.divider()
                            st.markdown("🔍纠纷对应的交换记录")
                            log_res = supabase.table("swap_logs").select("*").eq("id",target_swap_log_id).execute()
                            if log_res.data:
                                log_item = log_res.data[0]
                                st.write(f"渠道:{log_item.get('channel')}，补差:{log_item.get('gap')}，纠纷备注：{log_item.get('dispute_note','无')}")
                        c1,c2 = st.columns(2)
                        with c1:
                            if st.button("核实处理（处罚被举报人信誉‑5）", key=f"rep_approve_{rep['id']}"):
                                @st.dialog("确认处罚", width="small")
                                def confirm_punish():
                                    st.markdown("确认核实举报并扣减对方信誉-5？操作不可逆。")
                                    if st.button("✅确认执行"):
                                        reporter_uid = rep.get("reporter")
                                        bad_uid = None
                                        if target_good_id:
                                            g_data = supabase.table("goods").select("owner_id").eq("id",target_good_id).execute()
                                            if g_data.data:
                                                bad_uid = g_data.data[0]["owner_id"]
                                                update_user_reputation(bad_uid, -5)
                                        elif target_swap_log_id:
                                            l_data = supabase.table