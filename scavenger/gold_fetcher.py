"""
THE SCAVENGER — Gold Price Fetcher
Sumber: logam-mulia-api (proxy publik open-source, lihat
https://github.com/iamutaki/logam-mulia-api) — dipilih setelah
logammulia.com memasang Cloudflare bot-protection yang memblokir semua
request non-browser (termasuk `requests` Python) dengan 403, walau
sudah pakai User-Agent browser lengkap. Proxy ini sudah menangani itu di
sisi mereka lewat Cloudflare Worker sendiri, jadi cukup panggil endpoint
JSON-nya, tidak perlu scraping HTML lagi.

Endpoint utama: anekalogam (reseller LM Antam resmi, kasih sellPrice +
buybackPrice sekaligus — sebelumnya buyback_per_gram selalu null karena
scraper lama tidak pernah mengekstraknya). Fallback ke endpoint
logammulia (sumber asli, tapi tanpa buyback) kalau anekalogam gagal.
"""
import requests
import json
import logging
from datetime import datetime
from pathlib import Path

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s [SCAVENGER-GOLD] %(message)s')
log = logging.getLogger(__name__)

API_BASE = "https://logam-mulia-api.iamutaki.workers.dev/api/prices"


def _pick_1gr_antam(items):
    """Dari daftar item sumber anekalogam, pilih emas batangan Antam 1 gram
    yang bukan varian spesial (mis. Certicard) — nama produknya berubah
    tiap tahun ("LM Antam produksi tahun 2026", dst) jadi jangan cocokkan
    string persis, cukup exclude varian yang jelas beda SKU."""
    for it in items:
        if (
            it.get("material") == "gold"
            and it.get("weight") == 1
            and "certicard" not in (it.get("materialType") or "").lower()
        ):
            return it
    return None


def _pick_1gr(items):
    """Untuk endpoint logammulia (tidak ada buyback) — ambil emas batangan
    polos 1 gram, exclude varian edisi khusus (Gift Series, Batik, dll)."""
    exclude_keywords = ("gift", "batik", "karapan")
    for it in items:
        if (
            it.get("material") == "gold"
            and it.get("weight") == 1
            and not any(k in (it.get("materialType") or "").lower() for k in exclude_keywords)
        ):
            return it
    return None


def _fetch_from_source(source: str, picker):
    """Ambil & pilih 1 item harga dari salah satu endpoint logam-mulia-api.
    Raise kalau gagal/tidak ketemu; return (sell, buyback) kalau sukses."""
    resp = requests.get(f"{API_BASE}/{source}", timeout=15)
    resp.raise_for_status()
    payload = resp.json()
    if not payload.get("success"):
        raise ValueError(f"API {source} mengembalikan success=false")

    item = picker(payload.get("data") or [])
    if not item or not item.get("sellPrice"):
        raise ValueError(f"Tidak ketemu item emas Antam 1gr di sumber {source}")

    return item.get("sellPrice"), item.get("buybackPrice")


def fetch_gold_price() -> dict:
    """Ambil harga emas Antam + hitung change dari kemarin"""
    result = {
        "source": None,
        "fetched_at": datetime.now().isoformat(),
        "antam_per_gram": None,
        "buyback_per_gram": None,
        "prev_price": None,
        "change": None,
        "change_pct": None,
        "status": "error",
        "error": None
    }

    # Load harga kemarin dari file lokal
    history_path = Path.home() / "omni-invest/data/gold_history.json"
    prev_price = None
    history = []

    if history_path.exists():
        try:
            with open(history_path) as f:
                history = json.load(f)
            if history:
                prev_price = history[-1].get("price")
        except Exception:
            pass

    # Coba anekalogam dulu (ada buyback), fallback ke logammulia (sumber asli).
    sources = [
        ("anekalogam", _pick_1gr_antam),
        ("logammulia", _pick_1gr),
    ]
    sell_price = None
    buyback_price = None
    last_error = None

    for source_name, picker in sources:
        try:
            log.info(f"Fetching harga emas dari logam-mulia-api ({source_name})...")
            sell_price, buyback_price = _fetch_from_source(source_name, picker)
            result["source"] = source_name
            break
        except Exception as e:
            last_error = e
            log.warning(f"⚠️ Sumber {source_name} gagal: {e}")

    try:
        if sell_price:
            result["antam_per_gram"] = sell_price
            result["buyback_per_gram"] = buyback_price
            current = sell_price
            result["status"] = "success"

            # Hitung change dari harga kemarin
            if prev_price and prev_price != current:
                change = current - prev_price
                change_pct = round((change / prev_price) * 100, 2)
                result["prev_price"] = prev_price
                result["change"] = change
                result["change_pct"] = change_pct
            else:
                result["prev_price"] = prev_price or current
                result["change"] = 0
                result["change_pct"] = 0.0

            # Simpan ke history (max 30 hari)
            today = datetime.now().strftime("%Y-%m-%d")
            # Hindari duplikat hari yang sama
            history = [h for h in history if h.get("date") != today]
            history.append({
                "date": today,
                "price": current
            })
            # Keep max 30 data points
            history = history[-30:]

            history_path.parent.mkdir(parents=True, exist_ok=True)
            with open(history_path, "w") as f:
                json.dump(history, f, indent=2)

            log.info(f"✅ Emas ({result['source']}): Rp{current:,}/gram | change: {result['change_pct']}%")
        else:
            raise last_error or ValueError("Semua sumber harga emas gagal")

    except Exception as e:
        result["source"] = "fallback"
        result["error"] = str(e)
        result["antam_per_gram"] = 1089000
        result["change_pct"] = 0.0
        result["status"] = "fallback"
        log.error(f"❌ Error: {e}")

    return result


if __name__ == "__main__":
    data = fetch_gold_price()
    print(json.dumps(data, indent=2, ensure_ascii=False))
