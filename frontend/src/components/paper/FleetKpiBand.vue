<template>
  <!-- Z2 舰队头版 KPI 带（W1-5 组合舰队监控）：账户列表本地聚合——纯 computed，
       零 API 调用、零行级状态写入。字段实查（2026-12-19，service._account_summary）：
       账户 summary 无「今日盈亏」类字段（today_trade_count 为笔数非金额，return_pct
       为累计收益率非当日盈亏）——按总纲规则 6 以现成字段代位：总资产/持仓数，
       盈亏格用舰队累计盈亏 = Σ(总资产 − 初始资金)（仅聚合有净值记录的账户）。
       无数据降级：accounts 为空（或非数组）→ kpi=null 整带不渲染，页面 empty-state 接管。 -->
  <div v-if="kpi" class="fleet-band">
    <div class="fleet-cell">
      <p class="fleet-label">账户数</p>
      <p class="fleet-value">{{ kpi.accounts }}</p>
    </div>
    <div class="fleet-cell">
      <p class="fleet-label">运行中</p>
      <p class="fleet-value is-running"><span v-if="kpi.running > 0" class="pulse-dot" aria-hidden="true"></span>{{ kpi.running }}</p>
    </div>
    <div class="fleet-cell">
      <p class="fleet-label">已暂停</p>
      <p class="fleet-value is-paused">{{ kpi.paused }}</p>
    </div>
    <div class="fleet-cell">
      <p class="fleet-label">总资产</p>
      <p class="fleet-value is-hero">{{ formatMoney(kpi.totalValue) }}</p>
    </div>
    <div class="fleet-cell">
      <p class="fleet-label">持仓</p>
      <p class="fleet-value">{{ kpi.positions }}</p>
    </div>
    <div class="fleet-cell" title="舰队累计盈亏 = Σ(总资产 − 初始资金)，仅聚合有净值记录的账户">
      <p class="fleet-label">累计盈亏</p>
      <p class="fleet-value" :class="'pnl-' + pnl.sign">{{ pnl.text }}</p>
    </div>
  </div>
</template>

<script>
export default {
  name: 'FleetKpiBand',
  props: {
    // listAccounts 返回的账户行数组（行级 status/initial_capital + summary 概览）
    accounts: { type: Array, default: () => [] }
  },
  computed: {
    kpi() {
      // 降级守卫：父级传空数组/意外 null 都静默退化为「整带不渲染」
      if (!Array.isArray(this.accounts) || !this.accounts.length) return null;
      let running = 0;
      let positions = 0;
      let totalValue = 0;
      let hasValue = false;
      let fleetPnl = 0;
      let hasPnl = false;
      this.accounts.forEach((acct) => {
        if (!acct) return;
        if (acct.status === 'running') running += 1;
        const summary = acct.summary || {};
        const pos = Number(summary.position_count);
        if (Number.isFinite(pos)) positions += pos;
        const tv = summary.total_value;
        if (tv != null && Number.isFinite(Number(tv))) {
          totalValue += Number(tv);
          hasValue = true;
          const ic = acct.initial_capital;
          if (ic != null && Number.isFinite(Number(ic))) {
            fleetPnl += Number(tv) - Number(ic);
            hasPnl = true;
          }
        }
      });
      return {
        accounts: this.accounts.length,
        running,
        // 暂停数 = 全集 − 运行（status 非 'running' 一律归暂停侧，保守口径）
        paused: this.accounts.length - running,
        totalValue: hasValue ? totalValue : null,
        positions,
        fleetPnl: hasPnl ? fleetPnl : null
      };
    },
    // 涨跌 ▲▼ 纪律（overview.js formatPctPoints 同源语法）：正=▲up / 负=▼down（绝对值，
    // 方向由三角承载不重复负号）/ 零=· flat；分位精度比较防浮点残差（±1e-13）冒充涨跌
    pnl() {
      const raw = this.kpi ? this.kpi.fleetPnl : null;
      if (raw == null) return { sign: 'flat', text: '—' };
      const v = Math.round(raw * 100) / 100;
      if (v > 0) return { sign: 'up', text: `▲${this.formatMoney(v)}` };
      if (v < 0) return { sign: 'down', text: `▼${this.formatMoney(Math.abs(v))}` };
      return { sign: 'flat', text: '·0' };
    }
  },
  methods: {
    // 金额语法与 PaperTrading.formatMoney 先例一致（null → '—'，千分位 ≤2 位小数）
    formatMoney(v) {
      if (v == null) return '—';
      const n = Number(v);
      if (!Number.isFinite(n)) return '—';
      return n.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
    }
  }
};
</script>

<style scoped>
/* Z2 KPI 带：grid 语法与 RunReport kpi-band 同源（auto-fit minmax 140px——
   05ada2f 先例：1024vw 档复算回单行 6 轨）；下沿 hairline 与检索条分隔
   （报头下沿已有 2px rule，不重复画粗线） */
.fleet-band {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: var(--sp-2) var(--sp-3);
  padding: var(--sp-3);
  border-bottom: 1px solid var(--hairline);
}

.fleet-cell { min-width: 0; }

/* mono kicker（sec-eyebrow 方言逐字）：10px / 0.18em / uppercase / ink-3 */
.fleet-label {
  margin: 0;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--ink-3);
}

/* 大数字语法（kpi-value 正典）：mono 18 / 700 / tabular-nums；默认 ink，语义档覆写 */
.fleet-value {
  margin: 4px 0 0;
  font-family: var(--font-mono);
  font-size: 18px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
  white-space: nowrap;
}

/* 关键数字 = gold（.folio / kpi-value 先例）：总资产是舰队主数字 */
.fleet-value.is-hero { color: var(--gold); }
/* 运行 = accent（状态语法 v2）；已暂停 = ink-3 降档 */
.fleet-value.is-running { color: var(--accent); }
.fleet-value.is-paused { color: var(--ink-3); }
/* 涨跌语法（§12.2 红涨绿跌）：涨 = 700 up / 跌 = 400 down / 平 = ink-2 */
.fleet-value.pnl-up { color: var(--up); font-weight: 700; }
.fleet-value.pnl-down { color: var(--down); font-weight: 400; }
.fleet-value.pnl-flat { color: var(--ink-2); }

/* 运行状态脉冲灯：accent 状态点 + 外圈 ping 扩散（与页面账户行脉冲同源语法；
   prefers-reduced-motion 退化为静点，不闪） */
.pulse-dot {
  position: relative;
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--accent);
  margin-right: 6px;
  vertical-align: middle;
}

.pulse-dot::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: 50%;
  background: var(--accent);
  animation: fleet-ping 1.8s cubic-bezier(0, 0, 0.2, 1) infinite;
}

@keyframes fleet-ping {
  0% { transform: scale(1); opacity: 0.5; }
  75%, 100% { transform: scale(2.2); opacity: 0; }
}

@media (prefers-reduced-motion: reduce) {
  .pulse-dot::after { animation: none; }
}
</style>