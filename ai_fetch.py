"""Cari promo lewat Groq dengan cache TTL dan fallback saat rate limit / gagal."""
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import time

from groq import Groq

try:
    from groq import RateLimitError
except ImportError:  # fallback jika versi SDK berbeda
    RateLimitError = Exception

MODEL = "openai/gpt-oss-20b"  # kuota terpisah dari gpt-oss-120b
CACHE_DIR = Path(".cache/promo_groq")
DEFAULT_TTL_HOURS = 12
MAX_FINDINGS_CHARS = 4500


def _cache_path(mall: str, today: date, model: str = MODEL, cache_dir: Path = CACHE_DIR) -> Path:
    """Buat path file cache unik per mal, tanggal, dan model."""
    key_raw = f"{mall.strip().lower()}|{today.isoformat()}|{model}"
    digest = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:16]
    slug = "".join(ch if ch.isalnum() else "_" for ch in mall.strip().lower())[:30] or "mall"
    return cache_dir / f"{slug}_{today.isoformat()}_{digest}.json"


def _load_cache(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _save_cache(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def _is_fresh(record: dict | None, ttl_hours: int) -> bool:
    if not record or not record.get("fetched_at"):
        return False
    try:
        fetched_at = datetime.fromisoformat(record["fetched_at"])
    except ValueError:
        return False
    return (datetime.now() - fetched_at) < timedelta(hours=ttl_hours)


def _deserialize_promos(raw_promos: list[dict], mall: str, today: date) -> list[dict]:
    """Kembalikan tipe date pada start_date/end_date lalu jalankan validasi clean()."""
    rehydrated = []
    for item in raw_promos or []:
        copy_item = dict(item)
        if isinstance(copy_item.get("start_date"), date):
            copy_item["start_date"] = copy_item["start_date"].isoformat()
        if isinstance(copy_item.get("end_date"), date):
            copy_item["end_date"] = copy_item["end_date"].isoformat()
        rehydrated.append(copy_item)
    return clean({"promos": rehydrated}, mall, today)


def _is_rate_limit(exc: Exception) -> bool:
    if isinstance(exc, RateLimitError) and RateLimitError is not Exception:
        return True
    status_code = getattr(exc, "status_code", None)
    return status_code == 429 or "429" in str(exc) or "rate_limit" in str(exc).lower()


def search_promos(
    api_key: str,
    mall: str,
    today: date,
    *,
    ttl_hours: int = DEFAULT_TTL_HOURS,
    cache_dir: Path = CACHE_DIR,
    force_refresh: bool = False,
    pause_seconds: float = 1.5,
) -> list[dict]:
    """Cari promo dengan prioritas: cache fresh -> Groq API -> cache stale (fallback)."""
    cache_file = _cache_path(mall, today, MODEL, cache_dir)
    cached_record = _load_cache(cache_file)

    # 1. Gunakan cache jika masih dalam masa berlaku (TTL)
    if not force_refresh and _is_fresh(cached_record, ttl_hours):
        return _deserialize_promos(cached_record.get("promos") or [], mall, today)

    client = Groq(api_key=api_key, timeout=120)

    try:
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
        findings = (search.choices[0].message.content or "").strip()
        if not findings:
            return _deserialize_promos(cached_record.get("promos") or [], mall, today) if cached_record else []

        if pause_seconds > 0:
            time.sleep(pause_seconds)

        # Langkah 2: batasi panjang teks & rapikan menjadi JSON
        trimmed_findings = findings[:MAX_FINDINGS_CHARS]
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
                {"role": "user", "content": trimmed_findings},
            ],
            response_format={"type": "json_object"},
        )
        raw_json = json.loads(extract.choices[0].message.content or "{}")
        cleaned = clean(raw_json, mall, today)

        # Simpan hasil valid ke cache (serialisasi date ke ISO string)
        serializable_promos = [
            {
                **row,
                "start_date": row["start_date"].isoformat() if row["start_date"] else None,
                "end_date": row["end_date"].isoformat() if row["end_date"] else None,
            }
            for row in cleaned
        ]
        _save_cache(
            cache_file,
            {
                "mall": mall,
                "date": today.isoformat(),
                "model": MODEL,
                "fetched_at": datetime.now().isoformat(),
                "promos": serializable_promos,
            },
        )
        return cleaned

    except Exception as exc:
        # Fallback 1: pakai cache lama (meski sudah melewati TTL) jika tersedia
        if cached_record and cached_record.get("promos"):
            if _is_rate_limit(exc):
                print(f"[WARN] Rate limit 429 untuk '{mall}', memakai cache tersimpan.")
            else:
                print(f"[WARN] Gagal fetch '{mall}' ({exc}), memakai cache tersimpan.")
            return _deserialize_promos(cached_record["promos"], mall, today)

        # Fallback 2: jika tidak ada cache sama sekali, kembalikan list kosong aman
        if _is_rate_limit(exc):
            print(f"[WARN] Rate limit 429 untuk '{mall}' dan belum ada cache.")
        else:
            print(f"[WARN] Gagal fetch '{mall}' ({exc}) tanpa cache.")
        return []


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
