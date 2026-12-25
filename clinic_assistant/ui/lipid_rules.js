(function (globalScope) {
  'use strict';

  const LIPID_FIELDS = ['tc', 'tg', 'hdl', 'ldl'];
  const FIELD_LIMITS = { tc: 1000, tg: 10000, hdl: 300, ldl: 1000 };

  function toNumOrNull(val) {
    if (val === null || val === undefined || val === '') return null;
    const n = Number(val);
    return Number.isFinite(n) && n >= 0 ? n : null;
  }

  function resolveLipids(raw) {
    const values = {
      tc: toNumOrNull(raw && raw.tc),
      tg: toNumOrNull(raw && raw.tg),
      hdl: toNumOrNull(raw && raw.hdl),
      ldl: toNumOrNull(raw && raw.ldl),
      calculatedId: null,
      error: '',
    };

    for (const f of LIPID_FIELDS) {
      if (values[f] !== null && values[f] > FIELD_LIMITS[f]) {
        values.error = '請確認血脂數值與輸入範圍。';
        return values;
      }
    }

    const missing = LIPID_FIELDS.filter(f => values[f] === null);
    if (missing.length !== 1) return values;

    const field = missing[0];
    if (values.tg !== null && values.tg >= 400) {
      values.error = 'TG ≥ 400 mg/dL，無法使用 Friedewald 公式。請填入缺少的實測值。';
      return values;
    }

    let estimate;
    switch (field) {
      case 'ldl': estimate = values.tc - values.hdl - values.tg / 5; break;
      case 'tc':  estimate = values.ldl + values.hdl + values.tg / 5; break;
      case 'hdl': estimate = values.tc - values.ldl - values.tg / 5; break;
      case 'tg':  estimate = (values.tc - values.ldl - values.hdl) * 5; break;
    }

    const rounded = Math.round(estimate * 10) / 10;
    if (estimate < 0 || rounded > FIELD_LIMITS[field] || (field === 'tg' && rounded >= 400)) {
      values.error = '三項數值無法推算出有效的第四項，請核對檢驗報告。';
      return values;
    }

    values[field] = rounded;
    values.calculatedId = field;
    return values;
  }

  function lowHdl(hdl, gender, table) {
    const threshold = table === 1 && gender === 'female' ? 50 : 40;
    return hdl < threshold;
  }

  function calculateOldCore(data) {
    const {
      cad, cvd, carotid, pad, dm, age, gender, menopause, htn, smoker, earlyCad,
      lowHdlChecked, tc, ldl, hdl,
    } = data;

    // Per NHI 2.6.1 Table 2, CVD covers atherosclerotic CAD and ischemic cerebrovascular disease (incl. symptomatic carotid stenosis).
    const hasCvdOrDm = Boolean(cad || cvd || carotid || dm);
    const hasCarotidOnly = Boolean(carotid && !cad && !cvd && !dm);
    const padOnlyWarning = Boolean(pad && !hasCvdOrDm);
    const hdlRisk = hdl === null ? Boolean(lowHdlChecked) : lowHdl(hdl, gender, 2);
    const ageRisk = (gender === 'male' && age >= 45) || (gender === 'female' && (age >= 55 || Boolean(menopause)));

    let rfCount = 0;
    if (htn) rfCount++;
    if (smoker) rfCount++;
    if (earlyCad) rfCount++;
    if (hdlRisk) rfCount++;
    if (ageRisk) rfCount++;

    let category = '';
    let tcThreshold = null;
    let ldlThreshold = 190;
    let tcTarget = null;
    let ldlTarget = 160;
    let lifestyleNeeded = true;

    if (hasCvdOrDm) {
      category = '第一類（心血管疾病／DM）';
      tcThreshold = 160;
      ldlThreshold = 100;
      tcTarget = 160;
      ldlTarget = 100;
      lifestyleNeeded = false;
    } else if (rfCount >= 2) {
      category = `第二類（≥2項危險因子・${rfCount}項）`;
      tcThreshold = 200;
      ldlThreshold = 130;
      tcTarget = 200;
      ldlTarget = 130;
      lifestyleNeeded = true;
    } else if (rfCount === 1) {
      category = '第三類（1項危險因子）';
      tcThreshold = 240;
      ldlThreshold = 160;
      tcTarget = 240;
      ldlTarget = 160;
      lifestyleNeeded = true;
    } else {
      category = '第四類（0項危險因子）';
      tcThreshold = null;
      ldlThreshold = 190;
      tcTarget = null;
      ldlTarget = 160;
      lifestyleNeeded = true;
    }

    const tcPass = tcThreshold !== null && tc !== null && tc >= tcThreshold;
    const ldlPass = ldl !== null && ldl >= ldlThreshold;
    const eligible = tcPass || ldlPass;

    let passReason = '';
    if (tcThreshold === null) {
      if (ldl === null) passReason = '尚無 LDL-C 檢驗值（0項因子僅認 LDL-C ≥ 190）';
      else if (ldlPass) passReason = `目前 LDL-C ${ldl} ≥ 190，符合給付`;
      else passReason = `目前 LDL-C ${ldl}，未達起始門檻 190`;
    } else {
      if (tcPass && ldlPass) passReason = `TC ${tc} ≥ ${tcThreshold} 且 LDL-C ${ldl} ≥ ${ldlThreshold}，符合給付`;
      else if (ldlPass) passReason = `LDL-C ${ldl} ≥ ${ldlThreshold}，符合給付`;
      else if (tcPass) passReason = `TC ${tc} ≥ ${tcThreshold}，符合給付`;
      else if (tc === null && ldl === null) passReason = '尚無 TC 與 LDL-C 檢驗值，可於下方輸入外院數值';
      else if (ldl === null) passReason = `TC ${tc}（< ${tcThreshold}），尚無 LDL-C 檢驗值`;
      else if (tc === null) passReason = `LDL-C ${ldl}（< ${ldlThreshold}），尚無 TC 檢驗值`;
      else passReason = `目前 TC ${tc}（< ${tcThreshold}）且 LDL-C ${ldl}（< ${ldlThreshold}），未達標準`;
    }
    if (hasCarotidOnly) {
      passReason += '（有症狀頸動脈狹窄須由神經科醫師確立）';
    }
    if (padOnlyWarning) {
      passReason += '；另注意表二未單獨明列 PAD，建議核對合併症或改用表一品項';
    }

    return {
      category,
      tcThreshold,
      ldlThreshold,
      tcTarget,
      ldlTarget,
      lifestyleNeeded,
      eligible,
      passReason,
      rfCount,
      hasAscvdOrDm: hasCvdOrDm,
      hasCarotidOnly,
      padOnlyWarning,
      hdlRisk,
      ageRisk,
    };
  }

  function calculateNewCore(data) {
    const {
      cad, acs, pci, mi1y, miRecurrent, multivesselCad, pad, carotid, plaque,
      cvd, dm, ckd, cac, age, gender, htn, smoker, earlyCad, lowHdlChecked,
      metabolicSyndrome, hasBaselineLdl190, ldl, hdl,
    } = data;

    const hdlRisk = hdl === null ? Boolean(lowHdlChecked) : lowHdl(hdl, gender, 1);
    const ageRisk = (gender === 'male' && age >= 45) || (gender === 'female' && age >= 55);

    let rfCount = 0;
    if (htn) rfCount++;
    if (ageRisk) rfCount++;
    if (earlyCad) rfCount++;
    if (hdlRisk) rfCount++;
    if (smoker) rfCount++;
    if (metabolicSyndrome) rfCount++;

    const hasCad = Boolean(cad || acs || pci || mi1y || miRecurrent || multivesselCad);
    const hasAscvd = Boolean(hasCad || cvd || pad || carotid || plaque);
    const extreme = Boolean(
      (hasCad && (mi1y || miRecurrent || multivesselCad || (acs && dm) || pad || carotid)) ||
      (pad && (hasCad || carotid))
    );
    const veryHigh = !extreme && hasAscvd;
    const high = !extreme && !veryHigh && Boolean(dm || ckd || cac || hasBaselineLdl190 || (ldl !== null && ldl >= 190));

    let category = '';
    let ldlThreshold = 160;
    let ldlTarget = 160;
    let nonHdlTarget = null;
    let lifestyleNeeded = true;

    if (extreme) {
      category = '極高風險（Extreme）';
      ldlThreshold = 55; ldlTarget = 55; nonHdlTarget = 85; lifestyleNeeded = false;
    } else if (veryHigh) {
      category = '非常高風險（Very High）';
      ldlThreshold = 70; ldlTarget = 70; nonHdlTarget = 100; lifestyleNeeded = false;
    } else if (high) {
      category = (!dm && !ckd && !cac && hasBaselineLdl190 && (ldl === null || ldl < 190))
        ? '高風險（基線 LDL ≥ 190）'
        : '高風險（High）';
      ldlThreshold = 100; ldlTarget = 100; nonHdlTarget = 130; lifestyleNeeded = false;
    } else if (rfCount >= 2) {
      category = `中風險（${rfCount}項危險因子）`;
      ldlThreshold = 115; ldlTarget = 115; nonHdlTarget = 145; lifestyleNeeded = true;
    } else if (rfCount === 1) {
      category = '低風險（1項危險因子）';
      ldlThreshold = 130; ldlTarget = 130; nonHdlTarget = 160; lifestyleNeeded = true;
    } else {
      category = '一般風險（0項危險因子）';
      ldlThreshold = 160; ldlTarget = 160; nonHdlTarget = null; lifestyleNeeded = true;
    }

    const eligible = ldl !== null && ldl >= ldlThreshold;
    const passReason = ldl === null
      ? '尚無 LDL-C 檢驗值，可於下方輸入外院數值'
      : eligible
        ? `目前 LDL-C ${ldl} ≥ ${ldlThreshold} mg/dL，符合給付`
        : `目前 LDL-C ${ldl} mg/dL，未達起始門檻 ${ldlThreshold}`;

    return {
      category,
      ldlThreshold,
      ldlTarget,
      nonHdlTarget,
      lifestyleNeeded,
      eligible,
      passReason,
      rfCount,
      extreme,
      veryHigh,
      high,
      hdlRisk,
      ageRisk,
    };
  }

  function evaluateTgCore(tg, tc, hdl, hasCvdOrDm) {
    if (tg === null) {
      return {
        statusText: '未檢 TG',
        cls: 'pending',
        detail: '缺少 TG 數值，無法判定三酸甘油脂給付。',
      };
    }

    const ratio = (tc !== null && hdl !== null && hdl > 0) ? (tc / hdl) : null;
    const tgRatioOrHdlCriterion = hdl !== null && (hdl < 40 || (ratio !== null && ratio > 5));

    if (tg >= 500) {
      return {
        statusText: '符合 TG 給付 (≥500)',
        cls: 'eligible',
        detail: hasCvdOrDm
          ? 'TG ≥ 500 防範急性胰臟炎，藥物與非藥物可並行（健保目標 < 200）。'
          : 'TG ≥ 500 防範急性胰臟炎，藥物與非藥物可並行（無 CVD 健保目標 < 500，臨床建議 < 200）。',
      };
    }

    if (tg >= 200) {
      if (tc === null || hdl === null) {
        return {
          statusText: 'TG 資料待補 (200–499)',
          cls: 'incomplete',
          detail: 'TG 200–499 需有 TC 與 HDL-C 判定 TC/HDL-C > 5 或 HDL < 40。',
        };
      }
      if (!tgRatioOrHdlCriterion) {
        return {
          statusText: '未達 TG 給付標準',
          cls: 'not-eligible',
          detail: `TG ${tg}，未符合 TC/HDL-C > 5 (${ratio.toFixed(2)}) 或 HDL < 40 (${hdl})。`,
        };
      }
      return {
        statusText: '符合 TG 給付 (≥200+比值/低HDL)',
        cls: 'eligible',
        detail: hasCvdOrDm
          ? '合併 CVD/DM，可與非藥物治療並行（目標 TG < 200）。'
          : '無 CVD/DM，請確認已有 3–6 個月非藥物治療紀錄（目標 TG < 200）。',
      };
    }

    return {
      statusText: '未達 TG 給付標準',
      cls: 'not-eligible',
      detail: `TG ${tg} mg/dL 未達 ≥ 200 起始門檻。`,
    };
  }

  function evaluateContinuationTarget(lipid, newRes, oldRes, reviewCoronaryHistory) {
    const ldl = lipid.ldl;
    const tc = lipid.tc;
    const nonHdl = (tc !== null && lipid.hdl !== null) ? Number((tc - lipid.hdl).toFixed(1)) : null;

    let t1AtTarget = null;
    let t1Gap = null;
    if (ldl !== null) {
      t1AtTarget = ldl < newRes.ldlTarget;
      t1Gap = Number((ldl - newRes.ldlTarget).toFixed(1));
    }

    let t1NonHdlAtTarget = null;
    let t1NonHdlGap = null;
    if (nonHdl !== null && newRes.nonHdlTarget !== null && newRes.nonHdlTarget !== undefined) {
      t1NonHdlAtTarget = nonHdl < newRes.nonHdlTarget;
      t1NonHdlGap = Number((nonHdl - newRes.nonHdlTarget).toFixed(1));
    }

    let t2AtTarget = null;
    let t2BothAtTarget = null;
    let t2LdlGap = null;
    let t2TargetDesc = '';
    if (reviewCoronaryHistory) {
      t2TargetDesc = '表二專項目標 LDL < 70';
      if (ldl !== null) {
        t2AtTarget = ldl < 70;
        t2LdlGap = Number((ldl - 70).toFixed(1));
      }
    } else if (oldRes.tcTarget === null) {
      t2TargetDesc = `表二目標 LDL < ${oldRes.ldlTarget}`;
      if (ldl !== null) {
        t2AtTarget = ldl < oldRes.ldlTarget;
        t2LdlGap = Number((ldl - oldRes.ldlTarget).toFixed(1));
      }
    } else {
      t2TargetDesc = `表二目標 TC < ${oldRes.tcTarget} 或 LDL < ${oldRes.ldlTarget}`;
      const ldlOk = ldl !== null ? ldl < oldRes.ldlTarget : null;
      const tcOk = tc !== null ? tc < oldRes.tcTarget : null;
      if (ldlOk !== null && tcOk !== null) {
        t2AtTarget = ldlOk || tcOk;
        t2BothAtTarget = ldlOk && tcOk;
      } else if (ldlOk !== null) {
        t2AtTarget = ldlOk;
      } else if (tcOk !== null) {
        t2AtTarget = tcOk;
      }
      if (ldl !== null) {
        t2LdlGap = Number((ldl - oldRes.ldlTarget).toFixed(1));
      }
    }

    return {
      t1AtTarget,
      t1Gap,
      nonHdl,
      t1NonHdlAtTarget,
      t1NonHdlGap,
      t2AtTarget,
      t2BothAtTarget,
      t2LdlGap,
      t2TargetDesc,
    };
  }

  function evaluateAll(state) {
    const lipid = resolveLipids(state.rawLipids || {});
    const age = Number.isFinite(Number(state.age)) ? Number(state.age) : 50;
    const gender = state.gender === 'female' ? 'female' : 'male';
    const r = state.risks || {};

    const reviewCoronaryHistory = Boolean(r.acs || r.pci || r.mi1y || r.miRecurrent);

    const oldRes = calculateOldCore({
      cad: Boolean(r.cad || r.acs || r.pci || r.mi1y || r.miRecurrent || r.multivesselCad),
      cvd: Boolean(r.cvd),
      carotid: Boolean(r.carotid),
      pad: Boolean(r.pad),
      dm: Boolean(r.dm),
      age,
      gender,
      menopause: Boolean(r.menopause),
      htn: Boolean(r.htn),
      smoker: Boolean(r.smoker),
      earlyCad: Boolean(r.earlyCad),
      lowHdlChecked: Boolean(r.hdlTable2),
      tc: lipid.tc,
      ldl: lipid.ldl,
      hdl: lipid.hdl,
      tg: lipid.tg,
    });

    const newRes = calculateNewCore({
      cad: Boolean(r.cad),
      acs: Boolean(r.acs),
      pci: Boolean(r.pci),
      mi1y: Boolean(r.mi1y),
      miRecurrent: Boolean(r.miRecurrent),
      multivesselCad: Boolean(r.multivesselCad),
      pad: Boolean(r.pad),
      carotid: Boolean(r.carotid),
      plaque: Boolean(r.plaque),
      cvd: Boolean(r.cvd),
      dm: Boolean(r.dm),
      ckd: Boolean(r.ckd),
      cac: Boolean(r.cac),
      age,
      gender,
      htn: Boolean(r.htn),
      smoker: Boolean(r.smoker),
      earlyCad: Boolean(r.earlyCad),
      lowHdlChecked: Boolean(r.hdlTable1),
      metabolicSyndrome: Boolean(r.metabolicSyndrome),
      hasBaselineLdl190: Boolean(state.hasBaselineLdl190),
      tc: lipid.tc,
      ldl: lipid.ldl,
      hdl: lipid.hdl,
      tg: lipid.tg,
    });

    const tgRes = evaluateTgCore(lipid.tg, lipid.tc, lipid.hdl, oldRes.hasAscvdOrDm);
    const targetRes = evaluateContinuationTarget(lipid, newRes, oldRes, reviewCoronaryHistory);

    const dmContinuingEligible = Boolean(r.dm && state.isContinuingLipidRx);
    if (dmContinuingEligible) {
      const ldlInfo = lipid.ldl !== null ? `（目前 LDL-C ${lipid.ldl}）` : '';
      newRes.eligible = true;
      newRes.passReason = `糖尿病降膽固醇續用中，維持符合給付${ldlInfo}（外院起始者請於病歷註明續用原由）`;
      oldRes.eligible = true;
      oldRes.passReason = reviewCoronaryHistory
        ? `糖尿病降膽固醇續用中，維持符合給付${ldlInfo}；另請核對冠脈病史`
        : `糖尿病降膽固醇續用中，維持符合給付${ldlInfo}（外院起始者請於病歷註明續用原由）`;
    }

    if (lipid.ldl === null) {
      oldRes.coronaryReviewNote = '尚無 LDL-C 檢驗值，請核對表二專項（門檻 LDL ≥ 70）與診斷、處置及品項。';
    } else if (lipid.ldl >= 70) {
      oldRes.coronaryReviewNote = `目前 LDL-C ${lipid.ldl} ≥ 70（初判達表二專項門檻），請核對診斷、處置及品項。`;
    } else {
      oldRes.coronaryReviewNote = `目前 LDL-C ${lipid.ldl} < 70（未達表二專項起始門檻），請核對用藥前基準及品項。`;
    }

    const newPending = lipid.ldl === null;
    const oldPending = !oldRes.eligible && (lipid.ldl === null || (oldRes.tcThreshold !== null && lipid.tc === null));
    let newStatus = newRes.eligible ? '符合給付' : newPending ? '資料待補' : '未達標準';
    let oldStatus = dmContinuingEligible
      ? '符合給付'
      : reviewCoronaryHistory
        ? '需人工核對'
        : oldRes.eligible
          ? '符合給付'
          : oldPending
            ? '資料待補'
            : '未達標準';

    const preRx = state.preRxStatus || null;
    if (!dmContinuingEligible && state.isContinuingLipidRx && state.isPostRxLab) {
      if (!newRes.eligible && !newPending) {
        if (preRx && preRx.t1Eligible) {
          newStatus = '續用符合';
          newRes.continuingQualified = true;
          newRes.passReason = `用藥前基準（${preRx.date} LDL ${preRx.ldl ?? '--'}）符合表一門檻；目前用藥後 LDL-C ${lipid.ldl}`;
        } else {
          newStatus = '續用追蹤';
          newRes.continuingReview = true;
          newRes.passReason = `降膽固醇續用中（目前 LDL-C ${lipid.ldl} < 起始門檻 ${newRes.ldlThreshold}）；本院查無達標用藥前基準，請核對外院起始血脂`;
        }
      }
      if (!reviewCoronaryHistory && !oldRes.eligible && !oldPending) {
        if (preRx && preRx.t2Eligible) {
          oldStatus = '續用符合';
          oldRes.continuingQualified = true;
          oldRes.passReason = `用藥前基準（${preRx.date}）符合表二門檻；目前用藥後 LDL-C ${lipid.ldl ?? '--'}`;
        } else {
          oldStatus = '續用追蹤';
          oldRes.continuingReview = true;
          oldRes.passReason = '降膽固醇續用中（目前未達起始門檻）；本院查無達標用藥前基準，請核對外院起始血脂';
        }
      }
    }

    const smokerSelfPayWarning = Boolean(
      r.smoker && ((!newRes.extreme && !newRes.veryHigh && !newRes.high) || !oldRes.hasAscvdOrDm)
    );

    return {
      lipid,
      newRes,
      oldRes,
      newStatus,
      oldStatus,
      dmContinuingEligible,
      reviewCoronaryHistory: dmContinuingEligible ? false : reviewCoronaryHistory,
      smokerSelfPayWarning,
      tgRes,
      targetRes,
      ageRisk: newRes.ageRisk,
      hdlTable1Auto: lipid.hdl !== null ? lowHdl(lipid.hdl, gender, 1) : Boolean(r.hdlTable1),
      hdlTable2Auto: lipid.hdl !== null ? lowHdl(lipid.hdl, gender, 2) : Boolean(r.hdlTable2),
    };
  }

  const api = {
    resolveLipids,
    lowHdl,
    calculateOldCore,
    calculateNewCore,
    evaluateTgCore,
    evaluateContinuationTarget,
    evaluateAll,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  } else {
    globalScope.LipidRules = api;
  }
})(typeof window !== 'undefined' ? window : globalThis);
