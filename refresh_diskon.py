"""Cari promo mal per grup rotasi dan simpan ke tabel_diskon.

Grup dipilih lewat argumen pertama, contoh:
    python refresh_diskon.py jakarta
Tanpa argumen, default bekasi_tangerang.
"""
import os
import sys
from datetime import date

from ai_fetch import run_promo_lookup

# (kota, nama mall)
BEKASI = [
    ("Bekasi", "Pakuwon Mall Bekasi"),
    ("Bekasi", "Summarecon Mall Bekasi"),
    ("Bekasi", "Grand Metropolitan Bekasi"),
    ("Bekasi", "Metropolitan Mall Bekasi"),
    ("Bekasi", "Revo Town Bekasi"),
    ("Bekasi", "Grand Galaxy Park Bekasi"),
    ("Bekasi", "Living World Grand Wisata Bekasi"),
]

DEPOK = [
    ("Depok", "Margo City Depok"),
    ("Depok", "Depok Town Square"),
    ("Depok", "Pesona Square Depok"),
    ("Depok", "The Park Sawangan Depok"),
    ("Depok", "Trans Studio Mall Cibubur"),
]

JAKARTA = [
    ("Jakarta", "Mal Taman Anggrek Jakarta"),
    ("Jakarta", "Central Park Mall Jakarta"),
    ("Jakarta", "Senayan City Jakarta"),
    ("Jakarta", "Grand Indonesia Jakarta"),
    ("Jakarta", "Kota Kasablanka Jakarta"),
    ("Jakarta", "FX Sudirman Jakarta"),
    ("Jakarta", "Blok M Plaza Jakarta"),
]

TANGERANG = [
    ("Tangerang", "Summarecon Mall Serpong Tangerang"),
    ("Tangerang", "AEON Mall BSD City Tangerang"),
]

BOGOR = [
    ("Bogor", "AEON Mall Sentul City Bogor"),
    ("Bogor", "Botani Square Bogor"),
]

GRUP = {
    "bekasi_tangerang": BEKASI + TANGERANG,
    "depok_tangerang": DEPOK + TANGERANG,
    "depok_bogor": DEPOK + BOGOR,
    "jakarta": JAKARTA,
    "minggu": BEKASI[:3] + DEPOK[:3],
}

def main() -> int:
    api_key = os.environ.get("GROQ_API_KEY", "")
    if not api_key:
        print("GROQ_API_KEY belum diset.")
        return 1

    nama_grup = sys.argv[1] if len(sys.argv) > 1 else "bekasi_tangerang"
    if nama_grup not in GRUP:
        print(f"Grup tidak dikenal: {nama_grup}. Pilihan: {', '.join(GRUP)}")
        return 1

    malls = GRUP[nama_grup]
    print(f"Grup {nama_grup}: {len(malls)} mall")

    gagal = 0
    for kota, mall in malls:
        hasil = run_promo_lookup(api_key, mall, kota=kota, today=date.today())
        print(f"[{hasil['level']}] {mall}: {hasil['message']}")
        if hasil["level"] == "error":
            gagal += 1
    return 1 if gagal == len(malls) else 0

if __name__ == "__main__":
    sys.exit(main())
