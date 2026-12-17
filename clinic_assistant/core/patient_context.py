from concurrent.futures import ThreadPoolExecutor
from datetime import date
import re

from core.dbf_store import DbfStore


_FULLWIDTH_TRANS = str.maketrans("０１２３４５６７８９‐－：．", "0123456789--:.")
_HTN_ICD_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:[I|l1]10|[I|l]1[1235])(?:\.?[0-9A-Za-z]{1,4})?(?![A-Za-z0-9])"
    r"|(?<![A-Za-z0-9])40[1-5](?:\.?[0-9]{1,2})?(?![A-Za-z0-9])"
)
_DM_ICD_RE = re.compile(
    r"(?<![A-Za-z0-9])E(?:0[89]|1[0134])(?:\.?[0-9A-Za-z]{1,4})?(?![A-Za-z0-9])"
    r"|(?<![A-Za-z0-9])250(?:\.?[0-9]{1,2})?(?![A-Za-z0-9])"
)
_HLD_ICD_RE = re.compile(
    r"(?<![A-Za-z0-9])E78(?:\.?[0-589][0-9A-Za-z]{0,3})?(?![A-Za-z0-9.])"
    r"|(?<![A-Za-z0-9])272(?:\.?[0-49])?(?![A-Za-z0-9.])"
)

_HTN_ZH_EXCLUDES = (
    "非診斷為高血壓", "無高血壓診斷", "肺高血壓", "肺性高血壓", "肺動脈高血壓",
    "門脈高血壓", "顱內高血壓", "眼高血壓", "妊娠", "子癇", "母體高血壓",
    "新生兒", "家族史", "篩檢",
)
_HTN_EN_EXCLUDES = (
    "PULMONARY", "PORTAL", "INTRACRANIAL", "OCULAR", "WITHOUT",
    "GESTATIONAL", "PREGNANCY", "FAMILY",
)
_DM_ZH_KEYWORDS = ("糖尿病", "胰島素依賴型")
_DM_ZH_EXCLUDES = ("非糖尿病", "糖尿病前期", "楓葉糖尿病", "妊娠", "尿崩", "家族史", "篩檢")
_DM_EN_EXCLUDES = ("INSIPIDUS", "PREDIABETES", "NONDIABETIC", "NON-DIABETIC", "GESTATIONAL", "FAMILY")
_HLD_ZH_KEYWORDS = (
    "高血脂", "血脂過高", "血脂異常", "高膽固醇", "純高膽固醇", "高三酸甘油",
    "高甘油脂", "高甘油三酯", "高脂血症", "高脂質血症", "混合型高血脂",
    "高乳糜微粒", "脂蛋白過高",
)
_HLD_ZH_EXCLUDES = ("家族史", "篩檢")
_HLD_EN_KEYWORDS = (
    "HYPERLIPID", "DYSLIPID", "HYPERCHOLESTEROL", "HYPERTRIGLYCERID", "HYPERCHYLOMICRON",
)


def empty_three_highs() -> dict:
    return {
        "has_any": False,
        "htn": False,
        "dm": False,
        "hld": False,
        "labels": [],
    }


def _build_three_highs_dict(htn: bool, dm: bool, hld: bool) -> dict:
    labels = []
    if htn:
        labels.append("高血壓")
    if dm:
        labels.append("糖尿病")
    if hld:
        labels.append("高血脂")
    return {
        "has_any": bool(labels),
        "htn": bool(htn),
        "dm": bool(dm),
        "hld": bool(hld),
        "labels": labels,
    }


def match_current_visit_three_highs(ocr_lines: list[str]) -> dict:
    """Detect 三高 (HTN, DM, Hyperlipidemia) from OCR lines of WHT's current-visit diagnosis box."""
    htn = False
    dm = False
    hld = False

    for line in ocr_lines or []:
        raw_norm = re.sub(r"\s+", " ", (line or "")).strip().translate(_FULLWIDTH_TRANS)
        if not raw_norm:
            continue
        compact = re.sub(r"\s+", "", raw_norm)
        upper = raw_norm.upper()

        # HTN
        if not htn:
            if _HTN_ICD_RE.search(raw_norm):
                htn = True
            elif "高血壓" in compact and not any(ex in compact for ex in _HTN_ZH_EXCLUDES):
                htn = True
            elif "HYPERTENSION" in upper and not any(ex in upper for ex in _HTN_EN_EXCLUDES):
                htn = True

        # DM
        if not dm:
            if _DM_ICD_RE.search(upper):
                dm = True
            elif any(k in compact for k in _DM_ZH_KEYWORDS) and not any(ex in compact for ex in _DM_ZH_EXCLUDES):
                dm = True
            elif "DIABETES" in upper and not any(ex in upper for ex in _DM_EN_EXCLUDES):
                dm = True

        # HLD
        if not hld:
            if _HLD_ICD_RE.search(upper):
                hld = True
            elif any(k in compact for k in _HLD_ZH_KEYWORDS) and not any(ex in compact for ex in _HLD_ZH_EXCLUDES):
                hld = True
            elif any(k in upper for k in _HLD_EN_KEYWORDS) and "FAMILY" not in upper:
                hld = True

    return _build_three_highs_dict(htn, dm, hld)


def parse_roc_date(roc: str) -> date | None:
    """Parse 7-digit (or 6-digit) ROC date like '1151202' or '650101' into date."""
    s = (roc or "").strip()
    if not s.isdigit():
        return None
    if len(s) == 7:
        y = int(s[:3]) + 1911
        m = int(s[3:5])
        d = int(s[5:7])
    elif len(s) == 6:
        y = int(s[:2]) + 1911
        m = int(s[2:4])
        d = int(s[4:6])
    else:
        return None
    try:
        return date(y, m, d)
    except ValueError:
        return None


def format_roc_date(roc: str) -> str:
    s = (roc or "").strip()
    if len(s) == 7 and s.isdigit():
        return f"{int(s[:3])}/{s[3:5]}/{s[5:7]}"
    if len(s) == 6 and s.isdigit():
        return f"{int(s[:2])}/{s[2:4]}/{s[4:6]}"
    return s


def calc_age(birth_roc: str, ref_date: date | None = None) -> int | None:
    b = parse_roc_date(birth_roc)
    if b is None:
        return None
    today = ref_date or date.today()
    return today.year - b.year - ((today.month, today.day) < (b.month, b.day))


def detect_three_highs(dx_m: list[dict], dx_e: list[dict]) -> dict:
    """Detect whether patient diagnoses include 三高 (HTN, DM, Hyperlipidemia)."""
    htn = False
    dm = False
    hld = False

    def _scan_code(raw: str):
        nonlocal htn, dm, hld
        code = (raw or "").strip().upper().replace(".", "")
        if not code:
            return
        if code.startswith(("I10", "I11", "I12", "I13", "I15", "401", "402", "403", "404", "405")):
            htn = True
        if code.startswith(("E08", "E09", "E10", "E11", "E13", "250")):
            dm = True
        if code.startswith(("E78", "272")):
            hld = True

    for row in dx_m:
        for col in ("LABNO", "LACD01", "LACD02", "LACD03", "LACD04", "LACD05"):
            _scan_code(row.get(col, ""))
    for row in dx_e:
        _scan_code(row.get("LACD_EXT", ""))

    return _build_three_highs_dict(htn, dm, hld)


def build_patient_context(
    store: DbfStore,
    cid: str,
    title_gender: str | None = None,
    current_three_highs: dict | None = None,
) -> dict | None:
    """Assemble strictly read-only PatientContext from CO01M/CO18H/CO03M/CO03E/CO02P."""
    master = store.get_master()
    demo = master.get(cid)
    if not demo:
        return None

    k7 = demo["k7"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        f_labs = pool.submit(
            store.scan_by_kcstmr,
            "CO18H.DBF",
            k7,
            ["HDATE", "HPANNL", "HDSCP", "HVAL", "HRESULT"],
        )
        f_dx_m = pool.submit(
            store.scan_by_kcstmr,
            "CO03M.DBF",
            k7,
            ["IDATE", "LABNO", "LACD01", "LACD02", "LACD03", "LACD04", "LACD05"],
        )
        f_dx_e = pool.submit(store.scan_by_kcstmr, "CO03E.DBF", k7, ["EDATE", "LACD_EXT"])
        f_rx = pool.submit(store.scan_by_kcstmr, "CO02P.DBF", k7, ["PDATE", "KDRUG", "PDAY", "PTQTY"])

        labs = f_labs.result()
        dx_m = f_dx_m.result()
        dx_e = f_dx_e.result()
        rx = f_rx.result()

    drugs_master = store.get_drug_master()
    age = calc_age(demo["primary_birth"])
    if demo["primary_sex"] in ("0", "2"):
        gender = "female"
    elif demo["primary_sex"] == "1":
        gender = "male"
    elif title_gender in ("male", "female"):
        gender = title_gender
    else:
        gender = "male"
    gender_label = "女" if gender == "female" else "男"

    cur_3h = current_three_highs if isinstance(current_three_highs, dict) else empty_three_highs()
    hist_3h = detect_three_highs(dx_m, dx_e)

    return {
        "cid": cid,
        "k7": k7,
        "demographics": {
            "gender": gender,
            "gender_label": gender_label,
            "age": age,
            "birth_roc": demo["primary_birth"],
        },
        "labs": labs,
        "dx_m": dx_m,
        "dx_e": dx_e,
        "rx": rx,
        "drugs_master": drugs_master,
        "three_highs": cur_3h,
        "current_three_highs": cur_3h,
        "historical_three_highs": hist_3h,
        "today": date.today(),
    }
