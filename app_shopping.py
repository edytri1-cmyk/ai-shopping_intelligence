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
def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS promos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mall TEXT,
            tenant TEXT,
            title TEXT,
            description TEXT,
            discount TEXT,
            start_date TEXT,
            end_date TEXT,
            source TEXT,
            source_url TEXT,
            image_url TEXT,
            validated_at TEXT,
            is_active INTEGER DEFAULT 1
        )
    """)
    conn.commit()
    conn.close()

def get_active_promos():
    conn = sqlite3.connect(DB_PATH)
    today = date.today().isoformat()
    df = pd.read_sql_query(
        "SELECT * FROM promos WHERE end_date >= ? AND is_active = 1 ORDER BY end_date ASC",
        conn, params=(today,)
    )
    conn.close()
    return df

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
