import {calibrationCaption, empty, modeOptions, plotHeader, probeOptions, status} from '../components/common.js';
import {modes, releaseDay} from '../constants.js';
import {clock, escape, minute, round} from '../utils/format.js';
import {formData, handle, inlineError} from '../utils/form.js';
import {api, notify, profile} from '../store.js';

function orderCard(order, probes, canConvert) {
  const probeCode = escape(probes.find(p => p.id === order.probe_id)?.code || `#${order.probe_id}`);
  const candidates = (order.candidate_readings || order.candidates || []).map(value =>
    `<button type="button" class="chip" data-reading="${value}"
      aria-label="选择整数读数 ${value}">${value}</button>`).join('');
  const posted = order.posted || order.status === 'posted' || Boolean(order.receipt_id);
  const voucher = order.receipt || order.voucher;
  const postedBlock = posted
    ? `<p class="posted-line" data-testid="posted-voucher">已入账 · 凭证
         <strong>#${escape(order.receipt_id ?? voucher?.id ?? '')}</strong>
         · 校准 <strong>${round(voucher?.adjusted_lux ?? order.adjusted_lux)}</strong> lx
         · 版本 ${escape(order.verified_version || voucher?.version || order.version || '')}</p>
       ${canConvert ? `<button type="button" class="secondary retry-btn"
         data-testid="retry-order" data-reading="${order.posted_raw_lux ?? voucher?.raw_lux ?? ''}">
         断线重试（同单同读数取回原凭证）</button>${inlineError}` : ''}`
    : (canConvert ? `<form class="retest-form" data-order-id="${order.id}" data-testid="retest-form">
         <div class="two">
           <label>探头实测整数读数（lx）
             <input type="number" name="raw_lux" step="1" min="0" max="100000" required
               inputmode="numeric" placeholder="点选下方整数或手输"></label>
           <label class="retest-action">复测与签发
             <button type="submit">按现行曲线复测并签发</button></label>
         </div>${inlineError}</form>` : '<p class="empty">仅可查阅。</p>');
  return `<article class="order-card ${posted ? 'is-posted' : ''}" data-testid="adjustment-order"
      data-order-id="${order.id}">
    <header class="order-head">
      <h3>调灯单 #${order.id}</h3>
      ${status(posted ? 'posted' : 'open')}
    </header>
    <p class="order-meta">${escape(order.day)} ${clock(order.minute)} · ${probeCode}
      · ${escape(modes[order.mode] || order.mode)}
      · 目标 <strong>${round(order.target_min_lux ?? order.target_min)}</strong>–<strong>${round(order.target_max_lux ?? order.target_max)}</strong> lx</p>
    <p class="candidate-line"><span>量程内换算后落入原目标的整数读数：</span>
      <span class="chips" data-testid="candidate-list">${candidates || '<em>无</em>'}</span></p>
    ${postedBlock}
  </article>`;
}

function wireOrderCards(root, context) {
  root.querySelectorAll('.order-card').forEach(card => {
    const orderId = card.dataset.orderId;
    card.querySelectorAll('.chip').forEach(chip => chip.addEventListener('click', () => {
      const input = card.querySelector('.retest-form input[name="raw_lux"]');
      if (input) {
        input.value = chip.dataset.reading;
        input.focus();
      }
    }));
    const form = card.querySelector('.retest-form');
    handle(form, async formEl => {
      const data = formData(formEl, ['raw_lux']);
      const row = await api().retestAdjustment(orderId, data);
      notify(`调灯单 #${orderId} 已复测签发：凭证 #${row.id} · ${round(row.adjusted_lux)} lx（${row.version || ''}）。`);
      context.refresh();
    });
    const retry = card.querySelector('.retry-btn');
    if (retry) {
      retry.addEventListener('click', async () => {
        const message = card.querySelector('[data-form-error]');
        try {
          retry.disabled = true;
          if (message) message.textContent = '';
          const row = await api().retestAdjustment(orderId, {raw_lux: Number(retry.dataset.reading)});
          notify(`已取回原凭证 #${row.id}，未新增记录。`);
          context.refresh();
        } catch (error) {
          if (message) message.textContent = error.message;
        } finally {
          retry.disabled = false;
        }
      });
    }
  });
}

export async function showReadings(root, context) {
  const [probes, active, readings, orders] = await Promise.all([
    api().probes(), api().active(), api().readings(), api().adjustmentOrders(),
  ]);
  const canConvert = profile().role !== 'viewer';
  root.innerHTML = `${plotHeader('值班用表', '早班交接', '按探头、档位和时刻开调灯单：用现行分位曲线倒推目标照度内的整数读数；复测按提交时现行曲线校验原目标，验过的版本即入账版本。')}
    <section class="order-board" data-testid="order-board">
      <div class="order-list">
        <h2>调灯单</h2>
        ${orders.map(order => orderCard(order, probes, canConvert)).join('') || empty('还没有调灯单。在右侧设定目标照度范围后开单；倒推不出整数读数时不会开单。')}
      </div>
    </section>
    <div class="desk">
    <section>
      <div class="active-strip"><h2>现行换算单</h2>${active.map(row => `<p><a href="#calibrations?version=${row.id}">
        ${escape(row.version)}</a> · ${escape(row.release_day)} · ${escape(modes[row.mode])} · ${escape(calibrationCaption(row, probes))} ${status(row.state)}</p>`).join('') || empty('当前未签发任何时段。')}</div>
      <div class="scroll-table"><table><caption>已登记的读数凭证</caption>
      <thead><tr><th>日期和时间</th><th>探头</th><th>探头 lx</th><th>校准 lx</th><th>版本</th></tr></thead>
      <tbody>${readings.map(row => `<tr><td>${escape(row.day)} ${clock(row.minute)}</td>
        <td>${escape(probes.find(p => p.id === row.probe_id)?.code)}</td>
        <td>${round(row.raw_lux)}</td><td><strong>${round(row.adjusted_lux)}</strong></td>
        <td><a href="#calibrations?version=${row.calibration_id}">${escape(row.version)}</a></td></tr>`).join('')}</tbody></table></div>
      ${readings.length ? '' : empty('录入第一个匹配现行窗口的读数后，此表会显示使用的版本。')}
    </section>
    <aside class="paper-form">
      ${canConvert && probes.length ? `<h2>开调灯单</h2>
      <form id="order-form" data-testid="open-order-form">
        <label>探头<select name="probe_id">${probeOptions(probes)}</select></label>
        <div class="two"><label>日期<input type="date" name="day" value="${releaseDay}" required></label>
        <label>时间<input type="time" name="time" value="06:12" required></label></div>
        <label>档位<select name="mode">${modeOptions()}</select></label>
        <div class="two">
          <label>目标照度下限 lx<input type="number" name="target_min_lux" step="any" min="0" value="530" required></label>
          <label>目标照度上限 lx<input type="number" name="target_max_lux" step="any" min="0" value="560" required></label>
        </div>
        <button type="submit">倒推整数读数并开单</button>${inlineError}
      </form>
      <h2>普通抄录现场读数</h2><form id="convert-form">
        <label>探头<select name="probe_id">${probeOptions(probes)}</select></label>
        <div class="two"><label>日期<input type="date" name="day" value="${releaseDay}" required></label>
        <label>时间<input type="time" name="minute" value="06:12" required></label></div>
        <label>档位<select name="mode">${modeOptions()}</select></label>
        <label>探头原始亮度（lx）<input type="number" name="raw_lux" min="0" max="100000" step="any" value="480" required></label>
        <button type="submit">记入早班交接</button>${inlineError}</form>` : ''}
      <h2>下载今天的交接单</h2>
      <form id="export-form"><label>交接日期<input type="date" name="day" value="${releaseDay}" required></label>
      <button type="submit" class="secondary">导出 CSV</button>${inlineError}</form>
    </aside></div>`;

  wireOrderCards(root, context);

  handle(root.querySelector('#order-form'), async form => {
    const data = formData(form, ['probe_id', 'target_min_lux', 'target_max_lux']);
    data.minute = minute(data.time);
    delete data.time;
    const order = await api().openAdjustmentOrder(data);
    notify(`调灯单 #${order.id} 已开：找到 ${order.candidate_count ?? order.candidate_readings.length} 个整数读数。`);
    context.refresh();
  });

  handle(root.querySelector('#convert-form'), async form => {
    const data = formData(form, ['probe_id', 'raw_lux']);
    data.minute = minute(data.minute);
    const row = await api().convert(data);
    notify(`已登记 ${clock(row.minute)} · ${round(row.adjusted_lux)} lx。`);
    context.refresh();
  });
  handle(root.querySelector('#export-form'), async form => {
    const {day} = formData(form);
    const url = URL.createObjectURL(await api().export(day));
    const download = document.createElement('a');
    download.href = url;
    download.download = `light-shift-${day}.csv`;
    download.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
}
