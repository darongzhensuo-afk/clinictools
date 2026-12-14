(function (globalScope) {
  'use strict';

  const TREND_PRESETS = {
    lipid: { label: '血脂', keys: ['TC', 'TG', 'HDL', 'LDL'] },
    dm: { label: '血糖', keys: ['AC', 'A1c'] },
    renal: { label: '腎功', keys: ['BUN', 'Cr', 'eGFR', 'UACR'] },
    liver: { label: '肝功', keys: ['AST', 'ALT', 'GGT', 'ALP'] },
    custom: { label: '自選', keys: [] },
  };

  const SHORT_LABELS = {
    AC: 'AC',
    PC: 'PC',
    A1c: 'A1c',
    TC: 'TC',
    TG: 'TG',
    HDL: 'HDL',
    LDL: 'LDL',
    AST: 'AST',
    ALT: 'ALT',
    GGT: 'γ-GT',
    ALP: 'Alk-P',
    BUN: 'BUN',
    Cr: 'Cr',
    eGFR: 'eGFR',
    UACR: 'UACR',
    UA: 'UA',
    Na: 'Na',
    K: 'K',
    Ca: 'Ca',
    Alb: 'Alb',
    TSH: 'TSH',
    FT4: 'fT4',
  };

  function flagArrow(flag) {
    if (flag === 'H') return '↑';
    if (flag === 'L') return '↓';
    if (flag === 'A') return '*';
    return '';
  }

  function displayWidth(str) {
    const s = String(str || '');
    let w = 0;
    for (let i = 0; i < s.length; i++) {
      const code = s.charCodeAt(i);
      if (code > 0x7f && !(code >= 0x2190 && code <= 0x21ff)) {
        w += 2;
      } else {
        w += 1;
      }
    }
    return w;
  }

  function padLeft(str, width) {
    const s = String(str || '');
    const diff = width - displayWidth(s);
    return diff > 0 ? ' '.repeat(diff) + s : s;
  }

  function padRight(str, width) {
    const s = String(str || '');
    const diff = width - displayWidth(s);
    return diff > 0 ? s + ' '.repeat(diff) : s;
  }

  function getDefaultSingleKeys(dateEntry) {
    if (!dateEntry || !Array.isArray(dateEntry.items) || dateEntry.items.length === 0) {
      return [];
    }
    const chronic = dateEntry.items.filter(it => it.category === 'chronic');
    if (chronic.length > 0) {
      return chronic.map(it => it.key);
    }
    const nonDerived = dateEntry.items.filter(it => it.category !== 'derived');
    if (nonDerived.length > 0) {
      return nonDerived.map(it => it.key);
    }
    return dateEntry.items.map(it => it.key);
  }

  function formatSingleDate(dateEntry, selectedKeySet, options) {
    if (!dateEntry || !Array.isArray(dateEntry.items) || dateEntry.items.length === 0) {
      return '';
    }
    const showArrows = !options || options.showArrows !== false;
    const parts = [];
    for (const item of dateEntry.items) {
      if (selectedKeySet && !selectedKeySet.has(item.key)) {
        continue;
      }
      const suffix = item.unit_suffix || '';
      const arrow = showArrows ? flagArrow(item.flag) : '';
      parts.push(`${item.short} ${item.val}${suffix}${arrow}`);
    }
    if (parts.length === 0) {
      return '';
    }
    return `${dateEntry.hdate} Lab: ${parts.join(', ')}`;
  }

  function formatQuickPillCopy(dates) {
    if (!Array.isArray(dates) || dates.length === 0) {
      return '';
    }
    const latest = dates[0];
    const keys = new Set(getDefaultSingleKeys(latest));
    return formatSingleDate(latest, keys, { showArrows: true });
  }

  function formatTrendTable(dates, keys, maxRows) {
    const cols = Array.isArray(keys) ? keys.filter(Boolean) : [];
    if (cols.length === 0 || !Array.isArray(dates) || dates.length === 0) {
      return '';
    }

    const discoveredShorts = Object.assign({}, SHORT_LABELS);
    for (const d of dates) {
      if (!d || !Array.isArray(d.items)) continue;
      for (const it of d.items) {
        if (it && it.key && it.short && !discoveredShorts[it.key]) {
          discoveredShorts[it.key] = it.short;
        }
      }
    }
    const colShorts = cols.map(k => discoveredShorts[k] || k);

    const rows = [];
    for (const d of dates) {
      if (!d || !Array.isArray(d.items)) continue;
      const itemMap = new Map();
      for (const it of d.items) {
        if (it && it.key) {
          itemMap.set(it.key, it);
        }
      }
      let hasAny = false;
      const cells = cols.map(k => {
        const hit = itemMap.get(k);
        if (hit && hit.val !== null && hit.val !== undefined && String(hit.val).trim() !== '') {
          hasAny = true;
          return String(hit.val).trim();
        }
        return '-';
      });
      if (hasAny) {
        rows.push({ hdate: String(d.hdate || ''), cells });
      }
      if (typeof maxRows === 'number' && maxRows > 0 && rows.length >= maxRows) {
        break;
      }
    }

    if (rows.length === 0) {
      return '';
    }

    const dateColW = Math.max(7, ...rows.map(r => displayWidth(r.hdate)));
    const colWidths = colShorts.map((h, i) =>
      Math.max(displayWidth(h), ...rows.map(r => displayWidth(r.cells[i])))
    );

    const header =
      ' '.repeat(dateColW) +
      '  ' +
      colShorts.map((h, i) => padLeft(h, colWidths[i])).join('  ');

    const bodyLines = rows.map(
      r =>
        padRight(r.hdate, dateColW) +
        '  ' +
        r.cells.map((c, i) => padLeft(c, colWidths[i])).join('  ')
    );

    return [header, ...bodyLines].join('\n');
  }

  const api = {
    TREND_PRESETS,
    flagArrow,
    displayWidth,
    getDefaultSingleKeys,
    formatSingleDate,
    formatQuickPillCopy,
    formatTrendTable,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  } else {
    globalScope.LabFormatter = api;
  }
})(typeof window !== 'undefined' ? window : globalThis);
