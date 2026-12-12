(function (globalScope) {
  'use strict';

  function toNumOrNull(val) {
    if (val === null || val === undefined || val === '') return null;
    const n = Number(val);
    return Number.isFinite(n) && n >= 0 ? n : null;
  }

  function evaluateAll(state) {
    const egfr = toNumOrNull(state && state.egfr);
    const uacr = toNumOrNull(state && state.uacr);
    const lvef = toNumOrNull(state && state.lvef);

    const hasDM = Boolean(state && state.hasDM);
    const hasMetformin = Boolean(state && state.hasMetformin);
    const hasGLP1 = Boolean(state && state.hasGLP1);
    const hasAceiArb4w = Boolean(state && state.hasAceiArb4w);
    const hasHF = Boolean(state && state.hasHF);
    const inCKDPlan = Boolean(state && state.inCKDPlan);
    const isContinuingSglt2 = Boolean(state && state.isContinuingSglt2);
    const isT1DM = Boolean(state && state.isT1DM);
    const ckdExclusions = (state && state.ckdExclusions) || [];

    let safetyAlert = '';
    if (egfr !== null && egfr < 15) {
      safetyAlert = `eGFR ${egfr} < 15：依健保 2.16 規定應予停藥／不建議起始 SGLT2i。`;
    } else if (egfr !== null && egfr < 20 && !isContinuingSglt2) {
      safetyAlert = `eGFR ${egfr} < 20：仿單與健保不建議起始 SGLT2i 治療。`;
    }

    // 1. T2DM pathway
    let t2dm = { eligible: false, label: '第二型糖尿病', status: '未達標準', reason: '' };
    if (isT1DM) {
      t2dm.reason = '第1型糖尿病不適用健保 SGLT2i 給付。';
    } else if (!hasDM) {
      t2dm.reason = '未勾選第二型糖尿病 (T2DM)。';
    } else if (hasGLP1) {
      t2dm.reason = '不可與健保給付 GLP-1 RA 併用。';
    } else if (!hasMetformin) {
      t2dm.reason = '需先使用過最大耐受劑量 Metformin。';
    } else if (egfr === null) {
      t2dm.status = '資料待補';
      t2dm.reason = '請補填 eGFR 數值（需 ≥ 30）。';
    } else if (egfr < 30 && !(isContinuingSglt2 && egfr >= 20)) {
      t2dm.reason = `eGFR ${egfr} < 30，未達 T2DM 起始標準。`;
    } else {
      t2dm.eligible = true;
      t2dm.status = '符合給付';
      t2dm.reason = isContinuingSglt2 && egfr < 30
        ? `續用中 (eGFR ${egfr})，請留意腎功變化；口服降糖成分至多 4 種。`
        : `eGFR ${egfr} ≥ 30 且已用 Metformin（口服降糖成分至多 4 種）。`;
    }

    // 2. CKD pathway (NHI 2.16.2)
    let ckd = { eligible: false, label: '慢性腎臟病 (CKD)', status: '未達標準', reason: '' };
    if (isT1DM || ckdExclusions.length > 0) {
      ckd.reason = `具健保排除條件：${ckdExclusions.join('、') || '第1型糖尿病'}。`;
    } else if (egfr === null || uacr === null) {
      ckd.status = '資料待補';
      const miss = [egfr === null ? 'eGFR (25–60)' : null, uacr === null ? 'UACR (200–5000)' : null]
        .filter(Boolean).join('、');
      ckd.reason = `請補填 ${miss}。`;
    } else if (egfr < 25 || egfr > 60) {
      ckd.reason = `eGFR ${egfr} 未落於 25–60 區間。`;
    } else if (uacr < 200 || uacr > 5000) {
      ckd.reason = `UACR ${uacr} 未落於 200–5000 mg/g 區間。`;
    } else if (!hasAceiArb4w || !inCKDPlan) {
      const need = [
        !hasAceiArb4w ? '穩定 ACEI/ARB ≥ 4週' : null,
        !inCKDPlan ? '加入 Early-CKD / Pre-ESRD 計畫' : null,
      ].filter(Boolean).join('、');
      ckd.reason = `數值符合，尚缺：${need}。`;
    } else {
      ckd.eligible = true;
      ckd.status = '符合給付';
      ckd.reason = `eGFR ${egfr}、UACR ${uacr}，且已用 ACEI/ARB ≥ 4週並加入照護計畫。`;
    }

    // 3. Heart Failure pathway (NHI 2.16.1)
    let hf = { eligible: false, label: '心臟衰竭 (HF)', status: '未達標準', reason: '' };
    if (egfr !== null && egfr < 20 && !isContinuingSglt2) {
      hf.reason = `eGFR ${egfr} < 20，不建議起始。`;
    } else if (lvef === null) {
      hf.status = hasHF ? '資料待補' : '未達標準';
      hf.reason = hasHF ? '已勾選心衰條件，請填入 LVEF %（需 ≤ 49%）。' : '未填入 LVEF % 且未勾選心衰治療條件。';
    } else if (lvef > 49) {
      hf.reason = `LVEF ${lvef}% > 49%，未達給付標準。`;
    } else if (!hasHF) {
      hf.reason = `LVEF ${lvef}% ≤ 49%，尚需確認 NYHA II-IV 及 ACEI/ARB/ARNI + BB ≥ 4週。`;
    } else {
      hf.eligible = true;
      hf.status = '符合給付';
      hf.reason = lvef <= 40
        ? `HFrEF (LVEF ${lvef}% ≤ 40%) 且完成標準治療 ≥ 4週。`
        : `HFmrEF (LVEF ${lvef}% 41–49%)，需曾因心衰住院或心臟專科診斷。`;
    }

    const approvedList = [];
    if (t2dm.eligible) approvedList.push('DM');
    if (ckd.eligible) approvedList.push('CKD');
    if (hf.eligible) approvedList.push('HF');

    const overallEligible = approvedList.length > 0 && !(egfr !== null && egfr < 15);
    const overallStatus = (egfr !== null && egfr < 15)
      ? '停藥警示'
      : overallEligible
        ? `符合給付 (${approvedList.join('/')})`
        : '未達標準';

    const pillSummary = (egfr !== null && egfr < 15)
      ? `SGLT2 停藥・GFR ${egfr}`
      : overallEligible
        ? `SGLT2 符合(${approvedList.join('/')})`
        : `SGLT2 未達・${egfr !== null ? 'GFR ' + egfr : '缺GFR'}`;

    return {
      overallEligible,
      approvedList,
      approvedCount: approvedList.length,
      overallStatus,
      safetyAlert,
      pathways: { t2dm, ckd, hf },
      pillSummary,
      egfr,
      uacr,
      lvef,
    };
  }

  const api = { evaluateAll };
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  } else {
    globalScope.Sglt2iRules = api;
  }
})(typeof window !== 'undefined' ? window : globalThis);
