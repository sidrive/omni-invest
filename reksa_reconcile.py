"""
reksa_reconcile.py — Rekonsiliasi posisi reksa dana DB vs Bibit (Tahap 1 opsi-D)
================================================================================
Konsep: user buka app Bibit, ketik unit + (NAB rata-rata ATAU total modal)
per produk di UI "Sinkron Bibit" → backend bandingkan dengan portfolio.json
(source of truth), tandai delta, dan (mode apply) perbaiki sekali jalan.

Dipakai oleh serve_setup.py → POST /api/reksa-reconcile  (mode preview/apply).
Pure functions — mudah diuji tanpa Flask/Firestore.

Field input per item:
  id          : kode internal (wajib, harus ada di portfolio.reksadana)
  qty_unit    : jumlah unit menurut Bibit (wajib, >= 0)
  avg_buy_nab : rata-rata NAB pembelian menurut Bibit (opsional)
  total_modal : alternatif avg_buy_nab — modal total, avg = modal/qty (opsional)
"""
import json
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

# Toleransi "berubah": di bawah ini dianggap sama (hindari delta kosmetik float)
QTY_TOL = 1e-6
AVG_TOL = 1e-4


def _market_reksa_map() -> dict:
    """NAB live per kode internal dari market_latest.json (kalau ada)."""
    data_dir = Path(os.getenv(
        "DATA_DIR",
        Path(__file__).resolve().parent / "data",
    )).expanduser()
    try:
        with open(data_dir / "market_latest.json") as f:
            m = json.load(f)
        return m.get("reksadana", {}).get("reksa_dana", {}) or {}
    except Exception as e:
        logger.warning(f"[reconcile] market_latest.json tidak terbaca: {e}")
        return {}


def compute_reconcile(portfolio: dict, items: list) -> dict:
    """
    Bandingkan DB vs input Bibit. Return:
      {
        items:      [ { id, nama, db:{qty,avg,modal,nilai_live,nab_live},
                        bibit:{qty,avg,modal}, delta:{qty,avg,modal,nilai_live},
                        changed, warnings:[...] } ],
        updates:    { ID: {qty_unit, avg_buy_nab} },   # siap diterapkan
        missing_in_db: [id...],
        invalid:    [ {id, reason} ],
        summary:    { sent, changed, unchanged, missing, invalid },
      }
    Tidak mengubah portfolio — apply dilakukan pemanggil.
    """
    reksa_list = portfolio.get("reksadana", []) or []
    by_id = {r.get("id", "").upper().strip(): r for r in reksa_list}
    market = _market_reksa_map()

    results, updates, missing, invalid = [], {}, [], []

    for it in items:
        kid = str(it.get("id") or "").upper().strip()
        if not kid:
            invalid.append({"id": "", "reason": "id kosong"})
            continue

        asset = by_id.get(kid)
        if asset is None:
            missing.append(kid)
            continue

        # ── Validasi qty ──
        try:
            qty = float(it.get("qty_unit"))
        except (TypeError, ValueError):
            invalid.append({"id": kid, "reason": "qty_unit tidak valid"})
            continue
        if qty < 0:
            invalid.append({"id": kid, "reason": "qty_unit negatif"})
            continue

        # ── Validasi avg (langsung, atau dari total_modal) ──
        warnings = []
        avg = it.get("avg_buy_nab")
        if avg is not None and str(avg).strip() != "":
            try:
                avg = round(float(avg), 4)
                if avg <= 0:
                    invalid.append({"id": kid, "reason": "avg_buy_nab <= 0"})
                    continue
            except (TypeError, ValueError):
                invalid.append({"id": kid, "reason": "avg_buy_nab tidak valid"})
                continue
        else:
            avg = None
            modal_in = it.get("total_modal")
            if modal_in is not None and str(modal_in).strip() != "":
                try:
                    modal_in = float(modal_in)
                except (TypeError, ValueError):
                    invalid.append({"id": kid, "reason": "total_modal tidak valid"})
                    continue
                if modal_in <= 0:
                    invalid.append({"id": kid, "reason": "total_modal <= 0"})
                    continue
                if qty == 0:
                    invalid.append({"id": kid,
                                    "reason": "total_modal diisi tapi qty 0 — avg tidak bisa dihitung"})
                    continue
                avg = round(modal_in / qty, 4)
                warnings.append("avg dihitung dari total_modal ÷ qty")
            else:
                warnings.append("avg tidak diverifikasi (Bibit tidak memberi NAB rata-rata/modal)")

        # ── Nilai DB & Bibit ──
        db_qty = float(asset.get("qty_unit") or 0)
        db_avg = float(asset.get("avg_buy_nab") or 0)
        db_modal = db_qty * db_avg

        nab_live = (market.get(kid) or {}).get("current_nab")
        db_nilai_live = round(db_qty * nab_live, 2) if nab_live else None

        bibit_modal = round(qty * (avg or db_avg), 2)

        qty_changed = abs(qty - db_qty) > QTY_TOL
        avg_changed = avg is not None and abs(avg - db_avg) > AVG_TOL
        changed = qty_changed or avg_changed

        results.append({
            "id": kid,
            "nama": asset.get("nama", kid),
            "db": {
                "qty_unit": db_qty, "avg_buy_nab": db_avg,
                "modal": round(db_modal, 2), "nilai_live": db_nilai_live,
            },
            "bibit": {
                "qty_unit": qty,
                "avg_buy_nab": avg,          # None kalau user tidak isi
                "modal": bibit_modal,
            },
            "delta": {
                "qty_unit": round(qty - db_qty, 6),
                "avg_buy_nab": round(avg - db_avg, 4) if avg is not None else None,
                "modal": round(bibit_modal - db_modal, 2),
                "nilai_live": (round(qty * nab_live, 2) - db_nilai_live)
                              if (nab_live and db_nilai_live is not None) else None,
            },
            "changed": changed,
            "warnings": warnings,
        })

        if changed:
            updates[kid] = {
                "qty_unit": round(qty, 4),
                # avg: pakai nilai Bibit kalau ada; kalau tidak, pertahankan db_avg
                "avg_buy_nab": avg if avg is not None else round(db_avg, 4),
            }

    summary = {
        "sent": len(items),
        "changed": sum(1 for r in results if r["changed"]),
        "unchanged": sum(1 for r in results if not r["changed"]),
        "missing": len(missing),
        "invalid": len(invalid),
    }
    return {
        "items": results,
        "updates": updates,
        "missing_in_db": missing,
        "invalid": invalid,
        "summary": summary,
    }


def apply_updates(portfolio: dict, updates: dict) -> int:
    """Terapkan updates ke portfolio.reksadana (in-place). Return jumlah yang diubah."""
    changed = 0
    for r in portfolio.get("reksadana", []):
        kid = r.get("id", "").upper().strip()
        if kid in updates:
            u = updates[kid]
            r["qty_unit"] = u["qty_unit"]
            r["avg_buy_nab"] = u["avg_buy_nab"]
            changed += 1
    return changed
