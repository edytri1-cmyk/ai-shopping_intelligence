import os
from datetime import date, datetime

import pandas as pd
import requests
import streamlit as st

from ai_fetch import run_promo_lookup

# ================== CONFIG ==================
st.set_page_config(page_title="Diskon Bekasi Hari Ini", page_icon="🛍️", layout="wide")

MALLS = [
    "Pakuwon Mall Bekasi",
    "Summarecon Mall Bekasi",
    "Grand Metropolitan Bekasi",
    "Metropolitan Mall Bekasi",
    "Revo Town Bekasi",
    "Lagoon Avenue Bekasi",
    "Grand Galaxy Park Bekasi",
    "Bekasi Cyber Park",
]

def ambil_secret(nama: str) -> str:
    """Ambil secret dari environment, st.secrets datar, atau st.secrets berkelompok."""
    if os.environ.get(nama):
        return os.environ[nama]
    try:
        return st.secrets[nama]
    except Exception:
        pass
    alias = {
        "SUPABASE_URL": ("supabase", "url"),
        "SUPABASE_SERVICE_ROLE_KEY": ("supabase", "key"),
        "GROQ_API_KEY": ("api_keys", "GROQ_API_KEY"),
    }
    if nama in alias:
        grup, kunci = alias[nama]
        try:
            return st.secrets[grup][kunci]
        except Exception:
            return ""
    return ""

SUPABASE_URL = ambil_secret("SUPABASE_URL").rstrip("/")
SUPABASE_KEY = ambil_secret("SUPABASE_SERVICE_ROLE_KEY") or ambil_secret("SUPABASE_ANON_KEY")
GROQ_API_KEY = ambil_secret("GROQ_API_KEY")

# ai_fetch.py membaca dari os.environ, jadi salin secret ke sana
if SUPABASE_URL:
    os.environ["SUPABASE_URL"] = SUPABASE_URL
if SUPABASE_KEY:
    os.environ["SUPABASE_SERVICE_ROLE_KEY"] = SUPABASE_KEY

# ================== DATA DARI SUPABASE ==================
def get_all_promos() -> pd.DataFrame:
    """Baca tabel_diskon, petakan nama kolom Indonesia ke nama yang dipakai UI."""
    if not SUPABASE_URL or not SUPABASE_KEY:
        st.error("SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY belum diset di Secrets.")
        return pd.DataFrame()

    resp = requests.get(
        f"{SUPABASE_URL}/rest/v1/tabel_diskon",
        params={"select": "*", "order": "tanggal_berakhir.asc.nullslast"},
        headers={"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"},
        timeout=30,
    )
    resp.raise_for_status()
    rows = resp.json()

    df = pd.DataFrame(rows)
    if df.empty:
        return df

    df = df.rename(columns={
        "mal": "mall",
        "judul_promo": "title",
        "diskon_penawaran": "discount",
        "tanggal_mulai": "start_date",
        "tanggal_berakhir": "end_date",
        "nama_sumber": "source",
        "url_sumber": "source_url",
        "created_at": "validated_at",
    })
    df["description"] = ""
    return df

def get_active_promos(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    today = date.today().isoformat()
    aktif = df["end_date"].isna() | (df["end_date"] >= today)
    return df[aktif]

# ================== UI ==================
def main():
    st.title("🛍️ Diskon Bekasi Hari Ini")
    st.caption(f"Update terakhir: {datetime.now().strftime('%d %B %Y %H:%M')} WIB | Cakupan: Bekasi saja")

    with st.sidebar:
        st.header("Filter & Tools")
        selected_mall = st.multiselect("Pilih Mall", options=MALLS)
        if st.button("🔄 Refresh Data (Cari Promo Baru)"):
            if not GROQ_API_KEY:
                st.error("GROQ_API_KEY belum diset di Secrets.")
            else:
                target = selected_mall or MALLS
                for mall in target:
                    with st.spinner(f"Mencari promo {mall}..."):
                        hasil = run_promo_lookup(GROQ_API_KEY, mall)
                    if hasil["level"] == "error":
                        st.error(f"{mall}: {hasil['message']}")
                    elif hasil["level"] == "warning":
                        st.warning(f"{mall}: {hasil['message']}")
                    else:
                        st.success(f"{mall}: {hasil['message']}")
                st.rerun()

        st.markdown("---")
        st.subheader("Telegram Update")
        st.info("Join channel: @DiskonBekasiUpdate\natau ketik /start di bot @DiskonBekasiBot")

    try:
        df_all = get_all_promos()
    except Exception as exc:
        st.error(f"Gagal membaca tabel_diskon: {exc}")
        return

    if selected_mall and not df_all.empty:
        df_all = df_all[df_all["mall"].isin(selected_mall)]

    st.header("🔥 Promo Aktif Hari Ini (Tervalidasi)")
    df_active = get_active_promos(df_all)

    if df_active.empty:
        st.warning("Belum ada promo aktif. Klik Refresh Data di sidebar untuk mencari promo baru.")
    else:
        cols = st.columns(3)
        for i, (_, row) in enumerate(df_active.iterrows()):
            with cols[i % 3]:
                with st.container(border=True):
                    st.subheader(f"{row['tenant'] or '-'}")
                    st.caption(f"**{row['mall']}**")
                    st.markdown(f"**{row['title']}**")
                    st.markdown(f"💰 **Diskon:** {row['discount'] or '-'}")
                    st.markdown(f"📅 Berlaku s/d: **{row['end_date'] or 'tidak disebutkan'}**")
                    st.caption(f"Sumber: {row['source'] or '-'}")
                    if row["source_url"]:
                        st.markdown(f"[Lihat Sumber]({row['source_url']})")

    st.markdown("---")
    st.header("📋 Semua Promo & Produk")
    if df_all.empty:
        st.info("tabel_diskon masih kosong.")
    else:
        st.dataframe(
            df_all[["mall", "tenant", "title", "discount", "start_date", "end_date", "source"]],
            use_container_width=True,
            hide_index=True,
        )

if __name__ == "__main__":
    main()
