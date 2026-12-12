(function () {
  'use strict';

  const state = {
    isConfirmed: false,
    isCollapsed: false,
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

    // Pill summary
    const ldlLabel = lipid.ldl !== null ? `LDL ${lipid.ldl}` : '無LDL';
    const activeStatus = isTable2Drug ? oldStatus : newStatus;
    const activeEligible = isTable2Drug ? oldRes.eligible : newRes.eligible;
    let pillMsg = `${activeStatus}・${ldlLabel}`;
    let dotCls = activeEligible ? 'eligible' : 'not-eligible';
    if (rx.status === 'continuing' && state.selectedIndex === 0 && !activeInfo.isExternal) {
      if (evalResult.dmContinuingEligible) {
        const goalTxt = targetRes.t1AtTarget === true ? '目標達標' : targetRes.t1AtTarget === false ? '目標未達' : '';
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

  function renderIdleState(reasonText) {
    state.isConfirmed = false;
    state.sessionToken = null;
    state.lipids = [];
    state.rxInfo = null;
    state.autoRisks = {};
    state.manualRisks = {};
    state.selectedIndex = 0;
    clearExternalInputs();

    els.syncBadge.textContent = '待機中';
    els.syncBadge.className = 'sync-badge idle';
    els.idleReason.textContent = reasonText || '目前處於候診清單或未開啟看診視窗，已清空上一位資料。';
    els.idleView.hidden = false;
    els.activeView.hidden = true;
    els.pillDot.className = 'pill-dot idle';
    els.pillText.textContent = '待機中（候診清單）';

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

    state.isConfirmed = true;
    state.sessionToken = payload.session_token;
    state.demographics = payload.demographics || { gender: 'male', gender_label: '男', age: 50 };
    state.lipids = mod.lipids || [];
    state.rxInfo = mod.rx_info || { status: 'naive', status_label: '未曾在本院用藥' };
    state.autoRisks = mod.auto_risks || {};
    state.extraLabs = mod.extra_labs || {};
    state.ckdHint = mod.ckd_hint || null;
    state.dialysisWarning = Boolean(mod.dialysis_warning);

    if (isNewPatient) {
      state.selectedIndex = 0;
      state.userToggledCollapseForPatient = false;
      clearExternalInputs();
      state.manualRisks = {};
      for (const [k, info] of Object.entries(state.autoRisks)) {
        if (info && info.checked) state.manualRisks[k] = true;
      }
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
  };

  // Wire UI interactions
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

  window.addEventListener('pywebviewready', () => {
    callApi('get_initial_state').then(initial => {
      if (initial) window.onClinicStateUpdate(initial);
    });
  });
})();
