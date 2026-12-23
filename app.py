"""واجهة المساعد الدراسي. التشغيل:  streamlit run app.py"""
import os
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path

import streamlit as st

from agent import BASE_URL, AgentError, Lecture, Progress, StudyAgent

# على Streamlit Cloud المفتاح ينحط بـ Secrets
try:
    if "GEMINI_API_KEY" in st.secrets:
        os.environ.setdefault("GEMINI_API_KEY", str(st.secrets["GEMINI_API_KEY"]))
except Exception:
    pass    # ماكو ملف Secrets، يعني شغال على الحاسبة

HOSTED = bool(os.getenv("HOSTED")) or str(Path(__file__).resolve()).startswith("/mount/src")   # البرنامج على سيرفر مو على الحاسبة
DAILY_LIMIT = 300      # أقصى عدد أسئلة باليوم من كل الزوار، حتى ما يخلص حد المفتاح
SESSION_LIMIT = 40
HERE = Path(__file__).parent
LABELS = {
    "search_lecture": "🔎 بحث بالمحاضرة",
    "lecture_outline": "📑 تصفح المحاضرة",
    "make_quiz": "📝 سوّى كوز",
    "grade_answer": "✅ صحح جواب",
    "save_progress": "💾 حفظ ملاحظة",
    "get_progress": "📊 راجع مستواك",
}

st.set_page_config(page_title="المساعد الدراسي", page_icon="📚")
st.markdown("""<style>
.stMain, section[data-testid="stSidebar"] [data-testid="stSidebarContent"] {direction: rtl; text-align: right;}
.stMain :is(h1,h2,h3,p,li), section[data-testid="stSidebar"] :is(h2,p) {text-align: right;}
.stButton p, .stFormSubmitButton p {text-align: center !important;}
[data-testid="stChatInput"] textarea, .stTextInput input {unicode-bidi: plaintext;}
pre, code, [data-testid="stJson"] {direction: ltr; text-align: left;}
[data-testid="stAppDeployButton"] {display: none;}
.stMainBlockContainer {padding-top: 3.5rem;}
.hero, .score, .bar {direction: rtl; text-align: right;}
.hero {background: #0B4F4C; color: #F2F8F6; border-radius: 1rem; padding: 1.75rem 2rem; margin-bottom: .5rem;}
.hero .hi {font-size: 2.1rem; font-weight: 700; line-height: 1.35;}
.hero .sub {font-size: 1.05rem; line-height: 1.7; margin-top: .35rem; color: #CFE3DF;}
.hero bdi {color: #FFD27A; font-weight: 600;}
.bar {display: flex; gap: .75rem; align-items: baseline; padding-bottom: .75rem; margin-bottom: .5rem;
      border-bottom: 1px solid color-mix(in srgb, currentColor 18%, transparent);}
.bar b {font-size: 1.15rem;}
.bar span {opacity: .7; font-size: .9rem;}
.score {font-size: 2.4rem; font-weight: 700; line-height: 1.2;}
.score small {font-size: .95rem; font-weight: 400; opacity: .7;}
</style>""", unsafe_allow_html=True)


def saved_key():
    """يقرأ المفتاح من متغير البيئة أو من ملف .env"""
    if os.getenv("GEMINI_API_KEY"):
        return os.environ["GEMINI_API_KEY"]
    env = HERE / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            if line.strip().startswith("GEMINI_API_KEY="):
                return line.split("=", 1)[1].strip().strip("\"'")
    return ""


def show_steps(steps):
    with st.expander(f"خطوات الايجنت ({len(steps)})"):
        for i, s in enumerate(steps, 1):
            st.markdown(f"**{i}. {LABELS.get(s['tool'], s['tool'])}** — `{s['tool']}`")
            if s["tool"] == "make_quiz":
                st.caption("التفاصيل مخفية حتى ما تنكشف الأجوبة.")
            else:
                st.code(s["input"], language="json", wrap_lines=True)
                st.json(s["output"], expanded=False)


@st.cache_resource
def usage():
    return {"day": None, "count": 0}


def over_limit():
    """على السيرفر فقط: يحسب الأسئلة حتى ما يستهلك الزوار المفتاح."""
    if not HOSTED:
        return False
    u = usage()
    if u["day"] != date.today():
        u.update(day=date.today(), count=0)
    if u["count"] >= DAILY_LIMIT or st.session_state.get("asked", 0) >= SESSION_LIMIT:
        return True
    u["count"] += 1
    st.session_state.asked = st.session_state.get("asked", 0) + 1
    return False


def greeting():
    return "صباح الخير" if 4 <= datetime.now(timezone(timedelta(hours=3))).hour < 12 else "مساء الخير"


def hero(text):
    st.markdown(f'<div class="hero"><div class="hi">{greeting()}</div>'
                f'<div class="sub">{text}</div></div>', unsafe_allow_html=True)


def weakest(topics):
    """أكثر موضوع بيه أغلاط، أو None."""
    wrong = {n: t["wrong"] for n, t in topics.items() if t["wrong"]}
    return max(wrong, key=wrong.get) if wrong else None


def answer_sheet(quiz):
    """ورقة جواب: ترجع نص الأجوبة من يضغط الطالب على الزر."""
    pending = [(i, q) for i, q in enumerate(quiz, 1) if not q["graded"]]
    if not pending:
        return None
    with st.form("answers"):
        st.markdown("**ورقة الجواب**")
        picks = {i: st.radio(f"{i}. {q['question']}", list("ABCD"), index=None, horizontal=True,
                             key=f"q{id(quiz)}-{i}") for i, q in pending}
        if st.form_submit_button("صحح أجوبتي", type="primary", use_container_width=True):
            done = [f"السؤال {i}: {p}" for i, p in picks.items() if p]
            if done:
                return "أجوبتي، " + "، ".join(done)
            st.warning("اختار جواب واحد على الأقل.")
    return None


state = st.session_state
state.setdefault("chat", [])
state.setdefault("progress", Progress(None if HOSTED else HERE / "progress.json"))
topics = state.progress.topics

with st.sidebar:
    st.header("المحاضرة")
    upload = st.file_uploader("ارفع المحاضرة", type=["pdf", "pptx", "txt"], label_visibility="collapsed")
    key = saved_key()
    if not key:
        key = st.text_input("مفتاح Gemini API", type="password", help="مجاني من aistudio.google.com/apikey")
        if key and not HOSTED and st.button("احفظ المفتاح على هذا الجهاز", use_container_width=True):
            (HERE / ".env").write_text(f"GEMINI_API_KEY={key.strip()}\n", encoding="utf-8")
            st.rerun()
    if st.button("محادثة جديدة", icon=":material/add_comment:", use_container_width=True):
        state.chat = []
        state.pop("agent", None)
        state.pop("agent_id", None)

    st.header("مستواك")
    right = sum(t["correct"] for t in topics.values())
    total = right + sum(t["wrong"] for t in topics.values())
    if total:
        st.markdown(f'<div class="score">{round(100 * right / total)}% <small>{right} صح من {total}</small></div>',
                    unsafe_allow_html=True)
    elif not topics:
        st.caption("تطلع نتائجك هنا بعد أول كوز.")
    for name, t in sorted(topics.items(), key=lambda x: -x[1]["wrong"]):
        n = t["correct"] + t["wrong"]
        if n:
            st.progress(t["correct"] / n, text=f"\u2068{name}\u2069: {t['correct']} من {n}")
        else:
            st.caption(f"\u2068{name}\u2069: مسجل كموضوع صعب")
    if topics and st.button("مسح النتائج", use_container_width=True):
        state.progress.clear()
        st.rerun()

sample = HERE / "sample_lecture.txt"
if upload:
    state.use_sample = False
if not key or not (upload or state.get("use_sample")):
    missing = " و".join(x for x, ok in [("ارفع ملف المحاضرة", upload), ("حط مفتاح الـ API", key)] if not ok)
    hero(f"آني مساعدك الدراسي. أجاوبك من محاضرتك، أمتحنك، وأتذكر وين تغلط.<br>حتى نبدي، {missing} من القائمة الجانبية.")
    if key and st.button("جرب بمحاضرة جاهزة"):
        state.use_sample = True
        st.rerun()
    st.stop()

agent_id = (upload.file_id if upload else "sample", key)
if state.get("agent_id") != agent_id:
    try:
        with st.spinner("دا أقرأ المحاضرة..."):
            if upload:
                lecture = Lecture.from_file(upload.name, upload)
            else:
                with sample.open("rb") as f:
                    lecture = Lecture.from_file("Robot Control.txt", f)

    except Exception as e:
        st.error(str(e) if isinstance(e, ValueError) else f"ما كدرت أقرأ الملف: {e}")
        st.stop()
    state.agent = StudyAgent(key, lecture, state.progress,
                             base_url=os.getenv("AGENT_BASE_URL", BASE_URL))
    state.agent_id = agent_id
    state.chat = []

agent = state.agent
question = st.chat_input("اسأل عن المحاضرة، أو اكتب: امتحني 3 أسئلة")
info = f"<bdi>{escape(agent.lecture.name)}</bdi>"

if not state.chat and not question:
    weak = weakest(topics)
    hero(f"قريت {info}، بيها {len(agent.lecture.pages)} صفحة. " + (
        f"آخر مرة أكثر أغلاطك جانت بموضوع <bdi>{escape(weak)}</bdi>، نراجعه؟" if weak else "بشنو نبدي؟"))
    ideas = ["لخصلي المحاضرة", "امتحني 3 أسئلة", f"راجعلي \u2068{weak}\u2069" if weak else "شنو أهم المصطلحات؟"]
    for col, text in zip(st.columns(3), ideas):
        if col.button(text, use_container_width=True):
            question = text
else:
    st.markdown(f'<div class="bar"><b>المساعد الدراسي</b><span>{info}</span></div>', unsafe_allow_html=True)

ICONS = {"user": ":material/person:", "assistant": ":material/school:"}
for m in state.chat:
    with st.chat_message(m["role"], avatar=ICONS[m["role"]]):
        if m.get("steps"):
            show_steps(m["steps"])
        st.markdown(m["text"])

if not question:
    question = answer_sheet(agent.quiz)

if question and over_limit():
    st.error("وصل الموقع للحد المسموح من الأسئلة. جرب بعدين.")
    st.stop()

if question:
    with st.chat_message("user", avatar=ICONS["user"]):
        st.markdown(question)
    with st.chat_message("assistant", avatar=ICONS["assistant"]):
        try:
            with st.status("دا أفكر...") as status:
                answer, steps = agent.ask(
                    question, lambda s: status.update(label=LABELS.get(s["tool"], s["tool"])))
                status.update(label="خلصت", state="complete")
        except AgentError as e:
            st.error(str(e))
            st.stop()
    state.chat += [{"role": "user", "text": question},
                   {"role": "assistant", "text": answer, "steps": steps}]
    st.rerun()
