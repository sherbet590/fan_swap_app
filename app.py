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

base_path = Path(__file__).parent
env_file = base_path / ".env"
if env_file.exists():
    load_dotenv(dotenv_path=env_file)

SUPABASE_URL = st.secrets.get("SUPABASE_URL") or os.getenv("SUPABASE_URL")
SUPABASE_ANON_KEY = st.secrets.get("SUPABASE_ANON_KEY") or os.getenv("SUPABASE_ANON_KEY")
SUPABASE_SERVICE_ROLE_KEY = st.secrets.get("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY")

@st.cache_resource
def get_supabase() -> Client:
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise RuntimeError("环境变量读取失败，请检查.env")
    return create_client(SUPABASE_URL, SUPABASE_ANON_KEY)

supabase = get_supabase()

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

# --------------------------缓存查询优化--------------------------
@st.cache_data(ttl=30)
def get_want_counts_cached():
    rows = supabase.table("want_votes").select("good_id").execute().data or []
    cnt = {}
    for r in rows:
        gid = r["good_id"]
        cnt[gid] = cnt.get(gid, 0) + 1
    return cnt

@st.cache_data(ttl=30)
def get_goods_cached():
    res = supabase.table("goods").select("*").order("created_at", desc=True).execute()
    return res.data or []

@st.cache_data(ttl=25)
def get_user_cached(user_id: str):
    r = supabase.table("users").select("*").eq("id", user_id).execute()
    return r.data[0] if r.data else None

@st.cache_data(ttl=20)
def get_comments_good(good_id):
    res = supabase.table("comment").select("*,users(nickname)").eq("goods_id", good_id).order("created_at", desc=True).execute()
    return res.data or []

# --------------------------工具函数--------------------------
def user_has_wanted(user_id: str, good_id: str) -> bool:
    resp = supabase.table("want_votes").select("id").eq("user_id", user_id).eq("good_id", good_id).execute()
    return len(resp.data) > 0

def fetch_my_votes(uid):
    if not uid:
        return set()
    res = supabase.table("want_votes").select("good_id").eq("user_id", str(uid)).execute()
    voted = {r["good_id"] for r in res.data or []}
    return voted

def delete_good(good_id):
    supabase.table("goods").delete().eq("id", good_id).execute()

def toggle_vote(good_id, uid):
    voted = fetch_my_votes(uid)
    if good_id in voted:
        supabase.table("want_votes").delete().eq("good_id", good_id).eq("user_id", str(uid)).execute()
    else:
        supabase.table("want_votes").insert({"good_id": good_id, "user_id": str(uid)}).execute()

def get_my_goods(user_uid):
    res = supabase.table("goods").select("*").eq("owner_id", str(user_uid)).execute()
    return res.data or []

def upload_image_to_storage(file):
    import uuid
    safe_name = f"{uuid.uuid4().hex}_{file.name.encode('ascii', 'ignore').decode('ascii')}"
    path = safe_name
    supabase.storage.from_("wuliao_images").upload(path, file.getvalue(), file_options={"content-type": file.type})
    url = supabase.storage.from_("wuliao_images").get_public_url(path)
    return url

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
    supabase.table("swap_logs").insert(log).execute()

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
        dt = datetime.fromisoformat(x["expire_at"])
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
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
    tid = item["tier"]
    base = COST_TIER[tid]["base"]
    want_cnt = get_want_counts_cached().get(item["id"], 0)
    supply = max(1, item["stock"])
    ratio = want_cnt / supply
    multiplier = min(1 + ratio * 0.3, MAX_PREMIUM_RATIO)
    return round(base * multiplier, 2)

def get_item_sort_score(item):
    want_cnt = get_want_counts_cached().get(item["id"],0)
    supply = max(1, item["stock"])
    scarcity = want_cnt / supply
    owner = get_user_cached(item["owner_id"])
    rep = float(owner["reputation"]) if owner else 0
    return round(scarcity*0.6 + rep*0.008,3)

# 图片公共处理
def process_img_files(files):
    preview_list = []
    if not files:
        return preview_list
    try:
        for f in files:
            img = Image.open(f)
            img = ImageOps.exif_transpose(img)
            max_width = 1200
            if img.width > max_width:
                ratio = max_width / img.width
                new_size = (int(img.width * ratio), int(img.height * ratio))
                img = img.resize(new_size, Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            fmt = img.format if img.format else "JPEG"
            if fmt == "PNG":
                img.save(buf, format="PNG")
            else:
                img.save(buf, format="JPEG", quality=85)
            buf.seek(0)
            preview_list.append(buf.getvalue())
    except Exception as e:
        st.error(f"图片预处理失败:{e}")
    return preview_list

# --------------------------会话状态--------------------------
if "preview_img_list" not in st.session_state:
    st.session_state["preview_img_list"] = []
if "comment_img_bytes" not in st.session_state:
    st.session_state["comment_img_bytes"] = None
if "rouza_preview_bytes" not in st.session_state:
    st.session_state["rouza_preview_bytes"] = None

# --------------------------登录校验--------------------------
user_session = supabase.auth.get_user()
if (not user_session) or (not user_session.user):
    st.subheader("请登录")
    email = st.text_input("邮箱")
    pw = st.text_input("密码", type="password")
    c1, c2 = st.columns(2)
    with c1:
        if st.button("注册账号") and email and pw:
            supabase.auth.sign_up({"email": email, "password": pw})
            st.info("注册完成，请登录")
    with c2:
        if st.button("登录") and email and pw:
            try:
                supabase.auth.sign_in_with_password({"email": email, "password": pw})
                st.rerun()
            except Exception as e:
                st.error(f"登录失败：{e}")
    st.stop()

current_auth_user = user_session.user
uid = current_auth_user.id

profile_resp = supabase.table("users").select("*").eq("id", uid).execute()
data = profile_resp.data
if not data:
    st.error("找不到用户资料")
    st.stop()
profile = data[0]

# 强制设置昵称CN
nickname = profile.get("nickname")
if not nickname:
    st.warning("✨请先设置你的对外昵称(CN)，才能使用平台全部功能")
    new_nick = st.text_input("输入你的昵称，最多20字符", max_chars=20)
    if st.button("保存昵称") and new_nick.strip():
        supabase.table("users").update({"nickname": new_nick.strip()}).eq("id", uid).execute()
        get_user_cached.clear()
        st.rerun()
    st.stop()

is_fair_admin = profile.get("is_fair_admin", False)

# 侧边栏简化
st.sidebar.subheader(f"用户：{nickname}")
st.sidebar.metric("本场积分", profile.get("credit",0))
st.sidebar.metric("永久信誉分", profile.get("reputation",0))
st.sidebar.caption(f"漫展管理员: {is_fair_admin}")
if st.sidebar.button("退出登录"):
    supabase.auth.sign_out()
    st.rerun()

# Tab页面，新增个人中心
tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
    "发布无料", "交换广场", "自由交换区", "柔造码区", "现场附近", "统计可视化","个人中心"
])

# ==========Tab1 发布无料==========
with tab1:
    st.subheader("发布你的无料物料")
    name = st.text_input("无料名称")
    ip_tag = st.text_input("IP / 作品标签")
    tier_sel = st.selectbox("成本档位", list(COST_TIER.keys()), format_func=lambda x:COST_TIER[x]["name"])
    stock = st.number_input("准备数量", min_value=1, value=10)
    descr = st.text_area("简单介绍")
    is_traveler = st.checkbox("游场（无固定摊位）")

    files = st.file_uploader("上传图片", type=["png","jpg","jpeg"], accept_multiple_files=True)
    if files:
        st.session_state["preview_img_list"] = process_img_files(files)

    if st.session_state["preview_img_list"]:
        st.write("预览：")
        for b in st.session_state["preview_img_list"]:
            st.image(b, width=200)

    img_urls = []
    if st.button("发布"):
        if files:
            for f in files:
                img_urls.append(upload_image_to_storage(f))
            st.success(f"{len(img_urls)}张图片上传完成")
            supabase.table("goods").insert({
                "owner_id": uid,
                "name": name,
                "ip": ip_tag,
                "tier": tier_sel,
                "stock": stock,
                "descr": descr,
                "is_traveler": is_traveler,
                "image_urls": img_urls
            }).execute()
            st.success("发布成功，可以去【个人中心】查看你的无料")
            st.session_state["preview_img_list"] = []
            st.rerun()

# ==========Tab2 交换广场==========
with tab2:
    st.subheader("交换广场｜筛选 + 加权排序")
    col_f1, col_f2, col_f3, col_f4 = st.columns(4)
    with col_f1:
        ip_filter = st.text_input("IP 模糊筛选", "")
    with col_f2:
        tier_list = ["全部"] + [COST_TIER[k]["name"] for k in COST_TIER]
        tier_filter = st.selectbox("成本档位", tier_list)
    with col_f3:
        sort_opt = st.selectbox("排序", [
            "综合加权(稀缺+信誉)",
            "稀缺度优先",
            "信誉优先",
            "预估积分升序",
            "预估积分降序"
        ])
    with col_f4:
        area_filter = st.selectbox("位置", ["全部", "仅同区域"])

    goods = get_goods_cached()
    if ip_filter.strip():
        goods = [g for g in goods if ip_filter.lower() in g.get("ip","").lower()]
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

    if sort_opt == "综合加权(稀缺+信誉)":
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

    for it in goods:
        with st.container(border=True):
            c1, c2, c3, c4 = st.columns([2,1,1,1])
            with c1:
                urls = it.get("image_urls") or []
                if urls:
                    st.image(urls[0], width=120)
                owner_u = get_user_cached(it["owner_id"])
                owner_cn = owner_u.get("nickname","匿名")
                st.markdown(f"**{it.get('name','无标题')}**｜{it.get('ip','')} 发布者：`{owner_cn}`")
                st.caption(f"{COST_TIER[it['tier']]['name']}｜库存 {it.get('stock',0)}｜想要 {want_count_map.get(it['id'],0)}")
                st.caption(it.get("descr", ""))
            with c2:
                st.markdown(f"预估积分：{get_item_effective_point(it)}")
            with c3:
                if not user_has_wanted(uid, it["id"]):
                    if st.button("想要", key=f"want_{it['id']}"):
                        add_want(uid, it["id"])
                        st.rerun()
                else:
                    st.caption("已想要")
            with c4:
                rep_open = st.checkbox("举报", key=f"repbox_{it['id']}")
            if rep_open:
                sel_reason = st.selectbox("选择举报理由", report_reason_options, key=f"reason_{it['id']}")
                rep_text = st.text_area("补充描述（选填）",key=f"reptext_{it['id']}")
                if st.button("提交举报", key=f"submitrep_{it['id']}"):
                    insert_report({
                        "reporter": uid,
                        "target_good": it["id"],
                        "report_reason": sel_reason,
                        "report_desc": rep_text,
                        "status":"pending"
                    })
                    update_user_reputation(it["owner_id"], -5)
                    st.warning("举报提交完成，对方信誉 -5，等待管理员处理")
                    st.rerun()
        # 评论区
        st.markdown("📝留言评论")
        comment_file = st.file_uploader("评论附图(可选)",type=["png","jpg","jpeg"],key=f"comfu_{it['id']}")
        comment_bytes = None
        if comment_file:
            blist = process_img_files([comment_file])
            if blist:
                comment_bytes = blist[0]
                st.image(comment_bytes,width=150)
        comment_input = st.text_area("写下你的留言",key=f"comtext_{it['id']}")
        if st.button("提交评论",key=f"comsubmit_{it['id']}") and comment_input.strip():
            img_url = None
            if comment_bytes:
                class FakeFile:
                    def __init__(self,b_bytes,name):
                        self._buf = b_bytes
                        self.name=name
                    def getvalue(self):
                        return self._buf
                    @property
                    def type(self):
                        return "image/jpeg"
                fakef = FakeFile(comment_bytes,"comment.jpg")
                img_url = upload_image_to_storage(fakef)
            supabase.table("comment").insert({
                "goods_id":it["id"],
                "sender_uid":uid,
                "content":comment_input.strip(),
                "img_url":img_url
            }).execute()
            st.rerun()
        com_list = get_comments_good(it["id"])
        for com in com_list:
            cn_com = com.get("users",{}).get("nickname","匿名")
            st.markdown(f"**{cn_com}**: {com['content']}")
            if com.get("img_url"):
                st.image(com["img_url"],width=140)
        st.divider()

    # 发起交换意向
    st.subheader("发起交换意向（渠道：意向卡）")
    goods_all = get_goods_cached()
    my_goods = [g for g in goods_all if g["owner_id"] == uid]
    other_goods = [g for g in goods_all if g["owner_id"] != uid]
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
            "channel": "意向卡",
            "status": "pending",
            "confirm_from": False,
            "confirm_to": False
        })
        st.success("意向发送")

    st.subheader("待确认交换")
    reqs = get_swap_requests()
    for r in reqs:
        if r["status"] != "pending":
            continue
        st.write(f"渠道:{r['channel']}｜补差:{r['gap']}")
        if r["to_uid"] == uid:
            a,b,c = st.columns(3)
            with a:
                if st.button("接受", key=f"acc_{r['id']}"):
                    update_swap_req(r["id"], {"confirm_to": True})
                    st.rerun()
            with b:
                if st.button("婉拒", key=f"rej_{r['id']}"):
                    update_swap_req(r["id"], {"status": "rejected"})
                    st.rerun()
            with c:
                if st.button("举报放鸽子", key=f"rf_{r['id']}"):
                    update_user_reputation(r["from_uid"], -8)
                    update_swap_req(r["id"], {"status": "rejected"})
                    st.rerun()
        if r["from_uid"] == uid:
            if st.button("我方确认完成", key=f"cf_{r['id']}"):
                update_swap_req(r["id"], {"confirm_from": True})
                st.rerun()
        if r["confirm_from"] and r["confirm_to"]:
            update_swap_req(r["id"], {"status": "done"})
            from_u = get_user_cached(r["from_uid"])
            to_u = get_user_cached(r["to_uid"])
            new_credit = float(from_u["credit"]) - max(0, float(r["gap"]))
            update_user_credit(r["from_uid"], new_credit)
            update_user_reputation(r["from_uid"], 1)
            update_user_reputation(r["to_uid"], 1)
            insert_swap_log({
                "swap_id": r["id"],
                "channel": r["channel"],
                "gap": r["gap"],
                "me_uid": r["from_uid"],
                "other_uid": r["to_uid"]
            })
            st.success("交换完成，已写入日志")

# ==========Tab3 自由交换区==========
with tab3:
    st.subheader("自由交换区")
    free_text = st.text_area("写你的意向卡")
    if st.button("发布自由意向") and free_text.strip():
        insert_free_intent({
            "owner_id": uid,
            "content": free_text
        })
        st.success("发布")
    for intent in get_free_intents():
        st.write(intent["content"])
        if st.button("记录自由交换完成", key=f"free_{intent['id']}"):
            insert_swap_log({
                "swap_id": intent["id"],
                "channel": "自由区",
                "gap": 0,
                "me_uid": uid,
                "other_uid": None
            })
            st.success("已记录")

# ==========Tab4 柔造码区（新增预览图）==========
with tab4:
    st.subheader("柔造码专区")
    code = st.text_input("柔造码")
    ctype = st.radio("类型", ["分享码", "互换码"])
    ip_tag = st.text_input("IP")
    rz_file = st.file_uploader("上传预览图(可选)",type=["png","jpg","jpeg"])
    rz_preview_bytes = None
    if rz_file:
        plist = process_img_files([rz_file])
        if plist:
            rz_preview_bytes = plist[0]
            st.image(rz_preview_bytes,width=180)
    if st.button("上架柔造码"):
        preview_img_url = None
        if rz_preview_bytes:
            class FakeFile:
                def __init__(self,b_bytes,name):
                    self._buf = b_bytes
                    self.name=name
                def getvalue(self):
                    return self._buf
                @property
                def type(self):
                    return "image/jpeg"
            ff = FakeFile(rz_preview_bytes,"rouza.jpg")
            preview_img_url = upload_image_to_storage(ff)
        insert_rouza_code({
            "owner_id": uid,
            "code": code,
            "code_type": ctype,
            "ip_tag": ip_tag,
            "preview_img_url": preview_img_url
        })
        st.success("柔造码上架成功")
    for rc in get_rouza_codes():
        st.code(rc["code"])
        if rc.get("preview_img_url"):
            st.image(rc["preview_img_url"],width=160)
        if st.button("确认互换完成", key=f"rc_{rc['id']}"):
            update_user_reputation(rc["owner_id"], 1)
            insert_swap_log({
                "swap_id": rc["id"],
                "channel": "柔造码",
                "gap": 0,
                "me_uid": uid,
                "other_uid": rc["owner_id"]
            })

# ==========Tab5 现场附近==========
with tab5:
    st.subheader("附近广播")
    area_list = ["A馆","B馆","休息区","场外"]
    my_area = st.selectbox("我在", area_list)
    dur = st.radio("广播时长(分钟)", [15,30,60])
    if st.button("开启广播"):
        expire = datetime.utcnow() + timedelta(minutes=dur)
        set_location_broadcast(uid, my_area, expire)
        st.success("广播开启")
    broadcasts = get_location_broadcasts()
    for b in broadcasts:
        u = get_user_cached(b["user_id"])
        disp_cn = u.get("nickname","匿名")
        st.write(f"{disp_cn}｜{b['area']}")
        if b["user_id"] != uid and st.button("记录附近交换", key=f"near_{b['user_id']}"):
            insert_swap_log({
                "swap_id": None,
                "channel": "附近",
                "gap": 0,
                "me_uid": uid,
                "other_uid": b["user_id"]
            })
            st.success("已记录交换")

# ==========Tab6 统计可视化==========
with tab6:
    st.subheader("研究指标统计")
    logs = supabase.table("swap_logs").select("*").execute().data or []
    if not logs:
        st.info("暂无交换记录")
    else:
        df = pd.DataFrame(logs)
        st.dataframe(df)
        channel_counts = df["channel"].value_counts()
        st.metric("总交换对数", len(df))
        st.write("渠道分布：", channel_counts)
        fig, axes = plt.subplots(1,3, figsize=(15,4))
        channel_counts.plot(kind="bar", ax=axes[0])
        axes[0].set_title("交换渠道分布")
        axes[1].hist(df["gap"], bins=10)
        axes[1].set_title("补差频次")
        want_counts = list(get_want_counts_cached().values())
        axes[2].hist(want_counts, bins=8)
        axes[2].set_title("想要热度分布")
        plt.tight_layout()
        st.pyplot(fig)

# ==========Tab7 个人中心【全部迁移到此】==========
with tab7:
    st.subheader("👤个人中心")
    pc_tab1,pc_tab2,pc_tab3,pc_tab4 = st.tabs(["我的无料","交换历史","活动场次","账号设置"])
    with pc_tab1:
        st.markdown("### 我发布的全部无料")
        my_goods = get_my_goods(uid)
        if not my_goods:
            st.info("你还没有发布任何无料，请前往【发布无料】tab")
        else:
            for idx, g in enumerate(my_goods):
                with st.container(border=True):
                    c_img, c_info, c_operate = st.columns([1.2, 2, 1])
                    with c_img:
                        img_list = g.get("image_urls") or []
                        if len(img_list) > 0:
                            st.image(img_list[0], width=110)
                        else:
                            st.caption("无图片")
                    with c_info:
                        st.markdown(f"**{g.get('name','未命名')}**")
                        st.caption(f"IP标签：{g.get('ip','无')}")
                        st.caption(f"剩余库存：{g.get('stock',0)}")
                        st.caption(f"档位：{COST_TIER.get(g.get('tier'),{}).get('name','未知')}")
                    with c_operate:
                        del_key = f"mygood_del_{g['id']}_{idx}"
                        if st.button("🗑 删除本条", key=del_key):
                            delete_good(g["id"])
                            st.success("已删除你的无料，页面刷新")
                            st.rerun()
                st.divider()
    with pc_tab2:
        st.markdown("### 我的交换历史记录")
        my_logs = get_swap_logs_my(uid)
        if not my_logs:
            st.info("暂无交换记录")
        else:
            for log in my_logs:
                st.markdown(f"- 渠道：`{log.get('channel')}`｜补差：{log.get('gap',0)}")
    with pc_tab3:
        st.markdown("### 参加漫展场次历史")
        event_rows = supabase.table("user_event_record").select("*,fair(fair_name,hall_name)").eq("uid",uid).order("join_at",desc=True).execute().data or []
        if not event_rows:
            st.info("暂无参与场次记录")
        else:
            for ev in event_rows:
                fair_info = ev.get("fair",{}) or {}
                st.markdown(f"- {fair_info.get('fair_name','未知漫展')} {fair_info.get('hall_name','')} | {ev.get('join_at')}")
        st.divider()
        st.subheader("🎫漫展管理员申请")
        apply_text = st.text_area("填写申请说明，写明你的身份证明")
        apply_img_file = st.file_uploader("上传证明材料图片（可选）",type=["png","jpg","jpeg"])
        apply_img_url = None
        if apply_img_file:
            plist = process_img_files([apply_img_file])
            if plist:
                class FakeFile:
                    def __init__(self,b_bytes,name):
                        self._buf = b_bytes
                        self.name=name
                    def getvalue(self):
                        return self._buf
                    @property
                    def type(self):
                        return "image/jpeg"
                ff = FakeFile(plist[0],"apply.jpg")
                apply_img_url = upload_image_to_storage(ff)
        if st.button("提交管理员申请") and apply_text.strip():
            supabase.table("admin_apply").insert({
                "apply_uid":uid,
                "apply_text":apply_text,
                "proof_img_url":apply_img_url
            }).execute()
            st.success("申请已提交，等待审核")
    with pc_tab4:
        st.subheader("修改昵称(CN)")
        new_edit_nick = st.text_input("新昵称",value=nickname,max_chars=20)
        if st.button("更新昵称") and new_edit_nick.strip():
            supabase.table("users").update({"nickname":new_edit_nick.strip()}).eq("id",uid).execute()
            get_user_cached.clear()
            st.rerun()

    # 管理员专属面板
    if is_fair_admin:
        st.divider()
        st.subheader("🔧漫展管理员后台面板")
        adm_tab1,adm_tab2,adm_tab3 = st.tabs(["举报工单","管理员申请审核","漫展展厅管理"])
        with adm_tab1:
            reports_all = supabase.table("reports").select("*,reporter_user:nickname,target_good(*)").eq("status","pending").execute().data or []
            if not reports_all:
                st.info("暂无待处理举报")
            else:
                for rep in reports_all:
                    st.markdown(f"理由：{rep.get('report_reason')}")
                    st.markdown(f"补充：{rep.get('report_desc','')}")
                    c1,c2 = st.columns(2)
                    with c1:
                        if st.button("核实处理",key=f"rep_approve_{rep['id']}"):
                            supabase.table("reports").update({"status":"approved"}).eq("id",rep["id"]).execute()
                            st.rerun()
                    with c2:
                        if st.button("驳回举报",key=f"rep_rej_{rep['id']}"):
                            supabase.table("reports").update({"status":"rejected"}).eq("id",rep["id"]).execute()
                            st.rerun()
                    st.divider()
        with adm_tab2:
            apply_list = supabase.table("admin_apply").select("*,apply_user:nickname").eq("status","pending").execute().data or []
            if not apply_list:
                st.info("暂无待审核申请")
            else:
                for ap in apply_list:
                    st.markdown(f"申请说明：{ap.get('apply_text')}")
                    if ap.get("proof_img_url"):
                        st.image(ap["proof_img_url"],width=220)
                    aa,bb = st.columns(2)
                    with aa:
                        if st.button("通过申请",key=f"ap_pass_{ap['id']}"):
                            supabase.table("users").update({"is_fair_admin":True}).eq("id",ap["apply_uid"]).execute()
                            supabase.table("admin_apply").update({"status":"pass"}).eq("id",ap["id"]).execute()
                            get_user_cached.clear()
                            st.rerun()
                    with bb:
                        if st.button("拒绝申请",key=f"ap_ref_{ap['id']}"):
                            supabase.table("admin_apply").update({"status":"refuse"}).eq("id",ap["id"]).execute()
                            st.rerun()
                    st.divider()
        with adm_tab3:
            st.subheader("新增漫展展厅")
            f_name = st.text_input("漫展名称")
            f_hall = st.text_input("展厅名称")
            if st.button("写入展厅") and f_name.strip() and f_hall.strip():
                supabase.table("fair").insert({
                    "fair_name":f_name.strip(),
                    "hall_name":f_hall.strip(),
                    "admin_uid":uid
                }).execute()
                st.success("展厅录入成功")
            st.markdown("已有展厅列表")
            fair_list = supabase.table("fair").select("*").execute().data or []
            for f in fair_list:
                st.write(f"{f.get('fair_name')} - {f.get('hall_name')}")