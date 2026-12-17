import streamlit as st
import pandas as pd
from datetime import datetime, date
import sqlite3
import json
from pathlib import Path

# ================== CONFIG ==================
DB_PATH = "promos.db"
st.set_page_config(page_title="Diskon Bekasi Hari Ini", page_icon="🛍️", layout="wide")

# ================== DATABASE ==================
# ================== KONEKSI POSTGRESQL ==================
def get_engine():
    """Membuat SQLAlchemy engine (lebih stabil daripada pure psycopg2)"""
    if "postgres" in st.secrets:  # Streamlit Cloud
        conf = st.secrets["postgres"]
        url = f"postgresql+psycopg2://{conf['user']}:{conf['password']}@{conf['host']}:{conf['port']}/{conf['dbname']}"
    else:  # Lokal
        url = f"postgresql+psycopg2://{os.getenv('DB_USER')}:{os.getenv('DB_PASSWORD')}@{os.getenv('DB_HOST')}:{os.getenv('DB_PORT')}/{os.getenv('DB_NAME')}"
    
    return create_engine(url, pool_pre_ping=True)

def init_db():
    """Membuat tabel jika belum ada"""
    engine = get_engine()
    with engine.connect() as conn:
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
        conn.commit()
        
        # Index untuk performa
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_promos_end_date ON promos(end_date);"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_promos_mall ON promos(mall);"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_promos_active ON promos(is_active);"))
        conn.commit()

def get_active_promos(selected_malls=None):
    """Ambil promo yang masih aktif hari ini"""
    engine = get_engine()
    today = date.today()
    
    query = """
        SELECT * FROM promos 
        WHERE end_date >= :today 
          AND is_active = TRUE
    """
    params = {"today": today}
    
    if selected_malls:
        query += " AND mall = ANY(:malls)"
        params["malls"] = selected_malls
    
    query += " ORDER BY end_date ASC, validated_at DESC"
    
    df = pd.read_sql(text(query), engine, params=params)
    return df

def get_all_promos(selected_malls=None):
    engine = get_engine()
    query = "SELECT * FROM promos"
    params = {}
    
    if selected_malls:
        query += " WHERE mall = ANY(:malls)"
        params["malls"] = selected_malls
    
    query += " ORDER BY validated_at DESC"
    
    df = pd.read_sql(text(query), engine, params=params)
    return df

def insert_promo(promo: dict):
    """Insert satu promo baru"""
    engine = get_engine()
    with engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO promos 
            (mall, tenant, title, description, discount, start_date, end_date, source, source_url, image_url, validated_at)
            VALUES 
            (:mall, :tenant, :title, :description, :discount, :start_date, :end_date, :source, :source_url, :image_url, :validated_at)
        """), promo)
        conn.commit()

def deactivate_expired():
    """Nonaktifkan promo yang sudah lewat (bisa dijalankan terjadwal)"""
    engine = get_engine()
    with engine.connect() as conn:
        conn.execute(text("""
            UPDATE promos 
            SET is_active = FALSE 
            WHERE end_date < CURRENT_DATE AND is_active = TRUE
        """))
        conn.commit()

def get_all_promos():
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query("SELECT * FROM promos ORDER BY validated_at DESC", conn)
    conn.close()
    return df

# ================== MOCK DATA (untuk demo) ==================
def load_sample_data():
    """Jalankan sekali untuk mengisi data contoh"""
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
            "validated_at": datetime.now().isoformat()
        },
        # Tambahkan lebih banyak sample di sini
    ]
    conn = sqlite3.connect(DB_PATH)
    for s in samples:
        conn.execute("""
            INSERT INTO promos (mall, tenant, title, description, discount, start_date, end_date, source, source_url, image_url, validated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (s["mall"], s["tenant"], s["title"], s["description"], s["discount"],
              s["start_date"], s["end_date"], s["source"], s["source_url"], s["image_url"], s["validated_at"]))
    conn.commit()
    conn.close()

# ================== UI ==================
def main():
    init_db()
    
    st.title("🛍️ Diskon Bekasi Hari Ini")
    st.caption(f"Update terakhir: {datetime.now().strftime('%d %B %Y %H:%M')} WIB | Cakupan: Bekasi saja")

    # Sidebar
    with st.sidebar:
        st.header("Filter & Tools")
        selected_mall = st.multiselect("Pilih Mall", options=list(MALLS.keys()))
        if st.button("🔄 Refresh Data (Cari Promo Baru)"):
            with st.spinner("Sedang mencari promo terbaru..."):
                # TODO: Panggil fungsi fetch_promos() di sini
                st.success("Data diperbarui! (saat ini masih menggunakan data sample)")
        
        st.markdown("---")
        st.subheader("Telegram Update")
        st.info("Join channel: @DiskonBekasiUpdate\natau ketik /start di bot @DiskonBekasiBot")

    # === BAGIAN 1: Kartu Promo Aktif Hari Ini ===
    st.header("🔥 Promo Aktif Hari Ini (Tervalidasi)")
    
    df_active = get_active_promos()
    if selected_mall:
        df_active = df_active[df_active["mall"].isin(selected_mall)]

    if df_active.empty:
        st.warning("Belum ada promo aktif yang tervalidasi hari ini.")
    else:
        # Tampilkan sebagai kartu (3 kolom)
        cols = st.columns(3)
        for idx, row in df_active.iterrows():
            with cols[idx % 3]:
                with st.container(border=True):
                    st.subheader(f"{row['tenant']}")
                    st.caption(f"**{row['mall']}**")
                    st.markdown(f"**{row['title']}**")
                    st.write(row['description'])
                    st.markdown(f"💰 **Diskon:** {row['discount']}")
                    st.markdown(f"📅 Berlaku s/d: **{row['end_date']}**")
                    st.caption(f"Sumber: {row['source']}")
                    if row['source_url']:
                        st.markdown(f"[Lihat Sumber]({row['source_url']})")

    st.markdown("---")

    # === BAGIAN 2: Seluruh Promo / Produk ===
    st.header("📋 Semua Promo & Produk")
    df_all = get_all_promos()
    if selected_mall:
        df_all = df_all[df_all["mall"].isin(selected_mall)]
    
    st.dataframe(
        df_all[["mall", "tenant", "title", "discount", "start_date", "end_date", "source"]],
        use_container_width=True,
        hide_index=True
    )

if __name__ == "__main__":
    main()
