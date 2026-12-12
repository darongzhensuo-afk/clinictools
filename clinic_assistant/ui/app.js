(function () {
  'use strict';

  const state = {
    isConfirmed: false,
    isCollapsed: false,
    activeTab: 'lipid_nhi_261',
    userToggledCollapseForPatient: false,
    sessionToken: null,
    demographics: { gender: 'male', gender_label: '男', age: 50 },
    lipids: [],
    rxInfo: null,
    autoRisks: {},
    extraLabs: {},
    ckdHint: null,
    dialysisWarning: false,
    selectedIndex: 0,
    externalOverride: null, // { tc, tg, hdl, ldl, dateLabel }
    manualRisks: {},
    lastLipidEval: null,
    sglt2: {
      labs: {},
      rxInfo: {},
      autoFlags: {},
      hfHint: null,
      exclusions: { t1dm: false, ckd_exclusions: [] },
      manualFlags: {},
      manualLabs: { egfr: null, uacr: null, lvef: null },
      lastEval: null,
    },
  };

  const els = {
    pillView: document.getElementById('pill-view'),
    pillDot: document.getElementById('pill-dot'),
    pillText: document.getElementById('pill-text'),
    pillExpandBtn: document.getElementById('pill-expand-btn'),
    cardView: document.getElementById('card-view'),
    collapseBtn: document.getElementById('collapse-btn'),
    closeBtn: document.getElementById('close-btn'),
    syncBadge: document.getElementById('sync-badge'),
    idleView: document.getElementById('idle-view'),
    idleReason: document.getElementById('idle-reason'),
    activeView: document.getElementById('active-view'),
    ptDemo: document.getElementById('pt-demo'),
    drugTrackBadge: document.getElementById('drug-track-badge'),
    rxBadge: document.getElementById('rx-badge'),
    rxDetail: document.getElementById('rx-detail'),
    targetBanner: document.getElementById('target-banner'),
    cardNew: document.getElementById('card-new'),
    activeTrackNew: document.getElementById('active-track-new'),
    badgeNew: document.getElementById('badge-new'),
    catNew: document.getElementById('cat-new'),
    metaNew: document.getElementById('meta-new'),
    reasonNew: document.getElementById('reason-new'),
    lifeNew: document.getElementById('life-new'),
    cardOld: document.getElementById('card-old'),
    activeTrackOld: document.getElementById('active-track-old'),
    badgeOld: document.getElementById('badge-old'),
    catOld: document.getElementById('cat-old'),
    metaOld: document.getElementById('meta-old'),
    reasonOld: document.getElementById('reason-old'),
    lifeOld: document.getElementById('life-old'),
    tgBar: document.getElementById('tg-bar'),
    tgBadge: document.getElementById('tg-badge'),
    tgText: document.getElementById('tg-text'),
    lipidSourceTag: document.getElementById('lipid-source-tag'),
    restoreClinicBtn: document.getElementById('restore-clinic-btn'),
    noLipidsMsg: document.getElementById('no-lipids-msg'),
    lipidTiles: document.getElementById('lipid-tiles'),
    lipidError: document.getElementById('lipid-error'),
    historyCount: document.getElementById('history-count'),
    historyTbody: document.getElementById('history-tbody'),
    extTc: document.getElementById('ext-tc'),
    extTg: document.getElementById('ext-tg'),
    extHdl: document.getElementById('ext-hdl'),
    extLdl: document.getElementById('ext-ldl'),
    extDate: document.getElementById('ext-date'),
    applyExtBtn: document.getElementById('apply-ext-btn'),
    extraLabsTag: document.getElementById('extra-labs-tag'),
    riskPills: document.getElementById('risk-pills'),
    riskAlerts: document.getElementById('risk-alerts'),
    tabDotLipid: document.getElementById('tab-dot-lipid'),
    tabDotSglt2i: document.getElementById('tab-dot-sglt2i'),
    panelLipid: document.getElementById('panel-lipid'),
    panelSglt2i: document.getElementById('panel-sglt2i'),
    s2PtDemo: document.getElementById('s2-pt-demo'),
    s2OverallBadge: document.getElementById('s2-overall-badge'),
    s2RxBadge: document.getElementById('s2-rx-badge'),
    s2RxDetail: document.getElementById('s2-rx-detail'),
    s2SafetyAlert: document.getElementById('s2-safety-alert'),
    s2RestoreBtn: document.getElementById('s2-restore-btn'),
    s2Egfr: document.getElementById('s2-egfr'),
    s2Uacr: document.getElementById('s2-uacr'),
    s2Lvef: document.getElementById('s2-lvef'),
    s2EgfrDt: document.getElementById('s2-egfr-dt'),
    s2UacrDt: document.getElementById('s2-uacr-dt'),
    s2CardT2dm: document.getElementById('s2-card-t2dm'),
    s2BadgeT2dm: document.getElementById('s2-badge-t2dm'),
    s2ReasonT2dm: document.getElementById('s2-reason-t2dm'),
    s2CardCkd: document.getElementById('s2-card-ckd'),
    s2BadgeCkd: document.getElementById('s2-badge-ckd'),
    s2ReasonCkd: document.getElementById('s2-reason-ckd'),
    s2CardHf: document.getElementById('s2-card-hf'),
    s2BadgeHf: document.getElementById('s2-badge-hf'),
    s2ReasonHf: document.getElementById('s2-reason-hf'),
    s2OadTag: document.getElementById('s2-oad-tag'),
    s2Alerts: document.getElementById('s2-alerts'),
  };

  const RISK_LABELS = {
    cad: 'CAD', acs: 'ACS', pci: 'PCI/CABG', mi1y: '1年內MI',
    miRecurrent: '反覆MI', multivesselCad: '多支阻塞', cvd: '中風/TIA',
    pad: 'PAD', carotid: '頸動脈狹窄', plaque: '斑塊≥50%',
    dm: 'DM', ckd: 'CKD', cac: 'CAC≥400', htn: '高血壓',
    smoker: '吸菸', earlyCad: '早發家族史', metabolicSyndrome: '代謝症候群',
    hdlTable1: '低HDL(表一)', hdlTable2: '低HDL(表二)',
  };

  function callApi(method, ...args) {
    if (window.pywebview && window.pywebview.api && typeof window.pywebview.api[method] === 'function') {
      return window.pywebview.api[method](...args);
    }
    return Promise.resolve(null);
  }

  function setCollapsed(collapsed, fromUser) {
    state.isCollapsed = Boolean(collapsed);
    if (fromUser && state.isConfirmed) {
      state.userToggledCollapseForPatient = true;
    }
    els.pillView.hidden = !state.isCollapsed;
    els.cardView.hidden = state.isCollapsed;
    callApi('set_collapsed', state.isCollapsed);
  }

  function clearExternalInputs() {
    els.extTc.value = '';
    els.extTg.value = '';
    els.extHdl.value = '';
    els.extLdl.value = '';
    els.extDate.value = '';
    state.externalOverride = null;
  }

  function getActiveRawLipids() {
    if (state.externalOverride) {
      return {
        raw: state.externalOverride,
        sourceLabel: state.externalOverride.dateLabel
          ? `外院 ${state.externalOverride.dateLabel}`
          : '外院手動輸入',
        prev: null,
        isExternal: true,
      };
    }
    if (state.lipids.length > 0) {
      const idx = Math.min(state.selectedIndex, state.lipids.length - 1);
      const curr = state.lipids[idx];
      const prev = idx + 1 < state.lipids.length ? state.lipids[idx + 1] : null;
      const tag = curr.is_pre_rx ? `本院用藥前 ${curr.display_date}` : `本院 ${curr.display_date}`;
      return { raw: curr, sourceLabel: tag, prev, isExternal: false };
    }
    return {
      raw: { tc: null, tg: null, hdl: null, ldl: null },
      sourceLabel: '無資料',
      prev: null,
      isExternal: false,
    };
  }

  function syncRiskCheckboxesFromState() {
    document.querySelectorAll('input[data-risk]').forEach(cb => {
      const key = cb.dataset.risk;
      cb.checked = Boolean(state.manualRisks[key]);
    });
    document.querySelectorAll('[data-ev]').forEach(el => {
      const evKey = el.dataset.ev;
      const info = state.autoRisks[evKey];
      el.textContent = (info && info.evidence && info.evidence.length) ? info.evidence.join('、') : '';
    });
  }

  function formatDelta(currVal, prevVal, lowerIsBetter) {
    if (currVal === null || currVal === undefined || prevVal === null || prevVal === undefined) {
      return { text: '', cls: 'flat' };
    }
    const diff = Number((currVal - prevVal).toFixed(1));
    if (diff === 0) return { text: '持平', cls: 'flat' };
    const sign = diff > 0 ? '▲+' : '▼';
    let cls = 'flat';
    if (lowerIsBetter === true) cls = diff > 0 ? 'up' : 'down';
    else if (lowerIsBetter === false) cls = diff < 0 ? 'up' : 'down';
    return { text: `${sign}${diff}`, cls };
  }

  function renderLipids(evalResult, activeInfo) {
    const lipid = evalResult.lipid;
    const hasAny = lipid.tc !== null || lipid.tg !== null || lipid.hdl !== null || lipid.ldl !== null;

    els.lipidSourceTag.textContent = activeInfo.sourceLabel;
    els.restoreClinicBtn.hidden = !(activeInfo.isExternal || state.selectedIndex !== 0);
    els.noLipidsMsg.hidden = hasAny;
    els.lipidTiles.hidden = !hasAny;

    if (hasAny) {
      const map = [
        ['tc', 'val-tc', 'delta-tc', true],
        ['tg', 'val-tg', 'delta-tg', true],
        ['hdl', 'val-hdl', 'delta-hdl', false],
        ['ldl', 'val-ldl', 'delta-ldl', true],
      ];
      for (const [field, valId, deltaId, lowerGood] of map) {
        const vEl = document.getElementById(valId);
        const dEl = document.getElementById(deltaId);
        const val = lipid[field];
        const isCalc = lipid.calculatedId === field;
        vEl.textContent = val === null ? '--' : (isCalc ? `${val}*` : String(val));
        vEl.classList.toggle('calculated', isCalc);
        const prevVal = activeInfo.prev ? activeInfo.prev[field] : null;
        const delta = formatDelta(val, prevVal, lowerGood);
        dEl.textContent = delta.text;
        dEl.className = 'tile-delta ' + delta.cls;
      }
    }

    if (lipid.error) {
      els.lipidError.textContent = lipid.error;
      els.lipidError.hidden = false;
    } else {
      els.lipidError.hidden = true;
    }

    // History table
    els.historyCount.textContent = String(state.lipids.length);
    els.historyTbody.replaceChildren();
    state.lipids.forEach((row, idx) => {
      const tr = document.createElement('tr');
      tr.className = 'clickable' + (!state.externalOverride && idx === state.selectedIndex ? ' selected' : '');
      const cells = [
        row.display_date,
        row.tc ?? '--',
        row.tg ?? '--',
        row.hdl ?? '--',
        row.ldl ?? '--',
      ];
      cells.forEach(txt => {
        const td = document.createElement('td');
        td.textContent = String(txt);
        tr.appendChild(td);
      });
      const noteTd = document.createElement('td');
      if (row.is_pre_rx) {
        const span = document.createElement('span');
        span.className = 'pre-rx-tag';
        span.textContent = '用藥前';
        noteTd.appendChild(span);
      } else {
        noteTd.textContent = idx === 0 ? '最新' : '';
      }
      tr.appendChild(noteTd);
      tr.addEventListener('click', () => {
        state.externalOverride = null;
        state.selectedIndex = idx;
        recalculateAndRender();
      });
      els.historyTbody.appendChild(tr);
    });
  }

  function renderVerdicts(evalResult, activeInfo) {
    const { newRes, oldRes, newStatus, oldStatus, reviewCoronaryHistory, tgRes, targetRes, lipid } = evalResult;
    const rx = state.rxInfo || {};
    const statinTrack = rx.statin_track || rx.last_track || null;
    const isTable1Drug = statinTrack === 'table1' || statinTrack === 'ezetimibe_6w' || statinTrack === 'combo_6w';
    const isTable2Drug = statinTrack === 'table2';

    // Table 1
    els.cardNew.className = 'verdict-card' + (newRes.eligible ? ' eligible' : '') + (isTable1Drug ? ' current-drug-track' : '');
    els.activeTrackNew.hidden = !isTable1Drug;
    els.badgeNew.textContent = newStatus;
    els.badgeNew.className = 'badge ' + (newRes.eligible ? 'eligible' : 'neutral');
    els.catNew.textContent = newRes.category;
    els.metaNew.textContent = `門檻 LDL≥${newRes.ldlThreshold} | 目標 <${newRes.ldlTarget}` +
      (newRes.nonHdlTarget ? ` (non-HDL<${newRes.nonHdlTarget})` : '');
    els.reasonNew.textContent = newRes.passReason;
    els.lifeNew.textContent = newRes.lifestyleNeeded ? '※ 需確認 3–6 個月非藥物治療' : '可與藥物治療並行';

    // Table 2
    els.cardOld.className = 'verdict-card' + (reviewCoronaryHistory ? ' review' : oldRes.eligible ? ' eligible' : '') + (isTable2Drug ? ' current-drug-track' : '');
    els.activeTrackOld.hidden = !isTable2Drug;
    els.badgeOld.textContent = oldStatus;
    els.badgeOld.className = 'badge ' + (reviewCoronaryHistory ? 'review' : oldRes.eligible ? 'eligible' : 'neutral');
    if (reviewCoronaryHistory) {
      els.catOld.textContent = 'ACS / PCI / CABG 病史';
      els.metaOld.textContent = '門檻 LDL ≥ 70 | 目標 < 70';
      els.reasonOld.textContent = '請依表二專項核對診斷、處置及品項。';
      els.lifeOld.textContent = '可與藥物治療並行';
    } else {
      const thTxt = oldRes.tcThreshold === null ? `LDL≥${oldRes.ldlThreshold}` : `TC≥${oldRes.tcThreshold} 或 LDL≥${oldRes.ldlThreshold}`;
      const tgTxt = oldRes.tcTarget === null ? `LDL<${oldRes.ldlTarget}` : `TC<${oldRes.tcTarget} 或 LDL<${oldRes.ldlTarget}`;
      els.catOld.textContent = oldRes.category;
      els.metaOld.textContent = `門檻 ${thTxt} | 目標 ${tgTxt}`;
      els.reasonOld.textContent = oldRes.passReason;
      els.lifeOld.textContent = oldRes.lifestyleNeeded ? '※ 需確認 3–6 個月非藥物治療' : '可與藥物治療並行';
    }

    // TG Bar
    els.tgBar.className = 'tg-bar ' + tgRes.cls;
    els.tgBadge.textContent = tgRes.statusText;
    els.tgText.textContent = tgRes.detail;

    // Continuation Target Banner (Treatment Goal tracking, independent of DM reimbursement eligibility)
    if (rx.status === 'continuing' && !activeInfo.isExternal && state.selectedIndex === 0 && lipid.ldl !== null) {
      els.targetBanner.hidden = false;
      if (targetRes.t1AtTarget) {
        els.targetBanner.className = 'target-banner at-target';
        els.targetBanner.textContent = `治療目標追蹤（表一目標 LDL < ${newRes.ldlTarget}）：已達標（目前 ${lipid.ldl}）`;
      } else {
        els.targetBanner.className = 'target-banner off-target';
        els.targetBanner.textContent = `治療目標追蹤（表一目標 LDL < ${newRes.ldlTarget}）：未達標，距目標差 ${targetRes.t1Gap} mg/dL（可點歷次血脂查用藥前基準）`;
      }
    } else {
      els.targetBanner.hidden = true;
    }

    // Update Lipid tab dot & store latest eval for pill summary
    const activeEligible = isTable2Drug ? oldRes.eligible : newRes.eligible;
    state.lastLipidEval = { evalResult, activeInfo, isTable2Drug, activeEligible };
    els.tabDotLipid.className = 'tab-dot ' + (activeEligible ? 'eligible' : 'not-eligible');
    updatePillSummary();
  }

  function updatePillSummary() {
    if (!state.isConfirmed) {
      els.pillText.textContent = '候診待機';
      els.pillDot.className = 'pill-dot idle';
      return;
    }
    if (state.activeTab === 'sglt2i_nhi' && state.sglt2.lastEval) {
      const s2 = state.sglt2.lastEval;
      els.pillText.textContent = s2.pillSummary;
      els.pillDot.className = 'pill-dot ' + (s2.overallEligible ? 'eligible' : 'not-eligible');
      return;
    }
    if (state.lastLipidEval) {
      const { evalResult, activeInfo, isTable2Drug, activeEligible } = state.lastLipidEval;
      const { newStatus, oldStatus, targetRes, lipid } = evalResult;
      const rx = state.rxInfo || {};
      const ldlLabel = lipid.ldl !== null ? `LDL ${lipid.ldl}` : '無LDL';
      const activeStatus = isTable2Drug ? oldStatus : newStatus;
      let pillMsg = `${activeStatus}・${ldlLabel}`;
      let dotCls = activeEligible ? 'eligible' : 'not-eligible';
      if (rx.status === 'continuing' && state.selectedIndex === 0 && !activeInfo.isExternal) {
        if (evalResult.dmContinuingEligible) {
          const goalTxt = targetRes.t1AtTarget === true ? '達標' : targetRes.t1AtTarget === false ? '未達' : '';
          pillMsg = `DM續用符合${goalTxt ? '・' + goalTxt : ''}・${ldlLabel}`;
          dotCls = 'eligible';
        } else if (targetRes.t1AtTarget !== null) {
          pillMsg = (targetRes.t1AtTarget ? '續用達標' : '續用未達標') + `・${ldlLabel}`;
          dotCls = targetRes.t1AtTarget ? 'eligible' : 'not-eligible';
        }
      }
      els.pillText.textContent = pillMsg;
      els.pillDot.className = 'pill-dot ' + dotCls;
    }
  }

  function renderRiskSummary(evalResult) {
    // Sync dynamic HDL checkboxes when HDL numeric value is present
    const hdlVal = evalResult.lipid.hdl;
    const hdl1Cb = document.getElementById('chk-hdl1');
    const hdl2Cb = document.getElementById('chk-hdl2');
    if (hdlVal !== null) {
      state.manualRisks.hdlTable1 = evalResult.hdlTable1Auto;
      state.manualRisks.hdlTable2 = evalResult.hdlTable2Auto;
      hdl1Cb.checked = evalResult.hdlTable1Auto;
      hdl2Cb.checked = evalResult.hdlTable2Auto;
      hdl1Cb.disabled = true;
      hdl2Cb.disabled = true;
    } else {
      hdl1Cb.disabled = false;
      hdl2Cb.disabled = false;
    }

    // Risk pills
    els.riskPills.replaceChildren();
    const pills = [];
    if (evalResult.ageRisk) {
      const lbl = state.demographics.gender === 'female' ? '女≥55歲' : '男≥45歲';
      pills.push({ text: `${lbl} ✓`, manual: false });
    }
    for (const [key, lbl] of Object.entries(RISK_LABELS)) {
      if (!state.manualRisks[key]) continue;
      const auto = state.autoRisks[key];
      const isAuto = Boolean(auto && auto.checked);
      const ev = (isAuto && auto.evidence && auto.evidence.length) ? ` (${auto.evidence[0]})` : '';
      pills.push({ text: `${lbl} ✓${ev}`, manual: !isAuto });
    }
    if (pills.length === 0) {
      const s = document.createElement('span');
      s.className = 'risk-pill none';
      s.textContent = '無已勾選危險因子（0 項）';
      els.riskPills.appendChild(s);
    } else {
      pills.forEach(p => {
        const s = document.createElement('span');
        s.className = 'risk-pill' + (p.manual ? ' manual' : '');
        s.textContent = p.text;
        els.riskPills.appendChild(s);
      });
    }

    // Extra labs tag
    const ex = state.extraLabs || {};
    const parts = [];
    if (ex.latest_hba1c) parts.push(`A1c ${ex.latest_hba1c.value}%`);
    if (ex.latest_egfr) parts.push(`eGFR ${ex.latest_egfr.value}`);
    if (ex.latest_uacr) parts.push(`UACR ${ex.latest_uacr.value}`);
    els.extraLabsTag.textContent = parts.join(' | ');

    // Hints / Dialysis warning
    const alerts = [];
    if (state.dialysisWarning) alerts.push('偵測到透析相關診斷碼 (N186/Z992)，表一 CKD 僅適用非透析患者。');
    if (state.ckdHint) alerts.push(state.ckdHint);
    if (alerts.length) {
      els.riskAlerts.textContent = alerts.join(' ');
      els.riskAlerts.hidden = false;
    } else {
      els.riskAlerts.hidden = true;
    }
  }

  function recalculateAndRender() {
    if (!state.isConfirmed) return;
    const activeInfo = getActiveRawLipids();
    const evalResult = window.LipidRules.evaluateAll({
      rawLipids: activeInfo.raw,
      age: state.demographics.age ?? 50,
      gender: state.demographics.gender,
      risks: state.manualRisks,
      isContinuingLipidRx: Boolean(state.rxInfo && state.rxInfo.status === 'continuing'),
    });
    renderLipids(evalResult, activeInfo);
    renderVerdicts(evalResult, activeInfo);
    renderRiskSummary(evalResult);
  }

  function syncSglt2CheckboxesFromState() {
    document.querySelectorAll('input[data-s2]').forEach(cb => {
      cb.checked = Boolean(state.sglt2.manualFlags[cb.dataset.s2]);
    });
    document.querySelectorAll('[data-s2-ev]').forEach(el => {
      const info = state.sglt2.autoFlags[el.dataset.s2Ev];
      el.textContent = (info && info.evidence && info.evidence.length) ? info.evidence.join('、') : '';
    });
  }

  function recalculateSglt2AndRender() {
    if (!state.isConfirmed || !window.Sglt2iRules) return;
    const s2 = state.sglt2;
    const rx = s2.rxInfo.sglt2_rx || {};
    const res = window.Sglt2iRules.evaluateAll({
      egfr: els.s2Egfr.value,
      uacr: els.s2Uacr.value,
      lvef: els.s2Lvef.value,
      hasDM: Boolean(s2.manualFlags.hasDM),
      hasMetformin: Boolean(s2.manualFlags.hasMetformin),
      hasGLP1: Boolean(s2.manualFlags.hasGLP1),
      hasAceiArb4w: Boolean(s2.manualFlags.hasAceiArb4w),
      hasHF: Boolean(s2.manualFlags.hasHF),
      inCKDPlan: Boolean(s2.manualFlags.inCKDPlan),
      isContinuingSglt2: rx.status === 'continuing',
      isT1DM: Boolean(s2.exclusions && s2.exclusions.t1dm),
      ckdExclusions: (s2.exclusions && s2.exclusions.ckd_exclusions) || [],
    });
    s2.lastEval = res;

    els.s2OverallBadge.textContent = res.overallStatus;
    els.s2OverallBadge.className = 'badge ' + (res.safetyAlert && res.egfr < 15 ? 'review' : res.overallEligible ? 'eligible' : 'neutral');

    if (res.safetyAlert) {
      els.s2SafetyAlert.textContent = res.safetyAlert;
      els.s2SafetyAlert.hidden = false;
    } else {
      els.s2SafetyAlert.hidden = true;
    }

    const pairs = [
      ['t2dm', els.s2CardT2dm, els.s2BadgeT2dm, els.s2ReasonT2dm],
      ['ckd', els.s2CardCkd, els.s2BadgeCkd, els.s2ReasonCkd],
      ['hf', els.s2CardHf, els.s2BadgeHf, els.s2ReasonHf],
    ];
    for (const [k, cardEl, badgeEl, reasonEl] of pairs) {
      const p = res.pathways[k];
      const cls = p.eligible ? 'eligible' : p.status === '資料待補' ? 'pending' : '';
      cardEl.className = 's2-path-card' + (cls ? ' ' + cls : '');
      badgeEl.textContent = p.status;
      badgeEl.className = 'badge ' + (p.eligible ? 'eligible' : p.status === '資料待補' ? 'review' : 'neutral');
      reasonEl.textContent = p.reason;
    }

    const labs = s2.labs || {};
    const changedFromClinic =
      (els.s2Egfr.value !== (labs.egfr !== null && labs.egfr !== undefined ? String(labs.egfr) : '')) ||
      (els.s2Uacr.value !== (labs.uacr !== null && labs.uacr !== undefined ? String(labs.uacr) : '')) ||
      (els.s2Lvef.value !== '');
    els.s2RestoreBtn.hidden = !changedFromClinic;

    els.tabDotSglt2i.className = 'tab-dot ' + (res.egfr !== null && res.egfr < 15 ? 'danger' : res.overallEligible ? 'eligible' : 'not-eligible');
    updatePillSummary();
  }

  function renderIdleState(reasonText) {
    state.isConfirmed = false;
    state.sessionToken = null;
    state.lipids = [];
    state.rxInfo = null;
    state.autoRisks = {};
    state.manualRisks = {};
    state.selectedIndex = 0;
    state.lastLipidEval = null;
    state.sglt2 = {
      labs: {},
      rxInfo: {},
      autoFlags: {},
      hfHint: null,
      exclusions: { t1dm: false, ckd_exclusions: [] },
      manualFlags: {},
      manualLabs: { egfr: null, uacr: null, lvef: null },
      lastEval: null,
    };
    els.s2Egfr.value = '';
    els.s2Uacr.value = '';
    els.s2Lvef.value = '';
    clearExternalInputs();

    els.syncBadge.textContent = '待機中';
    els.syncBadge.className = 'sync-badge idle';
    els.idleReason.textContent = reasonText || '目前處於候診清單或未開啟看診視窗，已清空上一位資料。';
    els.idleView.hidden = false;
    els.activeView.hidden = true;
    els.tabDotLipid.className = 'tab-dot idle';
    els.tabDotSglt2i.className = 'tab-dot idle';
    els.pillDot.className = 'pill-dot idle';
    els.pillText.textContent = '候診待機';

    // Auto-collapse on waiting list / closed chart
    if (!state.isCollapsed) {
      setCollapsed(true, false);
    }
  }

  window.onClinicStateUpdate = function (payload) {
    if (!payload || payload.status !== 'confirmed') {
      renderIdleState(payload && payload.reason_zh ? payload.reason_zh : '');
      return;
    }

    const isNewPatient = payload.session_token !== state.sessionToken;
    const mod = (payload.modules && payload.modules.lipid_nhi_261) || {};
    const modS2 = (payload.modules && payload.modules.sglt2i_nhi) || {};

    state.isConfirmed = true;
    state.sessionToken = payload.session_token;
    state.demographics = payload.demographics || { gender: 'male', gender_label: '男', age: 50 };
    state.lipids = mod.lipids || [];
    state.rxInfo = mod.rx_info || { status: 'naive', status_label: '未曾在本院用藥' };
    state.autoRisks = mod.auto_risks || {};
    state.extraLabs = mod.extra_labs || {};
    state.ckdHint = mod.ckd_hint || null;
    state.dialysisWarning = Boolean(mod.dialysis_warning);

    state.sglt2.labs = modS2.labs || {};
    state.sglt2.rxInfo = modS2.rx_info || {};
    state.sglt2.autoFlags = modS2.auto_flags || {};
    state.sglt2.hfHint = modS2.hf_hint || null;
    state.sglt2.exclusions = modS2.exclusions || { t1dm: false, ckd_exclusions: [] };

    if (isNewPatient) {
      state.selectedIndex = 0;
      state.userToggledCollapseForPatient = false;
      clearExternalInputs();
      state.manualRisks = {};
      for (const [k, info] of Object.entries(state.autoRisks)) {
        if (info && info.checked) state.manualRisks[k] = true;
      }
      state.sglt2.manualFlags = {};
      for (const [k, info] of Object.entries(state.sglt2.autoFlags)) {
        if (info && info.checked) state.sglt2.manualFlags[k] = true;
      }
      els.s2Egfr.value = state.sglt2.labs.egfr !== null && state.sglt2.labs.egfr !== undefined ? String(state.sglt2.labs.egfr) : '';
      els.s2Uacr.value = state.sglt2.labs.uacr !== null && state.sglt2.labs.uacr !== undefined ? String(state.sglt2.labs.uacr) : '';
      els.s2Lvef.value = '';
      // Auto-expand when switching to a confirmed patient
      if (state.isCollapsed) {
        setCollapsed(false, false);
      }
    }

    els.syncBadge.textContent = '同步中';
    els.syncBadge.className = 'sync-badge live';
    els.idleView.hidden = true;
    els.activeView.hidden = false;

    const ageTxt = state.demographics.age !== null && state.demographics.age !== undefined
      ? `${state.demographics.age} 歲`
      : '年齡未知';
    els.ptDemo.textContent = `${state.demographics.gender_label}・${ageTxt}`;

    const rx = state.rxInfo;
    els.rxBadge.textContent = rx.status_label;
    els.rxBadge.className = 'rx-badge ' + (rx.status || 'naive');

    const trackCode = rx.statin_track || rx.last_track;
    const trackLabel = rx.statin_track_label || rx.last_track_label;
    const trackDno = rx.statin_dno || rx.last_dno;
    if (trackCode && trackLabel) {
      els.drugTrackBadge.hidden = false;
      els.drugTrackBadge.textContent = trackLabel;
      els.drugTrackBadge.className = 'track-badge ' + trackCode;
      els.drugTrackBadge.title = trackDno ? `健保碼 ${trackDno}` : '';
    } else {
      els.drugTrackBadge.hidden = true;
    }

    if (rx.last_drug) {
      let detailTxt = `${rx.last_drug}（最近 ${rx.last_date}）`;
      if (rx.statin_drug && rx.statin_drug !== rx.last_drug) {
        detailTxt += `｜並用 ${rx.statin_drug}（${rx.statin_date}）`;
      }
      if (trackDno) {
        detailTxt += ` [${trackDno}]`;
      }
      els.rxDetail.textContent = detailTxt;
    } else {
      els.rxDetail.textContent = '本院處方檔無降血脂藥紀錄';
    }

    syncRiskCheckboxesFromState();
    recalculateAndRender();

    // Update SGLT2i patient banner & panel
    els.s2PtDemo.textContent = `${state.demographics.gender_label}・${ageTxt}`;
    const s2Rx = (state.sglt2.rxInfo && state.sglt2.rxInfo.sglt2_rx) || { status: 'naive', status_label: '未曾開立 SGLT2i' };
    els.s2RxBadge.textContent = s2Rx.status_label;
    els.s2RxBadge.className = 'rx-badge ' + (s2Rx.status || 'naive');
    els.s2RxDetail.textContent = s2Rx.last_drug
      ? `${s2Rx.last_drug}（最近 ${s2Rx.last_date}）`
      : '本院處方檔無 SGLT2i 紀錄';
    els.s2EgfrDt.textContent = state.sglt2.labs.egfr_date ? `(${state.sglt2.labs.egfr_date})` : '';
    els.s2UacrDt.textContent = state.sglt2.labs.uacr_date ? `(${state.sglt2.labs.uacr_date})` : '';

    const oadCnt = state.sglt2.rxInfo.recent_oad_count;
    const oadParts = [];
    if (oadCnt) oadParts.push(`近90天口服降糖約 ${oadCnt} 類 (上限4)`);
    if (state.sglt2.labs.hba1c !== null && state.sglt2.labs.hba1c !== undefined) oadParts.push(`A1c ${state.sglt2.labs.hba1c}%`);
    els.s2OadTag.textContent = oadParts.join(' | ');

    const s2Alerts = [];
    if (state.sglt2.exclusions && state.sglt2.exclusions.ckd_exclusions && state.sglt2.exclusions.ckd_exclusions.length) {
      s2Alerts.push('排除警示：' + state.sglt2.exclusions.ckd_exclusions.join('；'));
    }
    if (state.sglt2.hfHint) s2Alerts.push(state.sglt2.hfHint);
    if (state.sglt2.rxInfo.self_pay_glp1_note) s2Alerts.push(state.sglt2.rxInfo.self_pay_glp1_note);
    if (s2Alerts.length) {
      els.s2Alerts.textContent = s2Alerts.join(' ');
      els.s2Alerts.hidden = false;
    } else {
      els.s2Alerts.hidden = true;
    }
    syncSglt2CheckboxesFromState();
    recalculateSglt2AndRender();
  };

  // Tab switching
  document.querySelectorAll('.tab-btn[data-tab]').forEach(btn => {
    btn.addEventListener('click', () => {
      const target = btn.dataset.tab;
      state.activeTab = target;
      document.querySelectorAll('.tab-btn[data-tab]').forEach(b => b.classList.toggle('active', b.dataset.tab === target));
      els.panelLipid.hidden = target !== 'lipid_nhi_261';
      els.panelSglt2i.hidden = target !== 'sglt2i_nhi';
      updatePillSummary();
    });
  });

  // Wire UI interactions (protect action buttons from drag capture)
  [els.collapseBtn, els.pillExpandBtn, els.closeBtn].forEach(btn => {
    btn.addEventListener('mousedown', ev => ev.stopPropagation());
  });
  els.collapseBtn.addEventListener('click', () => setCollapsed(true, true));
  els.pillExpandBtn.addEventListener('click', () => setCollapsed(false, true));
  els.closeBtn.addEventListener('click', () => callApi('close_app'));

  document.querySelectorAll('input[data-risk]').forEach(cb => {
    cb.addEventListener('change', () => {
      state.manualRisks[cb.dataset.risk] = cb.checked;
      recalculateAndRender();
    });
  });

  els.applyExtBtn.addEventListener('click', () => {
    state.externalOverride = {
      tc: els.extTc.value,
      tg: els.extTg.value,
      hdl: els.extHdl.value,
      ldl: els.extLdl.value,
      dateLabel: els.extDate.value.trim(),
    };
    recalculateAndRender();
  });

  els.restoreClinicBtn.addEventListener('click', () => {
    clearExternalInputs();
    state.selectedIndex = 0;
    recalculateAndRender();
  });

  document.querySelectorAll('input[data-s2]').forEach(cb => {
    cb.addEventListener('change', () => {
      state.sglt2.manualFlags[cb.dataset.s2] = cb.checked;
      recalculateSglt2AndRender();
    });
  });

  [els.s2Egfr, els.s2Uacr, els.s2Lvef].forEach(inp => {
    inp.addEventListener('input', recalculateSglt2AndRender);
  });

  els.s2RestoreBtn.addEventListener('click', () => {
    const labs = state.sglt2.labs || {};
    els.s2Egfr.value = labs.egfr !== null && labs.egfr !== undefined ? String(labs.egfr) : '';
    els.s2Uacr.value = labs.uacr !== null && labs.uacr !== undefined ? String(labs.uacr) : '';
    els.s2Lvef.value = '';
    recalculateSglt2AndRender();
  });

  window.addEventListener('pywebviewready', () => {
    callApi('get_initial_state').then(initial => {
      if (initial) window.onClinicStateUpdate(initial);
    });
  });
})();
