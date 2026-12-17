from datetime import date
import re

from core.config import CONTINUING_RX_DAYS
from core.patient_context import format_roc_date, parse_roc_date

EGFR_RE = re.compile(r"^eGFR(?:\(CKD-EPI\))?$", re.I)
UACR_RE = re.compile(r"^Microalbumin/creatinine\(U\)$", re.I)
HBA1C_RE = re.compile(r"^(?:HbA1c|A1c)$", re.I)
NUM_VAL_RE = re.compile(r"^[<>＝=]?\s*(\d+(?:\.\d+)?|\.\d+)$")

SGLT2_RE = re.compile(
    r"FORXIGA|JARDIANCE|XIGDUO|JARDIAMET|GLYXAMBI|QTERN|EMPAGLIF|DAPAGLIF|CANAGLIF|ERTUGLIF",
    re.I,
)
METFORMIN_RE = re.compile(
    r"METFORMIN|GLUCOPHAGE|ANTIGLUCO|GLUCOFIT|GLUCOMINE|GLUPIN|LIFORMIN|"
    r"BENTOMIN|VOLV|JANUMET|XIGDUO|AMARYL\s*M|GLIMET|DIABECON|ACTOSMET|LIAL",
    re.I,
)
GLP1_RE = re.compile(
    r"OZEMPIC|RYBELSUS|TRULICITY|VICTOZA|MOUNJARO|SEMAGLUT|DULAGLUT|LIRAGLUT|TIRZEPAT",
    re.I,
)
ACEI_ARB_RE = re.compile(
    r"SARTAN|PRIL\b|COZAAR|DIOVAN|MICARDIS|APROVEL|OLMETEC|ATACAND|EDARBI|"
    r"EXFORGE|SEVIKAR|TWYNSTA|ENTRESTO|HYZAAR|ZOSA|PERIPIL|SLUXDIN|LANDUET|IRBETAN|MAXIPRIL",
    re.I,
)
BB_RE = re.compile(
    r"BISOPROLOL|CARVEDILOL|METOPROLOL|PROPRANOLOL|ATENOLOL|NEBIVOLOL|"
    r"CONCOR|DILATREND|CARLATREND|INDERAL|ATEOL|BETACOR|KENCO|UROSIN|BETALOC",
    re.I,
)


def _to_num(val: str) -> float | None:
    m = NUM_VAL_RE.fullmatch((val or "").strip())
    if not m:
        return None
    v = float(m.group(1))
    return int(v) if v.is_integer() else round(v, 2)


def _to_int(val: str) -> int:
    try:
        return int(float((val or "").strip()))
    except (ValueError, TypeError):
        return 0


def _oad_class(drug_info: dict) -> str | None:
    dno = (drug_info.get("dno") or "").strip().upper()
    if not dno or dno.endswith("C"):
        return None
    datc = (drug_info.get("datc") or "").strip().upper()
    txt = f"{drug_info.get('kdrug', '')} {drug_info.get('desc1', '')} {drug_info.get('desc2', '')}"
    if datc.startswith("A10BA02"):
        return "Metformin"
    if datc.startswith("A10BB"):
        return "SU"
    if datc.startswith("A10BF"):
        return "Acarbose"
    if datc.startswith("A10BG"):
        return "TZD"
    if datc.startswith("A10BH"):
        return "DPP4i"
    if datc.startswith("A10BK"):
        return "SGLT2i"
    if datc.startswith("A10BX"):
        return "Glinide"
    if datc.startswith("A10BD"):
        return "ComboOAD"
    if METFORMIN_RE.search(txt):
        return "Metformin"
    if SGLT2_RE.search(txt):
        return "SGLT2i"
    return None


def _extract_labs(labs: list[dict]) -> dict:
    egfr_list = []
    uacr_list = []
    hba1c_list = []

    for row in labs:
        dt_roc = (row.get("HDATE") or "").strip()
        dt_obj = parse_roc_date(dt_roc)
        if dt_obj is None:
            continue
        desc = (row.get("HDSCP") or "").strip()
        val_num = _to_num(row.get("HVAL", ""))
        if val_num is None:
            continue
        if EGFR_RE.match(desc):
            egfr_list.append((dt_obj, format_roc_date(dt_roc), float(val_num)))
        elif UACR_RE.match(desc):
            uacr_list.append((dt_obj, format_roc_date(dt_roc), float(val_num)))
        elif HBA1C_RE.match(desc):
            hba1c_list.append((dt_obj, format_roc_date(dt_roc), float(val_num)))

    egfr_list.sort(key=lambda x: x[0], reverse=True)
    uacr_list.sort(key=lambda x: x[0], reverse=True)
    hba1c_list.sort(key=lambda x: x[0], reverse=True)

    return {
        "egfr": egfr_list[0][2] if egfr_list else None,
        "egfr_date": egfr_list[0][1] if egfr_list else None,
        "egfr_history": [{"date": d, "value": v} for _, d, v in egfr_list[:5]],
        "uacr": uacr_list[0][2] if uacr_list else None,
        "uacr_date": uacr_list[0][1] if uacr_list else None,
        "uacr_history": [{"date": d, "value": v} for _, d, v in uacr_list[:5]],
        "hba1c": hba1c_list[0][2] if hba1c_list else None,
        "hba1c_date": hba1c_list[0][1] if hba1c_list else None,
    }


def _extract_rx(rx_rows: list[dict], drugs_master: dict[str, dict], today: date) -> dict:
    sglt2_rx = []
    metformin_rx = []
    nhi_glp1_rx = []
    self_pay_glp1_rx = []
    acei_arb_rx = []
    bb_rx = []
    recent_oad_classes = set()

    for row in rx_rows:
        kd = (row.get("KDRUG") or "").strip()
        if not kd:
            continue
        info = drugs_master.get(kd)
        if not info:
            continue
        dno = (info.get("dno") or "").strip().upper()
        if dno.endswith("C"):
            continue
        dt_roc = (row.get("PDATE") or "").strip()
        dt_obj = parse_roc_date(dt_roc)
        if dt_obj is None:
            continue

        datc = (info.get("datc") or "").strip().upper()
        txt = f"{kd} {info.get('desc1', '')} {info.get('desc2', '')}"
        days_ago = (today - dt_obj).days
        pday = _to_int(row.get("PDAY", ""))
        entry = {
            "dt_obj": dt_obj,
            "display_date": format_roc_date(dt_roc),
            "name": info["display_name"],
            "dno": dno,
            "pday": pday,
            "days_ago": days_ago,
        }

        if datc.startswith(("A10BK", "A10BD15", "A10BD16", "A10BD19", "A10BD20", "A10BD21", "A10BD23", "A10BD24", "A10BD25")) or SGLT2_RE.search(txt):
            sglt2_rx.append(entry)

        if datc.startswith("A10BA02") or METFORMIN_RE.search(txt):
            metformin_rx.append(entry)

        if datc.startswith("A10BJ") or GLP1_RE.search(txt):
            if dno:
                if days_ago <= 90:
                    nhi_glp1_rx.append(entry)
            elif days_ago <= 90:
                self_pay_glp1_rx.append(entry)

        if (datc.startswith(("C09A", "C09B", "C09C", "C09D")) or ACEI_ARB_RE.search(txt)) and days_ago <= 180:
            acei_arb_rx.append(entry)

        if (datc.startswith("C07") or BB_RE.search(txt)) and days_ago <= 180:
            bb_rx.append(entry)

        if days_ago <= 90:
            oad = _oad_class(info)
            if oad:
                if oad == "ComboOAD":
                    if METFORMIN_RE.search(txt):
                        recent_oad_classes.add("Metformin")
                    if SGLT2_RE.search(txt):
                        recent_oad_classes.add("SGLT2i")
                    if re.search(r"AMARYL|GLIMET", txt, re.I):
                        recent_oad_classes.add("SU")
                    if re.search(r"JANUMET|TRAJENTA|GALVUS|QTERN|GLYXAMBI", txt, re.I):
                        recent_oad_classes.add("DPP4i")
                    if re.search(r"DIABECON|ACTOSMET", txt, re.I):
                        recent_oad_classes.add("TZD")
                else:
                    recent_oad_classes.add(oad)

    for lst in (sglt2_rx, metformin_rx, nhi_glp1_rx, self_pay_glp1_rx, acei_arb_rx, bb_rx):
        lst.sort(key=lambda x: x["dt_obj"], reverse=True)

    if not sglt2_rx:
        sglt2_summary = {
            "status": "naive",
            "status_label": "未曾開立 SGLT2i",
            "last_drug": None,
            "last_date": None,
        }
    else:
        lat = sglt2_rx[0]
        is_cont = lat["days_ago"] <= CONTINUING_RX_DAYS
        sglt2_summary = {
            "status": "continuing" if is_cont else "prior",
            "status_label": "SGLT2i 續用中" if is_cont else "曾開立 SGLT2i",
            "last_drug": lat["name"],
            "last_date": lat["display_date"],
        }

    def _has_4w(rx_list: list[dict]) -> tuple[bool, list[str]]:
        if not rx_list:
            return False, []
        latest = rx_list[0]
        earliest = rx_list[-1]
        span_days = (today - earliest["dt_obj"]).days
        total_pdays = sum(max(0, x["pday"]) for x in rx_list)
        ok = span_days >= 28 or total_pdays >= 28
        ev = [f"{latest['name'][:14]} ({latest['display_date']})"] if ok else []
        return ok, ev

    acei_4w, acei_ev = _has_4w(acei_arb_rx)
    bb_4w, bb_ev = _has_4w(bb_rx)

    return {
        "sglt2_rx": sglt2_summary,
        "metformin": metformin_rx[0] if metformin_rx else None,
        "nhi_glp1": nhi_glp1_rx[0] if nhi_glp1_rx else None,
        "self_pay_glp1": self_pay_glp1_rx[0] if self_pay_glp1_rx else None,
        "acei_arb_4w": acei_4w,
        "acei_arb_ev": acei_ev,
        "acei_arb_latest": acei_arb_rx[0] if acei_arb_rx else None,
        "bb_4w": bb_4w,
        "bb_ev": bb_ev,
        "recent_oad_count": len(recent_oad_classes),
        "has_non_insulin_oad": bool(recent_oad_classes),
    }


def _extract_dx(dx_m: list[dict], dx_e: list[dict], today: date) -> dict:
    hits: dict[str, dict] = {}
    ckd_exclusions: dict[str, str] = {}

    def record(code_raw: str, dt_roc: str):
        code = re.sub(r"[.\s]", "", (code_raw or "").upper())
        if not code:
            return
        dt_obj = parse_roc_date(dt_roc)
        if dt_obj is None:
            return
        d_str = format_roc_date(dt_roc)
        days_ago = (today - dt_obj).days

        def put(cat: str):
            prev = hits.get(cat)
            if prev is None or dt_obj > prev["dt_obj"]:
                hits[cat] = {"code": code, "dt_obj": dt_obj, "display_date": d_str}

        if code.startswith(("E11", "250")):
            put("t2dm")
        if code.startswith("E10"):
            put("t1dm")
            ckd_exclusions["t1dm"] = f"第1型糖尿病 ({code} {d_str})"
        if code.startswith("I50"):
            put("hf")
        if code.startswith("N18"):
            put("ckd")
        if code.startswith(("Q612", "Q613")):
            ckd_exclusions["pkd"] = f"多囊腎 ({code} {d_str})"
        if code.startswith("M32"):
            ckd_exclusions["sle"] = f"紅斑性狼瘡 ({code} {d_str})"
        if code.startswith(("M313", "M317", "M301")):
            ckd_exclusions["anca"] = f"ANCA血管炎 ({code} {d_str})"
        if code.startswith("Z94"):
            ckd_exclusions["transplant"] = f"器官移植 ({code} {d_str})"
        if code.startswith(("I21", "I200", "I63", "G45")) and days_ago <= 84:
            ckd_exclusions["acute_cv_12w"] = f"12週內急性心血管/中風 ({code} {d_str})"

    for row in dx_m:
        dt_roc = (row.get("IDATE") or "").strip()
        for col in ("LABNO", "LACD01", "LACD02", "LACD03", "LACD04", "LACD05"):
            if row.get(col):
                record(row[col], dt_roc)

    for row in dx_e:
        dt_roc = (row.get("EDATE") or "").strip()
        ext = row.get("LACD_EXT", "")
        if ext:
            for token in re.split(r"[,;\s/|]+", ext):
                if token:
                    record(token, dt_roc)

    return {"hits": hits, "ckd_exclusions": list(ckd_exclusions.values())}


class Sglt2iNhiModule:
    module_id = "sglt2i_nhi"
    title = "SGLT2i 給付"

    def evaluate(self, ctx: dict) -> dict:
        today: date = ctx["today"]
        labs = _extract_labs(ctx["labs"])
        rx_info = _extract_rx(ctx["rx"], ctx["drugs_master"], today)
        dx_res = _extract_dx(ctx["dx_m"], ctx["dx_e"], today)
        dx_hits = dx_res["hits"]

        cur_3h = ctx.get("current_three_highs") or {}
        is_t1dm = "t1dm" in dx_hits
        dm_ev = []
        if "t2dm" in dx_hits:
            h = dx_hits["t2dm"]
            dm_ev.append(f"診斷 {h['code']} ({h['display_date']})")
        elif cur_3h.get("dm") and not is_t1dm:
            dm_ev.append("當次診斷 (看診中)")
        if not is_t1dm and labs["hba1c"] is not None and labs["hba1c"] >= 6.5:
            dm_ev.append(f"HbA1c {labs['hba1c']:g}% ({labs['hba1c_date']})")
        if not is_t1dm and rx_info["metformin"]:
            m = rx_info["metformin"]
            dm_ev.append(f"處方 {m['name'][:14]} ({m['display_date']})")

        has_dm = bool(dm_ev) and not is_t1dm

        met_ev = []
        if rx_info["metformin"]:
            m = rx_info["metformin"]
            met_ev.append(f"{m['name'][:16]} ({m['display_date']})")

        glp1_ev = []
        if rx_info["nhi_glp1"]:
            g = rx_info["nhi_glp1"]
            glp1_ev.append(f"健保 {g['name'][:14]} ({g['display_date']})")

        self_pay_glp1_note = None
        if rx_info["self_pay_glp1"]:
            sg = rx_info["self_pay_glp1"]
            self_pay_glp1_note = f"近90天有自費 GLP-1 ({sg['name'][:12]} {sg['display_date']})，不計入健保併用禁忌"

        has_hf_auto = ("hf" in dx_hits) and rx_info["acei_arb_4w"] and rx_info["bb_4w"]
        hf_ev = []
        hf_hint = None
        if "hf" in dx_hits:
            hf_ev.append(f"診斷 {dx_hits['hf']['code']} ({dx_hits['hf']['display_date']})")
            if not has_hf_auto:
                hf_hint = (
                    f"曾有心衰診斷 {dx_hits['hf']['code']} ({dx_hits['hf']['display_date']})，"
                    "請確認 LVEF ≤ 49%、NYHA II-IV 及 ACEI/ARB+BB 穩定 ≥ 4週"
                )
        if rx_info["bb_ev"]:
            hf_ev.extend(rx_info["bb_ev"])

        return {
            "module_id": self.module_id,
            "title": self.title,
            "labs": labs,
            "rx_info": {
                "sglt2_rx": rx_info["sglt2_rx"],
                "recent_oad_count": rx_info["recent_oad_count"],
                "self_pay_glp1_note": self_pay_glp1_note,
            },
            "auto_flags": {
                "hasDM": {"checked": has_dm, "evidence": dm_ev},
                "hasMetformin": {"checked": bool(met_ev), "evidence": met_ev},
                "hasGLP1": {"checked": bool(glp1_ev), "evidence": glp1_ev},
                "hasAceiArb4w": {"checked": rx_info["acei_arb_4w"], "evidence": rx_info["acei_arb_ev"]},
                "hasHF": {"checked": has_hf_auto, "evidence": hf_ev},
                "inCKDPlan": {"checked": False, "evidence": []},
            },
            "hf_hint": hf_hint,
            "exclusions": {
                "t1dm": is_t1dm,
                "ckd_exclusions": dx_res["ckd_exclusions"],
            },
        }
