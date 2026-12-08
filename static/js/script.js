/* Hisaab Kitaab frontend.
 *
 * Plain JavaScript, no build step. Every page loads this one file and starts
 * only the parts whose elements it finds:
 *   dashboard           -> initDashboard()
 *   transactions list   -> initTransactions()
 *   add / edit form     -> initForm()
 *
 * All data comes from the FastAPI JSON API with fetch(). Anything that comes
 * from the API or from a user is put on the page as text, never as HTML.
 */
(() => {
  'use strict';

  /* ======================================================================
     Helpers
     ====================================================================== */

  const $ = (selector, root = document) => root.querySelector(selector);

  /** Build an element. Children that are strings become text nodes (safe). */
  function h(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value === null || value === undefined || value === false) continue;
      if (key === 'class') node.className = value;
      else node.setAttribute(key, value === true ? '' : value);
    }
    for (const child of children.flat()) {
      if (child !== null && child !== undefined && child !== false) node.append(child);
    }
    return node;
  }

  // ---- formatting ----
  const rupees = new Intl.NumberFormat('en-IN', {
    style: 'currency', currency: 'INR', minimumFractionDigits: 2, maximumFractionDigits: 2,
  });
  /** 1234.5 -> ₹1,234.50 (Indian digit grouping). Negatives use a real minus sign. */
  const money = (n) => rupees.format(n).replace('-', '−');

  const percentFmt = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 1 });
  const dateFmt = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
  const monthFmt = new Intl.DateTimeFormat('en-IN', { month: 'long', year: 'numeric' });

  const pad = (n) => String(n).padStart(2, '0');
  /** Local calendar date as YYYY-MM-DD. (toISOString() is UTC and gives the wrong day in IST at night.) */
  const isoDate = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  /** 'YYYY-MM-DD' -> local Date (new Date('2026-11-16') would be parsed as UTC). */
  const parseISO = (s) => {
    const [y, m, d] = s.split('-').map(Number);
    return new Date(y, m - 1, d);
  };
  const formatDay = (iso) => dateFmt.format(parseISO(iso));

  // ---- talking to the API ----
  const FIELD_LABELS = { amount: 'Amount', category_id: 'Category', date: 'Date', note: 'Note', type: 'Type' };

  class ApiError extends Error {
    constructor(status, detail) {
      super(describeError(detail, status));
      this.status = status;
      this.detail = detail;
    }
  }

  /** The API reports errors two ways: a string (our own checks) or a list (validation). */
  function describeError(detail, status) {
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail.length) {
      return detail.map((d) => {
        const field = Array.isArray(d.loc) ? d.loc[d.loc.length - 1] : null;
        return field && FIELD_LABELS[field] ? `${FIELD_LABELS[field]}: ${d.msg}.` : `${d.msg}.`;
      }).join(' ');
    }
    return `Something went wrong (error ${status}).`;
  }

  async function api(path, { method = 'GET', params, body } = {}) {
    const url = new URL(path, window.location.origin);
    for (const [key, value] of Object.entries(params || {})) {
      if (value !== undefined && value !== null && value !== '') url.searchParams.set(key, value);
    }
    let response;
    try {
      response = await fetch(url, {
        method,
        headers: body ? { 'Content-Type': 'application/json' } : undefined,
        body: body ? JSON.stringify(body) : undefined,
      });
    } catch {
      throw new ApiError(0, "Can't reach the server. Check that it's running, then try again.");
    }
    if (response.status === 204) return null;
    let data = null;
    try { data = await response.json(); } catch { /* not JSON */ }
    if (!response.ok) throw new ApiError(response.status, data && data.detail);
    return data;
  }

  // ---- page feedback ----
  function showError(message) {
    const box = $('#page-error');
    box.textContent = message;
    box.hidden = false;
  }
  function clearError() {
    const box = $('#page-error');
    box.hidden = true;
    box.textContent = '';
  }

  let toastTimer;
  function toast(message) {
    const box = $('#toast');
    box.textContent = message;
    box.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => box.classList.remove('show'), 3500);
  }

  /** One row of the ledger: Money in and Money out are separate columns. */
  function ledgerRow(tx, withActions) {
    const label = tx.note || tx.category.name;
    const isIncome = tx.type === 'income';
    return h('tr', {},
      h('td', { class: 'date' }, formatDay(tx.date)),
      h('td', { class: 'desc' }, tx.note ? tx.note : h('span', { class: 'muted' }, 'No note')),
      h('td', { class: 'cat' }, tx.category.name),
      h('td', { class: 'num in' }, isIncome ? money(tx.amount) : ''),
      h('td', { class: 'num out' }, isIncome ? '' : money(tx.amount)),
      withActions && h('td', { class: 'act' },
        h('a', { href: `/edit/${tx.id}`, 'aria-label': `Edit ${label}, ${formatDay(tx.date)}` }, 'Edit'),
        h('button', {
          type: 'button', class: 'link-btn danger', 'data-action': 'delete', 'data-id': tx.id,
          'aria-label': `Delete ${label}, ${formatDay(tx.date)}`,
        }, 'Delete'),
      ),
    );
  }

  const lastDayOfMonth = (year, month) => new Date(year, month, 0).getDate(); // month is 1-12

  /* ======================================================================
     Charts (Chart.js, bundled in static/js/vendor)
     ======================================================================
     Colour roles: income = series 1 (blue), expenses = series 2 (orange) in
     every chart; the doughnut uses series 1-5 in rank order and gray for
     "Other". All colours come from CSS custom properties.                  */

  const chartsAvailable = () => typeof window.Chart !== 'undefined';
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  function chartColors() {
    return {
      surface: cssVar('--paper'),
      ink: cssVar('--ink'),
      ink2: cssVar('--ink-2'),
      muted: cssVar('--chart-muted'),
      grid: cssVar('--chart-grid'),
      axis: cssVar('--chart-axis'),
      income: cssVar('--series-1'),
      expense: cssVar('--series-2'),
      other: cssVar('--series-other'),
      slots: [1, 2, 3, 4, 5].map((n) => cssVar(`--series-${n}`)),
    };
  }

  /** '#2A78D6', 0.1 -> 'rgba(42, 120, 214, 0.1)' */
  function withAlpha(hex, alpha) {
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${n >> 16}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
  }
  /** Mix a colour with white; used for the "lifted" look of a hovered bar. */
  function lighten(hex, amount) {
    const n = parseInt(hex.slice(1), 16);
    const mix = (c) => Math.round(c + (255 - c) * amount);
    return `rgb(${mix(n >> 16)}, ${mix((n >> 8) & 255)}, ${mix(n & 255)})`;
  }

  const compactFmt = new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 1 });
  const compactRupees = (v) => `₹${compactFmt.format(v)}`; // axis ticks: ₹10K, ₹1.2L
  const sumPaise = (values) => values.reduce((total, v) => total + Math.round(v * 100), 0) / 100;

  const charts = {};
  function drawChart(canvasId, config) {
    if (charts[canvasId]) charts[canvasId].destroy();
    charts[canvasId] = new window.Chart($(`#${canvasId}`), config);
    return charts[canvasId];
  }
  function dropChart(canvasId) {
    if (charts[canvasId]) { charts[canvasId].destroy(); delete charts[canvasId]; }
  }

  let chartsConfigured = false;
  function configureCharts() {
    if (chartsConfigured || !chartsAvailable()) return;
    const c = chartColors();
    window.Chart.defaults.font.family = cssVar('--body');
    window.Chart.defaults.font.size = 12;
    window.Chart.defaults.color = c.muted;
    // Change only the duration: replacing the whole defaults.animation object breaks tooltip animation.
    window.Chart.defaults.animation.duration = reducedMotion ? 0 : 300;
    chartsConfigured = true;
  }

  /** Tooltip: dark, values in bold, a short line as each series' key. */
  function tooltipStyle(c, callbacks) {
    return {
      backgroundColor: c.ink, titleColor: '#FFFFFF', bodyColor: '#FFFFFF', footerColor: '#D5DCE8',
      titleFont: { weight: '400' }, bodyFont: { weight: '600' }, footerFont: { weight: '400' },
      padding: 10, cornerRadius: 4, boxPadding: 4, usePointStyle: true,
      callbacks: { labelPointStyle: () => ({ pointStyle: 'line', rotation: 0 }), ...callbacks },
    };
  }

  /** A vertical hairline that follows the pointer on the line chart. */
  const crosshairPlugin = {
    id: 'crosshair',
    beforeDatasetsDraw(chart, _args, opts) {
      const active = chart.tooltip && chart.tooltip.getActiveElements();
      if (!active || !active.length) return;
      const { ctx, chartArea } = chart;
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(active[0].element.x, chartArea.top);
      ctx.lineTo(active[0].element.x, chartArea.bottom);
      ctx.lineWidth = 1;
      ctx.strokeStyle = opts.color;
      ctx.stroke();
      ctx.restore();
    },
  };

  /** One direct label, on the last point of the line: the number the reader most wants. */
  const endLabelPlugin = {
    id: 'endLabel',
    afterDatasetsDraw(chart, _args, opts) {
      const values = chart.data.datasets[0].data;
      let index = values.length - 1;
      while (index >= 0 && (values[index] === null || values[index] === undefined)) index -= 1;
      if (index < 0) return;
      const point = chart.getDatasetMeta(0).data[index];
      const { ctx, chartArea } = chart;
      ctx.save();
      ctx.font = `600 12px ${cssVar('--body')}`;
      ctx.fillStyle = opts.color;
      ctx.textAlign = 'right';
      ctx.textBaseline = 'bottom';
      ctx.fillText(money(values[index]), Math.min(point.x + 4, chartArea.right + 8), Math.max(12, point.y - 10));
      ctx.restore();
    },
  };

  /** 'YYYY-MM' -> ['Nov', '2026'] (year shown on the first label and each January) or 'Nov'. */
  function monthTick(yearMonth, showYear) {
    const [year, month] = yearMonth.split('-').map(Number);
    const short = new Date(year, month - 1, 1).toLocaleString('en-IN', { month: 'short' });
    return showYear || month === 1 ? [short, String(year)] : short;
  }
  const monthName = (yearMonth) => {
    const [year, month] = yearMonth.split('-').map(Number);
    return monthFmt.format(new Date(year, month - 1, 1));
  };

  /** Up to 5 categories get their own slice. With more, the top 4 stay and the rest fold into
   *  a gray "Other": past 5 colours the slices stop being easy to tell apart. */
  function pieSlices(categories, c) {
    const entry = (cat, color, name) => ({ name: name || cat.category, total: cat.total, percentage: cat.percentage, color });
    if (categories.length <= 5) return categories.map((cat, i) => entry(cat, c.slots[i]));
    const top = categories.slice(0, 4).map((cat, i) => entry(cat, c.slots[i]));
    const rest = categories.slice(4);
    return [...top, {
      name: `Other (${rest.length} categories)`,
      total: sumPaise(rest.map((r) => r.total)),
      percentage: Math.round(rest.reduce((s, r) => s + r.percentage, 0) * 100) / 100,
      color: c.other,
    }];
  }

  /* ======================================================================
     Dashboard
     ====================================================================== */

  function initDashboard() {
    const now = new Date();
    const state = { year: now.getFullYear(), month: now.getMonth() + 1, all: false };
    let latest = 0; // ignore responses that arrive after a newer request was made

    const body = $('#dashboard-body');
    const prevBtn = $('#prev-period');
    const nextBtn = $('#next-period');
    const allBtn = $('#all-time');

    const periodLabel = () => (state.all ? 'All time' : monthFmt.format(new Date(state.year, state.month - 1, 1)));
    const periodParams = () => (state.all ? {} : { month: state.month, year: state.year });

    function savedNote(summary) {
      const pct = summary.savings_percentage;
      if (pct === null) return summary.total_expenses > 0 ? 'No income recorded in this period.' : '';
      if (pct >= 0) return `You kept ${percentFmt.format(pct)}% of your income.`;
      return `Expenses were ${percentFmt.format(100 - pct)}% of income.`;
    }

    function renderStatement(summary) {
      $('#s-income').textContent = money(summary.total_income);
      $('#s-expenses').textContent = money(summary.total_expenses);
      const balance = $('#s-balance');
      balance.textContent = money(summary.balance);
      balance.classList.toggle('negative', summary.balance < 0);
      $('#s-saved').textContent = savedNote(summary);
    }

    /** Doughnut of spending by category. The list beside it is the legend and the table view. */
    function renderCategories(categories) {
      const hasData = categories.length > 0;
      $('#cat-panel').hidden = !hasData;
      $('#cat-empty').hidden = hasData;
      if (!hasData) { dropChart('cat-chart'); return; }

      const c = chartColors();
      const slices = pieSlices(categories, c);
      $('#cat-list').replaceChildren(...slices.map((s) => h('li', {},
        h('span', { class: 'swatch', 'aria-hidden': 'true', style: `background:${s.color}` }),
        h('span', { class: 'cat-name' }, s.name),
        h('span', { class: 'cat-amt' }, money(s.total)),
        h('span', { class: 'cat-pct' }, `${percentFmt.format(s.percentage)}%`),
      )));

      const canvas = $('#cat-chart');
      canvas.setAttribute('aria-label',
        `Doughnut chart of spending by category in ${periodLabel()}: ` +
        `${slices.map((s) => `${s.name} ${percentFmt.format(s.percentage)}%`).join(', ')}. The same figures are listed beside it.`);
      $('#cat-box').hidden = !chartsAvailable();
      if (!chartsAvailable()) return;
      configureCharts();
      drawChart('cat-chart', {
        type: 'doughnut',
        data: {
          labels: slices.map((s) => s.name),
          datasets: [{
            data: slices.map((s) => s.total),
            backgroundColor: slices.map((s) => s.color),
            borderColor: c.surface, borderWidth: 2, hoverOffset: 4,
          }],
        },
        options: {
          responsive: true, maintainAspectRatio: false, cutout: '62%',
          plugins: {
            legend: { display: false },
            tooltip: tooltipStyle(c, {
              title: (items) => items[0].label,
              label: (item) => `${money(item.parsed)}  (${percentFmt.format(slices[item.dataIndex].percentage)}%)`,
              labelPointStyle: () => ({ pointStyle: 'rect', rotation: 0 }),
            }),
          },
        },
      });
    }

    /** Line chart: cumulative spending day by day for a month; spending per month for "All time". */
    function renderTrend(trend, today) {
      const c = chartColors();
      let labels; let values; let titles; let dayAmounts; let tableHead; let tableRows; let summary;

      if (state.all) {
        labels = trend.map((m, i) => monthTick(m.month, i === 0));
        values = trend.map((m) => m.expenses);
        titles = trend.map((m) => monthName(m.month));
        dayAmounts = null;
        tableHead = ['Month', 'Spent'];
        tableRows = trend.map((m) => [monthName(m.month), money(m.expenses)]);
        summary = `Line chart of spending in each of the last 12 months, ${money(sumPaise(values))} in total.`;
        $('#trend-heading').textContent = 'Spending by month';
      } else {
        const isCurrentMonth = state.year === today.getFullYear() && state.month === today.getMonth() + 1;
        const through = isCurrentMonth ? today.getDate() : trend.length; // don't draw the future
        let running = 0;
        values = trend.map((d, i) => {
          if (i >= through) return null;
          running += Math.round(d.expenses * 100);
          return running / 100;
        });
        labels = trend.map((d, i) => String(i + 1));
        titles = trend.map((d) => formatDay(d.date));
        dayAmounts = trend.map((d) => d.expenses);
        tableHead = ['Date', 'Spent that day', 'Spent so far'];
        tableRows = trend.slice(0, through).map((d, i) => [formatDay(d.date), money(d.expenses), money(values[i])]);
        const last = trend[through - 1];
        summary = `Line chart of spending through ${periodLabel()}, reaching ${money(running / 100)} by ${last ? formatDay(last.date) : 'the end of the month'}.`;
        $('#trend-heading').textContent = 'Spending through the month';
      }

      const total = sumPaise(trend.map((d) => d.expenses));
      const hasData = total > 0;
      $('#trend-empty').hidden = hasData;
      $('#trend-empty').textContent = state.all ? 'No spending recorded in the last 12 months.' : `No spending recorded in ${periodLabel()}.`;
      $('#trend-box').hidden = !hasData || !chartsAvailable();
      $('#trend-details').hidden = !hasData;

      // The table view: the same numbers as the chart, readable without a pointer or colour vision.
      $('#trend-head').replaceChildren(h('tr', {}, tableHead.map((text, i) => h('th', { scope: 'col', class: i ? 'num' : null }, text))));
      $('#trend-rows').replaceChildren(...tableRows.map((row) => h('tr', {}, row.map((text, i) => h('td', { class: i ? 'num' : null }, text)))));

      if (!hasData || !chartsAvailable()) { dropChart('trend-chart'); return; }
      $('#trend-chart').setAttribute('aria-label', `${summary} The same figures are in the table below the chart.`);
      configureCharts();
      const lastIndex = values.reduce((last, v, i) => (v === null ? last : i), -1);
      drawChart('trend-chart', {
        type: 'line',
        data: {
          labels,
          datasets: [{
            label: state.all ? 'Spent' : 'Spent so far',
            data: values,
            borderColor: c.expense, backgroundColor: withAlpha(c.expense, 0.1), fill: true,
            borderWidth: 2, tension: 0, borderJoinStyle: 'round', borderCapStyle: 'round',
            pointRadius: (ctx) => (ctx.dataIndex === lastIndex ? 4 : 0), pointHoverRadius: 5,
            pointBackgroundColor: c.expense, pointBorderColor: c.surface, pointBorderWidth: 2,
          }],
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          interaction: { mode: 'index', intersect: false },
          layout: { padding: { top: 18, right: 8 } },
          scales: {
            x: { grid: { display: false }, border: { color: c.axis }, ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: state.all ? 12 : 10 } },
            y: { beginAtZero: true, grid: { color: c.grid }, border: { display: false }, ticks: { maxTicksLimit: 5, callback: compactRupees } },
          },
          plugins: {
            legend: { display: false },
            crosshair: { color: c.axis },
            endLabel: { color: c.ink },
            tooltip: tooltipStyle(c, {
              title: (items) => titles[items[0].dataIndex],
              label: (item) => `${money(item.parsed.y)}  ${state.all ? 'spent' : 'spent so far'}`,
              afterLabel: (item) => (dayAmounts ? `${money(dayAmounts[item.dataIndex])} on this day` : ''),
            }),
          },
        },
        plugins: [crosshairPlugin, endLabelPlugin],
      });
    }

    function renderRecent(recent) {
      const hasRows = recent.length > 0;
      $('#recent-rows').replaceChildren(...recent.map((tx) => ledgerRow(tx, false)));
      $('#recent-table').hidden = !hasRows;
      $('#recent-empty').hidden = hasRows;
      $('#recent-empty-title').textContent = state.all ? 'No transactions yet' : `No transactions in ${periodLabel()}`;
      $('#view-all').href = state.all
        ? '/history'
        : `/history?period=custom&date_from=${state.year}-${pad(state.month)}-01&date_to=${state.year}-${pad(state.month)}-${pad(lastDayOfMonth(state.year, state.month))}`;
    }

    function insightTile(label, value) {
      return h('div', { class: 'insight-tile' }, h('p', { class: 'label' }, label), h('p', { class: 'value' }, value));
    }

    function renderInsights(insights) {
      $('#insights-unavailable').hidden = true;
      if (!insights) { $('#insights-unavailable').hidden = false; $('#insights-grid').hidden = true; $('#insights-empty').hidden = true; return; }
      const hasAny = insights.highest_spending_category || insights.largest_expense || insights.most_frequent_category;
      $('#insights-grid').hidden = !hasAny;
      $('#insights-empty').hidden = hasAny;
      if (!hasAny) return;

      const tiles = [];
      if (insights.highest_spending_category) {
        tiles.push(insightTile('Highest spending category',
          `${insights.highest_spending_category.category}: ${money(insights.highest_spending_category.amount)}`));
      }
      if (insights.largest_expense) {
        const le = insights.largest_expense;
        tiles.push(insightTile('Largest expense',
          h('span', {}, money(le.amount), h('span', { class: 'sub' }, `${le.note || le.category}, ${formatDay(le.date)}`))));
      }
      if (insights.most_frequent_category) {
        const mf = insights.most_frequent_category;
        tiles.push(insightTile('Most frequent category', `${mf.category} (${mf.count} time${mf.count === 1 ? '' : 's'})`));
      }
      if (insights.month_over_month_change !== null && insights.month_over_month_change !== undefined) {
        const change = insights.month_over_month_change;
        const dir = change > 0 ? 'up' : change < 0 ? 'down' : '';
        const word = change > 0 ? 'more' : change < 0 ? 'less' : 'the same as';
        tiles.push(insightTile('Vs. last month',
          h('span', { class: dir }, `${percentFmt.format(Math.abs(change))}% ${word}`, h('span', { class: 'sub' }, 'spending compared to the previous month'))));
      }
      if (insights.average_daily_spending !== null && insights.average_daily_spending !== undefined) {
        tiles.push(insightTile('Average daily spending', money(insights.average_daily_spending)));
      }
      $('#insights-grid').replaceChildren(...tiles);
    }

    async function load() {
      const mine = ++latest;
      const today = new Date();
      $('#period-label').textContent = periodLabel();
      prevBtn.disabled = nextBtn.disabled = state.all;
      allBtn.setAttribute('aria-pressed', String(state.all));
      body.classList.add('is-loading'); // keep the previous charts on screen, dimmed, while new data loads
      const params = periodParams();
      const trendRequest = state.all
        ? api('/analytics/monthly', { params: { months: 12, end: `${today.getFullYear()}-${pad(today.getMonth() + 1)}` } })
        : api('/analytics/daily', { params: { year: state.year, month: state.month } });
      const insightsRequest = state.all ? Promise.resolve(null) : api('/insights', { params: { month: state.month, year: state.year } });
      try {
        const [summary, categories, recent, trend, insights] = await Promise.all([
          api('/summary', { params }),
          api('/summary/categories', { params }),
          api('/transactions', { params: { ...params, limit: 8 } }),
          trendRequest,
          insightsRequest,
        ]);
        if (mine !== latest) return;
        clearError();
        body.hidden = false; // show first, so the charts are drawn at their real size
        renderStatement(summary);
        renderCategories(categories);
        renderTrend(trend, today);
        renderRecent(recent);
        renderInsights(insights);
      } catch (err) {
        if (mine !== latest) return;
        showError(err.message);
      } finally {
        if (mine === latest) {
          $('#dashboard-loading').hidden = true;
          body.classList.remove('is-loading');
        }
      }
    }

    function shiftMonth(delta) {
      const d = new Date(state.year, state.month - 1 + delta, 1);
      state.year = d.getFullYear();
      state.month = d.getMonth() + 1;
      load();
    }

    prevBtn.addEventListener('click', () => shiftMonth(-1));
    nextBtn.addEventListener('click', () => shiftMonth(1));
    allBtn.addEventListener('click', () => { state.all = !state.all; load(); });
    load();
  }

  /* ======================================================================
     Transactions page: filters, table, pagination, delete
     ====================================================================== */

  function initTransactions() {
    const PAGE_SIZE = 20;
    const PERIODS = ['all', 'this', 'last', 'custom'];
    const query = new URLSearchParams(window.location.search);

    const state = {
      q: query.get('q') || '',
      type: ['income', 'expense'].includes(query.get('type')) ? query.get('type') : '',
      category: /^\d+$/.test(query.get('category_id') || '') ? query.get('category_id') : '',
      period: PERIODS.includes(query.get('period')) ? query.get('period') : 'all',
      from: query.get('date_from') || '',
      to: query.get('date_to') || '',
      page: 0,
    };
    if (state.period === 'all' && (state.from || state.to)) state.period = 'custom';

    const search = $('#search');
    const typeSel = $('#f-type');
    const categorySel = $('#f-category');
    const periodSel = $('#f-period');
    const fromInput = $('#f-from');
    const toInput = $('#f-to');
    const filterError = $('#filter-error');
    const rowsBody = $('#rows');
    const confirmDialog = $('#confirm');
    let categories = [];
    let shown = new Map(); // id -> transaction currently on screen (for the delete dialog)
    let latest = 0;

    const filtersActive = () => Boolean(state.q.trim() || state.type || state.category || state.period !== 'all');

    function apiParams() {
      const p = {};
      if (state.q.trim()) p.q = state.q.trim();
      if (state.type) p.type = state.type;
      if (state.category) p.category_id = state.category;
      const now = new Date();
      if (state.period === 'this') {
        p.month = now.getMonth() + 1; p.year = now.getFullYear();
      } else if (state.period === 'last') {
        const d = new Date(now.getFullYear(), now.getMonth() - 1, 1);
        p.month = d.getMonth() + 1; p.year = d.getFullYear();
      } else if (state.period === 'custom') {
        if (state.from) p.date_from = state.from;
        if (state.to) p.date_to = state.to;
      }
      return p;
    }

    /** Keep the address bar in step with the filters so a filtered view can be bookmarked or shared. */
    function syncURL() {
      const p = new URLSearchParams();
      if (state.q.trim()) p.set('q', state.q.trim());
      if (state.type) p.set('type', state.type);
      if (state.category) p.set('category_id', state.category);
      if (state.period !== 'all') p.set('period', state.period);
      if (state.period === 'custom') {
        if (state.from) p.set('date_from', state.from);
        if (state.to) p.set('date_to', state.to);
      }
      const qs = p.toString();
      history.replaceState(null, '', qs ? `?${qs}` : window.location.pathname);
    }

    function fillCategoryOptions() {
      const option = (c) => h('option', { value: c.id }, c.name);
      const group = (label, type) => h('optgroup', { label }, categories.filter((c) => c.type === type).map(option));
      const options = [h('option', { value: '' }, 'All categories')];
      if (state.type === 'income') options.push(...categories.filter((c) => c.type === 'income').map(option));
      else if (state.type === 'expense') options.push(...categories.filter((c) => c.type === 'expense').map(option));
      else options.push(group('Expense', 'expense'), group('Income', 'income'));
      categorySel.replaceChildren(...options);
      // Drop the category filter if it no longer fits the chosen type.
      const stillValid = [...categorySel.querySelectorAll('option')].some((o) => o.value === state.category);
      if (!stillValid) state.category = '';
      categorySel.value = state.category;
    }

    function reflectControls() {
      typeSel.value = state.type;
      periodSel.value = state.period;
      fromInput.value = state.from;
      toInput.value = state.to;
      $('#f-from-wrap').hidden = $('#f-to-wrap').hidden = state.period !== 'custom';
      $('#clear-filters').hidden = !filtersActive();
      const exportLink = $('#export-csv');
      if (exportLink) {
        const url = new URL('/transactions/export/csv', window.location.origin);
        for (const [key, value] of Object.entries(apiParams())) url.searchParams.set(key, value);
        exportLink.href = url.pathname + url.search;
      }
    }

    /** Show exactly one of: loading message, results table, empty message. */
    function setView(view) {
      $('#loading').hidden = view !== 'loading';
      $('#ledger').hidden = view !== 'table';
      $('#empty').hidden = view !== 'empty';
      if (view !== 'table') $('#pager').hidden = true;
    }

    function render(summary, rows) {
      shown = new Map(rows.map((tx) => [tx.id, tx]));
      if (summary.transaction_count === 0) {
        const filtered = filtersActive();
        $('#empty-title').textContent = filtered ? 'No transactions match these filters' : 'No transactions yet';
        $('#empty-text').textContent = filtered
          ? 'Try a different search, or widen the period.'
          : 'Add your first income or expense to start your accounts.';
        $('#empty-add').hidden = filtered;
        $('#empty-clear').hidden = !filtered;
        setView('empty');
        return;
      }

      rowsBody.replaceChildren(...rows.map((tx) => ledgerRow(tx, true)));
      $('#foot-label').textContent = summary.transaction_count > rows.length ? 'Total of all matching transactions' : 'Total';
      $('#t-in').textContent = money(summary.total_income);
      $('#t-out').textContent = money(summary.total_expenses);
      const balanceCell = $('#t-balance');
      balanceCell.firstElementChild.textContent = money(summary.balance);
      balanceCell.classList.toggle('negative', summary.balance < 0);

      const total = summary.transaction_count;
      const first = state.page * PAGE_SIZE + 1;
      $('#pager-status').textContent = `Showing ${first}–${first + rows.length - 1} of ${total}`;
      $('#prev-page').disabled = state.page === 0;
      $('#next-page').disabled = first + rows.length - 1 >= total;
      setView('table');
      $('#pager').hidden = total <= PAGE_SIZE;
    }

    async function load() {
      reflectControls();
      syncURL();
      if (state.period === 'custom' && state.from && state.to && state.from > state.to) {
        filterError.textContent = 'The start date must be on or before the end date.';
        setView('empty');
        $('#empty-title').textContent = 'Check the date range';
        $('#empty-text').textContent = 'The start date comes after the end date.';
        $('#empty-add').hidden = true;
        $('#empty-clear').hidden = true;
        return;
      }
      filterError.textContent = '';
      const mine = ++latest;
      setView('loading');
      const params = apiParams();
      try {
        const [summary, rows] = await Promise.all([
          api('/summary', { params }),
          api('/transactions', { params: { ...params, skip: state.page * PAGE_SIZE, limit: PAGE_SIZE } }),
        ]);
        if (mine !== latest) return;
        if (rows.length === 0 && state.page > 0) { // e.g. the last row of the last page was deleted
          state.page = Math.max(0, Math.ceil(summary.transaction_count / PAGE_SIZE) - 1);
          return load();
        }
        clearError();
        render(summary, rows);
      } catch (err) {
        if (mine !== latest) return;
        showError(err.message);
        $('#loading').hidden = true;
      }
    }

    function changeFilters(update) {
      Object.assign(state, update);
      state.page = 0;
      load();
    }

    function clearFilters() {
      search.value = '';
      Object.assign(state, { q: '', type: '', category: '', period: 'all', from: '', to: '' });
      fillCategoryOptions();
      changeFilters({});
    }

    // ---- delete flow ----
    function askToDelete(tx) {
      const label = tx.note || tx.category.name;
      $('#confirm-text').textContent = `${label}, ${money(tx.amount)} on ${formatDay(tx.date)}, will be removed permanently.`;
      if (typeof confirmDialog.showModal !== 'function') { // very old browsers
        if (window.confirm(`Delete ${label}?`)) doDelete(tx.id);
        return;
      }
      confirmDialog.returnValue = '';
      confirmDialog.showModal();
      confirmDialog.addEventListener('close', () => {
        if (confirmDialog.returnValue === 'delete') doDelete(tx.id);
      }, { once: true });
    }

    async function doDelete(id) {
      try {
        await api(`/transactions/${id}`, { method: 'DELETE' });
        toast('Transaction deleted');
        load();
      } catch (err) {
        showError(err.message);
      }
    }

    // ---- wire up ----
    let searchTimer;
    search.value = state.q;
    search.addEventListener('input', () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => changeFilters({ q: search.value }), 250);
    });
    search.form.addEventListener('submit', (e) => {
      e.preventDefault();
      clearTimeout(searchTimer);
      changeFilters({ q: search.value });
    });
    typeSel.addEventListener('change', () => { state.type = typeSel.value; fillCategoryOptions(); changeFilters({}); });
    categorySel.addEventListener('change', () => changeFilters({ category: categorySel.value }));
    periodSel.addEventListener('change', () => changeFilters({ period: periodSel.value }));
    fromInput.addEventListener('change', () => changeFilters({ from: fromInput.value }));
    toInput.addEventListener('change', () => changeFilters({ to: toInput.value }));
    $('#clear-filters').addEventListener('click', clearFilters);
    $('#empty-clear').addEventListener('click', clearFilters);
    $('#filters').addEventListener('submit', (e) => e.preventDefault());
    $('#prev-page').addEventListener('click', () => { state.page -= 1; load(); });
    $('#next-page').addEventListener('click', () => { state.page += 1; load(); });
    rowsBody.addEventListener('click', (e) => {
      const button = e.target.closest('[data-action="delete"]');
      if (!button) return;
      const tx = shown.get(Number(button.dataset.id));
      if (tx) askToDelete(tx);
    });

    if (query.get('flash') === 'saved') toast('Changes saved');

    (async () => {
      try {
        categories = await api('/categories');
      } catch (err) {
        showError(err.message);
        $('#loading').hidden = true;
        return;
      }
      fillCategoryOptions();
      load();
    })();
  }

  /* ======================================================================
     Add / edit transaction form
     ====================================================================== */

  function initForm() {
    const form = $('#tx-form');
    const editId = form.dataset.editId ? Number(form.dataset.editId) : null;
    const inputs = {
      amount: $('#amount'),
      category: $('#category'),
      date: $('#date'),
      note: $('#note'),
    };
    const submitBtn = $('#submit');
    let categories = [];

    const currentType = () => form.elements.type.value;

    function fillCategories(selectedId = '') {
      const options = categories.filter((c) => c.type === currentType());
      inputs.category.replaceChildren(
        h('option', { value: '' }, 'Choose a category'),
        ...options.map((c) => h('option', { value: c.id }, c.name)),
      );
      inputs.category.value = String(selectedId);
    }

    function showFieldErrors(errors) {
      for (const field of Object.keys(inputs)) {
        const message = errors[field] || '';
        $(`#${field}-error`).textContent = message;
        if (message) inputs[field].setAttribute('aria-invalid', 'true');
        else inputs[field].removeAttribute('aria-invalid');
      }
      const firstBad = Object.keys(inputs).find((f) => errors[f]);
      if (firstBad) inputs[firstBad].focus();
    }

    /** Check the form the same way the API will, so mistakes are caught before sending. */
    function readForm() {
      const errors = {};
      const rawAmount = inputs.amount.value.replace(/[,\s₹]/g, '');
      if (!rawAmount) errors.amount = 'Enter an amount.';
      else if (!/^\d+(\.\d{1,2})?$/.test(rawAmount)) errors.amount = 'Use digits with up to 2 decimal places, like 499.50.';
      else if (Number(rawAmount) <= 0) errors.amount = 'The amount must be more than 0.';
      else if (rawAmount.split('.')[0].length > 10) errors.amount = 'That amount is too large.';

      if (!inputs.category.value) errors.category = 'Choose a category.';
      if (!inputs.date.value) errors.date = 'Choose a date.';

      const note = inputs.note.value.trim();
      return {
        errors,
        body: {
          amount: rawAmount, // sent as text so no precision is lost
          type: currentType(),
          category_id: Number(inputs.category.value),
          note: note || null,
          date: inputs.date.value,
        },
      };
    }

    /** Turn an API error into field messages where possible; return true if all of it was shown. */
    function showApiError(err) {
      const errors = {};
      if (Array.isArray(err.detail)) {
        for (const d of err.detail) {
          let field = Array.isArray(d.loc) ? d.loc[d.loc.length - 1] : null;
          if (field === 'category_id') field = 'category';
          if (field in inputs) errors[field] = `${d.msg}.`;
        }
      } else if (err.status === 422 && typeof err.detail === 'string') {
        errors.category = err.detail; // "category does not exist" / "category doesn't match the type"
      }
      if (Object.keys(errors).length) { showFieldErrors(errors); return true; }
      return false;
    }

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      clearError();
      const { errors, body } = readForm();
      showFieldErrors(errors);
      if (Object.keys(errors).length) return;

      submitBtn.disabled = true;
      try {
        if (editId) {
          await api(`/transactions/${editId}`, { method: 'PUT', body });
          window.location.href = '/history?flash=saved';
          return;
        }
        await api('/transactions', { method: 'POST', body });
        toast('Transaction added');
        inputs.amount.value = '';
        inputs.note.value = '';
        hideSuggestion();
        inputs.amount.focus(); // keep type, category and date: people often add several in a row
      } catch (err) {
        if (!showApiError(err)) showError(err.message);
      } finally {
        submitBtn.disabled = false;
      }
    });

    for (const radio of form.elements.type) {
      radio.addEventListener('change', () => {
        fillCategories();
        showFieldErrors({});
        hideSuggestion();
      });
    }

    // ---- smart category suggestion ----
    const suggestChip = $('#suggest-chip');
    let suggestTimer;
    let suggestLatest = 0;

    function hideSuggestion() {
      suggestChip.hidden = true;
      suggestChip.replaceChildren();
    }

    function showSuggestion(categoryId, categoryName) {
      suggestChip.replaceChildren(
        `Suggested category: ${categoryName}. `,
        h('button', { type: 'button', id: 'suggest-apply' }, 'Use it'),
      );
      suggestChip.hidden = false;
      $('#suggest-apply', suggestChip).addEventListener('click', () => {
        inputs.category.value = String(categoryId);
        hideSuggestion();
      });
    }

    async function checkSuggestion() {
      const note = inputs.note.value.trim();
      if (!note || inputs.category.value) { hideSuggestion(); return; }
      const mine = ++suggestLatest;
      let result;
      try {
        result = await api('/categories/suggest', { params: { note, type: currentType() } });
      } catch {
        return; // a failed suggestion is silent: it's a convenience, not a requirement
      }
      if (mine !== suggestLatest) return;
      if (result.category_id && inputs.category.value !== String(result.category_id)) {
        showSuggestion(result.category_id, result.category);
      } else {
        hideSuggestion();
      }
    }

    inputs.note.addEventListener('input', () => {
      clearTimeout(suggestTimer);
      suggestTimer = setTimeout(checkSuggestion, 400);
    });
    inputs.category.addEventListener('change', hideSuggestion);

    (async () => {
      let existing = null;
      try {
        categories = await api('/categories');
        if (editId) existing = await api(`/transactions/${editId}`);
      } catch (err) {
        $('#form-loading').hidden = true;
        if (err.status === 404) $('#not-found').hidden = false;
        else showError(err.message);
        return;
      }

      if (existing) {
        form.elements.type.value = existing.type;
        fillCategories(existing.category_id);
        inputs.amount.value = Number(existing.amount).toFixed(2);
        inputs.date.value = existing.date;
        inputs.note.value = existing.note || '';
      } else {
        fillCategories();
        inputs.date.value = isoDate(new Date());
      }
      $('#form-loading').hidden = true;
      form.hidden = false;
      if (!existing) inputs.amount.focus();
    })();
  }

  /* ======================================================================
     Reports: income vs expenses by month
     ====================================================================== */

  function initReports() {
    const rangeSel = $('#range');
    let months = 6;
    let latest = 0;
    let lastRows = null;
    let resizeTimer;

    function renderTable(rows) {
      const newestFirst = [...rows].reverse();
      $('#monthly-rows').replaceChildren(...newestFirst.map((r) => h('tr', {},
        h('td', { class: 'month' }, monthName(r.month)),
        h('td', { class: 'num m-in', 'data-label': 'Money in' }, money(r.income)),
        h('td', { class: `num m-out`, 'data-label': 'Money out' }, money(r.expenses)),
        h('td', { class: `num m-bal${r.balance < 0 ? ' m-neg' : ''}`, 'data-label': 'Balance' }, money(r.balance)),
        h('td', { class: 'num saved', 'data-label': 'Saved' },
          r.savings_percentage === null ? h('span', { class: 'note' }, 'No income') : `${percentFmt.format(r.savings_percentage)}%`),
      )));
      const income = sumPaise(rows.map((r) => r.income));
      const expenses = sumPaise(rows.map((r) => r.expenses));
      $('#mt-in').textContent = money(income);
      $('#mt-out').textContent = money(expenses);
      const balance = $('#mt-balance');
      balance.firstElementChild.textContent = money(Math.round((income - expenses) * 100) / 100);
      balance.classList.toggle('negative', income < expenses);
    }

    /** Grouped bars: money in beside money out for each month. */
    function renderChart(rows) {
      $('#bar-box').hidden = !chartsAvailable();
      if (!chartsAvailable()) return;
      configureCharts();
      const c = chartColors();
      // Keep each month's pair of bars tight (max 24px each) however wide the chart is.
      const slotWidth = ($('#bar-box').clientWidth - 64) / rows.length;
      const categoryPercentage = Math.max(0.2, Math.min(0.9, 52 / slotWidth));
      const bar = (label, key, color) => ({
        label, data: rows.map((r) => r[key]),
        backgroundColor: color, hoverBackgroundColor: lighten(color, 0.18),
        borderRadius: { topLeft: 4, topRight: 4, bottomLeft: 0, bottomRight: 0 }, borderSkipped: false,
        borderColor: c.surface, borderWidth: { left: 1, right: 1, top: 0, bottom: 0 }, // the 2px gap between touching bars
        maxBarThickness: 24, barPercentage: 1, categoryPercentage,
      });
      $('#bar-chart').setAttribute('aria-label',
        `Bar chart of money in and money out for each month from ${monthName(rows[0].month)} to ${monthName(rows[rows.length - 1].month)}. The same figures are in the table below the chart.`);
      drawChart('bar-chart', {
        type: 'bar',
        data: { labels: rows.map((r, i) => monthTick(r.month, i === 0)), datasets: [bar('Money in', 'income', c.income), bar('Money out', 'expenses', c.expense)] },
        options: {
          responsive: true, maintainAspectRatio: false,
          interaction: { mode: 'index', intersect: false },
          layout: { padding: { top: 4 } },
          scales: {
            x: { grid: { display: false }, border: { color: c.axis }, ticks: { maxRotation: 0 } },
            y: { beginAtZero: true, grid: { color: c.grid }, border: { display: false }, ticks: { maxTicksLimit: 6, callback: compactRupees } },
          },
          plugins: {
            legend: {
              position: 'top', align: 'start',
              labels: { usePointStyle: true, pointStyle: 'rectRounded', boxWidth: 10, boxHeight: 10, padding: 18, color: c.ink2 },
            },
            tooltip: tooltipStyle(c, {
              title: (items) => monthName(rows[items[0].dataIndex].month),
              label: (item) => `${money(item.parsed.y)}  ${item.dataset.label}`,
              labelPointStyle: () => ({ pointStyle: 'rect', rotation: 0 }),
              footer: (items) => `Balance ${money(rows[items[0].dataIndex].balance)}`,
            }),
          },
        },
      });
    }

    function render(rows) {
      const hasData = rows.some((r) => r.income > 0 || r.expenses > 0);
      $('#reports-body').hidden = !hasData;
      $('#reports-empty').hidden = hasData;
      $('#reports-empty-title').textContent = `No transactions in the last ${months} months`;
      if (!hasData) { dropChart('bar-chart'); return; }
      renderTable(rows);
      renderChart(rows);
    }

    async function load() {
      const mine = ++latest;
      const today = new Date();
      $('#reports-body').classList.add('is-loading');
      try {
        const rows = await api('/analytics/monthly', { params: { months, end: `${today.getFullYear()}-${pad(today.getMonth() + 1)}` } });
        if (mine !== latest) return;
        clearError();
        lastRows = rows;
        render(rows);
      } catch (err) {
        if (mine !== latest) return;
        showError(err.message);
      } finally {
        if (mine === latest) {
          $('#reports-loading').hidden = true;
          $('#reports-body').classList.remove('is-loading');
        }
      }
    }

    rangeSel.addEventListener('change', () => { months = Number(rangeSel.value); load(); });
    window.addEventListener('resize', () => { // bar thickness depends on the chart's width
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => { if (lastRows && !$('#reports-body').hidden) renderChart(lastRows); }, 200);
    });
    load();
  }

  /* ======================================================================
     Budgets + recurring transactions
     ====================================================================== */

  function initBudgets() {
    const now = new Date();
    const state = { year: now.getFullYear(), month: now.getMonth() + 1 };
    let editingBudgetId = null; // null = "set a new budget"; a number = editing that budget
    let expenseCategories = [];
    let latest = 0;

    const prevBtn = $('#prev-period');
    const nextBtn = $('#next-period');
    const form = $('#budget-form');
    const categorySel = $('#budget-category');
    const amountInput = $('#budget-amount');
    const cancelBtn = $('#budget-cancel');

    function periodLabel() {
      return monthFmt.format(new Date(state.year, state.month - 1, 1));
    }

    function fillCategoryOptions(selectedId) {
      categorySel.replaceChildren(...expenseCategories.map((c) => h('option', { value: c.id }, c.name)));
      if (selectedId) categorySel.value = String(selectedId);
    }

    function resetForm() {
      editingBudgetId = null;
      $('#budget-form-mode').textContent = 'Set a budget';
      $('#budget-submit').textContent = 'Save budget';
      cancelBtn.hidden = true;
      amountInput.value = '';
      categorySel.disabled = false;
      $('#budget-amount-error').textContent = '';
      $('#budget-category-error').textContent = '';
    }

    function startEdit(row) {
      editingBudgetId = row.budget_id;
      $('#budget-form-mode').textContent = `Edit budget for ${row.category}`;
      $('#budget-submit').textContent = 'Save changes';
      cancelBtn.hidden = false;
      categorySel.value = String(row.category_id);
      categorySel.disabled = true; // the budget already belongs to this category
      amountInput.value = Number(row.budget).toFixed(2);
      amountInput.focus();
    }

    function statusNote(row) {
      if (row.status === 'no_budget') return 'No budget set for this category.';
      if (row.status === 'exceeded') return `${percentFmt.format(row.percentage)}% of budget, over by ${money(row.spent - row.budget)}.`;
      if (row.status === 'warning') return `${percentFmt.format(row.percentage)}% of budget.`;
      return `${percentFmt.format(row.percentage)}% of budget.`;
    }

    function budgetRow(row) {
      const figures = row.budget === null
        ? h('span', { class: 'budget-row-figures' }, money(row.spent), ' spent')
        : h('span', { class: 'budget-row-figures' }, h('span', { class: 'spent' }, money(row.spent)), ` of ${money(row.budget)}`);
      return h('li', { class: 'budget-row', 'data-status': row.status },
        h('div', { class: 'budget-row-head' },
          h('span', { class: 'cat-name' }, row.category),
          figures,
        ),
        h('div', { class: 'budget-bar-track', role: 'presentation' },
          h('div', { class: 'budget-bar-fill', style: `width:${Math.min(100, row.percentage || 0)}%` }),
        ),
        h('span', { class: `budget-status-note ${row.status}` }, statusNote(row)),
        h('div', { class: 'budget-row-actions' },
          h('button', { type: 'button', class: 'link-btn', 'data-action': 'set', 'data-id': row.category_id }, row.budget === null ? 'Set budget' : 'Edit'),
          row.budget !== null && h('button', { type: 'button', class: 'link-btn danger', 'data-action': 'remove', 'data-id': row.budget_id }, 'Remove'),
        ),
      );
    }

    let lastRows = [];
    async function loadBudgets() {
      const mine = ++latest;
      $('#period-label').textContent = periodLabel();
      try {
        lastRows = await api('/budgets/status', { params: { month: state.month, year: state.year } });
        if (mine !== latest) return;
        clearError();
        $('#budgets-empty').hidden = lastRows.length > 0;
        $('#budgets-body').hidden = lastRows.length === 0;
        $('#budget-list').replaceChildren(...lastRows.map(budgetRow));
      } catch (err) {
        if (mine !== latest) return;
        showError(err.message);
      } finally {
        if (mine === latest) $('#budgets-loading').hidden = true;
      }
    }

    $('#budget-list').addEventListener('click', (e) => {
      const setBtn = e.target.closest('[data-action="set"]');
      const removeBtn = e.target.closest('[data-action="remove"]');
      if (setBtn) {
        const row = lastRows.find((r) => r.category_id === Number(setBtn.dataset.id));
        if (row.budget_id) startEdit(row);
        else { resetForm(); categorySel.value = String(row.category_id); amountInput.focus(); }
      } else if (removeBtn) {
        (async () => {
          try {
            await api(`/budgets/${removeBtn.dataset.id}`, { method: 'DELETE' });
            toast('Budget removed');
            loadBudgets();
          } catch (err) { showError(err.message); }
        })();
      }
    });

    cancelBtn.addEventListener('click', resetForm);

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      clearError();
      const raw = amountInput.value.replace(/[,\s₹]/g, '');
      let hasError = false;
      if (!categorySel.value) { $('#budget-category-error').textContent = 'Choose a category.'; hasError = true; }
      else $('#budget-category-error').textContent = '';
      if (!raw || !/^\d+(\.\d{1,2})?$/.test(raw) || Number(raw) <= 0) {
        $('#budget-amount-error').textContent = 'Enter an amount greater than 0.';
        hasError = true;
      } else {
        $('#budget-amount-error').textContent = '';
      }
      if (hasError) return;

      try {
        await api('/budgets', {
          method: 'POST',
          body: { category_id: Number(categorySel.value), month: state.month, year: state.year, amount: raw },
        });
        toast(editingBudgetId ? 'Budget updated' : 'Budget saved');
        resetForm();
        loadBudgets();
      } catch (err) {
        $('#budget-amount-error').textContent = err.message;
      }
    });

    function shiftMonth(delta) {
      const d = new Date(state.year, state.month - 1 + delta, 1);
      state.year = d.getFullYear();
      state.month = d.getMonth() + 1;
      resetForm();
      loadBudgets();
    }
    prevBtn.addEventListener('click', () => shiftMonth(-1));
    nextBtn.addEventListener('click', () => shiftMonth(1));

    // ---- recurring transactions ----
    const rForm = $('#recurring-form');
    const rAddToggle = $('#recurring-add-toggle');
    const rCategorySel = $('#r-category');
    const rAmount = $('#r-amount');
    const rDay = $('#r-day');
    const rNote = $('#r-note');
    let allCategories = [];
    let editingRecurringId = null;

    const rCurrentType = () => rForm.elements['r-type'].value;

    function fillRecurringCategories(selectedId) {
      const options = allCategories.filter((c) => c.type === rCurrentType());
      rCategorySel.replaceChildren(...options.map((c) => h('option', { value: c.id }, c.name)));
      if (selectedId) rCategorySel.value = String(selectedId);
    }

    function showRecurringForm() {
      rForm.hidden = false;
      rAddToggle.setAttribute('aria-expanded', 'true');
      rAddToggle.hidden = true;
    }
    function hideRecurringForm() {
      rForm.hidden = true;
      rAddToggle.hidden = false;
      rAddToggle.setAttribute('aria-expanded', 'false');
      rForm.reset();
      fillRecurringCategories();
      editingRecurringId = null;
      $('#recurring-submit').textContent = 'Add recurring transaction';
    }

    function recurringRow(r) {
      const isIncome = r.type === 'income';
      const due = r.is_due ? `Due now (was due ${formatDay(r.next_due_date)})` : `Next due ${formatDay(r.next_due_date)}`;
      return h('li', { class: `recurring-row${r.is_active ? '' : ' is-inactive'}` },
        h('div', { class: 'recurring-main' },
          h('span', {}, `${r.category.name}: ${isIncome ? '' : '−'}${money(r.amount)} on day ${r.day_of_month}`),
          r.note && h('span', { class: 'note' }, r.note),
        ),
        h('span', { class: `recurring-due${r.is_due && r.is_active ? ' is-due' : ''}` }, r.is_active ? due : 'Paused'),
        h('div', { class: 'recurring-actions' },
          r.is_active && h('button', { type: 'button', class: 'link-btn', 'data-action': 'log', 'data-id': r.id }, 'Log it'),
          h('button', { type: 'button', class: 'link-btn', 'data-action': 'edit', 'data-id': r.id }, 'Edit'),
          h('button', { type: 'button', class: 'link-btn danger', 'data-action': 'delete', 'data-id': r.id }, 'Delete'),
        ),
      );
    }

    let lastRecurring = [];
    async function loadRecurring() {
      try {
        lastRecurring = await api('/recurring');
        clearError();
        $('#recurring-empty').hidden = lastRecurring.length > 0;
        $('#recurring-list').replaceChildren(...lastRecurring.map(recurringRow));
      } catch (err) {
        showError(err.message);
      }
    }

    rAddToggle.addEventListener('click', showRecurringForm);
    $('#recurring-form-cancel').addEventListener('click', hideRecurringForm);
    for (const radio of rForm.elements['r-type']) radio.addEventListener('change', () => fillRecurringCategories());

    $('#recurring-list').addEventListener('click', (e) => {
      const button = e.target.closest('button[data-action]');
      if (!button) return;
      const id = Number(button.dataset.id);
      const r = lastRecurring.find((x) => x.id === id);
      if (!r) return;
      if (button.dataset.action === 'log') {
        (async () => {
          try {
            await api(`/recurring/${id}/log`, { method: 'POST' });
            toast('Logged as a transaction');
            loadRecurring();
          } catch (err) { showError(err.message); }
        })();
      } else if (button.dataset.action === 'delete') {
        (async () => {
          try {
            await api(`/recurring/${id}`, { method: 'DELETE' });
            toast('Recurring transaction removed');
            loadRecurring();
          } catch (err) { showError(err.message); }
        })();
      } else if (button.dataset.action === 'edit') {
        editingRecurringId = id;
        showRecurringForm();
        rForm.elements['r-type'].value = r.type;
        fillRecurringCategories(r.category_id);
        rAmount.value = Number(r.amount).toFixed(2);
        rDay.value = r.day_of_month;
        rNote.value = r.note || '';
        $('#recurring-submit').textContent = 'Save changes';
      }
    });

    rForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      clearError();
      const raw = rAmount.value.replace(/[,\s₹]/g, '');
      const day = Number(rDay.value);
      let ok = true;
      if (!raw || !/^\d+(\.\d{1,2})?$/.test(raw) || Number(raw) <= 0) { $('#r-amount-error').textContent = 'Enter an amount greater than 0.'; ok = false; }
      else $('#r-amount-error').textContent = '';
      if (!rCategorySel.value) { $('#r-category-error').textContent = 'Choose a category.'; ok = false; }
      else $('#r-category-error').textContent = '';
      if (!day || day < 1 || day > 28) { $('#r-day-error').textContent = 'Use a day from 1 to 28.'; ok = false; }
      else $('#r-day-error').textContent = '';
      if (!ok) return;

      const body = {
        amount: raw, type: rCurrentType(), category_id: Number(rCategorySel.value),
        note: rNote.value.trim() || null, day_of_month: day,
      };
      try {
        if (editingRecurringId) {
          await api(`/recurring/${editingRecurringId}`, { method: 'PUT', body: { ...body, is_active: true } });
          toast('Recurring transaction updated');
        } else {
          await api('/recurring', { method: 'POST', body });
          toast('Recurring transaction added');
        }
        hideRecurringForm();
        loadRecurring();
      } catch (err) {
        showError(err.message);
      }
    });

    (async () => {
      try {
        [expenseCategories, allCategories] = await Promise.all([
          api('/categories', { params: { type: 'expense' } }),
          api('/categories'),
        ]);
      } catch (err) {
        showError(err.message);
        $('#budgets-loading').hidden = true;
        return;
      }
      fillCategoryOptions();
      fillRecurringCategories();
      loadBudgets();
      loadRecurring();
    })();
  }

  /* ======================================================================
     Start
     ====================================================================== */

  document.addEventListener('DOMContentLoaded', () => {
    $('#current-month').textContent = monthFmt.format(new Date());
    if ($('#dashboard-body')) initDashboard();
    if ($('#filters')) initTransactions();
    if ($('#tx-form')) initForm();
    if ($('#reports-body')) initReports();
    if ($('#budgets-body')) initBudgets();
  });
})();
