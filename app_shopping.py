import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from ai_fetch import format_promo_message, search_promos

# ================== CONFIG ==================
st.set_page_config(page_title="Diskon Bekasi Hari Ini", page_icon="🛍️", layout="wide")

WIB = ZoneInfo("Asia/Jakarta")

# Sesuaikan daftar mall di sini
MALLS = {
    "Pakuwon Mall Bekasi": {},
    "Summarecon Mall Bekasi": {},
    "Grand Metropolitan Mall": {},
    "Metropolitan Mall Bekasi": {},
    "Mega Bekasi Hypermall": {},
}


def now_wib() -> datetime:
    """Waktu WIB tanpa info zona, cocok untuk kolom TIMESTAMP."""
    return datetime.now(WIB).replace(tzinfo=None)


def today_wib() -> date:
    return datetime.now(WIB).date()


def normalize_py_date(value):
    """Konversi berbagai tipe tanggal/NaT/NaN menjadi datetime.date atau None."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass

    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            return date.fromisoformat(s[:10])
        except ValueError:
            return None
    return None


def normalize_str(value, max_len: int | None = None) -> str | None:
    """Konversi nilai aman ke string (atau None jika kosong/NaN)."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    s = str(value).strip()
    if not s:
        return None
    return s[:max_len] if max_len else s


# ================== KONEKSI POSTGRESQL ==================
def get_db_config() -> dict:
    """Ambil konfigurasi dari st.secrets, atau environment variable jika lokal."""
    try:
        if "postgres" in st.secrets:  # Streamlit Cloud
            return dict(st.secrets["postgres"])
    except FileNotFoundError:  # secrets.toml tidak ada
        pass

    return {
        "user": os.getenv("DB_USER"),
        "password": os.getenv("DB_PASSWORD"),
        "host": os.getenv("DB_HOST", "localhost"),
        "port": os.getenv("DB_PORT", "5432"),
        "dbname": os.getenv("DB_NAME"),
    }


@st.cache_resource
def get_engine():
    """Membuat SQLAlchemy engine (sekali saja, lalu dipakai ulang)."""
    conf = get_db_config()
    missing = [k for k in ("user", "password", "dbname") if not conf.get(k)]
    if missing:
        raise RuntimeError(f"Konfigurasi database belum lengkap: {', '.join(missing)}")

    url = URL.create(
        "postgresql+psycopg2",
        username=conf["user"],
        password=str(conf["password"]),
        host=conf["host"],
        port=int(conf["port"]),
        database=conf["dbname"],
    )
    return create_engine(url, pool_pre_ping=True)


def init_db():
    """Membuat tabel dan index jika belum ada."""
    with get_engine().begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS promos (
                id SERIAL PRIMARY KEY,
                mall VARCHAR(100) NOT NULL,
                tenant VARCHAR(150),
                title VARCHAR(255) NOT NULL,
                description TEXT,
                discount VARCHAR(100),
                start_date DATE,
                end_date DATE,
                source VARCHAR(255),
                source_url TEXT,
                image_url TEXT,
                validated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                is_active BOOLEAN DEFAULT TRUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_promos_end_date ON promos(end_date);"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_promos_mall ON promos(mall);"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_promos_active ON promos(is_active);"))


def read_query(query: str, params: dict) -> pd.DataFrame:
    with get_engine().connect() as conn:
        return pd.read_sql(text(query), conn, params=params)


def get_active_promos(selected_malls=None):
    """Ambil promo yang sudah mulai dan belum berakhir hari ini."""
    query = """
        SELECT * FROM promos
        WHERE end_date >= :today
          AND (start_date IS NULL OR start_date <= :today)
          AND is_active = TRUE
    """
    params = {"today": today_wib()}

    if selected_malls:
        query += " AND mall = ANY(:malls)"
        params["malls"] = list(selected_malls)

    query += " ORDER BY end_date ASC, validated_at DESC"
    return read_query(query, params)


def get_all_promos(selected_malls=None):
    query = "SELECT * FROM promos"
    params = {}

    if selected_malls:
        query += " WHERE mall = ANY(:malls)"
        params["malls"] = list(selected_malls)

    query += " ORDER BY validated_at DESC"
    return read_query(query, params)


def insert_promo(promo: dict):
    """Insert satu promo baru."""
    with get_engine().begin() as conn:
        conn.execute(text("""
            INSERT INTO promos
            (mall, tenant, title, description, discount, start_date, end_date,
             source, source_url, image_url, validated_at)
            VALUES
            (:mall, :tenant, :title, :description, :discount, :start_date, :end_date,
             :source, :source_url, :image_url, :validated_at)
        """), promo)


def deactivate_expired():
    """Nonaktifkan promo yang sudah lewat (bisa dijalankan terjadwal)."""
    with get_engine().begin() as conn:
        conn.execute(
            text("""
                UPDATE promos
                SET is_active = FALSE
                WHERE end_date < :today AND is_active = TRUE
            """),
            {"today": today_wib()},
        )


# ================== ADMIN: CARI PROMO DENGAN AI ==================
def get_secret(name: str):
    try:
        if name in st.secrets:
            return st.secrets[name]
    except FileNotFoundError:
        pass
    return os.getenv(name)


def promo_exists(promo: dict) -> bool:
    mall_val = normalize_str(promo.get("mall"), 100) or ""
    title_val = normalize_str(promo.get("title"), 255) or ""
    url_val = normalize_str(promo.get("source_url")) or ""

    query = """
        SELECT 1 FROM promos
        WHERE mall = :mall
          AND title = :title
          AND COALESCE(source_url, '') = :source_url
        LIMIT 1
    """
    return not read_query(
        query,
        {"mall": mall_val, "title": title_val, "source_url": url_val},
    ).empty


def _extract_promos_list(raw_result) -> list[dict]:
    """Dukung return search_promos() baik berupa dict baru maupun list lama."""
    if isinstance(raw_result, dict):
        items = raw_result.get("promos") or []
    elif isinstance(raw_result, list):
        items = raw_result
    else:
        items = []
    return [item for item in items if isinstance(item, dict)]


def admin_panel():
    api_key, admin_password = get_secret("GROQ_API_KEY"), get_secret("ADMIN_PASSWORD")
    with st.expander("🔐 Admin: cari promo dengan AI"):
        if not api_key or not admin_password:
            st.warning("Isi GROQ_API_KEY dan ADMIN_PASSWORD di Secrets.")
            return
        if st.text_input("Password admin", type="password") != admin_password:
            return

        mall = st.selectbox("Mall yang dicari", list(MALLS))
        if st.button("🔎 Cari promo"):
            with st.spinner("AI sedang mencari..."):
                try:
                    raw_res = search_promos(api_key, mall, today_wib())
                    promos = _extract_promos_list(raw_res)
                    st.session_state.drafts = promos
                    st.session_state.draft_meta = raw_res if isinstance(raw_res, dict) else {}
                except Exception as e:
                    st.session_state.pop("drafts", None)
                    st.session_state.pop("draft_meta", None)
                    st.error(f"Pencarian gagal: {e}")
                    return

        meta = st.session_state.get("draft_meta") or {}
        if meta:
            level, msg = format_promo_message(mall, meta)
            if level == "error":
                st.error(msg)
            elif level == "warning":
                st.warning(msg)
            elif level in {"info", "cache"}:
                st.info(msg)
            else:
                st.success(msg)

        if "drafts" not in st.session_state:
            return

        drafts = st.session_state.drafts
        if not drafts:
            if not meta:
                st.info("AI tidak menemukan promo dengan sumber yang jelas.")
            return

        st.write("Buka tiap URL, perbaiki data bila perlu, lalu centang yang benar.")
        base_cols = [
            "mall",
            "tenant",
            "title",
            "description",
            "discount",
            "start_date",
            "end_date",
            "source",
            "source_url",
        ]
        normalized_rows = []
        for item in drafts:
            row_dict = {col: item.get(col) for col in base_cols}
            row_dict["mall"] = normalize_str(row_dict.get("mall"), 100) or mall
            row_dict["start_date"] = normalize_py_date(row_dict.get("start_date"))
            row_dict["end_date"] = normalize_py_date(row_dict.get("end_date"))
            normalized_rows.append(row_dict)

        table = pd.DataFrame(normalized_rows, columns=base_cols)
        table.insert(0, "setujui", False)

        edited = st.data_editor(
            table,
            hide_index=True,
            disabled=["mall"],
            column_config={
                "start_date": st.column_config.DateColumn("start_date"),
                "end_date": st.column_config.DateColumn("end_date"),
                "source_url": st.column_config.LinkColumn("source_url"),
            },
        )

        if st.button("💾 Simpan yang dicentang"):
            saved = skipped = 0
            approved_df = edited[edited["setujui"] == True]  # noqa: E712

            for row in approved_df.to_dict("records"):
                title_val = normalize_str(row.get("title"), 255)
                end_val = normalize_py_date(row.get("end_date"))
                start_val = normalize_py_date(row.get("start_date"))
                mall_val = normalize_str(row.get("mall"), 100) or mall

                payload = {
                    "mall": mall_val,
                    "tenant": normalize_str(row.get("tenant"), 150),
                    "title": title_val,
                    "description": normalize_str(row.get("description")),
                    "discount": normalize_str(row.get("discount"), 100),
                    "start_date": start_val,
                    "end_date": end_val,
                    "source": normalize_str(row.get("source"), 255),
                    "source_url": normalize_str(row.get("source_url")),
                    "image_url": "",
                    "validated_at": now_wib(),
                }

                if not title_val or not end_val or promo_exists(payload):
                    skipped += 1
                    continue

                insert_promo(payload)
                saved += 1

            st.success(f"{saved} disimpan, {skipped} dilewati (tanpa judul/tanggal akhir, atau sudah ada).")


# ================== MOCK DATA (untuk demo) ==================
def load_sample_data():
    """Isi data contoh. Dilewati jika tabel sudah berisi data."""
    if not get_all_promos().empty:
        return

    samples = [
        {
            "mall": "Pakuwon Mall Bekasi",
            "tenant": "Adidas",
            "title": "End of Season Sale 2026",
            "description": "Diskon 10% - 50% tanpa minimum pembelian",
            "discount": "10%-50%",
            "start_date": "2026-12-07",
            "end_date": "2027-01-10",
            "source": "Instagram @pakuwonmallbekasi",
            "source_url": "https://www.instagram.com/pakuwonmallbekasi/",
            "image_url": "",
            "validated_at": now_wib(),
        },
    ]
    for sample in samples:
        insert_promo(sample)


# ================== UI ==================
def main():
    st.title("🛍️ Diskon Bekasi Hari Ini")
    st.caption(f"Powered by PostgreSQL | Update: {now_wib():%d %B %Y %H:%M} WIB")

    try:
        init_db()
        # load_sample_data()  # hapus tanda # untuk mengisi data contoh
    except Exception as e:
        st.error(f"Gagal terhubung ke database: {e}")
        st.stop()

    with st.sidebar:
        st.header("Filter")
        selected_mall = st.multiselect("Pilih Mall", options=list(MALLS))

        if st.button("🔄 Refresh & Validasi Data"):
            with st.spinner("Memvalidasi promo..."):
                deactivate_expired()
                st.success("Selesai!")

    admin_panel()

    # === Kartu Promo Aktif ===
    st.header("🔥 Promo Aktif Hari Ini")
    df_active = get_active_promos(selected_mall)

    if df_active.empty:
        st.info("Belum ada promo aktif yang tervalidasi.")
    else:
        cols = st.columns(3)
        for i, (_, row) in enumerate(df_active.iterrows()):
            with cols[i % 3]:
                with st.container(border=True):
                    st.markdown(f"### {row['tenant'] or row['mall']}")
                    st.caption(f"**{row['mall']}**")
                    st.write(f"**{row['title']}**")
                    st.write(row["description"] or "")
                    st.markdown(f"**Diskon:** `{row['discount'] or '-'}`")
                    st.markdown(f"Berlaku s/d: **{row['end_date']}**")
                    st.caption(f"Sumber: {row['source'] or '-'}")
                    if row["source_url"]:
                        st.link_button("Lihat Sumber", row["source_url"])

    st.divider()


if __name__ == "__main__":
    main()
