"""Cari promo semua mal dan simpan ke tabel_diskon. Dijalankan cron harian."""
import os
import sys
from datetime import date

from ai_fetch import run_promo_lookup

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

def main() -> int:
    api_key = os.environ.get("GROQ_API_KEY", "")
    if not api_key:
        print("GROQ_API_KEY belum diset.")
        return 1

    gagal = 0
    for mall in MALLS:
        hasil = run_promo_lookup(api_key, mall, today=date.today())
        print(f"[{hasil['level']}] {mall}: {hasil['message']}")
        if hasil["level"] == "error":
            gagal += 1
    return 1 if gagal == len(MALLS) else 0

if __name__ == "__main__":
    sys.exit(main())