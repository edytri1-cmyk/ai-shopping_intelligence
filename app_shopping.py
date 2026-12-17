import os, uuid
from datetime import date, datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlparse
from html import escape
import requests
import streamlit as st

st.set_page_config(page_title="Promo Diskon Bekasi", page_icon="🛍️",
                   layout="centered", initial_sidebar_state="collapsed")
WIB = ZoneInfo("Asia/Jakarta")
TABLE_NAME, VISITOR_TABLE, PAGE_SIZE = "tabel_diskon", "statistik_pengunjung", 1000
now_wib = lambda: datetime.now(WIB)

def inject_custom_css():
    st.markdown("""
    <style>
    .stApp{background:linear-gradient(180deg,#fff8f6,#fff 50%,#fffafa)}
    .block-container{max-width:1100px;padding:1rem .8rem 2rem}
    /* Paksa semua teks hitam, tidak ada abu-abu */
    .stApp, .stApp p, .stApp span, .stApp label, .stApp div,
    [data-testid="stCaptionContainer"], [data-testid="stMetricLabel"],
    [data-testid="stMetricValue"], [data-testid="stMarkdownContainer"]{
        color:#111111 !important;}
    input::placeholder{color:#111111 !important;opacity:1}
    .main-title{font-size:1.9rem;font-weight:800;color:#111;line-height:1.2}
    .sub-caption{font-size:.95rem;color:#111;margin:.25rem 0}
    div[data-testid="stVerticalBlockBorderWrapper"]{
        background:#fff;border:1px solid #f0e0dc!important;border-radius:16px!important;
        box-shadow:0 4px 12px rgba(180,60,40,.08);padding:8px 4px;height:100%}
    .tenant-title{font-size:1.15rem;font-weight:700;color:#111;line-height:1.3}
    .mall-text{font-size:.9rem;color:#111;margin-bottom:8px}
    .promo-title{font-size:.98rem;font-weight:600;color:#111;margin-bottom:10px}
    .discount-box{background:linear-gradient(135deg,#fff1f0,#ffe9e6);
        border:1px solid #ffd2cc;border-radius:12px;padding:12px 10px;
        text-align:center;margin:6px 0 12px}
    .discount-label{font-size:.72rem;color:#7a120c!important;font-weight:700;letter-spacing:.5px}
    .discount-value{font-size:1.2rem;font-weight:800;color:#8f1d14!important;margin-top:3px;line-height:1.3}
    .meta-text,.status-badge{font-size:.9rem;color:#111;margin:3px 0}
    .status-badge{font-weight:700}
    /* Label khusus berakhir hari ini */
    .ending-today{background:#b42318;border-radius:999px;padding:6px 12px;
        text-align:center;margin:8px 0}
    .ending-today span{color:#ffffff !important;font-size:.92rem;font-weight:800}
    /* Tombol Refresh dan Lihat Sumber Promo: abu-abu, teks putih */
    .stButton > button,
    [data-testid="stLinkButton"] a{
        min-height:48px;font-size:1rem;font-weight:700;
        background-color:#6b7280 !important;
        border:1px solid #4b5563 !important;
        border-radius:12px !important;
        color:#ffffff !important;
        text-decoration:none !important;}
    .stButton > button p,
    [data-testid="stLinkButton"] a p,
    [data-testid="stLinkButton"] a span{color:#ffffff !important;}
    .stButton > button:hover,
    [data-testid="stLinkButton"] a:hover{
        background-color:#4b5563 !important;
        border-color:#374151 !important;
        color:#ffffff !important;}
    .stButton > button:active,
    [data-testid="stLinkButton"] a:active{
        background-color:#374151 !important;
        color:#ffffff !important;}
    .stButton > button:focus,
    [data-testid="stLinkButton"] a:focus{
        box-shadow:0 0 0 3px rgba(107,114,128,.35) !important;
        color:#ffffff !important;}
    div[data-testid="stMetric"]{background:#fff;border:1px solid #f0e0dc;
        border-radius:14px;padding:10px}
    /* HP: semua kolom menumpuk 1 kolom */
    @media (max-width:768px){
      .block-container{padding:.7rem .6rem 1.5rem}
      .main-title{font-size:1.55rem}
      div[data-testid="stHorizontalBlock"]{flex-direction:column;gap:.7rem}
      div[data-testid="column"]{width:100%!important;flex:1 1 100%!important;min-width:100%!important}
      .discount-value{font-size:1.1rem}
    }
    </style>""", unsafe_allow_html=True)

# ---------- Supabase ----------
def get_supabase_config():
    url = key = None
    try:
        conf = st.secrets.get("supabase", {})
        url = conf.get("url") or conf.get("SUPABASE_URL") or st.secrets.get("SUPABASE_URL")
        key = (conf.get("key") or conf.get("SUPABASE_KEY") or st.secrets.get("SUPABASE_KEY")
               or st.secrets.get("SUPABASE_ANON_KEY"))
    except Exception:
        pass
    url = url or os.getenv("SUPABASE_URL")
    key = key or os.getenv("SUPABASE_KEY") or os.getenv("SUPABASE_ANON_KEY")
    if not url or not key:
        raise RuntimeError("Isi SUPABASE_URL dan SUPABASE_KEY di Streamlit Secrets.")
    url = str(url).strip().rstrip("/")
    if urlparse(url).scheme != "https":
        raise RuntimeError("SUPABASE_URL harus https://xxxx.supabase.co")
    return url, str(key).strip()

def headers(key, extra=None):
    h = {"apikey": key, "Accept": "application/json"}
    if key.startswith("eyJ"): h["Authorization"] = f"Bearer {key}"
    return {**h, **(extra or {})}

@st.cache_data(ttl=60, show_spinner=False)
def fetch_all_promos():
    url, key = get_supabase_config(); rows, offset = [], 0
    while True:
        r = requests.get(f"{url}/rest/v1/{TABLE_NAME}", headers=headers(key), timeout=30,
            params={"select":"id,tenant,mal,judul_promo,diskon_penawaran,tanggal_mulai,tanggal_berakhir,nama_sumber,url_sumber",
                    "order":"tanggal_berakhir.asc.nullslast,tenant.asc",
                    "limit":PAGE_SIZE,"offset":offset})
        if not r.ok: raise RuntimeError(f"Supabase HTTP {r.status_code}: {r.text[:1000]}")
        batch = r.json(); rows += batch
        if len(batch) < PAGE_SIZE: return rows
        offset += PAGE_SIZE

# ---------- Statistik pengunjung ----------
def catat_dan_ambil_statistik():
    if "session_id" not in st.session_state:
        st.session_state.session_id = str(uuid.uuid4())
    url, key = get_supabase_config()
    endpoint = f"{url}/rest/v1/{VISITOR_TABLE}"
    try:
        if not st.session_state.get("kunjungan_tercatat"):
            r = requests.post(endpoint, timeout=15,
                headers=headers(key, {"Content-Type": "application/json",
                                      "Prefer": "resolution=ignore-duplicates"}),
                json={"session_id": st.session_state.session_id,
                      "tanggal": now_wib().date().isoformat()})
            if not r.ok:
                st.error(f"Gagal mencatat kunjungan: HTTP {r.status_code} - {r.text[:500]}")
                return None, None
            st.session_state.kunjungan_tercatat = True

        def hitung(params):
            r = requests.get(endpoint, timeout=15, params=params,
                headers=headers(key, {"Prefer": "count=exact", "Range": "0-0"}))
            if not r.ok:
                st.error(f"Gagal menghitung pengunjung: HTTP {r.status_code} - {r.text[:500]}")
                return None
            return int(r.headers.get("content-range", "/0").split("/")[-1])

        total = hitung({"select": "id"})
        hari_ini = hitung({"select": "id",
                           "tanggal": f"eq.{now_wib().date().isoformat()}"})
        return total, hari_ini
    except Exception as exc:
        st.error(f"Statistik pengunjung error: {exc}")
        return None, None

# ---------- Helpers & card ----------
def parse_date(v):
    try: return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError: return None
def format_date(v):
    d = parse_date(v); return d.strftime("%d-%m-%Y") if d else "Tidak disebutkan"
def promo_status(row):
    t, s, e = now_wib().date(), parse_date(row.get("tanggal_mulai")), parse_date(row.get("tanggal_berakhir"))
    if e and e < t: return "Sudah berakhir","🔴"
    if e and e == t: return "Berakhir hari ini","⏰"
    if s and s > t: return "Akan datang","🔵"
    if not s or not e: return "Perlu diverifikasi","🟠"
    return "Sedang berlangsung","🟢"
def promo_sudah_berakhir(row):
    berakhir = parse_date(row.get("tanggal_berakhir"))
    return berakhir is not None and berakhir < now_wib().date()
def promo_berakhir_hari_ini(row):
    return parse_date(row.get("tanggal_berakhir")) == now_wib().date()
safe = lambda v, f="—": str(v).strip() if v and str(v).strip() else f
def valid_url(v):
    p = urlparse(str(v).strip()) if v else None
    return bool(p and p.scheme in ("http","https") and p.netloc)

def deduplikasi_promo(promos):
    """Data isinya sama tapi id beda: tampilkan id terbesar saja."""
    def kunci(row):
        return tuple(
            safe(row.get(kolom), "").strip().lower()
            for kolom in ("tenant", "mal", "judul_promo",
                          "diskon_penawaran", "tanggal_mulai",
                          "tanggal_berakhir", "url_sumber")
        )
    def nilai_id(row):
        try:
            return int(row.get("id"))
        except (TypeError, ValueError):
            return -1
    terpilih = {}
    for row in promos:
        k = kunci(row)
        if k not in terpilih or nilai_id(row) > nilai_id(terpilih[k]):
            terpilih[k] = row
    return sorted(terpilih.values(),
                  key=lambda r: (str(r.get("tanggal_berakhir") or "9999-12-31"),
                                 safe(r.get("tenant"), "").lower()))

def render_promo_card(row):
    status, icon = promo_status(row)
    with st.container(border=True):
        st.markdown(f'<div class="tenant-title">{escape(safe(row.get("tenant"),"Tenant tidak disebutkan"))}</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="mall-text">🏬 {escape(safe(row.get("mal"),"Mall tidak disebutkan"))}</div>', unsafe_allow_html=True)
        if promo_berakhir_hari_ini(row):
            st.markdown('<div class="ending-today"><span>⏰ BERAKHIR HARI INI</span></div>',
                        unsafe_allow_html=True)
        st.markdown(f'<div class="promo-title">{escape(safe(row.get("judul_promo"),"Promo tanpa judul"))}</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="discount-box"><div class="discount-label">PENAWARAN DISKON</div>'
                    f'<div class="discount-value">{escape(safe(row.get("diskon_penawaran"),"Lihat detail promo"))}</div></div>',
                    unsafe_allow_html=True)
        st.markdown(f'<div class="meta-text">📅 Mulai: {format_date(row.get("tanggal_mulai"))}</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="meta-text">📅 Berakhir: {format_date(row.get("tanggal_berakhir"))}</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="status-badge">{icon} {status}</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="meta-text">🔎 Sumber: {escape(safe(row.get("nama_sumber"),"Sumber tidak disebutkan"))}</div>', unsafe_allow_html=True)
        if valid_url(row.get("url_sumber")):
            st.link_button("Lihat Sumber Promo ↗", str(row["url_sumber"]).strip(), use_container_width=True)
        else:
            st.markdown('<div class="meta-text">URL sumber belum tersedia</div>', unsafe_allow_html=True)

def main():
    inject_custom_css()
    st.markdown('<div class="main-title">🛍️ Promo Diskon Bekasi</div>', unsafe_allow_html=True)
    st.markdown('<div class="sub-caption">AI Shopping Intelligence — Know the real price before you buy</div>', unsafe_allow_html=True)
    st.markdown(f'<div class="sub-caption">Data dari Supabase · Diperbarui: {now_wib():%d-%m-%Y %H:%M} WIB</div>', unsafe_allow_html=True)
    if st.button("🔄 Refresh Data", use_container_width=True):
        fetch_all_promos.clear(); st.rerun()
    try:
        with st.spinner("Mengambil seluruh promo dari Supabase..."):
            promos = fetch_all_promos()
    except Exception as exc:
        st.error(f"Tidak dapat mengambil data promo: {exc}"); st.stop()
    if not promos:
        st.info("Belum ada data promo di tabel_diskon Supabase."); st.stop()

    # Sembunyikan promo yang sudah berakhir sebelum hari ini
    promos = [r for r in promos if not promo_sudah_berakhir(r)]

    # Data duplikat: tampilkan id terbesar / terakhir masuk saja
    promos = deduplikasi_promo(promos)

    if not promos:
        st.info("Tidak ada promo yang masih berlaku saat ini."); st.stop()

    total_pengunjung, pengunjung_hari_ini = catat_dan_ambil_statistik()
    st.markdown("### 👥 Statistik Pengunjung")
    v1, v2 = st.columns(2)
    v1.metric("Total Pengunjung", f"{total_pengunjung:,}".replace(",",".") if total_pengunjung is not None else "Belum tersedia")
    v2.metric("Pengunjung Hari Ini", f"{pengunjung_hari_ini:,}".replace(",",".") if pengunjung_hari_ini is not None else "Belum tersedia")
    if total_pengunjung is None:
        st.warning("Tabel statistik_pengunjung belum dibuat atau policy RLS belum aktif di Supabase.")

    malls = sorted({str(r["mal"]).strip() for r in promos if r.get("mal") and str(r["mal"]).strip()})
    selected = st.selectbox("🏬 Filter berdasarkan Mall", ["Semua Mall"] + malls)
    displayed = promos if selected == "Semua Mall" else \
        [r for r in promos if str(r.get("mal") or "").strip() == selected]
    active = sum(promo_status(r)[0] in ("Sedang berlangsung", "Berakhir hari ini")
                 for r in displayed)
    ending_today = sum(promo_berakhir_hari_ini(r) for r in displayed)
    m1, m2, m3 = st.columns(3)
    m1.metric("Total Promo", len(displayed))
    m2.metric("Sedang Berlangsung", active)
    m3.metric("⏰ Berakhir Hari Ini", ending_today)
    st.markdown("### 🔥 Daftar Promo")
    st.markdown(f'<div class="sub-caption">Menampilkan {len(displayed)} promo</div>', unsafe_allow_html=True)
    if not displayed:
        st.info("Tidak ada promo untuk mall yang dipilih."); return
    for i in range(0, len(displayed), 3):
        cols = st.columns(3, gap="medium")
        for col, promo in zip(cols, displayed[i:i+3]):
            with col: render_promo_card(promo)

if __name__ == "__main__":
    main()
