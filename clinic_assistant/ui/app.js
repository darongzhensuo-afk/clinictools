(function () {
  'use strict';

  const state = {
    isConfirmed: false,
    isCollapsed: true,
    activeTab: 'lipid_nhi_261',
    sessionToken: null,
    demographics: { gender: 'male', gender_label: '男', age: 50 },
    threeHighs: { has_any: false, labels: [] },
    historicalThreeHighs: { has_any: false, labels: [] },
    unsavedStatins: [],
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
    labCopy: {
      dates: [],
      availableItems: [],
      mode: 'single',
      selectedDateIdx: 0,
      selectedKeys: new Set(),
      trendPreset: 'lipid',
      trendMaxRows: 3,
      customTrendKeys: new Set(['TC', 'TG', 'HDL', 'LDL']),
    },
  };

  const els = {
    pillView: document.getElementById('pill-view'),
    pillDrag: document.getElementById('pill-drag'),
    pillResizeLeft: document.getElementById('pill-resize-left'),
    pillResizeRight: document.getElementById('pill-resize-right'),
    pillDot: document.getElementById('pill-dot'),
    pillMarquee: document.getElementById('pill-marquee'),
    pillMarqueeTrack: document.getElementById('pill-marquee-track'),
    pillText: document.getElementById('pill-text'),
    pillTextClone: document.getElementById('pill-text-clone'),
    pillExpandBtn: document.getElementById('pill-expand-btn'),
    cardView: document.getElementById('card-view'),
    cardDrag: document.getElementById('card-drag'),
    collapseBtn: document.getElementById('collapse-btn'),
    syncBadge: document.getElementById('sync-badge'),
    idleView: document.getElementById('idle-view'),
    idleReason: document.getElementById('idle-reason'),
    activeView: document.getElementById('active-view'),
    ptDemo: document.getElementById('pt-demo'),
    threeHighsBadge: document.getElementById('three-highs-badge'),
    drugTrackBadge: document.getElementById('drug-track-badge'),
    rxBadge: document.getElementById('rx-badge'),
    rxDetail: document.getElementById('rx-detail'),
    unsavedStatinBanner: document.getElementById('unsaved-statin-banner'),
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
    tabDotLab: document.getElementById('tab-dot-lab'),
    panelLipid: document.getElementById('panel-lipid'),
    panelSglt2i: document.getElementById('panel-sglt2i'),
    panelLab: document.getElementById('panel-lab'),
    labPtDemo: document.getElementById('lab-pt-demo'),
    labEmptyMsg: document.getElementById('lab-empty-msg'),
    labSingleBox: document.getElementById('lab-single-box'),
    labTrendBox: document.getElementById('lab-trend-box'),
    labPreviewBox: document.getElementById('lab-preview-box'),
    labDateSelect: document.getElementById('lab-date-select'),
    labItemGrid: document.getElementById('lab-item-grid'),
    labCustomGrid: document.getElementById('lab-custom-grid'),
    labPreview: document.getElementById('lab-preview'),
    labCopyBtn: document.getElementById('lab-copy-btn'),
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

  let marqueeRafId = 0;

  function updatePillMarquee() {
    if (!els.pillMarquee || els.pillView.hidden) return;
    const boxW = els.pillMarquee.clientWidth;
    if (boxW <= 0) return;

    const wasOverflowing = els.pillMarquee.classList.contains('is-overflowing');
    const padRight = wasOverflowing ? parseFloat(getComputedStyle(els.pillText).paddingRight) || 0 : 0;
    const textW = Math.max(0, Math.ceil(els.pillText.getBoundingClientRect().width - padRight));

    if (textW > boxW + 1) {
      const text = els.pillText.textContent || '';
      if (els.pillTextClone.textContent !== text) {
        els.pillTextClone.textContent = text;
      }
      const gap = 28;
      const dist = textW + gap;
      const dur = Math.max(4.5, dist / 36);
      els.pillMarqueeTrack.style.setProperty('--marquee-dist', `-${dist}px`);
      els.pillMarqueeTrack.style.setProperty('--marquee-dur', `${dur.toFixed(2)}s`);
      els.pillMarquee.classList.add('is-overflowing');
    } else {
      els.pillMarquee.classList.remove('is-overflowing');
      if (els.pillTextClone.textContent) {
        els.pillTextClone.textContent = '';
      }
      els.pillMarqueeTrack.style.removeProperty('--marquee-dist');
      els.pillMarqueeTrack.style.removeProperty('--marquee-dur');
    }
  }

  function scheduleMarqueeUpdate() {
    if (marqueeRafId) cancelAnimationFrame(marqueeRafId);
    marqueeRafId = requestAnimationFrame(() => {
      marqueeRafId = 0;
      updatePillMarquee();
    });
  }

  window.updatePillMarquee = updatePillMarquee;

  function setCollapsed(collapsed, fromUser) {
    state.isCollapsed = Boolean(collapsed);
    els.pillView.hidden = !state.isCollapsed;
    els.cardView.hidden = state.isCollapsed;
    if (fromUser) {
      callApi('set_collapsed', state.isCollapsed);
    }
    if (state.isCollapsed) {
      scheduleMarqueeUpdate();
      setTimeout(updatePillMarquee, 120);
    }
  }

  window.onSyncCollapsedState = function (collapsed) {
    state.isCollapsed = Boolean(collapsed);
    els.pillView.hidden = !state.isCollapsed;
    els.cardView.hidden = state.isCollapsed;
    if (state.isCollapsed) {
      scheduleMarqueeUpdate();
      setTimeout(updatePillMarquee, 120);
    }
  };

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
    const primaryUnsaved = state.unsavedStatins && state.unsavedStatins.length > 0 ? state.unsavedStatins[0] : null;
    const statinTrack = (primaryUnsaved && primaryUnsaved.track) || rx.statin_track || rx.last_track || null;
    const isTable1Drug = statinTrack === 'table1' || statinTrack === 'ezetimibe_6w' || statinTrack === 'combo_6w';
    const isTable2Drug = statinTrack === 'table2' || statinTrack === 'ezetimibe_3m' || statinTrack === 'combo_3m';
    const pillLabel = primaryUnsaved ? '開立中' : '目前用藥';

    // Table 1
    els.cardNew.className = 'verdict-card' + (newRes.eligible ? ' eligible' : '') + (isTable1Drug ? ' current-drug-track' : '');
    els.activeTrackNew.textContent = pillLabel;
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
    els.activeTrackOld.textContent = pillLabel;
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

    // Continuation Target Banner (Treatment Goal tracking on post-Rx labs only; pre-Rx baseline uses reimbursement eligibility)
    const isPreRxLab = Boolean(activeInfo.raw && activeInfo.raw.is_pre_rx);
    if (rx.status === 'continuing' && !activeInfo.isExternal && state.selectedIndex === 0 && !isPreRxLab && lipid.ldl !== null) {
      els.targetBanner.hidden = false;
      if (targetRes.t1AtTarget) {
        els.targetBanner.className = 'target-banner at-target';
        els.targetBanner.textContent = `治療目標追蹤（表一目標 LDL < ${newRes.ldlTarget}）：目標已達（目前 ${lipid.ldl}）`;
      } else {
        els.targetBanner.className = 'target-banner off-target';
        els.targetBanner.textContent = `治療目標追蹤（表一目標 LDL < ${newRes.ldlTarget}）：LDL 目標未達，距目標差 ${targetRes.t1Gap} mg/dL（可點歷次血脂查用藥前基準）`;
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

  async function writeClipboard(text) {
    if (!text) return false;
    try {
      const ok = await callApi('copy_text', text);
      if (ok) return true;
    } catch (_) {
      // ignore and fall back
    }
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_) {
        return false;
      }
    }
    return false;
  }

  function updatePillSummary() {
    if (!state.isConfirmed) {
      els.pillText.textContent = '候診待機';
      els.pillDot.className = 'pill-dot idle';
      callApi('update_tray_tooltip', '候診待機');
      scheduleMarqueeUpdate();
      return;
    }
    if (state.activeTab === 'sglt2i_nhi' && state.sglt2.lastEval) {
      const s2 = state.sglt2.lastEval;
      els.pillText.textContent = s2.pillSummary;
      els.pillDot.className = 'pill-dot ' + (s2.overallEligible ? 'eligible' : 'not-eligible');
      callApi('update_tray_tooltip', s2.pillSummary);
      scheduleMarqueeUpdate();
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
      const isPreRxLab = Boolean(activeInfo.raw && activeInfo.raw.is_pre_rx);
      if (rx.status === 'continuing' && state.selectedIndex === 0 && !activeInfo.isExternal) {
        if (evalResult.dmContinuingEligible) {
          const goalTxt = (!isPreRxLab && targetRes.t1AtTarget !== null)
            ? (targetRes.t1AtTarget ? '目標已達' : '目標未達')
            : '';
          pillMsg = `DM續用符合給付${goalTxt ? '・' + goalTxt : ''}・${ldlLabel}`;
          dotCls = 'eligible';
        } else if (isPreRxLab) {
          pillMsg = `${activeStatus}・${ldlLabel}`;
          dotCls = activeEligible ? 'eligible' : 'not-eligible';
        } else if (targetRes.t1AtTarget !== null) {
          const goalTxt = targetRes.t1AtTarget ? '目標已達' : '目標未達';
          if (activeEligible) {
            pillMsg = `${activeStatus}・${goalTxt}・${ldlLabel}`;
            dotCls = 'eligible';
          } else {
            pillMsg = `續用中・${goalTxt}・${ldlLabel}`;
            dotCls = targetRes.t1AtTarget ? 'eligible' : 'not-eligible';
          }
        }
      }
      els.pillText.textContent = pillMsg;
      if (state.unsavedStatins && state.unsavedStatins.length > 0) {
        const u0 = state.unsavedStatins[0];
        const prefix = `開立${u0.short_track || u0.track_label}`;
        pillMsg = `${prefix}・${pillMsg}`;
        els.pillText.textContent = pillMsg;
      }
      els.pillDot.className = 'pill-dot ' + dotCls;
      callApi('update_tray_tooltip', pillMsg);
      scheduleMarqueeUpdate();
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

  function refreshLabPreview() {
    if (!window.LabFormatter) return;
    const lc = state.labCopy;
    if (!lc.dates.length) {
      els.labPreview.value = '';
      return;
    }
    if (lc.mode === 'single') {
      const entry = lc.dates[lc.selectedDateIdx] || lc.dates[0];
      els.labPreview.value = window.LabFormatter.formatSingleDate(entry, lc.selectedKeys, { showArrows: true });
    } else {
      const preset = window.LabFormatter.TREND_PRESETS[lc.trendPreset];
      const keys = lc.trendPreset === 'custom'
        ? lc.availableItems.map(it => it.key).filter(k => lc.customTrendKeys.has(k))
        : (preset ? preset.keys : []);
      els.labPreview.value = window.LabFormatter.formatTrendTable(
        lc.dates,
        keys,
        lc.trendMaxRows > 0 ? lc.trendMaxRows : null
      );
    }
  }

  function renderLabSingleGrid() {
    const lc = state.labCopy;
    const entry = lc.dates[lc.selectedDateIdx];
    els.labItemGrid.replaceChildren();
    if (!entry) return;
    entry.items.forEach(item => {
      const btn = document.createElement('button');
      btn.type = 'button';
      const selected = lc.selectedKeys.has(item.key);
      btn.className = 'lab-item-chip' + (selected ? ' selected' : '') + (item.flag ? ' flag-' + item.flag : '');
      const arrow = window.LabFormatter ? window.LabFormatter.flagArrow(item.flag) : '';
      const valSpan = document.createElement('span');
      valSpan.textContent = `${item.short} ${item.val}${item.unit_suffix || ''}`;
      btn.appendChild(valSpan);
      if (arrow) {
        const abn = document.createElement('span');
        abn.className = 'abn-tag';
        abn.textContent = arrow;
        btn.appendChild(abn);
      }
      btn.addEventListener('click', () => {
        if (lc.selectedKeys.has(item.key)) {
          lc.selectedKeys.delete(item.key);
        } else {
          lc.selectedKeys.add(item.key);
        }
        renderLabSingleGrid();
        refreshLabPreview();
      });
      els.labItemGrid.appendChild(btn);
    });
  }

  function renderLabCustomTrendGrid() {
    const lc = state.labCopy;
    els.labCustomGrid.replaceChildren();
    if (lc.trendPreset !== 'custom') {
      els.labCustomGrid.hidden = true;
      return;
    }
    els.labCustomGrid.hidden = false;
    lc.availableItems.forEach(item => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lab-item-chip' + (lc.customTrendKeys.has(item.key) ? ' selected' : '');
      btn.textContent = item.short;
      btn.addEventListener('click', () => {
        if (lc.customTrendKeys.has(item.key)) {
          lc.customTrendKeys.delete(item.key);
        } else {
          lc.customTrendKeys.add(item.key);
        }
        renderLabCustomTrendGrid();
        refreshLabPreview();
      });
      els.labCustomGrid.appendChild(btn);
    });
  }

  function renderLabCopyPanel() {
    const lc = state.labCopy;
    const hasDates = lc.dates.length > 0;
    els.labEmptyMsg.hidden = hasDates;
    els.labSingleBox.hidden = !hasDates || lc.mode !== 'single';
    els.labTrendBox.hidden = !hasDates || lc.mode !== 'trend';
    els.labPreviewBox.hidden = !hasDates;

    document.querySelectorAll('[data-lab-mode]').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.labMode === lc.mode);
    });
    document.querySelectorAll('[data-trend-preset]').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.trendPreset === lc.trendPreset);
    });
    document.querySelectorAll('[data-trend-rows]').forEach(btn => {
      btn.classList.toggle('active', Number(btn.dataset.trendRows) === lc.trendMaxRows);
    });

    els.labDateSelect.replaceChildren();
    lc.dates.forEach((d, idx) => {
      const opt = document.createElement('option');
      opt.value = String(idx);
      opt.textContent = `${d.display_date} (${d.items.length}項${d.has_abnormal ? '・有異常' : ''})`;
      els.labDateSelect.appendChild(opt);
    });
    if (hasDates) {
      lc.selectedDateIdx = Math.min(lc.selectedDateIdx, lc.dates.length - 1);
      els.labDateSelect.value = String(lc.selectedDateIdx);
      renderLabSingleGrid();
      renderLabCustomTrendGrid();
      refreshLabPreview();
    } else {
      els.labPreview.value = '';
    }
  }

  function renderIdleState(reasonText) {
    state.isConfirmed = false;
    state.sessionToken = null;
    state.threeHighs = { has_any: false, labels: [] };
    state.historicalThreeHighs = { has_any: false, labels: [] };
    state.unsavedStatins = [];
    state.lipids = [];
    if (els.threeHighsBadge) els.threeHighsBadge.hidden = true;
    if (els.unsavedStatinBanner) els.unsavedStatinBanner.hidden = true;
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
    state.labCopy.dates = [];
    state.labCopy.availableItems = [];
    state.labCopy.selectedDateIdx = 0;
    state.labCopy.selectedKeys = new Set();
    els.labPreview.value = '';
    clearExternalInputs();

    els.syncBadge.textContent = '待機中';
    els.syncBadge.className = 'sync-badge idle';
    els.idleReason.textContent = reasonText || '目前處於候診清單或未開啟看診視窗，已清空上一位資料。';
    els.idleView.hidden = false;
    els.activeView.hidden = true;
    els.tabDotLipid.className = 'tab-dot idle';
    els.tabDotSglt2i.className = 'tab-dot idle';
    if (els.tabDotLab) els.tabDotLab.className = 'tab-dot idle';
    els.pillDot.className = 'pill-dot idle';
    els.pillText.textContent = '候診待機';
    callApi('update_tray_tooltip', '候診待機');
    scheduleMarqueeUpdate();
  }

  window.onClinicStateUpdate = function (payload) {
    if (!payload || payload.status !== 'confirmed') {
      renderIdleState(payload && payload.reason_zh ? payload.reason_zh : '');
      return;
    }

    const isNewPatient = payload.session_token !== state.sessionToken;
    const prevAutoRisks = state.autoRisks || {};
    const prevS2AutoFlags = (state.sglt2 && state.sglt2.autoFlags) || {};
    const mod = (payload.modules && payload.modules.lipid_nhi_261) || {};
    const modS2 = (payload.modules && payload.modules.sglt2i_nhi) || {};
    const modLab = (payload.modules && payload.modules.lab_copy) || {};

    state.isConfirmed = true;
    state.sessionToken = payload.session_token;
    state.demographics = payload.demographics || { gender: 'male', gender_label: '男', age: 50 };
    state.threeHighs = payload.current_three_highs || payload.three_highs || { has_any: false, labels: [] };
    state.historicalThreeHighs = payload.historical_three_highs || { has_any: false, labels: [] };
    state.unsavedStatins = payload.unsaved_statins || [];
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

    state.labCopy.dates = modLab.dates || [];
    state.labCopy.availableItems = modLab.available_items || [];

    if (isNewPatient) {
      state.selectedIndex = 0;
      state.labCopy.selectedDateIdx = 0;
      state.labCopy.selectedKeys = new Set(
        window.LabFormatter && state.labCopy.dates.length
          ? window.LabFormatter.getDefaultSingleKeys(state.labCopy.dates[0])
          : []
      );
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
    } else {
      for (const [k, info] of Object.entries(state.autoRisks)) {
        const wasChecked = Boolean(prevAutoRisks[k] && prevAutoRisks[k].checked);
        if (info && info.checked && !wasChecked) {
          state.manualRisks[k] = true;
        }
      }
      for (const [k, info] of Object.entries(state.sglt2.autoFlags)) {
        const wasChecked = Boolean(prevS2AutoFlags[k] && prevS2AutoFlags[k].checked);
        if (info && info.checked && !wasChecked) {
          state.sglt2.manualFlags[k] = true;
        }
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

    if (els.threeHighsBadge) {
      if (state.threeHighs && state.threeHighs.has_any && Array.isArray(state.threeHighs.labels) && state.threeHighs.labels.length) {
        els.threeHighsBadge.textContent = `當次三高：${state.threeHighs.labels.join('/')}`;
        els.threeHighsBadge.hidden = false;
      } else if (state.historicalThreeHighs && state.historicalThreeHighs.has_any && Array.isArray(state.historicalThreeHighs.labels) && state.historicalThreeHighs.labels.length) {
        els.threeHighsBadge.textContent = `過往三高：${state.historicalThreeHighs.labels.join('/')}`;
        els.threeHighsBadge.hidden = false;
      } else {
        els.threeHighsBadge.hidden = true;
      }
    }

    if (els.unsavedStatinBanner) {
      if (state.unsavedStatins && state.unsavedStatins.length > 0) {
        const u0 = state.unsavedStatins[0];
        const isT2 = u0.track === 'table2' || u0.track === 'ezetimibe_3m' || u0.track === 'combo_3m';
        const dnoTxt = u0.dno ? ` [${u0.dno}]` : '';
        const extraTxt = state.unsavedStatins.length > 1 ? ` 等共${state.unsavedStatins.length}項` : '';
        els.unsavedStatinBanner.textContent = `開立中（未存檔）：${u0.name} →【${u0.track_label}】${dnoTxt}${extraTxt}`;
        els.unsavedStatinBanner.className = 'unsaved-banner ' + (isT2 ? 'table2' : 'table1');
        els.unsavedStatinBanner.hidden = false;
      } else {
        els.unsavedStatinBanner.hidden = true;
      }
    }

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

    // Update Lab Copy panel & dot
    els.labPtDemo.textContent = `${state.demographics.gender_label}・${ageTxt}`;
    if (els.tabDotLab) {
      els.tabDotLab.className = 'tab-dot ' + (state.labCopy.dates.length ? 'eligible' : 'idle');
    }
    renderLabCopyPanel();
  };

  // Tab switching
  document.querySelectorAll('.tab-btn[data-tab]').forEach(btn => {
    btn.addEventListener('click', () => {
      const target = btn.dataset.tab;
      state.activeTab = target;
      document.querySelectorAll('.tab-btn[data-tab]').forEach(b => b.classList.toggle('active', b.dataset.tab === target));
      els.panelLipid.hidden = target !== 'lipid_nhi_261';
      els.panelSglt2i.hidden = target !== 'sglt2i_nhi';
      if (els.panelLab) els.panelLab.hidden = target !== 'lab_copy';
      updatePillSummary();
    });
  });

  // Wire UI interactions (protect action buttons from drag capture)
  [els.pillExpandBtn, els.collapseBtn].forEach(btn => {
    if (!btn) return;
    btn.addEventListener('mousedown', ev => ev.stopPropagation());
  });
  [els.pillDrag, els.cardDrag].forEach(el => {
    if (!el) return;
    el.addEventListener('mousedown', ev => {
      if (ev.button !== 0) return;
      ev.preventDefault();
      callApi('begin_drag');
    });
  });
  if (els.pillResizeLeft) {
    els.pillResizeLeft.addEventListener('mousedown', ev => {
      if (ev.button !== 0) return;
      ev.preventDefault();
      ev.stopPropagation();
      callApi('begin_resize', 'left');
    });
  }
  if (els.pillResizeRight) {
    els.pillResizeRight.addEventListener('mousedown', ev => {
      if (ev.button !== 0) return;
      ev.preventDefault();
      ev.stopPropagation();
      callApi('begin_resize', 'right');
    });
  }
  if (typeof ResizeObserver !== 'undefined' && els.pillMarquee) {
    new ResizeObserver(() => scheduleMarqueeUpdate()).observe(els.pillMarquee);
  }
  window.addEventListener('resize', scheduleMarqueeUpdate);

  els.collapseBtn.addEventListener('click', () => setCollapsed(true, true));
  els.pillExpandBtn.addEventListener('click', () => setCollapsed(false, true));

  document.addEventListener('contextmenu', ev => {
    if (ev.target && typeof ev.target.closest === 'function' && ev.target.closest('input, textarea, select')) {
      return;
    }
    ev.preventDefault();
    callApi('show_context_menu');
  });

  document.querySelectorAll('[data-lab-mode]').forEach(btn => {
    btn.addEventListener('click', () => {
      state.labCopy.mode = btn.dataset.labMode;
      renderLabCopyPanel();
    });
  });

  els.labDateSelect.addEventListener('change', () => {
    state.labCopy.selectedDateIdx = Number(els.labDateSelect.value) || 0;
    const entry = state.labCopy.dates[state.labCopy.selectedDateIdx];
    state.labCopy.selectedKeys = new Set(
      window.LabFormatter && entry ? window.LabFormatter.getDefaultSingleKeys(entry) : []
    );
    renderLabSingleGrid();
    refreshLabPreview();
  });

  document.querySelectorAll('[data-lab-filter]').forEach(btn => {
    btn.addEventListener('click', () => {
      const entry = state.labCopy.dates[state.labCopy.selectedDateIdx];
      if (!entry) return;
      const mode = btn.dataset.labFilter;
      if (mode === 'chronic') {
        state.labCopy.selectedKeys = new Set(
          window.LabFormatter ? window.LabFormatter.getDefaultSingleKeys(entry) : []
        );
      } else if (mode === 'all') {
        state.labCopy.selectedKeys = new Set(entry.items.map(it => it.key));
      } else if (mode === 'abnormal') {
        state.labCopy.selectedKeys = new Set(entry.items.filter(it => Boolean(it.flag)).map(it => it.key));
      } else if (mode === 'clear') {
        state.labCopy.selectedKeys = new Set();
      }
      renderLabSingleGrid();
      refreshLabPreview();
    });
  });

  document.querySelectorAll('[data-trend-preset]').forEach(btn => {
    btn.addEventListener('click', () => {
      state.labCopy.trendPreset = btn.dataset.trendPreset;
      renderLabCopyPanel();
    });
  });

  document.querySelectorAll('[data-trend-rows]').forEach(btn => {
    btn.addEventListener('click', () => {
      state.labCopy.trendMaxRows = Number(btn.dataset.trendRows);
      renderLabCopyPanel();
    });
  });

  els.labCopyBtn.addEventListener('click', async () => {
    const txt = (els.labPreview.value || '').replace(/[\s\r\n]+$/, '');
    if (!txt.trim()) return;
    const ok = await writeClipboard(txt);
    const orig = '複製到剪貼簿';
    els.labCopyBtn.textContent = ok ? '已複製 ✓' : '複製失敗';
    els.labCopyBtn.classList.toggle('copied', ok);
    setTimeout(() => {
      els.labCopyBtn.textContent = orig;
      els.labCopyBtn.classList.remove('copied');
    }, 1400);
  });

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
      scheduleMarqueeUpdate();
    });
  });
})();
