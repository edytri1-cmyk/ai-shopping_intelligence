"""
status sumber,
simpan hasil ke Supabase (tabel_diskon), dan helper pemanggil."""
from datetime import date, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import time

import requests
from groq import Groq

try:
    from groq import RateLimitError
except ImportError:  # fallback jika versi SDK berbeda
    RateLimitError = Exception

MODEL = "openai/gpt-oss-120b"  # sementara: kuota 20b habis, browser_search hanya gpt-oss
CACHE_DIR = Path(".cache/promo_groq")
DEFAULT_TTL_HOURS = 12
MAX_FINDINGS_CHARS = 4500
SUPABASE_TABLE = "tabel_diskon"

CACHE_STATUSES = {
    "cache_fresh",
    "cache_stale_rate_limit",
    "cache_stale_error",
    "cache_stale_empty_live",
}
ERROR_NO_CACHE_STATUSES = {
    "rate_limit_no_cache",
    "error_no_cache",
}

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

def _deserialize_promos(raw_promos: list[dict], mall: str, today: date, kota: str = "") -> list[dict]:
    """Kembalikan tipe date pada start_date/end_date lalu jalankan validasi clean()."""
    rehydrated = []
    for item in raw_promos or []:
        copy_item = dict(item)
        if isinstance(copy_item.get("start_date"), date):
            copy_item["start_date"] = copy_item["start_date"].isoformat()
        if isinstance(copy_item.get("end_date"), date):
            copy_item["end_date"] = copy_item["end_date"].isoformat()
        rehydrated.append(copy_item)
    return clean({"promos": rehydrated}, mall, today, kota)

def _is_rate_limit(exc: Exception) -> bool:
    if isinstance(exc, RateLimitError) and RateLimitError is not Exception:
        return True
    status_code = getattr(exc, "status_code", None)
    return status_code == 429 or "429" in str(exc) or "rate_limit" in str(exc).lower()

def _build_result(
    promos: list[dict],
    source_status: str,
    *,
    is_live_groq: bool = False,
    error_type: str | None = None,
    error_message: str | None = None,
    fetched_at: str | None = None,
    cache_file: Path | None = None,
) -> dict:
    return {
        "promos": promos,
        "source_status": source_status,
        "is_live_groq": is_live_groq,
        "error_type": error_type,
        "error_message": error_message,
        "fetched_at": fetched_at,
        "cache_file": str(cache_file) if cache_file else None,
    }

def search_promos(
    api_key: str,
    mall: str,
    today: date,
    *,
    kota: str = "",
    ttl_hours: int = DEFAULT_TTL_HOURS,
    cache_dir: Path = CACHE_DIR,
    force_refresh: bool = False,
    pause_seconds: float = 1.5,
) -> dict:
    """Cari promo dengan prioritas: cache fresh -> Groq API -> cache stale (fallback)."""
    cache_file = _cache_path(mall, today, MODEL, cache_dir)
    cached_record = _load_cache(cache_file)

    # 1. Gunakan cache jika masih dalam masa berlaku (TTL)
    if not force_refresh and _is_fresh(cached_record, ttl_hours):
        promos = _deserialize_promos(cached_record.get("promos") or [], mall, today, kota)
        return _build_result(
            promos,
            "cache_fresh",
            is_live_groq=False,
            fetched_at=cached_record.get("fetched_at"),
            cache_file=cache_file,
        )

    client = Groq(api_key=api_key, timeout=120)

    try:
        # Langkah 1: cari di web (prioritaskan promo per tenant, abaikan event & kartu member mal)
        search = client.chat.completions.create(
            model=MODEL,
            reasoning_effort="low",  # hemat token
            messages=[{
                "role": "user",
                "content": (
                    f"Hari ini {today.isoformat()}. Cari promo diskon spesifik milik TENANT atau BRAND "
                    f"(seperti F&B, restoran, kafe, fashion, ritel, kecantikan, atau hiburan) yang sedang berlaku di {mall}. "
                    "WAJIB ABAIKAN: event/festival mal, grand prize, lucky draw/undian, lomba/challenge, "
                    "promo kartu member/loyalty card mal, atau promo umum 'semua tenant'. "
                    "Setiap item HARUS merujuk ke satu nama tenant/brand yang jelas dan spesifik. "
                    "Utamakan promo tenant di gerai mal tersebut atau situs/akun resmi tenant/sumber terpercaya. "
                    "Untuk tiap promo tulis: nama tenant spesifik, judul promo, besar diskon/penawaran, "
                    "tanggal mulai, tanggal berakhir, nama sumber, dan URL sumber. "
                    "Maksimal 5 promo. Jangan mengarang. Jika tidak disebutkan, tulis 'tidak disebutkan'."
                ),
            }],
            tools=[{"type": "browser_search"}],
            tool_choice="required",
        )
        findings = (search.choices[0].message.content or "").strip()
        if not findings:
            if cached_record and cached_record.get("promos"):
                stale_promos = _deserialize_promos(cached_record["promos"], mall, today, kota)
                return _build_result(
                    stale_promos,
                    "cache_stale_empty_live",
                    is_live_groq=True,
                    error_type="EmptyFindings",
                    error_message="Hasil pencarian Groq kosong; memakai cache tersimpan.",
                    fetched_at=cached_record.get("fetched_at"),
                    cache_file=cache_file,
                )
            return _build_result(
                [],
                "groq_live_empty",
                is_live_groq=True,
                fetched_at=datetime.now().isoformat(),
                cache_file=cache_file,
            )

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
        cleaned = clean(raw_json, mall, today, kota)
        now_iso = datetime.now().isoformat()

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
                "kota": kota,
                "date": today.isoformat(),
                "model": MODEL,
                "fetched_at": now_iso,
                "promos": serializable_promos,
            },
        )
        return _build_result(
            cleaned,
            "groq_live",
            is_live_groq=True,
            fetched_at=now_iso,
            cache_file=cache_file,
        )

    except Exception as exc:
        err_type = "RateLimitError" if _is_rate_limit(exc) else type(exc).__name__
        err_msg = str(exc)

        # Fallback 1: pakai cache lama (meski sudah melewati TTL) jika tersedia
        if cached_record and cached_record.get("promos"):
            stale_promos = _deserialize_promos(cached_record["promos"], mall, today, kota)
            status = "cache_stale_rate_limit" if _is_rate_limit(exc) else "cache_stale_error"
            print(f"[WARN] {status} untuk '{mall}' ({err_type}): memakai cache tersimpan.")
            return _build_result(
                stale_promos,
                status,
                is_live_groq=False,
                error_type=err_type,
                error_message=err_msg,
                fetched_at=cached_record.get("fetched_at"),
                cache_file=cache_file,
            )

        # Fallback 2: tanpa cache
        status = "rate_limit_no_cache" if _is_rate_limit(exc) else "error_no_cache"
        print(f"[WARN] {status} untuk '{mall}' ({err_type}): {err_msg}")
        return _build_result(
            [],
            status,
            is_live_groq=False,
            error_type=err_type,
            error_message=err_msg,
            fetched_at=cached_record.get("fetched_at") if cached_record else None,
            cache_file=cache_file,
        )

def parse_date(value):
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None

def clean(data: dict, mall: str, today: date, kota: str = "") -> list[dict]:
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
            "kota": kota,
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

# --- Penyimpanan ke Supabase (tabel_diskon) ---

def _fingerprint(promo: dict) -> str:
    """Kunci unik promo: mal + tenant + judul + URL sumber.

    Rumusnya sama persis dengan backfill SQL memakai digest(..., 'sha256'),
    jadi fingerprint data lama dan data baru konsisten.
    """
    raw = "|".join([
        str(promo.get("mall") or "").strip().lower(),
        str(promo.get("tenant") or "").strip().lower(),
        str(promo.get("title") or "").strip().lower(),
        str(promo.get("source_url") or "").strip().lower(),
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

def _promo_to_row(promo: dict) -> dict:
    """Petakan hasil clean() ke kolom tabel_diskon.

    id dan created_at tidak dikirim, diisi otomatis oleh Supabase.
    Tabel tidak punya kolom description, jadi digabung ke diskon_penawaran.
    """
    discount = (promo.get("discount") or "").strip()
    description = (promo.get("description") or "").strip()
    if description and description.lower() not in discount.lower():
        discount = f"{discount} - {description}" if discount else description

    return {
        "tenant": promo.get("tenant") or None,
        "mal": promo.get("mall"),
        "kota": promo.get("kota") or None,
        "judul_promo": promo.get("title"),
        "diskon_penawaran": discount or None,
        "tanggal_mulai": promo["start_date"].isoformat() if promo.get("start_date") else None,
        "tanggal_berakhir": promo["end_date"].isoformat() if promo.get("end_date") else None,
        "nama_sumber": promo.get("source") or None,
        "url_sumber": promo.get("source_url"),
        "fingerprint": _fingerprint(promo),
    }

def save_promos_to_supabase(promos: list[dict]) -> int:
    """Upsert promo ke tabel_diskon berdasarkan fingerprint.

    Promo yang sudah ada akan diperbarui, bukan diduplikat.
    Kembalikan jumlah baris yang dikirim.
    """
    if not promos:
        return 0

    supabase_url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    service_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    if not supabase_url or not service_key:
        raise RuntimeError(
            "SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY belum diset di environment."
        )

    # Buang duplikat di dalam satu batch, Postgres menolak upsert
    # yang menyentuh baris yang sama dua kali dalam satu perintah.
    rows_by_fingerprint = {}
    for promo in promos:
        row = _promo_to_row(promo)
        rows_by_fingerprint[row["fingerprint"]] = row
    rows = list(rows_by_fingerprint.values())

    resp = requests.post(
        f"{supabase_url}/rest/v1/{SUPABASE_TABLE}",
        params={"on_conflict": "fingerprint"},
        headers={
            "apikey": service_key,
            "Authorization": f"Bearer {service_key}",
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        },
        json=rows,
        timeout=30,
    )
    resp.raise_for_status()
    return len(rows)

def format_promo_message(mall: str, res: dict) -> tuple[str, str]:
    """Kembalikan (level, pesan) yang dibedakan antara error API Groq, cache, dan kosong live."""
    status = res.get("source_status", "error_no_cache")
    promos = res.get("promos") or []
    fetched_at = res.get("fetched_at")
    err_type = res.get("error_type") or "UnknownError"
    err_msg = res.get("error_message") or ""

    if status in ERROR_NO_CACHE_STATUSES:
        if status == "rate_limit_no_cache":
            return (
                "error",
                f"Error API Groq (Rate Limit 429) untuk {mall} dan belum ada cache. Detail: {err_msg}",
            )
        return (
            "error",
            f"Error API Groq ({err_type}) untuk {mall} dan belum ada cache. Detail: {err_msg}",
        )

    if status == "groq_live_empty":
        return (
            "info",
            f"Terhubung live ke Groq, namun tidak ditemukan promo aktif dengan sumber jelas untuk {mall}.",
        )

    if status in CACHE_STATUSES:
        time_label = f" (cache diambil: {fetched_at})" if fetched_at else ""
        if status == "cache_fresh":
            if promos:
                return ("cache", f"Data dari cache aktif untuk {mall}{time_label} ({len(promos)} promo).")
            return ("cache", f"Data dari cache aktif kosong untuk {mall}{time_label}.")

        reason = f" karena {err_type}" if res.get("error_type") else ""
        if promos:
            return (
                "warning",
                f"Data dari cache lama (fallback{reason}) untuk {mall}{time_label} ({len(promos)} promo); pembaruan live gagal.",
            )
        return (
            "warning",
            f"Pembaruan live gagal{reason} untuk {mall} dan cache lama tidak memiliki promo aktif.",
        )

    if status == "groq_live":
        return (
            "success",
            f"Berhasil memuat {len(promos)} promo terbaru langsung dari Groq (live).",
        )

    return ("warning", f"Status tidak dikenal ({status}) untuk {mall}.")

def run_promo_lookup(
    api_key: str,
    mall: str,
    kota: str = "",
    today: date | None = None,
    *,
    ttl_hours: int = DEFAULT_TTL_HOURS,
    cache_dir: Path = CACHE_DIR,
    force_refresh: bool = False,
    pause_seconds: float = 1.5,
    save_to_supabase: bool = True,
) -> dict:
    """Jalankan search_promos(), simpan hasilnya ke tabel_diskon,
    lalu sertakan level + pesan yang siap dipakai pemanggil."""
    target_date = today or date.today()
    res = search_promos(
        api_key=api_key,
        mall=mall,
        today=target_date,
        kota=kota,
        ttl_hours=ttl_hours,
        cache_dir=cache_dir,
        force_refresh=force_refresh,
        pause_seconds=pause_seconds,
    )
    level, message = format_promo_message(mall, res)
    promos = res.get("promos") or []

    saved_count = 0
    save_error = None
    if save_to_supabase and promos:
        try:
            saved_count = save_promos_to_supabase(promos)
            message += f" {saved_count} promo disimpan ke {SUPABASE_TABLE}."
        except Exception as exc:
            save_error = str(exc)
            print(f"[WARN] Gagal simpan ke Supabase untuk '{mall}': {save_error}")
            message += f" Gagal menyimpan ke {SUPABASE_TABLE}: {save_error}"
            if level == "success":
                level = "warning"

    return {
        "level": level,
        "message": message,
        "promos": promos,
        "saved_count": saved_count,
        "save_error": save_error,
        "raw": res,
    }
