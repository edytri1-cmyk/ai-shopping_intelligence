import html
import os
from datetime import date, datetime

import pandas as pd
import requests
import streamlit as st

# ================== CONFIG ==================
st.set_page_config(page_title="Diskon Mall Hari Ini", page_icon="🛍️", layout="wide")

MALLS_PER_KOTA = {
    "Bekasi": [
        "Pakuwon Mall Bekasi",
        "Summarecon Mall Bekasi",
        "Grand Metropolitan Bekasi",
        "Metropolitan Mall Bekasi",
        "Revo Town Bekasi",
        "Grand Galaxy Park Bekasi",
        "Living World Grand Wisata Bekasi",
    ],
    "Depok": [
        "Margo City Depok",
        "Depok Town Square",
        "Pesona Square Depok",
        "The Park Sawangan Depok",
        "Trans Studio Mall Cibubur",
    ],
    "Jakarta": [
        "Mal Taman Anggrek Jakarta",
        "Central Park Mall Jakarta",
        "Senayan City Jakarta",
        "Grand Indonesia Jakarta",
        "Kota Kasablanka Jakarta",
        "FX Sudirman Jakarta",
        "Blok M Plaza Jakarta",
    ],
    "Tangerang": [
        "Summarecon Mall Serpong Tangerang",
        "AEON Mall BSD City Tangerang",
    ],
    "Bogor": [
        "AEON Mall Sentul City Bogor",
        "Botani Square Bogor",
    ],
}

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

def bersih(nilai, default: str = "-") -> str:
    """Ubah None/NaN/string kosong/'nan' jadi default, selain itu string rapi."""
    if nilai is None or (not isinstance(nilai, str) and pd.isna(nilai)):
        return default
    teks = str(nilai).strip()
    if not teks or teks.lower() in ("nan", "none", "null"):
        return default
    return teks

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
    if "kota" not in df.columns:
        df["kota"] = "Bekasi"
    df["kota"] = df["kota"].fillna("Bekasi")
    return df

def get_active_promos(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    today = date.today().isoformat()
    # Potong ke 10 karakter pertama supaya aman kalau ada bagian jam
    end = df["end_date"].astype(str).str[:10]
    aktif = df["end_date"].isna() | (end >= today)
    return df[aktif]

# ================== UI ==================
def main():
    st.title("🛍️ Info Daftar Diskon Belanja di Mall Hari Ini")
    st.markdown(
        f'<span style="color:#6b7280; font-size:0.85rem;">'
        f"Update terakhir: {datetime.now().strftime('%d %B %Y %H:%M')} WIB | </span>"
        f'<span style="color:#ec4899; font-weight:700; font-size:0.95rem;">'
        f"In This Economy, Jadilah konsumen yang cerdas dalam berbelanja ✌️</span>"
        f'<span style="color:#6b7280; font-size:0.85rem;">'
        f" | Cakupan lokasi Mall: Bekasi, Depok, Bogor, Jakarta, Tangerang</span>",
        unsafe_allow_html=True,
    )

    # Filter bertingkat, masing-masing satu pilihan: kota dulu, mall menyesuaikan
    selected_kota = st.selectbox(
        "Pilih Kota", options=["Semua kota"] + list(MALLS_PER_KOTA)
    )
    if selected_kota == "Semua kota":
        opsi_mall = [mall for malls in MALLS_PER_KOTA.values() for mall in malls]
    else:
        opsi_mall = MALLS_PER_KOTA[selected_kota]
    selected_mall = st.selectbox(
        "Pilih Mall", options=["Semua mall"] + opsi_mall
    )

    try:
        df_all = get_all_promos()
    except Exception as exc:
        st.error(f"Gagal membaca tabel_diskon: {exc}")
        return

    if selected_kota != "Semua kota" and not df_all.empty:
        df_all = df_all[df_all["kota"] == selected_kota]
    if selected_mall != "Semua mall" and not df_all.empty:
        df_all = df_all[df_all["mall"] == selected_mall]

    df_active = get_active_promos(df_all)
    today = date.today().isoformat()

    st.header("🔥 Promo Aktif Hari Ini (Tervalidasi)")

    if df_active.empty:
        st.warning("Belum ada promo aktif hari ini.")
        return

    # CSS: di layar HP (<=640px) paksa kolom menumpuk jadi 1 card per baris
    st.markdown(
        """
        <style>
        @media (max-width: 640px) {
            [data-testid="stHorizontalBlock"] {
                flex-direction: column;
            }
            [data-testid="stHorizontalBlock"] > div {
                width: 100% !important;
                flex: 1 1 100% !important;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    # Kartu berkelompok 4 per baris di laptop, menumpuk 1 per baris di HP
    rows = list(df_active.iterrows())
    for i in range(0, len(rows), 4):
        kelompok = rows[i:i + 4]
        cols = st.columns(len(kelompok))
        for col, (_, row) in zip(cols, kelompok):
            with col:
                with st.container(border=True):
                    st.subheader(bersih(row.get("tenant")))
                    nama_mall = html.escape(bersih(row.get("mall")))
                    nama_kota = html.escape(bersih(row.get("kota")))
                    st.markdown(
                        f'<span style="color:#16a34a; font-weight:700; '
                        f'font-size:0.95rem;">{nama_mall}</span>'
                        f'<span style="color:#6b7280; font-size:0.85rem;">'
                        f' · {nama_kota}</span>',
                        unsafe_allow_html=True,
                    )
                    st.markdown(f"**{bersih(row.get('title'))}**")
                    st.markdown(f"💰 **Diskon:** {bersih(row.get('discount'))}")

                    end_date = bersih(row.get("end_date"), default="")
                    end_date = end_date[:10] if end_date else None
                    if end_date is None:
                        st.markdown("📅 Berlaku s/d: **tidak disebutkan**")
                        st.markdown(":orange[**⚠️ PERLU DICEK TANGGAL AKHIR PROMO**]")
                    elif end_date == today:
                        st.markdown(f"📅 Berlaku s/d: **{end_date}**")
                        st.markdown(":red[**⚠️ PROMO BERAKHIR HARI INI**]")
                    else:
                        st.markdown(f"📅 Berlaku s/d: **{end_date}**")

                    st.caption(f"Sumber: {bersih(row.get('source'))}")
                    source_url = bersih(row.get("source_url"), default="")
                    if source_url.startswith("http"):
                        st.markdown(f"[Lihat Sumber]({source_url})")

if __name__ == "__main__":
    main()
