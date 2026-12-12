from datetime import date
from functools import lru_cache
import json
from pathlib import Path
import re

from core.config import BASE_DIR, CKD_PERSIST_DAYS, CONTINUING_RX_DAYS
from core.patient_context import format_roc_date, parse_roc_date

LIPID_PATTERNS = {
    "LDL-C": re.compile(r"^(?:LDL-?Cholesterol|LDL-?C|LDL)$|低密度脂蛋白", re.I),
    "HDL-C": re.compile(r"^(?:HDL-?Cholesterol|HDL-?C|HDL)$|高密度脂蛋白", re.I),
    "TC": re.compile(r"^(?:Cholesterol|T-?CHO|Total\s*Cholesterol|TC)$|總膽固醇", re.I),
    "TG": re.compile(r"^(?:Triglyceride|TG)$|三酸甘油", re.I),
}
LIPID_EXCLUDE_RE = re.compile(r"RATIO|比值|比率|NON.?HDL|非高密度|/|VLDL|超低密度", re.I)
NUM_VAL_RE = re.compile(r"^[<>＝=]?\s*(\d+(?:\.\d+)?|\.\d+)$")

LIPID_DRUG_RE = re.compile(
    r"ATORVA|ROSUVA|PITAVA|SIMVA|PRAVA|FLUVASTATIN|LOVAST|EZETIM|EZETROL|"
    r"FENOFIB|GEMFIB|LIPITOR|CRESTOR|LIVALO|VYTORIN|ATOZET|CADUET|LIPANTHYL|"
    r"TRICOR|FENOLIP|ATOTY|ATORIN|MECHOL|MAXATIN|MEVALOTIN|LESLIPID|DELIPIC|"
    r"LOZUTIN|SIMVAHEXAL|ROSULATOR|ANXOLIGHTOR|SIMA\+EZETIMIBE|QUESTRAN|"
    r"GEMNPID|GEMD|NILPID|SIVASIN|降脂|血脂",
    re.I,
)
LIPID_DRUG_EXCLUDE_RE = re.compile(r"NYSTATIN|MYCOSTATIN|FLUVACGEN", re.I)

DM_DRUG_RE = re.compile(
    r"METFORMIN|GLUCOPHAGE|ANTIGLUCO|GLUCOFIT|GLUCOMINE|GLUPIN|LIFORMIN|"
    r"BENTOMIN|VOLV|GLIMEPI|AMARYL|GLIPIRIDE|GLIMET|GLICLAZ|DIAMICRON|"
    r"GLICLAX|DIAMIN|GLIPIZ|GLIBEN|SITAGLIP|JANUVIA|JANUMET|LINAGLIP|"
    r"TRAJENTA|VILDAGLIP|GALVUS|SAXAGLIP|ONGLYZA|ALOGLIP|EMPAGLIF|"
    r"JARDIANCE|DAPAGLIF|FORXIGA|XIGDUO|CANAGLIF|PIOGLIT|ACTOS|PIOTAS|"
    r"DIABECON|ACARBOSE|GLUCOBAY|CARLIPIN|REPAGLIN|NOVONORM|REGLINIDE|"
    r"INSULIN|LANTUS|TOUJEO|TRESIBA|NOVORAPID|HUMALOG|LEVEMIR|OZEMPIC|"
    r"RYBELSUS|TRULICITY|VICTOZA|MOUNJARO|SEMAGLUT|DULAGLUT|LIRAGLUT|"
    r"TIRZEPAT|GLIX|KLUDONE|DAIL|LIAL",
    re.I,
)
DM_DRUG_EXCLUDE_RE = re.compile(r"WANSE|旺血|糖衣錠", re.I)
GLP1_RE = re.compile(
    r"OZEMPIC|RYBELSUS|TRULICITY|VICTOZA|MOUNJARO|SEMAGLUT|DULAGLUT|LIRAGLUT|TIRZEPAT",
    re.I,
)

HBA1C_RE = re.compile(r"^(?:HbA1c|A1c)$", re.I)
EGFR_RE = re.compile(r"^eGFR(?:\(CKD-EPI\))?$", re.I)
UACR_RE = re.compile(r"^Microalbumin/creatinine\(U\)$", re.I)
FIBRATE_RE = re.compile(r"FENOFIB|GEMFIB|LIPANTHYL|TRICOR|FENOLIP|GEMNPID|GEMD|NILPID|GEMBIT", re.I)
EZETIMIBE_RE = re.compile(r"EZETIM|EZETROL", re.I)
COMBO_EZE_RE = re.compile(r"VYTORIN|ATOZET|ROSUZET|SIMA\+EZETIMIBE|AGITIN|SACURE|EZTA-SM|ZOLITON|CRETROL", re.I)


@lru_cache(maxsize=1)
def load_nhi_drug_tables() -> dict[str, set[str]]:
    cfg_path = BASE_DIR / "config" / "nhi_261_drug_tables.json"
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    return {
        "table2_statin": {c.strip().upper() for c in data.get("table2_statin_dno", [])},
        "ezetimibe_3m": {c.strip().upper() for c in data.get("ezetimibe_3m_dno", [])},
        "combo_3m": {c.strip().upper() for c in data.get("combo_3m_dno", [])},
    }


def classify_lipid_track(drug_info: dict) -> dict[str, str]:
    """Classify a clinic lipid drug into NHI 2.6.1/2.6.2/2.6.3 track by official DNO & DATC."""
    tables = load_nhi_drug_tables()
    dno = (drug_info.get("dno") or "").strip().upper()
    datc = (drug_info.get("datc") or "").strip().upper()
    text = f"{drug_info.get('kdrug', '')} {drug_info.get('desc1', '')} {drug_info.get('desc2', '')}"

    if dno and dno in tables["table2_statin"]:
        return {"track": "table2", "track_label": "表二・特定品項", "dno": dno}

    if datc.startswith("C10AB") or (FIBRATE_RE.search(text) and "PRAVA" not in text.upper()):
        return {"track": "tg", "track_label": "TG 給付表 (Fibrate)", "dno": dno}

    if datc.startswith("C10BA") or COMBO_EZE_RE.search(text):
        if dno and dno in tables["combo_3m"]:
            return {"track": "combo_3m", "track_label": "2.6.3 複方 (需3個月)", "dno": dno}
        return {"track": "combo_6w", "track_label": "2.6.3 複方 (6-8週)", "dno": dno}

    if datc == "C10AX09" or (EZETIMIBE_RE.search(text) and not COMBO_EZE_RE.search(text)):
        if dno and dno in tables["ezetimibe_3m"]:
            return {"track": "ezetimibe_3m", "track_label": "2.6.2 Ezetimibe (需3個月)", "dno": dno}
        return {"track": "ezetimibe_6w", "track_label": "2.6.2 Ezetimibe (6-8週)", "dno": dno}

    if dno:
        return {"track": "table1", "track_label": "表一・新制", "dno": dno}
    return {"track": "unknown", "track_label": "無健保碼", "dno": ""}


def classify_drug(drug_info: dict) -> str | None:
    """Classify a CO09D drug entry into 'lipid', 'dm', or None."""
    dno = (drug_info.get("dno") or "").strip().upper()
    if dno.endswith("C"):
        return None
    datc = (drug_info.get("datc") or "").strip().upper()
    text = f"{drug_info.get('kdrug', '')} {drug_info.get('desc1', '')} {drug_info.get('desc2', '')}"

    if not LIPID_DRUG_EXCLUDE_RE.search(text):
        if datc.startswith("C10") or LIPID_DRUG_RE.search(text):
            return "lipid"

    if not DM_DRUG_EXCLUDE_RE.search(text):
        if GLP1_RE.search(text) and not dno:
            return None
        if datc.startswith("A10") or DM_DRUG_RE.search(text):
            return "dm"

    return None


def _to_num(val: str) -> float | None:
    m = NUM_VAL_RE.fullmatch((val or "").strip())
    if not m:
        return None
    v = float(m.group(1))
    return int(v) if v.is_integer() else round(v, 2)


def _extract_lipids_and_extra(labs: list[dict]) -> tuple[list[dict], dict]:
    by_date: dict[str, dict] = {}
    hba1c_list = []
    egfr_list = []
    uacr_list = []

    for row in labs:
        dt_roc = (row.get("HDATE") or "").strip()
        dt_obj = parse_roc_date(dt_roc)
        if dt_obj is None:
            continue
        desc = (row.get("HDSCP") or "").strip()
        val_num = _to_num(row.get("HVAL", ""))
        if val_num is None:
            continue

        if HBA1C_RE.match(desc):
            hba1c_list.append((dt_obj, dt_roc, float(val_num)))
        elif EGFR_RE.match(desc):
            egfr_list.append((dt_obj, dt_roc, float(val_num)))
        elif UACR_RE.match(desc):
            uacr_list.append((dt_obj, dt_roc, float(val_num)))

        if LIPID_EXCLUDE_RE.search(desc):
            continue
        for key, pat in LIPID_PATTERNS.items():
            if pat.search(desc):
                slot = by_date.setdefault(dt_roc, {"dt_obj": dt_obj})
                slot[key] = val_num
                break

    lipid_series = []
    for dt_roc in sorted(by_date.keys(), key=lambda d: by_date[d]["dt_obj"], reverse=True):
        entry = by_date[dt_roc]
        tc = entry.get("TC")
        tg = entry.get("TG")
        hdl = entry.get("HDL-C")
        ldl = entry.get("LDL-C")
        non_hdl = round(tc - hdl, 1) if (tc is not None and hdl is not None) else None
        ratio = round(tc / hdl, 2) if (tc is not None and hdl is not None and hdl > 0) else None
        lipid_series.append({
            "roc": dt_roc,
            "display_date": format_roc_date(dt_roc),
            "ad_date": entry["dt_obj"].isoformat(),
            "tc": tc,
            "tg": tg,
            "hdl": hdl,
            "ldl": ldl,
            "non_hdl": non_hdl,
            "ratio_tc_hdl": ratio,
            "is_pre_rx": False,
        })

    hba1c_list.sort(key=lambda x: x[0], reverse=True)
    egfr_list.sort(key=lambda x: x[0], reverse=True)
    uacr_list.sort(key=lambda x: x[0], reverse=True)

    extra = {
        "hba1c_all": hba1c_list,
        "egfr_all": egfr_list,
        "uacr_all": uacr_list,
        "latest_hba1c": {"value": hba1c_list[0][2], "date": format_roc_date(hba1c_list[0][1])} if hba1c_list else None,
        "latest_egfr": {"value": egfr_list[0][2], "date": format_roc_date(egfr_list[0][1])} if egfr_list else None,
        "latest_uacr": {"value": uacr_list[0][2], "date": format_roc_date(uacr_list[0][1])} if uacr_list else None,
    }
    return lipid_series, extra


def _extract_rx(rx_rows: list[dict], drugs_master: dict[str, dict], today: date) -> dict:
    lipid_rx = []
    dm_rx = []

    for row in rx_rows:
        kd = (row.get("KDRUG") or "").strip()
        if not kd:
            continue
        info = drugs_master.get(kd)
        if not info:
            continue
        kind = classify_drug(info)
        if not kind:
            continue
        dt_roc = (row.get("PDATE") or "").strip()
        dt_obj = parse_roc_date(dt_roc)
        if dt_obj is None:
            continue
        item = {
            "dt_obj": dt_obj,
            "roc": dt_roc,
            "display_date": format_roc_date(dt_roc),
            "kdrug": kd,
            "name": info["display_name"],
            "pday": row.get("PDAY", ""),
        }
        if kind == "lipid":
            item.update(classify_lipid_track(info))
            lipid_rx.append(item)
        elif kind == "dm":
            dm_rx.append(item)

    lipid_rx.sort(key=lambda x: x["dt_obj"], reverse=True)
    dm_rx.sort(key=lambda x: x["dt_obj"], reverse=True)

    if not lipid_rx:
        lipid_summary = {
            "status": "naive",
            "status_label": "未曾在本院用藥",
            "last_drug": None,
            "last_dno": None,
            "last_date": None,
            "last_roc": None,
            "last_track": None,
            "last_track_label": None,
            "statin_drug": None,
            "statin_dno": None,
            "statin_date": None,
            "statin_track": None,
            "statin_track_label": None,
            "first_roc": None,
            "first_dt": None,
            "days_since_last": None,
        }
    else:
        latest = lipid_rx[0]
        earliest = lipid_rx[-1]
        days = (today - latest["dt_obj"]).days
        is_cont = days <= CONTINUING_RX_DAYS

        # Prefer the most recent cholesterol-lowering agent (non-TG) for statin Table 1/2 badge
        chol_rx = [
            x for x in lipid_rx
            if x.get("track") not in ("tg", "unknown") and (today - x["dt_obj"]).days <= CONTINUING_RX_DAYS
        ]
        if not chol_rx:
            chol_rx = [x for x in lipid_rx if x.get("track") != "tg"]
        statin_ref = chol_rx[0] if chol_rx else latest

        lipid_summary = {
            "status": "continuing" if is_cont else "prior",
            "status_label": "續用中" if is_cont else "曾用藥",
            "last_drug": latest["name"],
            "last_dno": latest["dno"],
            "last_date": latest["display_date"],
            "last_roc": latest["roc"],
            "last_track": latest["track"],
            "last_track_label": latest["track_label"],
            "statin_drug": statin_ref["name"],
            "statin_dno": statin_ref["dno"],
            "statin_date": statin_ref["display_date"],
            "statin_track": statin_ref["track"],
            "statin_track_label": statin_ref["track_label"],
            "first_roc": earliest["roc"],
            "first_dt": earliest["dt_obj"],
            "days_since_last": days,
        }

    return {"lipid": lipid_summary, "dm_latest": dm_rx[0] if dm_rx else None}


def _match_icd_category(code: str) -> list[str]:
    cats = []
    if code.startswith(("I10", "I11", "I12", "I13", "I15")):
        cats.append("htn")
    if code.startswith(("E08", "E09", "E10", "E11", "E13", "250")):
        cats.append("dm_icd")
    if code.startswith("N18"):
        cats.append("ckd_icd")
    if code.startswith(("N186", "Z992")):
        cats.append("dialysis")
    if code.startswith(("I20", "I24", "I25")):
        cats.append("cad")
    if code.startswith(("I21", "I22")):
        cats.append("acs")
    if code.startswith(("I63", "I66", "I693", "G45")):
        cats.append("cvd")
    if code.startswith("I652"):
        cats.append("carotid")
    if code.startswith(("I702", "I739")):
        cats.append("pad")
    return cats


def _extract_diagnoses(dx_m: list[dict], dx_e: list[dict], today: date) -> dict:
    hits: dict[str, dict] = {}
    acs_dates: list[date] = []

    def record(code_raw: str, dt_roc: str):
        code = re.sub(r"[.\s]", "", (code_raw or "").upper())
        if not code:
            return
        dt_obj = parse_roc_date(dt_roc)
        if dt_obj is None:
            return
        for cat in _match_icd_category(code):
            if cat == "acs":
                acs_dates.append(dt_obj)
            prev = hits.get(cat)
            if prev is None or dt_obj > prev["dt_obj"]:
                hits[cat] = {
                    "code": code,
                    "dt_obj": dt_obj,
                    "display_date": format_roc_date(dt_roc),
                }

    for row in dx_m:
        dt_roc = (row.get("IDATE") or "").strip()
        for col in ("LACD01", "LACD02", "LACD03", "LACD04", "LACD05"):
            val = row.get(col, "")
            if val:
                record(val, dt_roc)

    for row in dx_e:
        dt_roc = (row.get("EDATE") or "").strip()
        ext = row.get("LACD_EXT", "")
        if ext:
            for token in re.split(r"[,;\s/|]+", ext):
                if token:
                    record(token, dt_roc)

    mi_1y = None
    if acs_dates:
        latest_acs = max(acs_dates)
        if (today - latest_acs).days <= 365:
            mi_1y = hits["acs"]

    hits["mi_1y_hit"] = mi_1y
    return hits


def _evaluate_ckd(dx_hits: dict, extra: dict) -> tuple[bool, list[str], str | None, bool]:
    evidence = []
    if "ckd_icd" in dx_hits:
        h = dx_hits["ckd_icd"]
        evidence.append(f"診斷 {h['code']} ({h['display_date']})")

    abn_egfr = [(dt, roc, val) for dt, roc, val in extra["egfr_all"] if val < 60.0]
    abn_uacr = [(dt, roc, val) for dt, roc, val in extra["uacr_all"] if val >= 30.0]
    abn_all = sorted(abn_egfr + abn_uacr, key=lambda x: x[0])

    lab_persistent = False
    ckd_hint = None
    if len(abn_all) >= 2:
        span_days = (abn_all[-1][0] - abn_all[0][0]).days
        if span_days >= CKD_PERSIST_DAYS:
            lab_persistent = True
            if abn_egfr:
                latest_e = abn_egfr[0]
                evidence.append(f"eGFR {latest_e[2]:g} ({format_roc_date(latest_e[1])}, 持續≥3月)")
            elif abn_uacr:
                latest_u = abn_uacr[0]
                evidence.append(f"UACR {latest_u[2]:g} ({format_roc_date(latest_u[1])}, 持續≥3月)")
        else:
            latest_a = abn_all[-1]
            ckd_hint = f"曾有異常腎功/蛋白尿 ({format_roc_date(latest_a[1])})，跨距未滿3個月請確認"
    elif len(abn_all) == 1 and "ckd_icd" not in dx_hits:
        dt, roc, val = abn_all[0]
        kind = "eGFR" if abn_egfr else "UACR"
        ckd_hint = f"單次 {kind} {val:g} ({format_roc_date(roc)})，尚未滿兩次間隔≥3個月"

    dialysis_warning = "dialysis" in dx_hits
    checked = ("ckd_icd" in dx_hits) or lab_persistent
    return checked, evidence, ckd_hint, dialysis_warning


class LipidNhi261Module:
    module_id = "lipid_nhi_261"
    title = "降血脂 2.6.1"

    def evaluate(self, ctx: dict) -> dict:
        today: date = ctx["today"]
        lipid_series, extra = _extract_lipids_and_extra(ctx["labs"])
        rx_info = _extract_rx(ctx["rx"], ctx["drugs_master"], today)
        dx_hits = _extract_diagnoses(ctx["dx_m"], ctx["dx_e"], today)

        first_rx_dt = rx_info["lipid"].get("first_dt")
        if first_rx_dt:
            for item in lipid_series:
                dt_obj = parse_roc_date(item["roc"])
                if dt_obj and dt_obj < first_rx_dt:
                    item["is_pre_rx"] = True

        # 3-source DM evaluation
        dm_evidence = []
        if "dm_icd" in dx_hits:
            h = dx_hits["dm_icd"]
            dm_evidence.append(f"診斷 {h['code']} ({h['display_date']})")
        abn_a1c = [(dt, roc, val) for dt, roc, val in extra["hba1c_all"] if val >= 6.5]
        if abn_a1c:
            _, roc, val = abn_a1c[0]
            dm_evidence.append(f"HbA1c {val:g}% ({format_roc_date(roc)})")
        if rx_info["dm_latest"]:
            dm_rx = rx_info["dm_latest"]
            dm_evidence.append(f"處方 {dm_rx['name'][:14]} ({dm_rx['display_date']})")

        ckd_checked, ckd_evidence, ckd_hint, dialysis_warning = _evaluate_ckd(dx_hits, extra)

        auto_risks = {
            "dm": {"checked": bool(dm_evidence), "evidence": dm_evidence},
            "ckd": {"checked": ckd_checked, "evidence": ckd_evidence},
            "htn": {
                "checked": "htn" in dx_hits,
                "evidence": [f"診斷 {dx_hits['htn']['code']} ({dx_hits['htn']['display_date']})"] if "htn" in dx_hits else [],
            },
            "cad": {
                "checked": "cad" in dx_hits,
                "evidence": [f"診斷 {dx_hits['cad']['code']} ({dx_hits['cad']['display_date']})"] if "cad" in dx_hits else [],
            },
            "acs": {
                "checked": "acs" in dx_hits,
                "evidence": [f"診斷 {dx_hits['acs']['code']} ({dx_hits['acs']['display_date']})"] if "acs" in dx_hits else [],
            },
            "mi_1y": {
                "checked": dx_hits.get("mi_1y_hit") is not None,
                "evidence": [f"近期MI {dx_hits['mi_1y_hit']['code']} ({dx_hits['mi_1y_hit']['display_date']})"]
                if dx_hits.get("mi_1y_hit")
                else [],
            },
            "cvd": {
                "checked": "cvd" in dx_hits,
                "evidence": [f"診斷 {dx_hits['cvd']['code']} ({dx_hits['cvd']['display_date']})"] if "cvd" in dx_hits else [],
            },
            "carotid": {
                "checked": "carotid" in dx_hits,
                "evidence": [f"診斷 {dx_hits['carotid']['code']} ({dx_hits['carotid']['display_date']})"] if "carotid" in dx_hits else [],
            },
            "pad": {
                "checked": "pad" in dx_hits,
                "evidence": [f"診斷 {dx_hits['pad']['code']} ({dx_hits['pad']['display_date']})"] if "pad" in dx_hits else [],
            },
        }

        rx_out = {k: v for k, v in rx_info["lipid"].items() if k != "first_dt"}
        return {
            "module_id": self.module_id,
            "title": self.title,
            "lipids": lipid_series,
            "rx_info": rx_out,
            "auto_risks": auto_risks,
            "extra_labs": {
                "latest_hba1c": extra["latest_hba1c"],
                "latest_egfr": extra["latest_egfr"],
                "latest_uacr": extra["latest_uacr"],
            },
            "ckd_hint": ckd_hint,
            "dialysis_warning": dialysis_warning,
        }
