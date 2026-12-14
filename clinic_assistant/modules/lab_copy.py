import re

from core.patient_context import format_roc_date, parse_roc_date

VITAL_ITEMS = {"BT", "BP", "BW", "BH"}
FLAG_MAP = {
    "偏高": "H",
    "偏低": "L",
    "異常": "A",
}

CHRONIC_RULES: list[tuple[re.Pattern, str, str, int, str]] = [
    (re.compile(r"^(?:Glucose_AC|GLUCOSE\s*AC|AC)$", re.I), "AC", "AC", 10, ""),
    (re.compile(r"^(?:Glucose_PC|GLUCOSE\s*PC|PC)$", re.I), "PC", "PC", 15, ""),
    (re.compile(r"^(?:HbA1c|A1C)$", re.I), "A1c", "A1c", 20, "%"),
    (re.compile(r"^(?:Cholesterol|T-?CHO|Total\s*Cholesterol|TC)$", re.I), "TC", "TC", 30, ""),
    (re.compile(r"^(?:Triglyceride|TG)$", re.I), "TG", "TG", 40, ""),
    (re.compile(r"^(?:HDL-?Cholesterol|HDL-?C|HDL)$", re.I), "HDL", "HDL", 50, ""),
    (re.compile(r"^(?:LDL-?Cholesterol|LDL-?C|LDL)$", re.I), "LDL", "LDL", 60, ""),
    (re.compile(r"^(?:S-?GOT\s*\(AST\)|S-?GOT|AST|GOT)$", re.I), "AST", "AST", 70, ""),
    (re.compile(r"^(?:S-?GPT\s*\(ALT\)|S-?GPT|ALT|GPT)$", re.I), "ALT", "ALT", 80, ""),
    (re.compile(r"^(?:γ-GT|r-GT|GGT|Gamma-?GT)$", re.I), "GGT", "γ-GT", 90, ""),
    (re.compile(r"^(?:Alk-P|ALP)$", re.I), "ALP", "Alk-P", 100, ""),
    (re.compile(r"^(?:B\.U\.N\.?|BUN)$", re.I), "BUN", "BUN", 110, ""),
    (re.compile(r"^(?:Creatinine|Cr)$", re.I), "Cr", "Cr", 120, ""),
    (re.compile(r"^(?:eGFR(?:\(CKD-EPI\))?|GFR)$", re.I), "eGFR", "eGFR", 130, ""),
    (re.compile(r"^(?:Microalbumin/creatinine\(U\)|UACR)$", re.I), "UACR", "UACR", 140, ""),
    (re.compile(r"^(?:Uric\s*Acid|UA)$", re.I), "UA", "UA", 150, ""),
    (re.compile(r"^(?:Na|Sodium)$", re.I), "Na", "Na", 160, ""),
    (re.compile(r"^(?:K|Potassium)$", re.I), "K", "K", 170, ""),
    (re.compile(r"^(?:Ca\(Calcium\)|Calcium|Ca)$", re.I), "Ca", "Ca", 180, ""),
    (re.compile(r"^(?:Albumin|Alb)$", re.I), "Alb", "Alb", 190, ""),
    (re.compile(r"^TSH$", re.I), "TSH", "TSH", 200, ""),
    (re.compile(r"^(?:Free\s*T4|fT4)$", re.I), "FT4", "fT4", 210, ""),
]

DERIVED_RULES: list[tuple[re.Pattern, str, str, int]] = [
    (re.compile(r"^eAG$", re.I), "eAG", "eAG", 910),
    (re.compile(r"^T-Cho/HDL-Cho$", re.I), "T_HDL_RATIO", "T-Cho/HDL", 920),
    (re.compile(r"^Non-HDL-C$", re.I), "NON_HDL", "Non-HDL", 930),
    (re.compile(r"^LDL-C/HDL-C$", re.I), "LDL_HDL_RATIO", "LDL/HDL", 940),
    (re.compile(r"^CKD\s*分期$", re.I), "CKD_STAGE", "CKD分期", 950),
    (re.compile(r"^A/G\s*Ratio$", re.I), "AG_RATIO", "A/G", 960),
]

CBC_RULES: list[tuple[re.Pattern, str, str, int]] = [
    (re.compile(r"^WBC$", re.I), "WBC", "WBC", 310),
    (re.compile(r"^RBC$", re.I), "RBC", "RBC", 320),
    (re.compile(r"^Hb$", re.I), "Hb", "Hb", 330),
    (re.compile(r"^Ht$", re.I), "Ht", "Ht", 340),
    (re.compile(r"^M\.C\.V\.?$", re.I), "MCV", "MCV", 350),
    (re.compile(r"^M\.C\.H\.?$", re.I), "MCH", "MCH", 360),
    (re.compile(r"^M\.C\.H\.C\.?$", re.I), "MCHC", "MCHC", 370),
    (re.compile(r"^(?:Platelet|PLT)$", re.I), "Plt", "Plt", 380),
    (re.compile(r"^(?:Neutrophil|Seg|Neu)$", re.I), "Neu", "Neu", 390),
    (re.compile(r"^(?:Lymphocytes|Lym)$", re.I), "Lym", "Lym", 395),
]

URINE_MAP: dict[str, tuple[str, str, int]] = {
    "WBC": ("U_WBC", "U-WBC", 510),
    "RBC": ("U_RBC", "U-RBC", 520),
    "GLUCOSE": ("U_GLU", "U-Glu", 530),
    "PROTEIN": ("U_PRO", "U-Pro", 540),
    "OCCULT BLOOD": ("U_OB", "U-OB", 550),
    "REACTION PH": ("U_PH", "U-pH", 560),
    "SPECIFIC GRAVITY": ("U_SG", "U-SG", 565),
    "KETONE BODY": ("U_KET", "U-Ket", 570),
    "BILIRUBIN": ("U_BIL", "U-Bil", 575),
    "UROBILINOGEN": ("U_URO", "U-Uro", 580),
    "BACTERIA": ("U_BAC", "U-Bac", 585),
    "APPEARANCE": ("U_APP", "U-App", 590),
    "CREATININE(URINE)": ("U_CR", "U-Cr", 592),
    "MICROALBUMIN": ("U_MALB", "U-mAlb", 594),
}


def classify_lab_item(hdscp: str, hpannl: str) -> dict:
    """Map raw CO18H item name + HPANNL into canonical key, clinical short name, and category."""
    name = (hdscp or "").strip()
    pannl = (hpannl or "").strip().upper()
    is_urine = pannl.startswith("Z01U") or name.upper() in ("CREATININE(URINE)", "MICROALBUMIN")

    for pat, key, short, order in DERIVED_RULES:
        if pat.match(name):
            return {"key": key, "short": short, "category": "derived", "order": order, "unit_suffix": ""}

    if is_urine:
        u_hit = URINE_MAP.get(name.upper())
        if u_hit:
            key, short, order = u_hit
            return {"key": key, "short": short, "category": "urine", "order": order, "unit_suffix": ""}
        safe_key = "U_" + re.sub(r"[^A-Za-z0-9]+", "_", name.upper()).strip("_")
        return {"key": safe_key or "U_OTHER", "short": f"U-{name}", "category": "urine", "order": 599, "unit_suffix": ""}

    for pat, key, short, order, suffix in CHRONIC_RULES:
        if pat.match(name):
            return {"key": key, "short": short, "category": "chronic", "order": order, "unit_suffix": suffix}

    for pat, key, short, order in CBC_RULES:
        if pat.match(name):
            return {"key": key, "short": short, "category": "cbc", "order": order, "unit_suffix": ""}

    return {"key": name, "short": name, "category": "other", "order": 450, "unit_suffix": ""}


class LabCopyModule:
    module_id = "lab_copy"
    title = "檢驗複製"

    def evaluate(self, ctx: dict) -> dict:
        by_date: dict[str, dict] = {}
        for row in ctx.get("labs", []):
            hdate = (row.get("HDATE") or "").strip()
            hdscp = (row.get("HDSCP") or "").strip()
            hval = (row.get("HVAL") or "").strip()
            hpannl = (row.get("HPANNL") or "").strip()
            hresult = (row.get("HRESULT") or "").strip()

            if not hdate or not hdscp or not hval:
                continue
            if hpannl == "__" or hdscp.upper() in VITAL_ITEMS:
                continue
            if parse_roc_date(hdate) is None:
                continue

            meta = classify_lab_item(hdscp, hpannl)
            flag = FLAG_MAP.get(hresult, "")
            bucket = by_date.setdefault(hdate, {})
            bucket[meta["key"]] = {
                "key": meta["key"],
                "short": meta["short"],
                "raw_name": hdscp,
                "val": hval,
                "unit_suffix": meta["unit_suffix"],
                "flag": flag,
                "category": meta["category"],
                "order": meta["order"],
            }

        sorted_dates = sorted(
            by_date.keys(),
            key=lambda d: parse_roc_date(d) or parse_roc_date("0010101"),
            reverse=True,
        )

        date_entries = []
        avail_map: dict[str, dict] = {}
        for hdate in sorted_dates:
            items = sorted(by_date[hdate].values(), key=lambda it: (it["order"], it["short"]))
            if not items:
                continue
            has_chronic = any(it["category"] == "chronic" for it in items)
            has_abnormal = any(bool(it["flag"]) for it in items)
            date_entries.append({
                "hdate": hdate,
                "display_date": format_roc_date(hdate),
                "items": items,
                "has_chronic": has_chronic,
                "has_abnormal": has_abnormal,
            })
            for it in items:
                if it["key"] not in avail_map:
                    avail_map[it["key"]] = {
                        "key": it["key"],
                        "short": it["short"],
                        "category": it["category"],
                        "order": it["order"],
                    }

        available_items = sorted(avail_map.values(), key=lambda it: (it["order"], it["short"]))
        return {
            "dates": date_entries,
            "available_items": available_items,
        }
