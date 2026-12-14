from concurrent.futures import ThreadPoolExecutor
from datetime import date
import re

from core.dbf_store import DbfStore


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


def build_patient_context(store: DbfStore, cid: str, title_gender: str | None = None) -> dict | None:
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
            ["IDATE", "LACD01", "LACD02", "LACD03", "LACD04", "LACD05"],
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
        "today": date.today(),
    }
