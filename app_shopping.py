from datetime import datetime, timezone
import json
import re
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import psycopg2
from psycopg2.extras import RealDictCursor
import streamlit as st

try:
  from google import genai

  HAS_GENAI = True
except ImportError:
  HAS_GENAI = False

WIB = ZoneInfo("Asia/Jakarta")

st.set_page_config(
    page_title="AI Shopping Intelligence",
    page_icon="🏷️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# CSS responsif untuk desktop & mobile
st.markdown(
    """
    <style>
        .block-container {
            padding-top: 1.4rem;
            padding-bottom: 2.5rem;
            max-width: 1280px;
        }
        .promo-card {
            border: 1px solid #e2e8f0;
            border-radius: 12px;
            padding: 16px;
            background-color: #ffffff;
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.06);
            margin-bottom: 14px;
        }
        .promo-header {
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
            align-items: center;
            margin-bottom: 8px;
        }
        .badge {
            display: inline-block;
            padding: 3px 9px;
            border-radius: 999px;
            font-size: 11px;
            font-weight: 700;
            letter-spacing: 0.3px;
        }
        .badge-flash {
            background-color: #fee2e2;
            color: #991b1b;
        }
        .badge-retail {
            background-color: #dbeafe;
            color: #1e40af;
        }
        .badge-corp {
            background-color: #fef3c7;
            color: #92400e;
        }
        .badge-seg {
            background-color: #f1f5f9;
            color: #334155;
        }
        .price-main {
            font-size: 20px;
            font-weight: 800;
            color: #0f172a;
            margin: 6px 0 2px 0;
        }
        .price-sub {
            font-size: 12px;
            color: #64748b;
            margin-bottom: 8px;
        }
        .promo-meta {
            font-size: 12.5px;
            color: #334155;
            line-height: 1.5;
        }
        .ai-box {
            background-color: #f8fafc;
            border-left: 4px solid #2563eb;
            border-radius: 8px;
            padding: 12px 16px;
            margin: 10px 0 16px 0;
        }
        @media (max-width: 640px) {
            .price-main {
                font-size: 18px;
            }
        }
    </style>
    """,
    unsafe_allow_html=True,
)


def format_idr(amount: Any) -> str:
  if amount is None or pd.isna(amount):
    return "-"
  val = float(amount)
  return f"Rp{val:,.0f}".replace(",", ".")


def get_db_connection():
  cfg = st.secrets["postgres"]
  return psycopg2.connect(
      host=cfg["host"],
      port=int(cfg.get("port", 5432)),
      dbname=cfg["dbname"],
      user=cfg["user"],
      password=cfg["password"],
      sslmode=cfg.get("sslmode", "require"),
      connect_timeout=10,
  )


def run_ttl_and_expiry_maintenance() -> dict[str, int]:
  """
    Memvalidasi masa berlaku promo (valid_until) dan batas kesegaran data (expires_at).
    Promo yang kedaluwarsa diubah menjadi EXPIRED, yang melewati TTL diubah menjadi NEEDS_CONFIRMATION,
    dan dicatat ke audit_logs.
    """
  stats = {"expired": 0, "needs_confirmation": 0}
  conn = get_db_connection()
  try:
    with conn:
      with conn.cursor(cursor_factory=RealDictCursor) as cur:
        # 1. Tandai promo yang sudah melewati valid_until sebagai EXPIRED
        cur.execute("""
                    UPDATE offers
                    SET trust_status = 'EXPIRED', updated_at = NOW()
                    WHERE trust_status = 'VERIFIED'
                      AND valid_until <= NOW()
                    RETURNING offer_id, trust_status, estimated_final_price;
                """)
        expired_rows = cur.fetchall()
        stats["expired"] = len(expired_rows)
        for row in expired_rows:
          cur.execute(
              """
                            INSERT INTO audit_logs (entity_type, entity_id, action, actor_type, actor_id, old_value, new_value)
                            VALUES ('Offer', %s, 'EXPIRE', 'SYSTEM', 'TTL_ENGINE',
                                    %s::jsonb, %s::jsonb);
                        """,
              (
                  str(row["offer_id"]),
                  json.dumps({"trust_status": "VERIFIED"}),
                  json.dumps({"trust_status": "EXPIRED", "reason": "valid_until_passed"}),
              ),
          )

        # 2. Tandai promo aktif yang melewati TTL (expires_at) sebagai NEEDS_CONFIRMATION
        cur.execute("""
                    UPDATE offers
                    SET trust_status = 'NEEDS_CONFIRMATION', updated_at = NOW()
                    WHERE trust_status = 'VERIFIED'
                      AND valid_until > NOW()
                      AND expires_at <= NOW()
                    RETURNING offer_id;
                """)
        ttl_rows = cur.fetchall()
        stats["needs_confirmation"] = len(ttl_rows)
        for row in ttl_rows:
          cur.execute(
              """
                            INSERT INTO audit_logs (entity_type, entity_id, action, actor_type, actor_id, old_value, new_value)
                            VALUES ('Offer', %s, 'TTL_EXCEEDED', 'SYSTEM', 'TTL_ENGINE',
                                    %s::jsonb, %s::jsonb);
                        """,
              (
                  str(row["offer_id"]),
                  json.dumps({"trust_status": "VERIFIED"}),
                  json.dumps({"trust_status": "NEEDS_CONFIRMATION", "reason": "expires_at_passed"}),
              ),
          )
  finally:
    conn.close()
  return stats


@st.cache_data(ttl=120)
def fetch_active_verified_offers(_refresh_tick: int = 0) -> pd.DataFrame:
  """
    Mengambil hanya promo resmi yang berstatus VERIFIED dan sedang aktif berjalan
    berdasarkan rentang waktu valid_from..valid_until serta belum melewati expires_at.
    """
  query = """
        SELECT
            o.offer_id::text AS offer_id,
            o.promo_program_type,
            o.target_segment,
            o.promo_mechanic,
            o.promo_code,
            o.min_order_qty,
            o.normal_price_claimed,
            o.observed_price,
            o.median_30d_price,
            o.estimated_final_price,
            o.currency,
            o.offer_url,
            o.valid_from,
            o.valid_until,
            o.last_verified_at,
            o.expires_at,
            o.trust_status,
            p.product_name,
            p.brand,
            p.category,
            p.model_number,
            p.specification,
            pr.principal_name,
            pr.principal_type,
            pr.official_domain
        FROM offers o
        JOIN products p ON o.product_id = p.product_id
        JOIN principals pr ON o.principal_id = pr.principal_id
        WHERE o.trust_status = 'VERIFIED'
          AND pr.domain_verified = TRUE
          AND NOW() BETWEEN o.valid_from AND o.valid_until
          AND NOW() < o.expires_at
        ORDER BY
            CASE o.promo_program_type
                WHEN 'FLASH_PROMO' THEN 1
                WHEN 'RETAIL_REGULER' THEN 2
                WHEN 'CORPORATE_MANUFACTURE' THEN 3
                ELSE 4
            END,
            o.updated_at DESC;
    """
  conn = get_db_connection()
  try:
    df = pd.read_sql_query(query, conn)
  finally:
    conn.close()
  return df


def submit_complaint(offer_id: str, reported_price: float | None, notes: str) -> None:
  conn = get_db_connection()
  try:
    with conn:
      with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
                    INSERT INTO complaints (offer_id, reported_price, notes, status)
                    VALUES (%s, %s, %s, 'RECEIVED')
                    RETURNING complaint_id;
                """,
            (offer_id, reported_price, notes.strip()),
        )
        comp = cur.fetchone()
        cur.execute(
            """
                    INSERT INTO audit_logs (entity_type, entity_id, action, actor_type, actor_id, new_value)
                    VALUES ('Complaint', %s, 'CREATE', 'USER', 'STREAMLIT_USER', %s::jsonb);
                """,
            (
                str(comp["complaint_id"]),
                json.dumps({"offer_id": offer_id, "reported_price": reported_price, "notes": notes.strip()}),
            ),
        )
  finally:
    conn.close()


def parse_ai_query(user_query: str, available_categories: list[str]) -> dict[str, Any]:
  """
    Menerjemahkan kalimat pencarian pengguna menjadi filter terstruktur.
    Menggunakan Gemini API jika tersedia, dengan fallback aturan deterministik lokal.
    """
  default_filter = {
      "keywords": [w.lower() for w in re.findall(r"[a-zA-Z0-9]+", user_query) if len(w) > 2],
      "program_types": [],
      "target_segment": None,
      "summary_hint": f"Pencarian untuk: '{user_query}'",
  }

  api_key = st.secrets.get("GEMINI_API_KEY")
  if HAS_GENAI and api_key:
    try:
      client = genai.Client(api_key=api_key)
      prompt = f"""
            Ekstrak niat pencarian promo aktif dari kalimat pengguna berikut.
            Kalimat pengguna: "{user_query}"
            Kategori yang ada di katalog: {available_categories}

            Kembalikan HANYA JSON valid dengan struktur:
            {{
              "keywords": ["kata", "kunci", "relevan"],
              "program_types": [],
              "target_segment": null,
              "summary_hint": "ringkasan singkat maksud pencarian dalam bahasa Indonesia"
            }}
            Nilai program_types hanya boleh berisi kombinasi dari: "FLASH_PROMO", "RETAIL_REGULER", "CORPORATE_MANUFACTURE".
            Jika pengguna bilang "promo reguler maupun flash promo" atau tidak menyebut tipe spesifik, biarkan program_types [] (artinya semua tipe promo aktif).
            Nilai target_segment hanya boleh "B2C_RETAIL", "B2B_CORPORATE", atau null.
            """
      response = client.models.generate_content(
          model="gemini-2.5-flash",
          contents=prompt,
      )
      text = (response.text or "").strip()
      text = re.sub(r"^```json\s*|\s*```$", "", text)
      parsed = json.loads(text)
      if isinstance(parsed, dict):
        return {
            "keywords": [str(k).lower() for k in parsed.get("keywords", []) if str(k).strip()],
            "program_types": [
                pt
                for pt in parsed.get("program_types", [])
                if pt in {"FLASH_PROMO", "RETAIL_REGULER", "CORPORATE_MANUFACTURE"}
            ],
            "target_segment": parsed.get("target_segment")
            if parsed.get("target_segment") in {"B2C_RETAIL", "B2B_CORPORATE"}
            else None,
            "summary_hint": parsed.get("summary_hint") or default_filter["summary_hint"],
        }
    except Exception:
      pass

  # Fallback lokal jika Gemini SDK/key belum dikonfigurasi
  q_lower = user_query.lower()
  prog_types: list[str] = []
  has_flash = "flash" in q_lower
  has_reguler = "reguler" in q_lower or "retail" in q_lower
  has_corp = any(w in q_lower for w in ["corporate", "korporasi", "b2b", "manufaktur", "pabrik", "moq", "grosir"])

  if has_flash and not has_reguler and not has_corp:
    prog_types = ["FLASH_PROMO"]
  elif has_reguler and not has_flash and not has_corp:
    prog_types = ["RETAIL_REGULER"]
  elif has_corp and not has_flash and not has_reguler:
    prog_types = ["CORPORATE_MANUFACTURE"]

  target_seg = None
  if has_corp:
    target_seg = "B2B_CORPORATE"
  elif any(w in q_lower for w in ["pria", "wanita", "anak", "konsumen", "b2c", "sepatu", "baju", "kaos"]):
    target_seg = "B2C_RETAIL"

  stop_words = {"promo", "diskon", "hari", "ini", "untuk", "yang", "sedang", "berjalan", "dan", "atau", "cari", "program", "produk"}
  keywords = [w for w in re.findall(r"[a-zA-Z0-9]+", q_lower) if len(w) > 1 and w not in stop_words]

  return {
      "keywords": keywords,
      "program_types": prog_types,
      "target_segment": target_seg,
      "summary_hint": f"Filter otomatis untuk: '{user_query}'",
  }


def filter_offers_by_ai(df: pd.DataFrame, parsed: dict[str, Any]) -> pd.DataFrame:
  if df.empty:
    return df

  out = df.copy()
  if parsed["program_types"]:
    out = out[out["promo_program_type"].isin(parsed["program_types"])]

  if parsed["target_segment"]:
    out = out[out["target_segment"].isin([parsed["target_segment"], "BOTH"])]

  keywords = parsed["keywords"]
  if keywords:
    searchable = (
        out["product_name"].fillna("")
        + " "
        + out["brand"].fillna("")
        + " "
        + out["category"].fillna("")
        + " "
        + out["model_number"].fillna("")
        + " "
        + out["principal_name"].fillna("")
        + " "
        + out["promo_mechanic"].fillna("")
        + " "
        + out["specification"].astype(str)
    ).str.lower()

    mask = pd.Series(False, index=out.index)
    for kw in keywords:
      mask = mask | searchable.str.contains(re.escape(kw), regex=True)
    out = out[mask]

  return out


@st.dialog("Laporkan Ketidaksesuaian Promo")
def open_complaint_dialog(offer_row: pd.Series):
  st.write(f"**Produk:** {offer_row['product_name']} ({offer_row['principal_name']})")
  st.caption(f"Offer ID: `{offer_row['offer_id']}` | Harga terpantau: {format_idr(offer_row['estimated_final_price'])}")
  with st.form("complaint_form", clear_on_submit=True):
    rep_price = st.number_input(
        "Harga yang Anda temukan di situs prinsipal (Rp, opsional)",
        min_value=0.0,
        step=1000.0,
        value=0.0,
    )
    notes = st.text_area(
        "Jelaskan ketidaksesuaian (misal: kode promo tidak berlaku, promo sudah berakhir, syarat MOQ berbeda)",
        placeholder="Contoh: Kode promo tidak aktif saat checkout di situs resmi.",
    )
    submitted = st.form_submit_button("Kirim Laporan")
    if submitted:
      if not notes.strip():
        st.warning("Mohon isi penjelasan ketidaksesuaian terlebih dahulu.")
      else:
        submit_complaint(
            offer_id=str(offer_row["offer_id"]),
            reported_price=rep_price if rep_price > 0 else None,
            notes=notes,
        )
        st.success("Laporan tercatat. Status penawaran akan diperiksa ulang.")
        st.rerun()


def render_offer_card(row: pd.Series, idx: int):
  prog_type = row["promo_program_type"]
  if prog_type == "FLASH_PROMO":
    prog_label = "⚡ FLASH PROMO"
    prog_css = "badge-flash"
  elif prog_type == "RETAIL_REGULER":
    prog_label = "🛍️ RETAIL REGULER"
    prog_css = "badge-retail"
  else:
    prog_label = "🏭 CORPORATE & MANUFAKTUR"
    prog_css = "badge-corp"

  seg_label = "B2B KORPORASI" if row["target_segment"] == "B2B_CORPORATE" else "B2C RETAIL"

  obs_price = float(row["observed_price"])
  med_price = float(row["median_30d_price"]) if pd.notna(row["median_30d_price"]) else None
  comp_text = ""
  if med_price and med_price > 0:
    diff_pct = ((med_price - obs_price) / med_price) * 100
    if diff_pct > 0:
      comp_text = f" • {diff_pct:.1f}% lebih rendah dari median 30 hari ({format_idr(med_price)})"
    else:
      comp_text = f" • Median 30 hari: {format_idr(med_price)}"

  until_dt = pd.to_datetime(row["valid_until"]).astimezone(WIB)
  ttl_dt = pd.to_datetime(row["expires_at"]).astimezone(WIB)
  code_info = f" • Kode: <code>{row['promo_code']}</code>" if pd.notna(row["promo_code"]) and row["promo_code"] else ""
  moq_info = f" • Min. order (MOQ): <b>{int(row['min_order_qty'])}</b>" if int(row["min_order_qty"]) > 1 else ""

  st.markdown(
      f"""
        <div class="promo-card">
            <div class="promo-header">
                <span class="badge {prog_css}">{prog_label}</span>
                <span class="badge badge-seg">{seg_label}</span>
                <span class="badge badge-seg">✅ VERIFIED</span>
            </div>
            <div style="font-weight:700; font-size:16px; color:#0f172a;">{row['product_name']}</div>
            <div class="price-sub">Prinsipal Resmi: <b>{row['principal_name']}</b> ({row['official_domain']}) • Kategori: {row['category']}</div>
            <div class="price-main">{format_idr(row['estimated_final_price'])}</div>
            <div class="price-sub">Mekanisme: {row['promo_mechanic']}{code_info}{moq_info}{comp_text}</div>
            <div class="promo-meta">
                🕒 Berlaku s.d.: <b>{until_dt.strftime('%d %b %Y %H:%M WIB')}</b><br>
                🔎 Kesegaran data (TTL) s.d.: {ttl_dt.strftime('%H:%M WIB')}
            </div>
        </div>
        """,
      unsafe_allow_html=True,
  )

  c1, c2 = st.columns([2, 1])
  with c1:
    st.link_button("Buka Situs Resmi", row["offer_url"], use_container_width=True)
  with c2:
    if st.button("Laporkan", key=f"report_{row['offer_id']}_{idx}", use_container_width=True):
      open_complaint_dialog(row)


def render_offers_grid(df_subset: pd.DataFrame, empty_message: str):
  if df_subset.empty:
    st.info(empty_message)
    return

  # 3 kolom pada layar lebar, otomatis menumpuk vertikal di mobile
  cols = st.columns(3)
  for idx, (_, row) in enumerate(df_subset.iterrows()):
    with cols[idx % 3]:
      render_offer_card(row, idx)


def main():
  if "refresh_tick" not in st.session_state:
    st.session_state.refresh_tick = 0
  if "last_refresh_wib" not in st.session_state:
    st.session_state.last_refresh_wib = datetime.now(WIB).strftime("%d %b %Y, %H:%M:%S WIB")

  # Header & Tombol Refresh
  col_title, col_action = st.columns([4.5, 1.5])
  with col_title:
    st.title("🏷️ AI Shopping Intelligence")
    st.caption(
        "Know the real price before you buy — Promo Resmi Aktif (Retail, Corporate & Manufaktur) • "
        f"Sinkronisasi: {st.session_state.last_refresh_wib}"
    )
  with col_action:
    st.write("")
    if st.button("🔄 Refresh Promo", type="primary", use_container_width=True):
      try:
        maint = run_ttl_and_expiry_maintenance()
        st.session_state.refresh_tick += 1
        st.session_state.last_refresh_wib = datetime.now(WIB).strftime("%d %b %Y, %H:%M:%S WIB")
        st.cache_data.clear()
        st.toast(
            f"Promo diperbarui! Kedaluwarsa: {maint['expired']}, Perlu cek ulang TTL: {maint['needs_confirmation']}"
        )
        st.rerun()
      except Exception as exc:
        st.error(f"Gagal memperbarui promo: {exc}")

  # Ambil data promo aktif terverifikasi dari PostgreSQL
  try:
    df_active = fetch_active_verified_offers(st.session_state.refresh_tick)
  except Exception as exc:
    st.error(f"Koneksi ke database PostgreSQL gagal. Periksa `.streamlit/secrets.toml` dan jaringan. Detail: {exc}")
    st.stop()

  # Pencarian Program Promo Berbasis AI
  st.subheader("🤖 Pencarian Program Promo Berbasis AI")
  ai_query = st.text_input(
      "Ketik kebutuhan promo Anda secara alami",
      placeholder="Contoh: promo hari ini untuk produk sepatu olahraga pria",
      label_visibility="collapsed",
  )

  if ai_query.strip():
    categories = sorted(df_active["category"].dropna().unique().tolist()) if not df_active.empty else []
    parsed = parse_ai_query(ai_query.strip(), categories)
    df_search = filter_offers_by_ai(df_active, parsed)

    st.markdown(
        f"""
        <div class="ai-box">
            <b>Ringkasan Pencarian AI:</b> {parsed['summary_hint']}<br>
            <span style="font-size:13px; color:#334155;">
                Ditemukan <b>{len(df_search)}</b> program promo resmi yang sedang aktif dan terverifikasi.
            </span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    render_offers_grid(
        df_search,
        "Tidak ada promo resmi aktif yang cocok dengan pencarian tersebut saat ini.",
    )
    st.divider()

  # Ringkasan metrik cepat
  m1, m2, m3, m4 = st.columns(4)
  m1.metric("Total Promo Aktif", len(df_active))
  m2.metric("Flash Promo", int((df_active["promo_program_type"] == "FLASH_PROMO").sum()) if not df_active.empty else 0)
  m3.metric("Retail Reguler", int((df_active["promo_program_type"] == "RETAIL_REGULER").sum()) if not df_active.empty else 0)
  m4.metric(
      "Corporate & Manufaktur",
      int((df_active["promo_program_type"] == "CORPORATE_MANUFACTURE").sum()) if not df_active.empty else 0,
  )

  # Tampilan Langsung Program Diskon (Semua / Flash / Retail / Corporate & Manufaktur)
  tab_all, tab_flash, tab_retail, tab_corp = st.tabs([
      "📋 Semua Promo Aktif",
      "⚡ Flash Promo",
      "🛍️ Retail Reguler",
      "🏭 Corporate & Manufaktur",
  ])

  with tab_all:
    render_offers_grid(df_active, "Belum ada program promo resmi aktif saat ini.")

  with tab_flash:
    df_flash = df_active[df_active["promo_program_type"] == "FLASH_PROMO"] if not df_active.empty else pd.DataFrame()
    render_offers_grid(df_flash, "Tidak ada Flash Promo resmi yang sedang berlangsung saat ini.")

  with tab_retail:
    df_retail = df_active[df_active["promo_program_type"] == "RETAIL_REGULER"] if not df_active.empty else pd.DataFrame()
    render_offers_grid(df_retail, "Tidak ada Promo Retail Reguler aktif saat ini.")

  with tab_corp:
    df_corp = (
        df_active[df_active["promo_program_type"] == "CORPORATE_MANUFACTURE"] if not df_active.empty else pd.DataFrame()
    )
    render_offers_grid(df_corp, "Tidak ada program promo Corporate & Manufaktur aktif saat ini.")


if __name__ == "__main__":
  main()