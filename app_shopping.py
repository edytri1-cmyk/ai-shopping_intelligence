import os
from datetime import date, datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlparse
from html import escape

import requests
import streamlit as st


# ================== KONFIGURASI ==================
st.set_page_config(
    page_title="Promo Diskon Bekasi",
    page_icon="🛍️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

WIB = ZoneInfo("Asia/Jakarta")
TABLE_NAME = "tabel_diskon"
PAGE_SIZE = 1000


def now_wib() -> datetime:
    return datetime.now(WIB)


# ================== CUSTOM CSS ==================
def inject_custom_css():
    st.markdown(
        """
        <style>
        /* ===== GLOBAL ===== */
        html, body, [class*="css"] {
            font-family: 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
        }

        .stApp {
            background: linear-gradient(180deg, #fff7f5 0%, #fffaf8 40%, #ffffff 100%);
        }

        /* Header */
        .main-title {
            font-size: clamp(1.6rem, 2.5vw, 2.2rem);
            font-weight: 800;
            color: #1f1f1f;
            margin-bottom: 0.2rem;
        }

        .sub-caption {
            font-size: clamp(0.85rem, 1.2vw, 1rem);
            color: #666;
            margin-bottom: 0.3rem;
        }

        /* Metric cards */
        div[data-testid="stMetric"] {
            background: white;
            border: 1px solid #f0e4e1;
            border-radius: 14px;
            padding: 12px 16px;
            box-shadow: 0 2px 8px rgba(180, 60, 40, 0.06);
        }

        /* Promo Card */
        .promo-card {
            background: #ffffff;
            border: 1px solid #f0e0dc;
            border-radius: 16px;
            padding: 18px 16px 16px 16px;
            min-height: 370px;
            height: 100%;
            box-shadow: 0 4px 14px rgba(180, 60, 40, 0.07);
            transition: all 0.2s ease;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
        }

        .promo-card:hover {
            transform: translateY(-3px);
            box-shadow: 0 8px 20px rgba(180, 60, 40, 0.12);
        }

        .tenant-name {
            font-size: clamp(1.05rem, 1.4vw, 1.25rem);
            font-weight: 700;
            color: #222;
            margin-bottom: 2px;
            line-height: 1.3;
        }

        .mall-name {
            font-size: 0.88rem;
            color: #777;
            margin-bottom: 8px;
        }

        .promo-title {
            font-size: clamp(0.92rem, 1.15vw, 1.02rem);
            font-weight: 600;
            color: #333;
            margin-bottom: 10px;
            min-height: 42px;
        }

        .discount-box {
            background: linear-gradient(135deg, #fff1f0, #ffe8e5);
            border: 1px solid #ffd2cc;
            border-radius: 12px;
            padding: 12px 10px;
            text-align: center;
            margin: 8px 0 12px 0;
        }

        .discount-label {
            font-size: 0.72rem;
            letter-spacing: 0.6px;
            color: #a32018;
            font-weight: 600;
        }

        .discount-value {
            font-size: clamp(1.15rem, 1.6vw, 1.4rem);
            font-weight: 800;
            color: #b42318;
            line-height: 1.25;
            margin-top: 2px;
        }

        .meta-text {
            font-size: 0.82rem;
            color: #555;
            margin: 2px 0;
        }

        .status-text {
            font-size: 0.84rem;
            font-weight: 600;
            margin-top: 6px;
        }

        /* Filter box */
        .filter-box {
            background: white;
            border: 1px solid #f0e4e1;
            border-radius: 14px;
            padding: 12px 16px;
            margin-bottom: 18px;
            box-shadow: 0 2px 8px rgba(180, 60, 40, 0.05);
        }

        /* Hide Streamlit default padding a bit */
        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 2rem;
        }

        /* Button */
        .stLinkButton > a {
            border-radius: 10px !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


# ================== SUPABASE ==================
def get_supabase_config() -> tuple[str, str]:
    url = None
    key = None

    try:
        if "supabase" in st.secrets:
            conf = st.secrets["supabase"]
            url = conf.get("url") or conf.get("SUPABASE_URL")
            key = (
                conf.get("key")
                or conf.get("SUPABASE_KEY")
                or conf.get("secret_key")
            )

        url = url or st.secrets.get("SUPABASE_URL")
        key = (
            key
            or st.secrets.get("SUPABASE_KEY")
            or st.secrets.get("SUPABASE_SECRET_KEY")
            or st.secrets.get("SUPABASE_ANON_KEY")
        )
    except (FileNotFoundError, KeyError, AttributeError):
        pass

    url = url or os.getenv("SUPABASE_URL")
    key = (
        key
        or os.getenv("SUPABASE_KEY")
        or os.getenv("SUPABASE_SECRET_KEY")
        or os.getenv("SUPABASE_ANON_KEY")
    )

    if not url or not key:
        raise RuntimeError(
            "Konfigurasi Supabase belum lengkap. Isi SUPABASE_URL dan "
            "SUPABASE_KEY pada Streamlit Secrets atau environment variables."
        )

    url = str(url).strip().rstrip("/")
    key = str(key).strip()

    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise RuntimeError(
            "SUPABASE_URL tidak valid. Gunakan https://xxxx.supabase.co"
        )

    return url, key


def get_supabase_headers(key: str) -> dict:
    headers = {
        "apikey": key,
        "Accept": "application/json",
    }
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


@st.cache_data(ttl=60, show_spinner=False)
def fetch_all_promos() -> list[dict]:
    url, key = get_supabase_config()
    endpoint = f"{url}/rest/v1/{TABLE_NAME}"
    headers = get_supabase_headers(key)

    all_rows = []
    offset = 0

    while True:
        params = {
            "select": (
                "id,tenant,mal,judul_promo,diskon_penawaran,"
                "tanggal_mulai,tanggal_berakhir,nama_sumber,url_sumber"
            ),
            "order": "tanggal_berakhir.asc.nullslast,tenant.asc",
            "limit": PAGE_SIZE,
            "offset": offset,
        }

        try:
            response = requests.get(
                endpoint,
                headers=headers,
                params=params,
                timeout=30,
            )
        except requests.RequestException as exc:
            raise RuntimeError(f"Gagal menghubungi Supabase: {exc}") from exc

        if not response.ok:
            raise RuntimeError(
                f"Supabase HTTP {response.status_code}: {response.text[:1500]}"
            )

        try:
            rows = response.json()
        except ValueError as exc:
            raise RuntimeError("Respons Supabase bukan JSON yang valid.") from exc

        if not isinstance(rows, list):
            raise RuntimeError(
                "Format respons Supabase tidak sesuai: seharusnya daftar data."
            )

        all_rows.extend(rows)

        if len(rows) < PAGE_SIZE:
            break

        offset += PAGE_SIZE

    return all_rows


# ================== HELPERS ==================
def format_date(value) -> str:
    if value is None or value == "":
        return "Tidak disebutkan"

    if isinstance(value, (date, datetime)):
        return value.strftime("%d-%m-%Y")

    try:
        return date.fromisoformat(str(value)[:10]).strftime("%d-%m-%Y")
    except (TypeError, ValueError):
        return "Tidak disebutkan"


def parse_date(value):
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def promo_status(row: dict) -> tuple[str, str]:
    today = now_wib().date()
    start = parse_date(row.get("tanggal_mulai"))
    end = parse_date(row.get("tanggal_berakhir"))

    if end and end < today:
        return "Sudah berakhir", "🔴"

    if start and start > today:
        return "Akan datang", "🔵"

    if start is None or end is None:
        return "Perlu diverifikasi", "🟠"

    return "Sedang berlangsung", "🟢"


def safe_text(value, fallback="—") -> str:
    if value is None:
        return fallback
    result = str(value).strip()
    return result if result else fallback


def valid_http_url(value) -> bool:
    if not value:
        return False
    parsed = urlparse(str(value).strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


# ================== CARD ==================
def render_promo_card(row: dict):
    tenant = safe_text(row.get("tenant"), "Tenant tidak disebutkan")
    mall = safe_text(row.get("mal"), "Mall tidak disebutkan")
    title = safe_text(row.get("judul_promo"), "Promo tanpa judul")
    discount = safe_text(row.get("diskon_penawaran"), "Lihat detail promo")
    source = safe_text(row.get("nama_sumber"), "Sumber tidak disebutkan")
    source_url = row.get("url_sumber")
    status, status_icon = promo_status(row)

    safe_discount = escape(discount)
    safe_tenant = escape(tenant)
    safe_mall = escape(mall)
    safe_title = escape(title)
    safe_source = escape(source)

    card_html = f"""
    <div class="promo-card">
        <div>
            <div class="tenant-name">{safe_tenant}</div>
            <div class="mall-name">🏬 {safe_mall}</div>
            <div class="promo-title">{safe_title}</div>

            <div class="discount-box">
                <div class="discount-label">PENAWARAN DISKON</div>
                <div class="discount-value">{safe_discount}</div>
            </div>

            <div class="meta-text">📅 Mulai: {format_date(row.get('tanggal_mulai'))}</div>
            <div class="meta-text">📅 Berakhir: {format_date(row.get('tanggal_berakhir'))}</div>
            <div class="status-text">{status_icon} {status}</div>
            <div class="meta-text">🔎 Sumber: {safe_source}</div>
        </div>
    </div>
    """
    st.markdown(card_html, unsafe_allow_html=True)

    if valid_http_url(source_url):
        st.link_button(
            "Lihat Sumber Promo ↗",
            str(source_url).strip(),
            use_container_width=True,
        )
    else:
        st.caption("URL sumber belum tersedia.")


# ================== DASHBOARD ==================
def main():
    inject_custom_css()

    # Header
    st.markdown('<div class="main-title">🛍️ Promo Diskon Bekasi</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="sub-caption">AI Shopping Intelligence — Know the real price before you buy</div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        f'<div class="sub-caption">Data dari Supabase · Diperbarui: {now_wib():%d-%m-%Y %H:%M} WIB</div>',
        unsafe_allow_html=True,
    )

    # Refresh
    col_refresh = st.columns([6, 1])
    with col_refresh[1]:
        if st.button("🔄 Refresh", use_container_width=True):
            fetch_all_promos.clear()
            st.rerun()

    # Fetch data
    try:
        with st.spinner("Mengambil seluruh promo dari Supabase..."):
            promos = fetch_all_promos()
    except Exception as exc:
        st.error(f"Tidak dapat mengambil data promo: {exc}")
        st.info(
            "Periksa SUPABASE_URL, SUPABASE_KEY, hak akses SELECT, "
            "serta keberadaan tabel public.tabel_diskon."
        )
        st.stop()

    if not promos:
        st.info("Belum ada data promo di tabel_diskon Supabase.")
        st.stop()

    # Filter Mall
    malls = sorted({
        str(row.get("mal")).strip()
        for row in promos
        if row.get("mal") and str(row.get("mal")).strip()
    })

    st.markdown('<div class="filter-box">', unsafe_allow_html=True)
    selected_mall = st.selectbox(
        "🏬 Filter berdasarkan Mall",
        options=["Semua Mall"] + malls,
        index=0,
    )
    st.markdown('</div>', unsafe_allow_html=True)

    displayed_promos = promos
    if selected_mall != "Semua Mall":
        displayed_promos = [
            row for row in promos
            if str(row.get("mal") or "").strip() == selected_mall
        ]

    # Metrics
    active_count = sum(
        1 for row in displayed_promos
        if promo_status(row)[0] == "Sedang berlangsung"
    )

    m1, m2, m3 = st.columns(3)
    m1.metric("Total Promo", len(displayed_promos))
    m2.metric("Sedang Berlangsung", active_count)
    m3.metric("Status Lain / Perlu Verifikasi", len(displayed_promos) - active_count)

    st.markdown("### 🔥 Daftar Promo")
    st.caption(f"Menampilkan {len(displayed_promos)} promo")

    if not displayed_promos:
        st.info("Tidak ada promo untuk mall yang dipilih.")
        st.stop()

    # Cards - 3 kolom, ukuran seragam
    columns_per_row = 3
    for start_index in range(0, len(displayed_promos), columns_per_row):
        cols = st.columns(columns_per_row, gap="medium")
        batch = displayed_promos[start_index:start_index + columns_per_row]

        for col, promo in zip(cols, batch):
            with col:
                render_promo_card(promo)


if __name__ == "__main__":
    main()
