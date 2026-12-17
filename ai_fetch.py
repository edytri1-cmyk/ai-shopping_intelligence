"""Cari promo lewat Groq: (1) pencarian web, (2) ubah hasilnya jadi JSON."""
import json
from datetime import date

from groq import Groq

MODEL = "openai/gpt-oss-20b"  # kuota terpisah dari gpt-oss-120b


def search_promos(api_key: str, mall: str, today: date) -> list[dict]:
    client = Groq(api_key=api_key, timeout=120)

    # Langkah 1: cari di web
    search = client.chat.completions.create(
        model=MODEL,
        reasoning_effort="low",  # hemat token
        messages=[{
            "role": "user",
            "content": (
                f"Hari ini {today.isoformat()}. Cari promo diskon yang sedang berlaku di {mall}. "
                "Utamakan situs resmi mall atau tenant, lalu berita. Untuk tiap promo tulis: "
                "nama tenant, judul, besar diskon, tanggal mulai, tanggal berakhir, nama sumber, "
                "dan URL sumber. Maksimal 5 promo. Jangan mengarang. Jika tidak disebutkan, tulis 'tidak disebutkan'."
            ),
        }],
        tools=[{"type": "browser_search"}],
        tool_choice="required",
    )
    findings = search.choices[0].message.content or ""
    if not findings.strip():
        return []

    # Langkah 2: rapikan menjadi JSON (pencarian web tidak bisa digabung dengan mode JSON terstruktur)
    extract = client.chat.completions.create(
        model=MODEL,
        reasoning_effort="low",  # hemat token
        messages=[
            {"role": "system", "content": (
                'Ubah teks menjadi JSON: {"promos": [{"tenant": "", "title": "", "description": "", '
                '"discount": "", "start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD", '
                '"source": "", "source_url": ""}]}. Pakai hanya informasi dari teks. '
                "Isi null jika tidak ada. Jangan menebak tanggal atau URL."
            )},
            {"role": "user", "content": findings},
        ],
        response_format={"type": "json_object"},
    )
    return clean(json.loads(extract.choices[0].message.content), mall, today)


def parse_date(value):
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def clean(data: dict, mall: str, today: date) -> list[dict]:
    """Buang data tanpa judul atau URL, serta promo yang sudah berakhir."""
    results = []
    for p in data.get("promos") or []:
        url = str(p.get("source_url") or "")
        end = parse_date(p.get("end_date"))
        if not p.get("title") or not url.startswith(("http://", "https://")):
            continue
        if end and end < today:
            continue
        results.append({
            "mall": mall,
            "tenant": str(p.get("tenant") or "")[:150],
            "title": str(p["title"])[:255],
            "description": str(p.get("description") or ""),
            "discount": str(p.get("discount") or "")[:100],
            "start_date": parse_date(p.get("start_date")),
            "end_date": end,
            "source": str(p.get("source") or "")[:255],
            "source_url": url,
        })
    return results
