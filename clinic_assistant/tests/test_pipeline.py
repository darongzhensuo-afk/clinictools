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
from core.wht_tracker import WhtTracker  # noqa: E402
from modules.lipid_nhi_261 import LipidNhi261Module, classify_drug, classify_lipid_track  # noqa: E402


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
