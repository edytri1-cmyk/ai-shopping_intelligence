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
)

WIB = ZoneInfo("Asia/Jakarta")
TABLE_NAME = "tabel_diskon"
PAGE_SIZE = 1000


def now_wib() -> datetime:
    return datetime.now(WIB)


def get_supabase_config() -> tuple[str, str]:
    """
    Ambil konfigurasi dari Streamlit Secrets atau environment variables.

    Format Streamlit secrets yang didukung:
        [supabase]
        url = "https://xxxx.supabase.co"
        key = "..."

    Alternatif:
        SUPABASE_URL = "..."
        SUPABASE_KEY = "..."
    """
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
    """
    Legacy anon/service_role JWT memerlukan Authorization Bearer.
    API key baru sb_secret_/sb_publishable_ dikirim melalui apikey.
    """
    headers = {
        "apikey": key,
        "Accept": "application/json",
    }

    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"

    return headers


@st.cache_data(ttl=60, show_spinner=False)
def fetch_all_promos() -> list[dict]:
    """Ambil seluruh record, termasuk jika jumlahnya lebih dari 1.000."""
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
            raise RuntimeError(
                f"Gagal menghubungi Supabase: {exc}"
            ) from exc

        if not response.ok:
            raise RuntimeError(
                f"Supabase HTTP {response.status_code}: {response.text[:1500]}"
            )

        try:
            rows = response.json()
        except ValueError as exc:
            raise RuntimeError(
                "Respons Supabase bukan JSON yang valid."
            ) from exc

        if not isinstance(rows, list):
            raise RuntimeError(
                "Format respons Supabase tidak sesuai: seharusnya daftar data."
            )

        all_rows.extend(rows)

        if len(rows) < PAGE_SIZE:
            break

        offset += PAGE_SIZE

    return all_rows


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
    """Tanggal kosong tidak otomatis dianggap sebagai promo aktif."""
    today = now_wib().date()
    start = parse_date(row.get("tanggal_mulai"))
    end = parse_date(row.get("tanggal_berakhir"))

    if end and end < today:
        return "Sudah berakhir", "🔴"

    if start and start > today:
        return "Akan datang", "🔵"

    if start is None or end is None:
        return "Masa berlaku perlu diverifikasi", "🟠"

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


def render_promo_card(row: dict):
    tenant = safe_text(row.get("tenant"), "Tenant tidak disebutkan")
    mall = safe_text(row.get("mal"), "Mall tidak disebutkan")
    title = safe_text(row.get("judul_promo"), "Promo tanpa judul")
    discount = safe_text(
        row.get("diskon_penawaran"),
        "Lihat detail promo",
    )
    source = safe_text(
        row.get("nama_sumber"),
        "Sumber tidak disebutkan",
    )
    source_url = row.get("url_sumber")
    status, status_icon = promo_status(row)

    with st.container(border=True):
        st.subheader(tenant)
        st.caption(f"🏬 {mall}")
        st.markdown(f"**{title}**")

        # Escape teks dari database sebelum ditampilkan sebagai HTML.
        safe_discount = escape(discount)
        st.markdown(
            f"""
            <div style="
                background: #fff1f0;
                border: 1px solid #ffd6d2;
                border-radius: 10px;
                padding: 12px;
                margin: 8px 0;
                text-align: center;
            ">
                <div style="font-size: 12px; color: #8f1d14;">
                    PENAWARAN DISKON
                </div>
                <div style="
                    font-size: 22px;
                    font-weight: 700;
                    color: #b42318;
                ">
                    {safe_discount}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.caption(
            f"📅 Mulai: {format_date(row.get('tanggal_mulai'))}"
        )
        st.caption(
            f"📅 Berakhir: {format_date(row.get('tanggal_berakhir'))}"
        )
        st.caption(f"{status_icon} {status}")
        st.caption(f"🔎 Sumber: {source}")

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
    st.title("🛍️ Promo Diskon Bekasi")
    st.caption(
        "AI Shopping Intelligence — Know the real price before you buy"
    )
    st.caption(
        f"Data dari Supabase · Diperbarui: {now_wib():%d-%m-%Y %H:%M} WIB"
    )

    left, right = st.columns([5, 1])
    with left:
        st.header("Seluruh Promo Diskon")
    with right:
        if st.button("🔄 Refresh", use_container_width=True):
            fetch_all_promos.clear()
            st.rerun()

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

    # Default menampilkan semua mall dan seluruh promo.
    malls = sorted({
        str(row.get("mal")).strip()
        for row in promos
        if row.get("mal") and str(row.get("mal")).strip()
    })

    selected_mall = st.selectbox(
        "Filter berdasarkan mall",
        options=["Semua Mall"] + malls,
        index=0,
    )

    displayed_promos = promos
    if selected_mall != "Semua Mall":
        displayed_promos = [
            row for row in promos
            if str(row.get("mal") or "").strip() == selected_mall
        ]

    active_count = sum(
        1
        for row in displayed_promos
        if promo_status(row)[0] == "Sedang berlangsung"
    )

    metric1, metric2, metric3 = st.columns(3)
    metric1.metric("Total Promo", len(displayed_promos))
    metric2.metric("Sedang Berlangsung", active_count)
    metric3.metric(
        "Status Lain / Perlu Verifikasi",
        len(displayed_promos) - active_count,
    )

    st.divider()

    if not displayed_promos:
        st.info("Tidak ada promo untuk mall yang dipilih.")
        st.stop()

    # Tampilkan semua record dalam card tiga kolom.
    columns_per_row = 3
    for start_index in range(
        0,
        len(displayed_promos),
        columns_per_row,
    ):
        cols = st.columns(columns_per_row)
        batch = displayed_promos[
            start_index:start_index + columns_per_row
        ]

        for col, promo in zip(cols, batch):
            with col:
                render_promo_card(promo)


if __name__ == "__main__":
    main()
