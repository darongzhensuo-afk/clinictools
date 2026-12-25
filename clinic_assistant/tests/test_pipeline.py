from datetime import date, timedelta
import hashlib
import hmac
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app import ClinicAssistantController, get_expanded_size  # noqa: E402
from core.config import resolve_visw_dir  # noqa: E402
from core.dbf_store import DbfStore, normalize_text  # noqa: E402
from core.hotkey import GlobalHotkeyManager, MOD_ALT, MOD_NOREPEAT, VK_SPACE  # noqa: E402
from core.patient_context import (  # noqa: E402
    build_patient_context,
    detect_three_highs,
    empty_three_highs,
    match_current_visit_three_highs,
)
from core.toast_bubble import ToastBubbleManager  # noqa: E402
from core.wht_tracker import (  # noqa: E402
    WhtTracker,
    _extract_candidate_ids,
    _locate_dx_box,
    parse_title_fields,
    verify_patient_candidates,
)
from modules.lab_copy import LabCopyModule  # noqa: E402
from modules.lipid_nhi_261 import (  # noqa: E402
    LipidNhi261Module,
    classify_drug,
    classify_lipid_track,
    match_unsaved_lipid_drugs,
)
from modules.sglt2i_nhi import Sglt2iNhiModule  # noqa: E402


def to_roc7(d: date) -> str:
    return f"{d.year - 1911:03d}{d.month:02d}{d.day:02d}"


class TestClinicalRulesAndClassifier(unittest.TestCase):
    def test_drug_classifier_exclusions(self):
        self.assertEqual(
            classify_drug({"kdrug": "OLIPI", "dno": "AC52530100", "datc": "C10AA05", "desc1": "Atorin 20mg", "desc2": ""}),
            "lipid",
        )
        self.assertEqual(
            classify_drug({"kdrug": "OCADU0", "dno": "BC24391100", "datc": "C10BX03", "desc1": "Caduet 5;10mg", "desc2": ""}),
            "lipid",
        )
        self.assertIsNone(
            classify_drug({"kdrug": "DLMYCO", "dno": "A034904139", "datc": "", "desc1": "(N)Mycostatin oral", "desc2": ""})
        )
        self.assertIsNone(
            classify_drug({"kdrug": "DTNYST", "dno": "AC18895100", "datc": "", "desc1": "(I)Nystatin 500,000U", "desc2": ""})
        )
        self.assertIsNone(
            classify_drug({"kdrug": "FLU4", "dno": "J000157206", "datc": "", "desc1": "Fluvacgen(高端)", "desc2": ""})
        )
        # DM drugs & exclusions
        self.assertEqual(
            classify_drug({"kdrug": "OMETF", "dno": "AC386801G0", "datc": "A10BA02", "desc1": "Metformin 500mg", "desc2": ""}),
            "dm",
        )
        self.assertEqual(
            classify_drug({"kdrug": "IOZEM", "dno": "KC01107216", "datc": "A10BJ06", "desc1": "Ozempic", "desc2": ""}),
            "dm",
        )
        # Self-pay GLP-1 (DNO == '') must NOT trigger DM
        self.assertIsNone(
            classify_drug({"kdrug": "IMOUN2", "dno": "", "datc": "", "desc1": "猛健樂注射劑2.5mg", "desc2": "MOUNJARO"})
        )
        # Wanse & lab code 09140C must NOT trigger DM
        self.assertIsNone(
            classify_drug({"kdrug": "OIRON3", "dno": "AC028461G0", "datc": "", "desc1": "Wanse旺血糖衣錠", "desc2": ""})
        )
        self.assertIsNone(
            classify_drug({"kdrug": "EPC", "dno": "09140C", "datc": "", "desc1": "PC sugar", "desc2": "飯後血糖"})
        )

    def test_three_source_dm_and_ckd_persistence(self):
        mod = LipidNhi261Module()
        today = date(2026, 12, 12)
        d1 = to_roc7(today - timedelta(days=120))
        d2 = to_roc7(today - timedelta(days=10))
        drugs_master = {
            "OMETF": {"kdrug": "OMETF", "dno": "AC386801G0", "datc": "A10BA02", "desc1": "Metformin", "desc2": "", "display_name": "Metformin"},
            "OLIPI": {"kdrug": "OLIPI", "dno": "AC52530100", "datc": "C10AA05", "desc1": "Lipitor", "desc2": "", "display_name": "Lipitor"},
        }
        # Case 1: DM by HbA1c >= 6.5 only, CKD by 2x eGFR < 60 spanning 110 days
        ctx = {
            "cid": "999",
            "k7": "0000999",
            "demographics": {"gender": "male", "gender_label": "男", "age": 55, "birth_roc": "0600101"},
            "labs": [
                {"HDATE": d1, "HDSCP": "HbA1c", "HVAL": "6.8"},
                {"HDATE": d1, "HDSCP": "eGFR", "HVAL": "54"},
                {"HDATE": d2, "HDSCP": "eGFR(CKD-EPI)", "HVAL": "52"},
                {"HDATE": d2, "HDSCP": "HDL-Cholesterol", "HVAL": "45"},
                {"HDATE": d2, "HDSCP": "T-Cho/HDL-Cho", "HVAL": "4.8"},
                {"HDATE": d2, "HDSCP": "Non-HDL-C", "HVAL": "160"},
            ],
            "dx_m": [],
            "dx_e": [],
            "rx": [],
            "drugs_master": drugs_master,
            "today": today,
        }
        res = mod.evaluate(ctx)
        self.assertTrue(res["auto_risks"]["dm"]["checked"])
        self.assertTrue(res["auto_risks"]["ckd"]["checked"])
        self.assertFalse(res["dialysis_warning"])
        self.assertEqual(len(res["lipids"]), 1)
        self.assertEqual(res["lipids"][0]["hdl"], 45)
        self.assertIsNone(res["lipids"][0]["tc"])

        # Case 2: Single abnormal eGFR (no N18), DM by Rx only, N186 dialysis -> CKD must NOT auto-check
        ctx2 = {
            "cid": "998",
            "k7": "0000998",
            "demographics": {"gender": "female", "gender_label": "女", "age": 60, "birth_roc": "0550101"},
            "labs": [{"HDATE": d2, "HDSCP": "eGFR", "HVAL": "58"}],
            "dx_m": [{"IDATE": d2, "LACD01": "N18.6", "LACD02": "", "LACD03": "", "LACD04": "", "LACD05": ""}],
            "dx_e": [],
            "rx": [{"PDATE": d2, "KDRUG": "OMETF", "PDAY": "28", "PTQTY": "28"}],
            "drugs_master": drugs_master,
            "today": today,
        }
        res2 = mod.evaluate(ctx2)
        self.assertTrue(res2["auto_risks"]["dm"]["checked"])
        self.assertFalse(res2["auto_risks"]["ckd"]["checked"])
        self.assertTrue(res2["dialysis_warning"])

        # Case 3: Historical abnormal eGFR >= 90d apart, but latest recovered normal -> CKD NOT auto-checked + hint
        d_old1 = to_roc7(today - timedelta(days=300))
        d_old2 = to_roc7(today - timedelta(days=180))
        ctx3 = {
            "cid": "997",
            "k7": "0000997",
            "demographics": {"gender": "male", "gender_label": "男", "age": 52, "birth_roc": "0620101"},
            "labs": [
                {"HDATE": d_old1, "HDSCP": "eGFR", "HVAL": "55"},
                {"HDATE": d_old2, "HDSCP": "eGFR", "HVAL": "54"},
                {"HDATE": d2, "HDSCP": "eGFR", "HVAL": "72"},
            ],
            "dx_m": [
                {"IDATE": d2, "LACD01": "I21.09", "LACD02": "Z95.5", "LACD03": "E11.51", "LACD04": "", "LACD05": ""},
            ],
            "dx_e": [],
            "rx": [{"PDATE": d2, "KDRUG": "OFENO", "PDAY": "28", "PTQTY": "28"}],
            "drugs_master": {
                **drugs_master,
                "OFENO": {"kdrug": "OFENO", "dno": "BC23770100", "datc": "C10AB05", "desc1": "Lipanthyl 160mg", "desc2": "", "display_name": "Lipanthyl"},
            },
            "today": today,
        }
        res3 = mod.evaluate(ctx3)
        self.assertFalse(res3["auto_risks"]["ckd"]["checked"])
        self.assertIsNotNone(res3["ckd_hint"])
        self.assertIn("回復正常", res3["ckd_hint"])
        # Audit fixes: mi1y key name, Z95.5 -> pci, E11.51 -> pad, fibrate-only -> chol_status naive
        self.assertTrue(res3["auto_risks"]["mi1y"]["checked"])
        self.assertTrue(res3["auto_risks"]["pci"]["checked"])
        self.assertTrue(res3["auto_risks"]["pad"]["checked"])
        self.assertEqual(res3["rx_info"]["status"], "continuing")
        self.assertEqual(res3["rx_info"]["chol_status"], "naive")
        self.assertIn("僅TG藥", res3["rx_info"]["status_label"])

        # Case 4: Non-dialysis N18.3 still auto-checks CKD; mixed eGFR+UACR <90d each does NOT falsely persist
        ctx4 = {
            "cid": "996",
            "k7": "0000996",
            "demographics": {"gender": "male", "gender_label": "男", "age": 60, "birth_roc": "0550101"},
            "labs": [
                {"HDATE": d1, "HDSCP": "eGFR", "HVAL": "55"},
                {"HDATE": d2, "HDSCP": "Microalbumin/creatinine(U)", "HVAL": "45"},
            ],
            "dx_m": [{"IDATE": d2, "LACD01": "N18.3", "LACD02": "", "LACD03": "", "LACD04": "", "LACD05": ""}],
            "dx_e": [],
            "rx": [],
            "drugs_master": drugs_master,
            "today": today,
        }
        res4 = mod.evaluate(ctx4)
        self.assertTrue(res4["auto_risks"]["ckd"]["checked"])
        self.assertFalse(res4["dialysis_warning"])

        ctx5 = dict(ctx4, dx_m=[])
        res5 = mod.evaluate(ctx5)
        self.assertFalse(res5["auto_risks"]["ckd"]["checked"])

    def test_lipid_rules_js_if_node_available(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed; JS rules tested via WebView smoke test")
        js_path = (BASE_DIR / "ui" / "lipid_rules.js").as_posix()
        script = f"""
        const assert = require('assert');
        const R = require('{js_path}');
        // 1. Friedewald 3-of-4
        const f1 = R.resolveLipids({{ tc: 200, tg: 150, hdl: 50, ldl: null }});
        assert.strictEqual(f1.ldl, 120);
        assert.strictEqual(f1.calculatedId, 'ldl');
        // TG >= 400 blocks Friedewald
        const f2 = R.resolveLipids({{ tc: 250, tg: 450, hdl: 40, ldl: null }});
        assert.ok(f2.error.length > 0);
        // 2. Extreme risk (CAD + MI within 1y -> LDL >= 55)
        const e1 = R.evaluateAll({{
          rawLipids: {{ tc: 150, tg: 100, hdl: 45, ldl: 60 }},
          age: 58, gender: 'male',
          risks: {{ cad: true, mi1y: true }}
        }});
        assert.strictEqual(e1.newRes.ldlThreshold, 55);
        assert.strictEqual(e1.newRes.eligible, true);
        assert.strictEqual(e1.oldStatus, '需人工核對');
        // 3. Table 1 vs Table 2 HDL threshold difference for female (45 -> low for Table 1 <50, NOT Table 2 <40)
        const e2 = R.evaluateAll({{
          rawLipids: {{ tc: 210, tg: 100, hdl: 45, ldl: 145 }},
          age: 50, gender: 'female',
          risks: {{ htn: true }}
        }});
        assert.strictEqual(e2.hdlTable1Auto, true);
        assert.strictEqual(e2.hdlTable2Auto, false);
        assert.strictEqual(e2.newRes.rfCount, 2); // htn + low HDL (<50)
        assert.strictEqual(e2.newRes.ldlThreshold, 115);
        assert.strictEqual(e2.oldRes.rfCount, 1); // htn only
        assert.strictEqual(e2.oldRes.ldlThreshold, 160);
        // 4. TG >= 200 with TC/HDL > 5
        const e3 = R.evaluateAll({{
          rawLipids: {{ tc: 240, tg: 220, hdl: 42, ldl: 154 }},
          age: 40, gender: 'male',
          risks: {{}}
        }});
        assert.strictEqual(e3.tgRes.cls, 'eligible');
        // 5. DM continuing patient: ALWAYS eligible on Table 1 & Table 2, while treatment goal still tracks < 100
        const e4 = R.evaluateAll({{
          rawLipids: {{ tc: 145, tg: 110, hdl: 51, ldl: 72 }},
          age: 58, gender: 'male',
          risks: {{ dm: true }},
          isContinuingLipidRx: true
        }});
        assert.strictEqual(e4.dmContinuingEligible, true);
        assert.strictEqual(e4.newStatus, '符合給付');
        assert.strictEqual(e4.oldStatus, '符合給付');
        assert.strictEqual(e4.targetRes.t1AtTarget, true);
        const e5 = R.evaluateAll({{
          rawLipids: {{ tc: 195, tg: 140, hdl: 48, ldl: 112 }},
          age: 58, gender: 'male',
          risks: {{ dm: true }},
          isContinuingLipidRx: true
        }});
        assert.strictEqual(e5.newStatus, '符合給付');
        assert.strictEqual(e5.oldStatus, '符合給付');
        assert.strictEqual(e5.targetRes.t1AtTarget, false);
        assert.strictEqual(e5.targetRes.t1Gap, 12);
        // Naive DM patient with LDL 72 & TC 145 is NOT eligible (no continuing override)
        const e6 = R.evaluateAll({{
          rawLipids: {{ tc: 145, tg: 110, hdl: 51, ldl: 72 }},
          age: 58, gender: 'male',
          risks: {{ dm: true }},
          isContinuingLipidRx: false
        }});
        assert.strictEqual(e6.dmContinuingEligible, false);
        assert.strictEqual(e6.newStatus, '未達標準');
        assert.strictEqual(e6.oldStatus, '未達標準');
        // Missing lipids case: clear 資料待補 + '尚無' wording
        const e7 = R.evaluateAll({{
          rawLipids: {{ tc: null, tg: null, hdl: null, ldl: null }},
          age: 50, gender: 'male',
          risks: {{}},
          isContinuingLipidRx: false
        }});
        assert.strictEqual(e7.newStatus, '資料待補');
        assert.strictEqual(e7.oldStatus, '資料待補');
        assert.ok(e7.newRes.passReason.includes('尚無'));
        assert.ok(e7.oldRes.passReason.includes('尚無'));
        // 6. Table 2 carotid -> Cat 1; isolated PAD triggers warning in Table 2
        const e8 = R.evaluateAll({{
          rawLipids: {{ tc: 170, tg: 100, hdl: 50, ldl: 100 }},
          age: 50, gender: 'male',
          risks: {{ carotid: true }}
        }});
        assert.strictEqual(e8.oldRes.hasAscvdOrDm, true);
        assert.strictEqual(e8.oldStatus, '符合給付');
        assert.ok(e8.oldRes.passReason.includes('神經科'));
        const e9 = R.evaluateAll({{
          rawLipids: {{ tc: 190, tg: 100, hdl: 50, ldl: 120 }},
          age: 40, gender: 'male',
          risks: {{ pad: true }}
        }});
        assert.strictEqual(e9.oldRes.padOnlyWarning, true);
        assert.strictEqual(e9.newRes.veryHigh, true);
        // 7. Female <55 menopause counts for Table 2 ageRisk (not Table 1 unless counted)
        const e10 = R.evaluateAll({{
          rawLipids: {{ tc: 245, tg: 100, hdl: 55, ldl: 150 }},
          age: 50, gender: 'female',
          risks: {{ menopause: true }}
        }});
        assert.strictEqual(e10.oldRes.ageRisk, true);
        assert.strictEqual(e10.oldRes.rfCount, 1);
        assert.strictEqual(e10.oldStatus, '符合給付');
        // 8. Historical baseline LDL >= 190 keeps patient in Table 1 High Risk even after lowering
        const e11 = R.evaluateAll({{
          rawLipids: {{ tc: 200, tg: 100, hdl: 50, ldl: 130 }},
          age: 40, gender: 'male',
          risks: {{}},
          hasBaselineLdl190: true
        }});
        assert.strictEqual(e11.newRes.high, true);
        assert.strictEqual(e11.newRes.ldlTarget, 100);
        assert.strictEqual(e11.targetRes.t1NonHdlAtTarget, false); // non-HDL 150 >= 130
        // 9. Smoker self-pay warning when counted in low/mod risk
        const e12 = R.evaluateAll({{
          rawLipids: {{ tc: 210, tg: 100, hdl: 50, ldl: 140 }},
          age: 40, gender: 'male',
          risks: {{ smoker: true }}
        }});
        assert.strictEqual(e12.smokerSelfPayWarning, true);
        // 10. Non-DM continuing status differentiation + Table 2 goal tracking
        // 50yo male + HTN = 2 RFs -> Table 1 th 115, Table 2 th 200/130
        const e13 = R.evaluateAll({{
          rawLipids: {{ tc: 195, tg: 100, hdl: 50, ldl: 105 }},
          age: 50, gender: 'male',
          risks: {{ htn: true }},
          isContinuingLipidRx: true,
          isPostRxLab: true,
          preRxStatus: {{ t1Eligible: true, t2Eligible: false, date: '114/01/01', ldl: 155, tc: 230 }}
        }});
        assert.strictEqual(e13.newStatus, '續用符合');
        assert.strictEqual(e13.oldStatus, '續用追蹤');
        assert.strictEqual(e13.targetRes.t2AtTarget, true); // Table 2 Cat 2 (HTN+age) TC<200 OR LDL<130
        // 11. TG >= 500 without CVD states NHI target < 500
        const e14 = R.evaluateAll({{
          rawLipids: {{ tc: 220, tg: 550, hdl: 35, ldl: null }},
          age: 40, gender: 'male',
          risks: {{}}
        }});
        assert.ok(e14.tgRes.detail.includes('< 500'));
        console.log('JS_RULES_OK');
        """
        proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
        self.assertIn("JS_RULES_OK", proc.stdout)

    def test_sglt2i_module_and_js_rules(self):
        mod = Sglt2iNhiModule()
        today = date(2026, 12, 12)
        d_old = to_roc7(today - timedelta(days=40))
        d_new = to_roc7(today - timedelta(days=5))
        drugs_master = {
            "OMETF": {"kdrug": "OMETF", "dno": "AC386801G0", "datc": "A10BA02", "desc1": "Metformin 500mg", "desc2": "", "display_name": "Metformin"},
            "OCOZA": {"kdrug": "OCOZA", "dno": "AC45847100", "datc": "C09CA01", "desc1": "Losartan 50mg", "desc2": "", "display_name": "Losartan"},
            "IMOUN2": {"kdrug": "IMOUN2", "dno": "", "datc": "", "desc1": "猛健樂注射劑2.5mg", "desc2": "MOUNJARO", "display_name": "Mounjaro"},
            "IOZEM": {"kdrug": "IOZEM", "dno": "KC01107216", "datc": "A10BJ06", "desc1": "Ozempic", "desc2": "", "display_name": "Ozempic"},
        }
        # Self-pay GLP-1 (IMOUN2) must NOT trigger hasGLP1; ACEI/ARB 40d ago triggers hasAceiArb4w
        ctx = {
            "cid": "901",
            "k7": "0000901",
            "demographics": {"gender": "male", "gender_label": "男", "age": 58, "birth_roc": "0570101"},
            "labs": [
                {"HDATE": d_new, "HDSCP": "eGFR(CKD-EPI)", "HVAL": "42"},
                {"HDATE": d_new, "HDSCP": "Microalbumin/creatinine(U)", "HVAL": "350"},
                {"HDATE": d_new, "HDSCP": "HbA1c", "HVAL": "7.3"},
            ],
            "dx_m": [{"IDATE": d_new, "LACD01": "E11.9", "LACD02": "N18.3", "LACD03": "", "LACD04": "", "LACD05": ""}],
            "dx_e": [],
            "rx": [
                {"PDATE": d_old, "KDRUG": "OCOZA", "PDAY": "28", "PTQTY": "28"},
                {"PDATE": d_new, "KDRUG": "OMETF", "PDAY": "28", "PTQTY": "28"},
                {"PDATE": d_new, "KDRUG": "IMOUN2", "PDAY": "28", "PTQTY": "1"},
            ],
            "drugs_master": drugs_master,
            "today": today,
        }
        res = mod.evaluate(ctx)
        self.assertTrue(res["auto_flags"]["hasDM"]["checked"])
        self.assertTrue(res["auto_flags"]["hasMetformin"]["checked"])
        self.assertFalse(res["auto_flags"]["hasGLP1"]["checked"])
        self.assertTrue(res["auto_flags"]["hasAceiArb4w"]["checked"])
        self.assertIsNotNone(res["rx_info"]["self_pay_glp1_note"])

        # NHI GLP-1 (IOZEM) must trigger hasGLP1; E10 must flag T1DM exclusion
        ctx["dx_m"] = [{"IDATE": d_new, "LACD01": "E10.9", "LACD02": "", "LACD03": "", "LACD04": "", "LACD05": ""}]
        ctx["rx"].append({"PDATE": d_new, "KDRUG": "IOZEM", "PDAY": "28", "PTQTY": "1"})
        res2 = mod.evaluate(ctx)
        self.assertTrue(res2["auto_flags"]["hasGLP1"]["checked"])
        self.assertTrue(res2["exclusions"]["t1dm"])
        self.assertFalse(res2["auto_flags"]["hasDM"]["checked"])

        node = shutil.which("node")
        if not node:
            return
        js_path = (BASE_DIR / "ui" / "sglt2i_rules.js").as_posix()
        script = f"""
        const assert = require('assert');
        const S = require('{js_path}');
        // T2DM eligible
        const r1 = S.evaluateAll({{ egfr: 55, uacr: 20, lvef: null, hasDM: true, hasMetformin: true, hasGLP1: false }});
        assert.strictEqual(r1.pathways.t2dm.eligible, true);
        assert.strictEqual(r1.overallEligible, true);
        // Blocked by NHI GLP-1
        const r2 = S.evaluateAll({{ egfr: 55, hasDM: true, hasMetformin: true, hasGLP1: true }});
        assert.strictEqual(r2.pathways.t2dm.eligible, false);
        // CKD eligible (eGFR 25-60, UACR 200-5000, ACEI/ARB >=4w, CKD plan)
        const r3 = S.evaluateAll({{ egfr: 42, uacr: 350, hasAceiArb4w: true, inCKDPlan: true }});
        assert.strictEqual(r3.pathways.ckd.eligible, true);
        // CKD missing plan -> ineligible
        const r4 = S.evaluateAll({{ egfr: 42, uacr: 350, hasAceiArb4w: true, inCKDPlan: false }});
        assert.strictEqual(r4.pathways.ckd.eligible, false);
        // HF eligible
        const r5 = S.evaluateAll({{ egfr: 48, lvef: 38, hasHF: true }});
        assert.strictEqual(r5.pathways.hf.eligible, true);
        // eGFR < 15 critical alert blocks overall
        const r6 = S.evaluateAll({{ egfr: 14, hasDM: true, hasMetformin: true, isContinuingSglt2: true }});
        assert.strictEqual(r6.overallEligible, false);
        assert.ok(r6.safetyAlert.length > 0);
        console.log('SGLT2_JS_OK');
        """
        proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
        self.assertIn("SGLT2_JS_OK", proc.stdout)

    def test_female_msex_zero_and_7digit_id_ocr_extraction(self):
        tf = parse_title_fields("女  年齡:55.1.2  生日:0600501  電話:0912-345678")
        self.assertIn("0", tf["sex_codes"])
        self.assertEqual(tf["birth"], "0600501")
        self.assertEqual(tf["tel"], "0912345678")

        tf_pref = parse_title_fields("【同日就診】女  年齡:60.2.1  生日:0550101  電話:0912-345678")
        self.assertEqual(tf_pref["gender_label"], "女")
        self.assertIn("0", tf_pref["sex_codes"])
        self.assertEqual(tf_pref["birth"], "0550101")

        # Direct 7-digit 100****
        c1, _ = _extract_candidate_ids([("1001234測試姓名", [("1001234", (20, 100)), ("測試姓名", (200, 100))])], 1920, 1080, scale=2.0)
        self.assertIn("1001234", c1)
        # Confusable O/I in 100****
        c2, _ = _extract_candidate_ids([("I0O1234測試", [("I0O1234", (20, 100))])], 1920, 1080, scale=2.0)
        self.assertIn("1001234", c2)
        # Split tokens "100" + "1234"
        c3, _ = _extract_candidate_ids([("1001234", [("100", (20, 100)), ("1234", (90, 100))])], 1920, 1080, scale=2.0)
        self.assertIn("1001234", c3)
        # Merged ID+CJK token with O/0 confusion ("O000123測試名")
        c4, tb4 = _extract_candidate_ids([("O000123測錯字", [("O000123測錯字", (20, 100))])], 1920, 1080, scale=2.0)
        self.assertIn("123", c4)

        # 4-tier verification: partial MingLiU bitmap name hit (only 1 of 3 chars) + strict sex/birth + tel
        mock_master = {
            "123": {
                "cid": "123",
                "k7": "0000123",
                "names": {"王測試"},
                "sex": {"0"},
                "birth": {"0550101"},
                "tel": {"0912345678"},
            },
            "999": {
                "cid": "999",
                "k7": "0000999",
                "names": {"林其他"},
                "sex": {"0"},
                "birth": {"0550101"},
                "tel": {"0987654321"},
            },
        }
        # 6-digit birth without leading zero also matches 0550101
        tf_ok = parse_title_fields("女  年齡:71.1.0  生日:550101  電話:0912-345678")
        self.assertEqual(verify_patient_candidates(c4, tb4, tf_ok, mock_master), ["123"])
        # Wrong birth strictly rejected even when ID matches
        tf_bad_birth = parse_title_fields("女  年齡:70.1.0  生日:0560101  電話:0912-345678")
        self.assertEqual(verify_patient_candidates(c4, tb4, tf_bad_birth, mock_master), [])
        # Wrong sex strictly rejected even when ID matches
        tf_bad_sex = parse_title_fields("男  年齡:71.1.0  生日:0550101  電話:0912-345678")
        self.assertEqual(verify_patient_candidates(c4, tb4, tf_bad_sex, mock_master), [])

    def test_lab_copy_module_and_js_formatter(self):
        mod = LabCopyModule()
        ctx = {
            "labs": [
                {"HDATE": "1151214", "HPANNL": "__", "HDSCP": "BT", "HVAL": "36.5", "HRESULT": ""},
                {"HDATE": "1151214", "HPANNL": "__", "HDSCP": "BP", "HVAL": "120/76", "HRESULT": ""},
                {"HDATE": "1151214", "HPANNL": "Z01401", "HDSCP": "Glucose_AC", "HVAL": "112", "HRESULT": "偏高"},
                {"HDATE": "1151214", "HPANNL": "Z01402", "HDSCP": "HbA1c", "HVAL": "6.5", "HRESULT": "偏高"},
                {"HDATE": "1151214", "HPANNL": "Z01301", "HDSCP": "Cholesterol", "HVAL": "182", "HRESULT": "正常"},
                {"HDATE": "1151214", "HPANNL": "Z01302", "HDSCP": "Triglyceride", "HVAL": "156", "HRESULT": "偏高"},
                {"HDATE": "1151214", "HPANNL": "Z01304", "HDSCP": "LDL-Cholesterol", "HVAL": "106", "HRESULT": "正常"},
                {"HDATE": "1151214", "HPANNL": "Z01B01", "HDSCP": "WBC", "HVAL": "6.8", "HRESULT": "正常"},
                {"HDATE": "1151214", "HPANNL": "Z01U18", "HDSCP": "WBC", "HVAL": "2-4", "HRESULT": "異常"},
                {"HDATE": "1151214", "HPANNL": "Z01U06", "HDSCP": "Glucose", "HVAL": "-", "HRESULT": "正常"},
                {"HDATE": "1150915", "HPANNL": "Z01301", "HDSCP": "Cholesterol", "HVAL": "198", "HRESULT": "正常"},
                {"HDATE": "1150915", "HPANNL": "Z01302", "HDSCP": "Triglyceride", "HVAL": "185", "HRESULT": "偏高"},
                {"HDATE": "1150915", "HPANNL": "Z01303", "HDSCP": "HDL-Cholesterol", "HVAL": "41", "HRESULT": "偏低"},
                {"HDATE": "1150915", "HPANNL": "Z01304", "HDSCP": "LDL-Cholesterol", "HVAL": "120", "HRESULT": "正常"},
                {"HDATE": "1150801", "HPANNL": "Z01420", "HDSCP": "TSH", "HVAL": "1.8", "HRESULT": "正常"},
            ],
        }
        res = mod.evaluate(ctx)
        dates = res["dates"]
        self.assertEqual([d["hdate"] for d in dates], ["1151214", "1150915", "1150801"])

        d0_items = {it["key"]: it for it in dates[0]["items"]}
        self.assertNotIn("BT", d0_items)
        self.assertNotIn("BP", d0_items)
        self.assertEqual(d0_items["AC"]["flag"], "H")
        self.assertEqual(d0_items["WBC"]["short"], "WBC")
        self.assertEqual(d0_items["U_WBC"]["short"], "U-WBC")
        self.assertEqual(d0_items["U_WBC"]["flag"], "A")
        self.assertEqual(d0_items["U_GLU"]["short"], "U-Glu")

        node = shutil.which("node")
        if not node:
            return
        js_path = (BASE_DIR / "ui" / "lab_formatter.js").as_posix()
        dates_json = json.dumps(dates, ensure_ascii=False)
        script = f"""
        const assert = require('assert');
        const L = require('{js_path}');
        const dates = {dates_json};
        // Single date shorthand with arrows and omitted missing HDL
        const quick = L.formatQuickPillCopy(dates);
        assert.strictEqual(quick, '1151214 Lab: AC 112↑, A1c 6.5%↑, TC 182, TG 156↑, LDL 106');
        // All items including urine disambiguation & WBC flag
        const all0 = L.formatSingleDate(dates[0], null, {{ showArrows: true }});
        assert.ok(all0.includes('WBC 6.8'));
        assert.ok(all0.includes('U-WBC 2-4*'));
        // Trend table skips TSH-only date 1150801 and uses '-' for missing HDL on 1151214
        const tbl = L.formatTrendTable(dates, ['TC', 'TG', 'HDL', 'LDL'], 3);
        const lines = tbl.split('\\n');
        assert.strictEqual(lines.length, 3);
        assert.ok(lines[0].trim().startsWith('TC'));
        assert.ok(lines[1].startsWith('1151214'));
        assert.ok(lines[1].includes(' - '));
        assert.ok(!lines[1].includes('↑'));
        assert.ok(lines[2].startsWith('1150915'));
        // Verify leading header padding is preserved when trimming trailing whitespace only
        const copiedTbl = tbl.replace(/[\\s\\r\\n]+$/, '');
        const copiedLines = copiedTbl.split('\\n');
        assert.ok(copiedLines[0].startsWith('       '));
        assert.strictEqual(copiedLines[0].length, copiedLines[1].length);
        assert.strictEqual(lines[0].length, lines[1].length);
        assert.strictEqual(lines[1].length, lines[2].length);
        // Latest date with only TSH/non-chronic falls back on quick copy
        const tshOnly = L.formatQuickPillCopy([dates[2]]);
        assert.strictEqual(tshOnly, '1150801 Lab: TSH 1.8');
        console.log('LAB_COPY_JS_OK');
        """
        proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
        self.assertIn("LAB_COPY_JS_OK", proc.stdout)

    def test_three_highs_detection(self):
        self.assertFalse(detect_three_highs(
            [{"LACD01": "J069", "LACD02": "", "LACD03": "", "LACD04": "", "LACD05": ""}],
            [],
        )["has_any"])
        th = detect_three_highs(
            [{"LACD01": "I10", "LACD02": "E11.9", "LACD03": "", "LACD04": "", "LACD05": ""}],
            [{"LACD_EXT": "E785"}],
        )
        self.assertTrue(th["has_any"])
        self.assertTrue(th["htn"] and th["dm"] and th["hld"])
        self.assertEqual(th["labels"], ["高血壓", "糖尿病", "高血脂"])

        th_icd9 = detect_three_highs(
            [{"LACD01": "272.4", "LACD02": "", "LACD03": "", "LACD04": "", "LACD05": ""}],
            [],
        )
        self.assertTrue(th_icd9["has_any"])
        self.assertEqual(th_icd9["labels"], ["高血脂"])

        # LABNO primary diagnosis + LACD01 secondary diagnosis (e.g., CAD primary + DM secondary)
        th_labno = detect_three_highs(
            [{"LABNO": "I10", "LACD01": "", "LACD02": "", "LACD03": "", "LACD04": "", "LACD05": ""}],
            [],
        )
        self.assertTrue(th_labno["htn"])

        mod = LipidNhi261Module()
        ctx_cad_dm = {
            "cid": "997",
            "k7": "0000997",
            "demographics": {"gender": "male", "gender_label": "男", "age": 62, "birth_roc": "0530101"},
            "labs": [],
            "dx_m": [{"IDATE": "1151216", "LABNO": "I25111", "LACD01": "E119", "LACD02": "N400", "LACD03": "", "LACD04": "", "LACD05": ""}],
            "dx_e": [],
            "rx": [],
            "drugs_master": {},
            "today": date(2026, 12, 16),
        }
        res_cad_dm = mod.evaluate(ctx_cad_dm)
        self.assertTrue(res_cad_dm["auto_risks"]["cad"]["checked"])
        self.assertTrue(res_cad_dm["auto_risks"]["dm"]["checked"])

    def test_locate_dx_box_covers_two_columns(self):
        from PIL import Image

        # Synthetic 1920x1080 WHT frame: olive dx grid (350..546), divider at 346, white bar at 550
        img = Image.new("RGB", (1920, 1080), (180, 210, 170))
        for x in range(0, 800):
            img.putpixel((x, 346), (120, 120, 120))
            for y in range(550, 560):
                img.putpixel((x, y), (255, 255, 255))
        box = _locate_dx_box(img, "ImageGrab")
        self.assertGreaterEqual(box[2], int(1920 * 0.40))
        self.assertGreaterEqual(box[3], int(1080 * 0.50))
        self.assertLessEqual(box[2], int(1920 * 0.42))

    def test_current_visit_three_highs_matcher(self):
        # Focused ICD-10/9 codes (including OCR-confused l10 / 110)
        r1 = match_current_visit_three_highs(["1 I10", "2 E11.9", "3 E78.5"])
        self.assertTrue(r1["has_any"] and r1["htn"] and r1["dm"] and r1["hld"])
        self.assertEqual(r1["labels"], ["高血壓", "糖尿病", "高血脂"])

        self.assertTrue(match_current_visit_three_highs(["l10"])["htn"])
        self.assertTrue(match_current_visit_three_highs(["110"])["htn"])
        self.assertTrue(match_current_visit_three_highs(["272.4"])["hld"])

        # Unfocused Chinese disease descriptions from CO07A / ICD10CM (including OCR spaces & Big5 truncation)
        r2 = match_current_visit_three_highs([
            "本 態 性 (原發性) 高 血 壓",
            "併有腎病表徵之第二型(非胰島素依賴型",
            "純高甘油脂血症",
        ])
        self.assertEqual(r2["labels"], ["高血壓", "糖尿病", "高血脂"])

        self.assertEqual(match_current_visit_three_highs(["第二型糖尿病，未伴有併發症"])["labels"], ["糖尿病"])
        self.assertEqual(match_current_visit_three_highs(["純高膽固醇血症"])["labels"], ["高血脂"])
        self.assertEqual(match_current_visit_three_highs(["混合型高血脂症"])["labels"], ["高血脂"])

        # Strict non-matches & false-positive exclusions
        non_matches = [
            "L10 天疱瘡",
            "J10 流感",
            "R03.0 血壓上升，非診斷為高血壓者",
            "R73.03 糖尿病前期",
            "E15 非糖尿病的低血糖性昏迷",
            "I27.0 原發性肺性高血壓",
            "Z83.42 家族性高膽固醇血症之家族史",
            "J06.9 急性上呼吸道感染",
            "E78.6 脂蛋白缺乏",
        ]
        for line in non_matches:
            res = match_current_visit_three_highs([line])
            self.assertFalse(res["has_any"], f"Unexpected match for: {line} -> {res}")

    def test_auto_window_state_machine_tray_and_card(self):
        visw_dir = resolve_visw_dir()
        ctrl = ClinicAssistantController(visw_dir, smoke_test=True)
        # Ensure pure state-machine test without real window
        ctrl.window = None

        no_3h = empty_three_highs()
        has_htn = {"has_any": True, "htn": True, "dm": False, "hld": False, "labels": ["高血壓"]}

        # 1. Starts hidden in System Tray; historical 三高 alone stays in tray
        self.assertTrue(ctrl._in_tray)
        ctrl._sync_auto_window_state({
            "status": "confirmed",
            "session_token": "tok-A",
            "current_three_highs": no_3h,
            "historical_three_highs": has_htn,
        })
        self.assertTrue(ctrl._in_tray)

        # Mid-visit 三高 appears on tok-A -> auto-restores & expands out of tray
        ctrl._sync_auto_window_state({
            "status": "confirmed",
            "session_token": "tok-A",
            "current_three_highs": has_htn,
            "historical_three_highs": has_htn,
        })
        self.assertFalse(ctrl._in_tray)
        self.assertEqual(ctrl._auto_expand_origin, "tray")

        # Same patient OCR flicker to no_3h must NOT collapse mid-visit
        ctrl._sync_auto_window_state({
            "status": "confirmed",
            "session_token": "tok-A",
            "current_three_highs": no_3h,
            "historical_three_highs": has_htn,
        })
        self.assertFalse(ctrl._in_tray)

        # Switching to another non-三高 patient auto-returns to System Tray
        ctrl._sync_auto_window_state({
            "status": "confirmed",
            "session_token": "tok-B",
            "current_three_highs": no_3h,
            "historical_three_highs": no_3h,
        })
        self.assertTrue(ctrl._in_tray)
        self.assertIsNone(ctrl._auto_expand_origin)

        # 2. Manual toggle_visibility opens and closes cleanly
        ctrl.toggle_visibility(from_user=True)
        self.assertFalse(ctrl._in_tray)
        ctrl.toggle_visibility(from_user=True)
        self.assertTrue(ctrl._in_tray)

        # 3. Returning to waiting list auto-returns back to System Tray
        ctrl._sync_auto_window_state({
            "status": "confirmed",
            "session_token": "tok-C",
            "current_three_highs": has_htn,
        })
        self.assertFalse(ctrl._in_tray)
        self.assertEqual(ctrl._auto_expand_origin, "tray")
        ctrl._sync_auto_window_state({"status": "no_chart"})
        self.assertTrue(ctrl._in_tray)
        self.assertIsNone(ctrl._auto_expand_origin)

        # 4. Manual dismissal on same patient prevents re-expanding; next patient resets
        ctrl._sync_auto_window_state({
            "status": "confirmed",
            "session_token": "tok-F",
            "current_three_highs": has_htn,
        })
        self.assertFalse(ctrl._in_tray)
        ctrl.minimize_to_tray(from_user=True)
        self.assertTrue(ctrl._in_tray)
        ctrl._sync_auto_window_state({
            "status": "confirmed",
            "session_token": "tok-F",
            "current_three_highs": has_htn,
        })
        self.assertTrue(ctrl._in_tray)  # still dismissed for tok-F

        ctrl._sync_auto_window_state({
            "status": "confirmed",
            "session_token": "tok-G",
            "current_three_highs": has_htn,
        })
        self.assertFalse(ctrl._in_tray)

    def test_global_hotkey_manager_loop(self):
        triggered = []
        hk = GlobalHotkeyManager(
            MOD_ALT | MOD_NOREPEAT,
            VK_SPACE,
            on_trigger=lambda: triggered.append(1),
            hotkey_id=42,
        )
        try:
            self.assertTrue(hk.start(), f"RegisterHotKey failed with error {hk.last_error}")
            self.assertTrue(hk.registered)
            self.assertIsNotNone(hk.thread_id)
            self.assertTrue(hk.trigger_for_test())
            deadline = time.monotonic() + 1.0
            while not triggered and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(len(triggered), 1)
        finally:
            hk.stop()
        self.assertFalse(hk.registered)
        self.assertIsNone(hk.thread_id)

    def test_expanded_card_size_reaches_screen_top(self):
        from unittest.mock import patch

        wa = (0, 0, 1920, 1032)
        self.assertEqual(get_expanded_size(wa), (540, 1032))

        visw_dir = resolve_visw_dir()
        ctrl = ClinicAssistantController(visw_dir, smoke_test=True)
        with patch("app.get_work_area", return_value=wa):
            x, y, w, h = ctrl._compute_card_rect()
            self.assertEqual((w, h), (540, 1032))
            self.assertEqual(y, 0)
            self.assertGreaterEqual(x, 0)
            self.assertLessEqual(x + w, 1920)

            # Legacy saved card_pos=(1483, 341) clamps safely inside work area & reaches top
            ctrl._card_pos = (1483, 341)
            lx, ly, lw, lh = ctrl._compute_card_rect()
            self.assertEqual((lw, lh), (540, 1032))
            self.assertEqual(ly, 0)
            self.assertEqual(lx, 1920 - 540)

    def test_unsaved_statin_matcher(self):
        drugs = {
            "OLIPI0": {"kdrug": "OLIPI0", "dno": "BC22890100", "datc": "C10AA05", "desc1": "Lipitor立普妥20mg", "desc2": "Lipitor原廠20mg", "display_name": "Lipitor立普妥20mg"},
            "OLIPI2": {"kdrug": "OLIPI2", "dno": "AC55952100", "datc": "C10AA05", "desc1": "Atoty亞妥悠20mg tab", "desc2": "Lipitor20mg/Atoty tab", "display_name": "Atoty亞妥悠20mg tab"},
            "OLIPI5": {"kdrug": "OLIPI5", "dno": "AC51598100", "datc": "C10AA05", "desc1": "ATOTY F.C.T 10mg", "desc2": "", "display_name": "ATOTY F.C.T 10mg"},
            "OTULI": {"kdrug": "OTULI", "dno": "BA25200100", "datc": "C10AA05", "desc1": "Tulip妥寧10mg", "desc2": "Tulip原廠10mg", "display_name": "Tulip妥寧10mg"},
            "OTULI1": {"kdrug": "OTULI1", "dno": "BC28789100", "datc": "C10AA05", "desc1": "Tulip妥寧(SDZ)10mg", "desc2": 'Tulip"SDZ"原廠10mg', "display_name": "Tulip妥寧(SDZ)10mg"},
            "OCRES": {"kdrug": "OCRES", "dno": "BC24597100", "datc": "C10AA07", "desc1": "Crestor冠脂妥5mg", "desc2": "Crestor原廠5mg", "display_name": "Crestor冠脂妥5mg"},
            "OROS0": {"kdrug": "OROS0", "dno": "BC24131100", "datc": "C10AA07", "desc1": "ROSUVASTATIN CALCIUM", "desc2": "CRESTOR 10MG FILM-COATED TABLE", "display_name": "ROSUVASTATIN CALCIUM"},
            "OROSU": {"kdrug": "OROSU", "dno": "AB57940100", "datc": "C10AA07", "desc1": "Rosulator利降脂10mg", "desc2": "Rosuvastatin(Crestor) 10mg", "display_name": "Rosulator利降脂10mg"},
            "OCADU0": {"kdrug": "OCADU0", "dno": "BC24391100", "datc": "C10BX03", "desc1": "複方Caduet脂脈優5;10mg", "desc2": "Caduet原廠5;10mg", "display_name": "複方Caduet脂脈優5;10mg"},
            "OPRAV": {"kdrug": "OPRAV", "dno": "AC48684100", "datc": "C10AA03", "desc1": "MECHOL勝脂40mg tab", "desc2": "PRAVASTATIN永信40mg tab", "display_name": "MECHOL勝脂40mg tab"},
            "EZE0": {"kdrug": "EZE0", "dno": "BC24250100", "datc": "C10BA02", "desc1": "SIMA+EZETIMIBE", "desc2": "(釋)VYTORIN TABLETS 10/20MG", "display_name": "SIMA+EZETIMIBE"},
            "OVYTO": {"kdrug": "OVYTO", "dno": "B024252100", "datc": "C10BA02", "desc1": "Vytorin維妥力10;10mg", "desc2": "Vytorin維妥力10;10mg", "display_name": "Vytorin維妥力10;10mg"},
            "OAMAR1": {"kdrug": "OAMAR1", "dno": "AB58071100", "datc": "A10BD02", "desc1": "Glimet利控糖2;500mg", "desc2": "複方AmarylM/Glimet2;500mg", "display_name": "Glimet利控糖2;500mg"},
            "OFENO": {"kdrug": "OFENO", "dno": "BC23770100", "datc": "C10AB05", "desc1": "Lipanthyl弗尼利脂寧160mg", "desc2": "", "display_name": "Lipanthyl弗尼利脂寧160mg"},
            "ONYST": {"kdrug": "ONYST", "dno": "A012345100", "datc": "A07AA02", "desc1": "Nystatin 50萬單位", "desc2": "", "display_name": "Nystatin"},
        }
        # Exact KDRUG + OCR O/0 confusable + Tulip SDZ disambiguation + TG/Nystatin exclusion
        h1 = match_unsaved_lipid_drugs(["OLIPIO Lipitor立普妥20mg", "Lipanthyl", "Nystatin"], drugs)
        self.assertEqual([(x["kdrug"], x["track"]) for x in h1], [("OLIPI0", "table1")])

        h2 = match_unsaved_lipid_drugs(["Crestor冠脂妥5mg"], drugs)
        self.assertEqual([(x["kdrug"], x["track"]) for x in h2], [("OCRES", "table2")])

        h3 = match_unsaved_lipid_drugs(["Tulip妥寧(SDZ)10mg", "Atoty亞妥悠20mg tab"], drugs)
        self.assertEqual([(x["kdrug"], x["track"]) for x in h3], [("OTULI1", "table1"), ("OLIPI2", "table2")])

        h4 = match_unsaved_lipid_drugs(["ROSUVASTATIN CALCIUM", "Vytorin維妥力"], drugs)
        self.assertEqual([(x["kdrug"], x["track"]) for x in h4], [("OROS0", "table1"), ("OVYTO", "combo_6w")])

        # Combo-prefix regression: non-lipid "複方" drugs must NEVER falsely trigger OCADU0 (Caduet)
        h_combo = match_unsaved_lipid_drugs(
            ["Glucophage原廠500mg", "複方AmarylM/Glimet2;500mg", "Forxiga 10mg", 'Tulip"SDZ"原廠10mg'],
            drugs,
        )
        self.assertEqual([(x["kdrug"], x["track"]) for x in h_combo], [("OTULI1", "table1")])
        self.assertEqual(
            match_unsaved_lipid_drugs(
                ["複方AmarylM/Glimet2;500mg", "Landuet帝脈複方10;25mg", "甘草止咳複方糖漿120ml"],
                drugs,
            ),
            [],
        )
        # Genuine Caduet still matches OCADU0 (table2)
        for cad_line in ("複方Caduet脂脈優5;10mg", "Caduet原廠5;10mg"):
            hc = match_unsaved_lipid_drugs([cad_line], drugs)
            self.assertEqual([(x["kdrug"], x["track"]) for x in hc], [("OCADU0", "table2")])

        # DDESC2 disambiguation & row-numbered focused KDRUG
        for line, expected in [
            ("Rosuvastatin(Crestor) 10mg", ("OROSU", "table2")),
            ("CRESTOR 10MG FILM-COATED TABLE", ("OROS0", "table1")),
            ("Crestor原廠5mg", ("OCRES", "table2")),
            ("PRAVASTATIN永信40mg tab", ("OPRAV", "table1")),
            ("(釋)VYTORIN TABLETS 10/20MG", ("EZE0", "combo_6w")),
            ("1 OTULI1", ("OTULI1", "table1")),
        ]:
            hm = match_unsaved_lipid_drugs([line], drugs)
            self.assertEqual([(x["kdrug"], x["track"]) for x in hm], [expected], f"Mismatch for {line!r}")

    def test_toast_hover_pause_and_3s_leave_timeout(self):
        from unittest.mock import patch

        class _FakeForm:
            IsDisposed = False
            Opacity = 0.0
            hidden = False

            def Hide(self):
                self.hidden = True

        class _FakeTimer:
            def Stop(self):
                pass

        mgr = ToastBubbleManager(lambda fn, sync=False: fn())
        mgr._form = _FakeForm()
        mgr._timer = _FakeTimer()
        mgr._phase = "hold"
        mgr._hold_ms = 5000
        mgr._phase_start = 100.0
        mgr._current_opacity = mgr.TARGET_OPACITY

        hovered = [True]
        mgr._is_cursor_over_bubble = lambda: hovered[0]

        with patch("core.toast_bubble.time.monotonic", return_value=110.0):
            mgr._on_tick_on_ui()
        self.assertEqual(mgr._phase, "hold")
        self.assertTrue(mgr._was_hovered)
        self.assertEqual(mgr._phase_start, 110.0)

        # Mouse leaves at t=110.5 -> hold timer switches to 3s from t=110.5
        hovered[0] = False
        with patch("core.toast_bubble.time.monotonic", return_value=110.5):
            mgr._on_tick_on_ui()
        self.assertEqual(mgr._phase, "hold")
        self.assertEqual(mgr._hold_ms, 3000)

        # At 2.5s after leave (113.0), still holding
        with patch("core.toast_bubble.time.monotonic", return_value=113.0):
            mgr._on_tick_on_ui()
        self.assertEqual(mgr._phase, "hold")

        # At 3.1s after leave (113.6), enters fade_out
        with patch("core.toast_bubble.time.monotonic", return_value=113.6):
            mgr._on_tick_on_ui()
        self.assertEqual(mgr._phase, "fade_out")

        # Moving cursor back during fade_out rescues back into fade_in
        hovered[0] = True
        with patch("core.toast_bubble.time.monotonic", return_value=113.7):
            mgr._on_tick_on_ui()
        self.assertEqual(mgr._phase, "fade_in")


class TestReadOnlyClinicIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.visw_dir = resolve_visw_dir()
        cls.store = DbfStore(cls.visw_dir)
        cls.mod = LipidNhi261Module()

    def _find_cid_by_probe_hmac(self, expected_tag: str) -> str | None:
        key_path = Path(r"D:\.codex-visw-readcheck-a09751\key.tmp")
        if not key_path.exists():
            return None
        key = key_path.read_bytes()
        master = self.store.get_master()
        for cid in master:
            if hmac.new(key, cid.encode(), hashlib.sha256).hexdigest()[:24] == expected_tag:
                return cid
        return None

    def test_clinic_drugs_and_patient_ab_anonymized(self):
        drugs = self.store.get_drug_master()
        lipid_cnt = sum(1 for d in drugs.values() if classify_drug(d) == "lipid")
        dm_cnt = sum(1 for d in drugs.values() if classify_drug(d) == "dm")
        self.assertGreaterEqual(lipid_cnt, 15)
        self.assertGreaterEqual(dm_cnt, 20)

        expected_tracks = {
            "OLIPI0": "table1",      # BC22890100 Lipitor 20mg
            "OTULI1": "table1",      # BC28789100 Tulip SDZ 10mg
            "OROS0": "table1",       # BC24131100 Crestor 10mg
            "OLIVA": "table1",       # BC25350100 Livalo 2mg
            "OPRAV": "table1",       # AC48684100 Mechol 40mg
            "OROSU": "table2",       # AB57940100 Rosulator 10mg
            "OCRES": "table2",       # BC24597100 Crestor 5mg
            "OTULI": "table2",       # BA25200100 Tulip 10mg
            "OCADU0": "table2",      # BC24391100 Caduet 5/10mg
            "OZOCO2": "table2",      # AC49841100 Simpotin 20mg
            "OLOVA1": "table2",      # AC39307100 Delipic 20mg
            "OLIPI3": "table2",      # A049226100 -> AC49226100 family match (Anxolightor 20mg)
            "OLIPI4": "table2",      # AB55272100 -> AC55272100 family match (Atorva 10mg)
            "DGQUES": "resin",       # A034796127 Questran (C10AC01)
            "OFENO": "tg",           # BC23770100 Lipanthyl 160mg
            "OEZET": "ezetimibe_6w", # BC24058100 Ezetrol 10mg
            "OVYTO": "combo_6w",     # B024252100 Vytorin 10/10mg
        }
        for kd, exp in expected_tracks.items():
            self.assertIn(kd, drugs)
            self.assertEqual(classify_lipid_track(drugs[kd])["track"], exp, f"track mismatch for {kd}")

        # Exhaustive CO09D check: 0 false positives across all non-cholesterol drugs (KDRUG, desc1, desc2, normalized)
        chol_kds = {
            k.strip().upper()
            for k, v in drugs.items()
            if classify_drug(v) == "lipid" and classify_lipid_track(v)["track"] not in ("tg", "unknown")
        }
        fp_hits = []
        for kd, v in drugs.items():
            if kd.strip().upper() in chol_kds:
                continue
            for fn, txt in (
                ("KDRUG", kd),
                ("desc1", v["desc1"]),
                ("desc2", v["desc2"]),
                ("norm1", normalize_text(v["desc1"])),
                ("norm2", normalize_text(v["desc2"])),
            ):
                if not txt:
                    continue
                hits = match_unsaved_lipid_drugs([txt], drugs)
                if hits:
                    fp_hits.append((kd, fn, [h["kdrug"] for h in hits]))
        self.assertEqual(fp_hits, [], f"Unexpected CO09D false positives: {fp_hits[:5]}")

        # All 14 active clinic cholesterol drugs must self-match 1-to-1 on KDRUG, desc1, and desc2
        active_14 = (
            "OCRES", "OLIVA", "OLIPI0", "OPRAV", "OTULI1", "OROSU", "OCADU0",
            "OEZET", "OZOCO2", "OTULI", "OLOVA1", "OLOVA2", "OPRAV2", "EZE0",
        )
        for kd in active_14:
            v = drugs[kd]
            for fn, txt in (("KDRUG", kd), ("desc1", v["desc1"]), ("desc2", v["desc2"])):
                if not txt:
                    continue
                got = [h["kdrug"] for h in match_unsaved_lipid_drugs([txt], drugs)]
                self.assertEqual(got, [kd], f"Active drug {kd} {fn} mismatch -> {got}")

        # Formulary combo-Rx regression: OMETF1 + OAMAR1 ("複方...") + OFORX + OTULI1 -> only OTULI1 (never OCADU0)
        combo_rx_kds = [k for k in ("OMETF1", "OAMAR1", "OFORX", "OTULI1") if k in drugs]
        if len(combo_rx_kds) == 4:
            for field in ("desc1", "desc2"):
                ocr_sim = [drugs[k][field] for k in combo_rx_kds if drugs[k].get(field)]
                matched_kds = [h["kdrug"] for h in match_unsaved_lipid_drugs(ocr_sim, drugs)]
                self.assertEqual(matched_kds, ["OTULI1"])

        cid_a = self._find_cid_by_probe_hmac("a2ab9871b56e7f786fb2e71b")
        cid_b = self._find_cid_by_probe_hmac("0322cc5a325c0b7c9c025fcf")
        if cid_a is None or cid_b is None:
            self.skipTest("local probe key.tmp not present on this machine")

        t0 = time.perf_counter()
        ctx_a = build_patient_context(self.store, cid_a)
        cold_ms = (time.perf_counter() - t0) * 1000
        res_a = self.mod.evaluate(ctx_a)

        t1 = time.perf_counter()
        ctx_a_warm = build_patient_context(self.store, cid_a)
        warm_ms = (time.perf_counter() - t1) * 1000
        self.assertIsNotNone(ctx_a_warm)

        res_b = self.mod.evaluate(build_patient_context(self.store, cid_b))
        s2_a = Sglt2iNhiModule().evaluate(ctx_a)
        self.assertIn("hasDM", s2_a["auto_flags"])
        self.assertIn("egfr", s2_a["labs"])

        # Verify a real female (MSEX=='0') 100**** chart resolves gender='female'
        master = self.store.get_master()
        female_100 = next((c for c, rec in master.items() if c.startswith("100") and len(c) == 7 and rec["primary_sex"] == "0"), None)
        self.assertIsNotNone(female_100)
        ctx_f100 = build_patient_context(self.store, female_100)
        self.assertEqual(ctx_f100["demographics"]["gender"], "female")
        self.assertEqual(ctx_f100["demographics"]["gender_label"], "女")

        # Verify partial MingLiU 16px name OCR (only 1 of 3 chars) resolves uniquely with strict title sex/birth/tel
        sample_cid, rec_sample = next(
            (
                (c, rec)
                for c, rec in master.items()
                if rec["names"]
                and len(next(iter(rec["names"]))) >= 3
                and len(rec["primary_birth"]) >= 5
                and any(len(t) >= 6 for t in rec["tel"])
            ),
            (None, None),
        )
        self.assertIsNotNone(sample_cid)
        nm_sample = next(iter(rec_sample["names"]))
        mid_char = nm_sample[len(nm_sample) // 2]
        tel_sample = next(t for t in rec_sample["tel"] if len(t) >= 6)
        sex_lbl_sample = "女" if ("0" in rec_sample["sex"] or "2" in rec_sample["sex"]) else "男"
        tf_sample = parse_title_fields(
            f"{sex_lbl_sample}  年齡:60.0.0  生日:{rec_sample['primary_birth']}  電話:{tel_sample}"
        )
        self.assertEqual(
            verify_patient_candidates({sample_cid}, f"{rec_sample['k7']} 誤{mid_char}誤", tf_sample, master),
            [sample_cid],
        )

        self.assertEqual(len(res_a["lipids"]), 3)
        self.assertEqual(len(res_b["lipids"]), 17)
        self.assertLess(warm_ms, 50.0)
        # Print only non-PII structural & timing metrics
        print(json.dumps({
            "clinic_lipid_drugs": lipid_cnt,
            "clinic_dm_drugs": dm_cnt,
            "patient_a_lipid_dates": len(res_a["lipids"]),
            "patient_b_lipid_dates": len(res_b["lipids"]),
            "cold_lookup_ms": round(cold_ms, 1),
            "warm_lookup_ms": round(warm_ms, 1),
        }, ensure_ascii=False))

    def test_live_wht_tracker_poll_anonymized(self):
        tracker = WhtTracker(self.store)
        try:
            res = tracker.poll()
            self.assertIn(res["status"], ("confirmed", "no_chart"))
            print(json.dumps({"live_poll_status": res["status"], "reason": res["reason"]}, ensure_ascii=False))
        finally:
            tracker.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
