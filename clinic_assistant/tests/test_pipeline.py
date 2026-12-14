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

from core.config import resolve_visw_dir  # noqa: E402
from core.dbf_store import DbfStore  # noqa: E402
from core.patient_context import build_patient_context  # noqa: E402
from core.wht_tracker import WhtTracker, _extract_candidate_ids, parse_title_fields  # noqa: E402
from modules.lab_copy import LabCopyModule  # noqa: E402
from modules.lipid_nhi_261 import LipidNhi261Module, classify_drug, classify_lipid_track  # noqa: E402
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

        # Case 2: Single abnormal eGFR (no N18) -> CKD unchecked with hint; DM by Rx only; N186 dialysis warning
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
        self.assertTrue(res2["auto_risks"]["ckd"]["checked"])
        self.assertTrue(res2["dialysis_warning"])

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
        // Verify equal column alignment across header & rows
        assert.strictEqual(lines[0].length, lines[1].length);
        assert.strictEqual(lines[1].length, lines[2].length);
        // Latest date with only TSH/non-chronic falls back on quick copy
        const tshOnly = L.formatQuickPillCopy([dates[2]]);
        assert.strictEqual(tshOnly, '1150801 Lab: TSH 1.8');
        console.log('LAB_COPY_JS_OK');
        """
        proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
        self.assertIn("LAB_COPY_JS_OK", proc.stdout)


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
            "OFENO": "tg",           # BC23770100 Lipanthyl 160mg
            "OEZET": "ezetimibe_6w", # BC24058100 Ezetrol 10mg
            "OVYTO": "combo_6w",     # B024252100 Vytorin 10/10mg
        }
        for kd, exp in expected_tracks.items():
            self.assertIn(kd, drugs)
            self.assertEqual(classify_lipid_track(drugs[kd])["track"], exp, f"track mismatch for {kd}")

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
