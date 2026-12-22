"""
PORTFOLIO HISTORY — Snapshot harian nilai portofolio
Untuk endpoint GET /api/portfolio-history (kontrak: docs/handoff/kiosk-data-api.md
di repo omni-invest-dashboard).

Aturan (dari handoff):
- Setiap kali pipeline selesai sukses → upsert SATU snapshot per tanggal (WIB).
  Run terakhir di hari itu yang menang.
- Angka diambil dari report yang sama dengan /api/report (summary.* + per kelas)
  supaya konsisten.
- Tanggal tanpa snapshot tidak diisi buatan; endpoint hanya memotong max `days`.
- Retensi maks 365 hari (file di-prune saat menulis).
"""
import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger("history")

WIB = ZoneInfo("Asia/Jakarta")
MAX_DAYS = 365  # retensi & batas atas query

# Data dir: konsisten dengan engine.py (DATA_DIR env), fallback ke <project>/data
DATA_DIR = Path(
    os.getenv("DATA_DIR", Path(__file__).resolve().parent.parent / "data")
).expanduser()
HISTORY_PATH = DATA_DIR / "portfolio_history.json"


def _today_wib() -> str:
    """Tanggal hari ini di WIB, format YYYY-MM-DD."""
    return datetime.now(WIB).strftime("%Y-%m-%d")


def build_snapshot(report: dict) -> dict | None:
    """Bentuk snapshot dari analyst report (bentuk sama dengan /api/report).

    Return None jika report tidak punya summary yang valid — snapshot tidak
    pernah ditulis setengah jadi.
    """
    summary = report.get("summary") or {}
    total_nilai = summary.get("total_nilai")
    total_modal = summary.get("total_modal")
    if total_nilai is None or total_modal is None:
        log.warning("⚠️ Report tanpa summary.total_nilai/total_modal — snapshot dilewati")
        return None

    def kelas(section: str) -> dict:
        data = report.get(section) or {}
        return {
            "nilai": data.get("total_nilai", 0),
            "pl_pct": data.get("total_pl_pct", 0),
        }

    return {
        "date": _today_wib(),
        "total_nilai": total_nilai,
        "total_modal": total_modal,
        "total_pl": summary.get("total_pl", round(total_nilai - total_modal)),
        "total_pl_pct": summary.get("total_pl_pct", 0),
        "per_kelas": {
            "emas": kelas("emas"),
            "saham": kelas("saham"),
            "reksa": kelas("reksadana"),  # report pakai key "reksadana", kontrak UI pakai "reksa"
            "valas": kelas("valas"),
        },
    }


def _load_file() -> list:
    try:
        if HISTORY_PATH.exists():
            with open(HISTORY_PATH) as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
            log.warning(f"⚠️ {HISTORY_PATH.name} bukan list — dianggap kosong")
    except Exception as e:
        log.warning(f"⚠️ Gagal baca {HISTORY_PATH.name}: {e}")
    return []


def _atomic_write(snapshots: list):
    """Tulis atomik: tulis ke file temp lalu os.replace — hindari file korup
    kalau proses mati di tengah menulis."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=DATA_DIR, prefix=".history-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(snapshots, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, HISTORY_PATH)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def save_daily_snapshot(report: dict) -> dict | None:
    """Upsert snapshot hari ini (WIB) dari analyst report. Run terakhir di
    hari itu yang menang. Best-effort: error tidak pernah menggagalkan pipeline.

    Return snapshot yang ditulis, atau None jika dilewati/gagal.
    """
    try:
        snap = build_snapshot(report)
        if snap is None:
            return None

        snapshots = _load_file()
        existing = {s.get("date"): s for s in snapshots if isinstance(s, dict)}
        existing[snap["date"]] = snap  # upsert — overwrite tanggal yang sama

        merged = sorted(existing.values(), key=lambda s: s.get("date", ""))
        if len(merged) > MAX_DAYS:
            merged = merged[-MAX_DAYS:]

        _atomic_write(merged)
        log.info(f"💾 Snapshot portofolio '{snap['date']}' tersimpan "
                 f"({len(merged)} hari tersimpan)")
        return snap
    except Exception as e:
        log.error(f"❌ Gagal simpan snapshot portofolio: {e}")
        return None


def load_history(days: int = 30) -> list:
    """Ambil histori snapshot, urut tanggal naik, maks `days` terakhir.
    Tanggal tanpa snapshot tidak diisi buatan."""
    snapshots = [s for s in _load_file() if isinstance(s, dict) and s.get("date")]
    snapshots.sort(key=lambda s: s["date"])
    return snapshots[-days:]
