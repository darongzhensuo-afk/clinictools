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
RESIN_RE = re.compile(r"QUESTRAN|CHOLESTYRAMINE|COLESEVELAM|COLESTIPOL", re.I)
EZETIMIBE_RE = re.compile(r"EZETIM|EZETROL", re.I)
COMBO_EZE_RE = re.compile(r"VYTORIN|ATOZET|ROSUZET|SIMA\+EZETIMIBE|AGITIN|SACURE|EZTA-SM|ZOLITON|CRETROL", re.I)


def _dno_family_keys(codes: set[str]) -> set[tuple[str, str]]:
    """Match NHI 10-char drug codes across legacy/renewed 2nd-char prefix (e.g. A049226100 <-> AC49226100)."""
    return {(c[0], c[2:]) for c in codes if len(c) == 10}


def _dno_in_table(dno: str, exact_set: set[str], family_set: set[tuple[str, str]]) -> bool:
    if not dno:
        return False
    if dno in exact_set:
        return True
    return len(dno) == 10 and (dno[0], dno[2:]) in family_set


@lru_cache(maxsize=1)
def load_nhi_drug_tables() -> dict[str, set]:
    cfg_path = BASE_DIR / "config" / "nhi_261_drug_tables.json"
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    t2 = {c.strip().upper() for c in data.get("table2_statin_dno", [])}
    eze_3m = {c.strip().upper() for c in data.get("ezetimibe_3m_dno", [])}
    cmb_3m = {c.strip().upper() for c in data.get("combo_3m_dno", [])}
    return {
        "table2_statin": t2,
        "table2_statin_fam": _dno_family_keys(t2),
        "ezetimibe_3m": eze_3m,
        "ezetimibe_3m_fam": _dno_family_keys(eze_3m),
        "combo_3m": cmb_3m,
        "combo_3m_fam": _dno_family_keys(cmb_3m),
    }


def classify_lipid_track(drug_info: dict) -> dict[str, str]:
    """Classify a clinic lipid drug into NHI 2.6.1/2.6.2/2.6.3 track by official DNO & DATC."""
    tables = load_nhi_drug_tables()
    dno = (drug_info.get("dno") or "").strip().upper()
    datc = (drug_info.get("datc") or "").strip().upper()
    text = f"{drug_info.get('kdrug', '')} {drug_info.get('desc1', '')} {drug_info.get('desc2', '')}"

    if _dno_in_table(dno, tables["table2_statin"], tables["table2_statin_fam"]):
        return {"track": "table2", "track_label": "表二・特定品項", "dno": dno}

    if datc.startswith("C10AB") or (FIBRATE_RE.search(text) and "PRAVA" not in text.upper()):
        return {"track": "tg", "track_label": "TG 給付表 (Fibrate)", "dno": dno}

    if datc.startswith("C10AC") or RESIN_RE.search(text):
        return {"track": "resin", "track_label": "膽酸結合樹脂 (2.6.1)", "dno": dno}

    if datc.startswith("C10BA") or COMBO_EZE_RE.search(text):
        if _dno_in_table(dno, tables["combo_3m"], tables["combo_3m_fam"]):
            return {"track": "combo_3m", "track_label": "2.6.3 複方 (需3個月)", "dno": dno}
        return {"track": "combo_6w", "track_label": "2.6.3 複方 (6-8週)", "dno": dno}

    if datc == "C10AX09" or (EZETIMIBE_RE.search(text) and not COMBO_EZE_RE.search(text)):
        if _dno_in_table(dno, tables["ezetimibe_3m"], tables["ezetimibe_3m_fam"]):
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


_KDRUG_CONF_TRANS = str.maketrans("OQIL|", "00111")

_SHORT_TRACK_MAP = {
    "table1": "表一",
    "table2": "表二",
    "resin": "樹脂",
    "ezetimibe_6w": "2.6.2",
    "ezetimibe_3m": "2.6.2(3m)",
    "combo_6w": "2.6.3",
    "combo_3m": "2.6.3(3m)",
}

_BRAND_PRIORITY_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"TULIP.*SDZ|妥寧\s*\(?\s*SDZ", re.I), "OTULI1"),
    (re.compile(r"TULIP|妥寧", re.I), "OTULI"),
    (re.compile(r"ATOTY.*10\s*MG|10\s*MG.*ATOTY", re.I), "OLIPI5"),
    (re.compile(r"ATOTY|亞妥悠", re.I), "OLIPI2"),
    (re.compile(r"ANXOLIGHTOR|善脂瑩", re.I), "OLIPI3"),
    (re.compile(r"ATORVA(?!STATIN)|立脂妥", re.I), "OLIPI4"),
    (re.compile(r"ATORIN|降脂妥", re.I), "OLIPI"),
    (re.compile(r"LIPITOR|立普妥", re.I), "OLIPI0"),
    (re.compile(r"LIVALO|力清之", re.I), "OLIVA"),
    (re.compile(r"ROSULATOR|利降脂|ROSUVASTATIN\s*\(?\s*CRESTOR\s*\)?", re.I), "OROSU"),
    (re.compile(r"ROSUVASTATIN|CRESTOR\s*10\s*MG|冠脂妥.*10\s*(?:MG|毫克)", re.I), "OROS0"),
    (re.compile(r"CRESTOR|冠脂妥", re.I), "OCRES"),
    (re.compile(r"CADUET|脂脈優", re.I), "OCADU0"),
    (re.compile(r"LESCOL|益脂可", re.I), "OLESC"),
    (re.compile(r"MEVALOTIN|美百樂鎮|PRAVASTATIN\s*原廠", re.I), "OPRAV2"),
    (re.compile(r"MAXATIN|抹脂|PRAVASTATIN\s*衛達", re.I), "OPRAV1"),
    (re.compile(r"MECHOL|勝脂|PRAVASTATIN\s*永信", re.I), "OPRAV"),
    (re.compile(r"LOZUTIN|路脂定", re.I), "OLOVA2"),
    (re.compile(r"DELIPIC|舒脂", re.I), "OLOVA1"),
    (re.compile(r"LESLIPID|特拿脂", re.I), "OLOVA"),
    (re.compile(r"LOVATIN", re.I), "D2LOV"),
    (re.compile(r"LOVASTA(?!/)", re.I), "DTLOV2"),
    (re.compile(r"LOVAST(?![A-Z])", re.I), "DTLOVA"),
    (re.compile(r"SIMPOTIN|血保定", re.I), "OZOCO2"),
    (re.compile(r"SIMVAHEXAL|喜克脂", re.I), "OZOCO1"),
    (re.compile(r"SIVASIN|律脂|ZOCOR\s*永信", re.I), "OZOCO"),
    (re.compile(r"EZETROL|怡妥", re.I), "OEZET"),
    (re.compile(r"SIMA\s*\+\s*EZETIMIBE|VYTORIN.*10\s*[/;]\s*20", re.I), "EZE0"),
    (re.compile(r"VYTORIN|維妥力", re.I), "OVYTO"),
    (re.compile(r"QUESTRAN", re.I), "DGQUES"),
]

_GENERIC_NAME_TOKENS = {
    "TABLET", "TABLETS", "COATED", "STATIN", "CALCIUM", "SODIUM",
    "LIPID", "CHOLESTEROL", "CAPSULE", "CAPSULES", "RELEASE",
}

_GENERIC_CJK_TOKENS = {
    "複方", "原廠", "學名", "膜衣錠", "膜衣", "糖衣錠", "糖衣", "腸溶錠", "腸溶",
    "持續性", "緩釋錠", "緩釋", "口溶錠", "口溶", "發泡錠", "咀嚼錠", "軟膠囊",
    "硬膠囊", "膠囊", "錠劑", "毫克", "公克", "公撮", "糖漿", "懸液", "粉劑",
    "顆粒", "外用", "內服", "自費", "健保", "公費", "專案", "管四", "管三",
    "永信", "衛達", "信東", "生達", "中化", "南光", "十全", "強生", "杏輝",
}

_UNSAVED_INDEX_CACHE: tuple | None = None


def _get_unsaved_lipid_index(
    drugs_master: dict[str, dict],
) -> tuple[dict[str, tuple[dict, dict]], dict[str, str], list[tuple[str, list[str], list[str]]]]:
    global _UNSAVED_INDEX_CACHE
    use_cache = len(drugs_master) >= 50
    if use_cache and _UNSAVED_INDEX_CACHE is not None:
        cached_ref, cached_len, cached_idx = _UNSAVED_INDEX_CACHE
        if cached_ref is drugs_master and cached_len == len(drugs_master):
            return cached_idx

    chol_by_kdrug: dict[str, tuple[dict, dict]] = {}
    confusable_map: dict[str, list[str]] = {}
    non_chol_conf: set[str] = set()
    non_chol_texts_cjk: list[str] = []
    non_chol_texts_eng: list[str] = []

    for kd, info in drugs_master.items():
        k_up = kd.strip().upper()
        is_chol = False
        if classify_drug(info) == "lipid":
            tr = classify_lipid_track(info)
            if tr["track"] not in ("tg", "unknown"):
                chol_by_kdrug[k_up] = (info, tr)
                norm_k = k_up.translate(_KDRUG_CONF_TRANS)
                confusable_map.setdefault(norm_k, []).append(k_up)
                is_chol = True
        if not is_chol:
            non_chol_conf.add(k_up.translate(_KDRUG_CONF_TRANS))
            d_txt = f"{info.get('desc1', '')} {info.get('desc2', '')}"
            non_chol_texts_cjk.append(d_txt)
            non_chol_texts_eng.append(re.sub(r"\s+", "", d_txt.upper()))

    unique_conf_map = {
        nk: ks[0]
        for nk, ks in confusable_map.items()
        if len(ks) == 1 and nk not in non_chol_conf
    }
    joined_non_chol_cjk = "\n".join(non_chol_texts_cjk)
    joined_non_chol_eng = "\n".join(non_chol_texts_eng)

    fallback_tokens: list[tuple[str, list[str], list[str]]] = []
    for k_up, (info, _) in chol_by_kdrug.items():
        desc1 = (info.get("desc1") or "").strip()
        cjk_parts = [
            cp for cp in re.findall(r"[\u4e00-\u9fff]{2,6}", desc1)
            if cp not in _GENERIC_CJK_TOKENS and cp not in joined_non_chol_cjk
        ]
        eng_parts = [
            ep for ep in re.findall(r"[A-Z]{6,}", desc1.upper())
            if ep not in _GENERIC_NAME_TOKENS and ep not in joined_non_chol_eng
        ]
        if cjk_parts or eng_parts:
            fallback_tokens.append((k_up, cjk_parts, eng_parts))

    idx = (chol_by_kdrug, unique_conf_map, fallback_tokens)
    if use_cache:
        _UNSAVED_INDEX_CACHE = (drugs_master, len(drugs_master), idx)
    return idx


def match_unsaved_lipid_drugs(ocr_lines: list[str], drugs_master: dict[str, dict]) -> list[dict]:
    """Match OCR lines from WHT's unsaved Rx box against clinic cholesterol-lowering drugs."""
    chol_by_kdrug, unique_conf_map, fallback_tokens = _get_unsaved_lipid_index(drugs_master)

    matched_kds: list[str] = []
    seen: set[str] = set()

    def _add_hit(kd: str):
        if kd in chol_by_kdrug and kd not in seen:
            seen.add(kd)
            matched_kds.append(kd)

    for raw_line in ocr_lines:
        line = (raw_line or "").strip()
        if not line:
            continue
        up = line.upper()
        tokens = re.findall(r"[A-Z0-9]{4,10}", up)
        line_hit = False

        # Tier 1: exact or 1-to-1 confusable KDRUG match
        for tok in tokens:
            if tok in chol_by_kdrug:
                _add_hit(tok)
                line_hit = True
            else:
                nk = tok.translate(_KDRUG_CONF_TRANS)
                if nk in unique_conf_map:
                    _add_hit(unique_conf_map[nk])
                    line_hit = True

        # Tier 2: ordered specific clinic brand / Chinese name rules
        if not line_hit:
            for pat, target_kd in _BRAND_PRIORITY_RULES:
                if pat.search(line) and target_kd in chol_by_kdrug:
                    _add_hit(target_kd)
                    line_hit = True
                    break

        # Tier 3: dynamic fallback for any newly added clinic statin in CO09D
        if not line_hit:
            compact_up = re.sub(r"\s+", "", up)
            for kd, cjk_parts, eng_parts in fallback_tokens:
                if any(cp in line for cp in cjk_parts) or any(ep in compact_up for ep in eng_parts):
                    _add_hit(kd)
                    break

    results = []
    for kd in matched_kds:
        info, tr = chol_by_kdrug[kd]
        track = tr["track"]
        results.append({
            "kdrug": kd,
            "name": info["display_name"],
            "dno": tr["dno"],
            "track": track,
            "track_label": tr["track_label"],
            "short_track": _SHORT_TRACK_MAP.get(track, track),
        })
    return results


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
            "chol_status": "naive",
            "chol_status_label": "未曾用降膽固醇藥",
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
            "chol_first_dt": None,
            "days_since_last": None,
        }
    else:
        latest = lipid_rx[0]
        earliest = lipid_rx[-1]
        days = (today - latest["dt_obj"]).days
        is_cont = days <= CONTINUING_RX_DAYS

        # Separate cholesterol-lowering drugs (statin / ezetimibe / combo / resin) from TG-only fibrates
        chol_rx_all = [x for x in lipid_rx if x.get("track") not in ("tg", "unknown")]
        if chol_rx_all:
            chol_latest = chol_rx_all[0]
            chol_earliest = chol_rx_all[-1]
            chol_days = (today - chol_latest["dt_obj"]).days
            chol_status = "continuing" if chol_days <= CONTINUING_RX_DAYS else "prior"
            chol_first_dt = chol_earliest["dt_obj"]
            statin_ref = chol_latest
        else:
            chol_status = "naive"
            chol_first_dt = None
            statin_ref = latest

        chol_label_map = {
            "continuing": "降膽固醇續用中",
            "prior": "曾用降膽固醇藥",
            "naive": "未曾用降膽固醇藥",
        }
        status_label = (
            "續用中 (僅TG藥)"
            if (is_cont and not chol_rx_all)
            else ("續用中" if is_cont else "曾用藥")
        )

        lipid_summary = {
            "status": "continuing" if is_cont else "prior",
            "status_label": status_label,
            "chol_status": chol_status,
            "chol_status_label": chol_label_map[chol_status],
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
            "chol_first_dt": chol_first_dt,
            "days_since_last": days,
        }

    return {"lipid": lipid_summary, "dm_latest": dm_rx[0] if dm_rx else None}


def _match_icd_category(code: str) -> list[str]:
    cats = []
    if code.startswith(("I10", "I11", "I12", "I13", "I15")):
        cats.append("htn")
    if code.startswith(("E08", "E09", "E10", "E11", "E13", "E14", "250")):
        cats.append("dm_icd")
    if code.startswith("N18"):
        cats.append("ckd_icd")
    if code.startswith(("N186", "Z992")):
        cats.append("dialysis")
    if code.startswith(("I20", "I24", "I25")):
        cats.append("cad")
    if code.startswith(("I200", "I21", "I22")):
        cats.append("acs")
    if code.startswith(("Z951", "Z955", "Z9861")):
        cats.append("pci")
    if code.startswith(("I63", "I66", "I693", "G45")):
        cats.append("cvd")
    if code.startswith("I652"):
        cats.append("carotid")
    if code.startswith(("I702", "I709", "I739", "E1151", "E1152")):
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
        for col in ("LABNO", "LACD01", "LACD02", "LACD03", "LACD04", "LACD05"):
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
    dialysis_warning = "dialysis" in dx_hits
    if dialysis_warning:
        # Per NHI 2.6.1 Table 1, CKD high-risk applies strictly to pre-dialysis CKD.
        return False, [], None, True

    evidence = []
    if "ckd_icd" in dx_hits:
        h = dx_hits["ckd_icd"]
        evidence.append(f"診斷 {h['code']} ({h['display_date']})")

    def _check_marker(series: list[tuple], pred) -> tuple[bool, bool, tuple | None, bool, tuple | None]:
        """Return (persistent, recovered, latest_abn, has_short_span_abn, latest_short_abn)."""
        abn = [x for x in series if pred(x[2])]
        if not abn:
            return False, False, None, False, None
        if len(abn) >= 2:
            span_days = (abn[0][0] - abn[-1][0]).days
            if span_days >= CKD_PERSIST_DAYS:
                if pred(series[0][2]):
                    return True, False, abn[0], False, None
                return False, True, abn[0], False, None
            return False, False, None, True, abn[0]
        return False, False, None, True, abn[0]

    egfr_persist, egfr_recov, egfr_latest, egfr_short, egfr_short_row = _check_marker(
        extra["egfr_all"], lambda v: v < 60.0
    )
    uacr_persist, uacr_recov, uacr_latest, uacr_short, uacr_short_row = _check_marker(
        extra["uacr_all"], lambda v: v >= 30.0
    )

    lab_persistent = egfr_persist or uacr_persist
    ckd_hint = None
    if egfr_persist and egfr_latest:
        evidence.append(f"eGFR {egfr_latest[2]:g} ({format_roc_date(egfr_latest[1])}, 持續≥3月)")
    elif uacr_persist and uacr_latest:
        evidence.append(f"UACR {uacr_latest[2]:g} ({format_roc_date(uacr_latest[1])}, 持續≥3月)")
    elif "ckd_icd" not in dx_hits:
        if egfr_recov or uacr_recov:
            ckd_hint = "曾有持續異常腎功/蛋白尿，但最新數值已回復正常，請確認是否仍屬 CKD"
        elif egfr_short or uacr_short:
            if egfr_short_row:
                _, roc, val = egfr_short_row
                ckd_hint = f"曾有異常 eGFR {val:g} ({format_roc_date(roc)})，尚無間隔≥3個月且持續異常紀錄"
            elif uacr_short_row:
                _, roc, val = uacr_short_row
                ckd_hint = f"曾有異常 UACR {val:g} ({format_roc_date(roc)})，尚無間隔≥3個月且持續異常紀錄"

    checked = ("ckd_icd" in dx_hits) or lab_persistent
    return checked, evidence, ckd_hint, False


class LipidNhi261Module:
    module_id = "lipid_nhi_261"
    title = "降血脂 2.6.1"

    def evaluate(self, ctx: dict) -> dict:
        today: date = ctx["today"]
        lipid_series, extra = _extract_lipids_and_extra(ctx["labs"])
        rx_info = _extract_rx(ctx["rx"], ctx["drugs_master"], today)
        dx_hits = _extract_diagnoses(ctx["dx_m"], ctx["dx_e"], today)

        first_chol_dt = rx_info["lipid"].get("chol_first_dt")
        if first_chol_dt:
            for item in lipid_series:
                dt_obj = parse_roc_date(item["roc"])
                if dt_obj and dt_obj < first_chol_dt:
                    item["is_pre_rx"] = True

        cur_3h = ctx.get("current_three_highs") or {}

        # 3-source DM evaluation (+ live current-visit unsaved DM diagnosis)
        dm_evidence = []
        if "dm_icd" in dx_hits:
            h = dx_hits["dm_icd"]
            dm_evidence.append(f"診斷 {h['code']} ({h['display_date']})")
        elif cur_3h.get("dm"):
            dm_evidence.append("當次診斷 (看診中)")
        abn_a1c = [(dt, roc, val) for dt, roc, val in extra["hba1c_all"] if val >= 6.5]
        if abn_a1c:
            _, roc, val = abn_a1c[0]
            dm_evidence.append(f"HbA1c {val:g}% ({format_roc_date(roc)})")
        if rx_info["dm_latest"]:
            dm_rx = rx_info["dm_latest"]
            dm_evidence.append(f"處方 {dm_rx['name'][:14]} ({dm_rx['display_date']})")

        ckd_checked, ckd_evidence, ckd_hint, dialysis_warning = _evaluate_ckd(dx_hits, extra)

        htn_checked = ("htn" in dx_hits) or bool(cur_3h.get("htn"))
        if "htn" in dx_hits:
            htn_evidence = [f"診斷 {dx_hits['htn']['code']} ({dx_hits['htn']['display_date']})"]
        elif cur_3h.get("htn"):
            htn_evidence = ["當次診斷 (看診中)"]
        else:
            htn_evidence = []

        auto_risks = {
            "dm": {"checked": bool(dm_evidence), "evidence": dm_evidence},
            "ckd": {"checked": ckd_checked, "evidence": ckd_evidence},
            "htn": {
                "checked": htn_checked,
                "evidence": htn_evidence,
            },
            "cad": {
                "checked": "cad" in dx_hits,
                "evidence": [f"診斷 {dx_hits['cad']['code']} ({dx_hits['cad']['display_date']})"] if "cad" in dx_hits else [],
            },
            "acs": {
                "checked": "acs" in dx_hits,
                "evidence": [f"診斷 {dx_hits['acs']['code']} ({dx_hits['acs']['display_date']})"] if "acs" in dx_hits else [],
            },
            "pci": {
                "checked": "pci" in dx_hits,
                "evidence": [f"診斷 {dx_hits['pci']['code']} ({dx_hits['pci']['display_date']})"] if "pci" in dx_hits else [],
            },
            "mi1y": {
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

        rx_out = {k: v for k, v in rx_info["lipid"].items() if k not in ("first_dt", "chol_first_dt")}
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
