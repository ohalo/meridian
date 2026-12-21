# 计划 5：策略列表样板页结构重设计 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 StrategiesIndex（策略列表）从「通用 admin 表格页」重设计为 Meridian 编辑部排版的**结构样板页**，供用户浏览器定调；定调后语法铺满计划 5b 全板块。

**Architecture:** 只动一个 SFC 的 `<template>` + `<style>`；`<script>`（647 行）与所有 api/路由/事件签名**零改动**。页面从「标题+8 按钮一行+7 列平铺表」重构为五区编辑部结构：Z1 档案报头 / Z2 检索条 / Z3 批量操作条（选中出现）/ Z4 排印列表 / Z5 页码排印。

**Tech Stack:** Vue 2 options API、scoped CSS、tokens.css v2 色板（accent 蓝/gold 金/up 红/down 绿/warn 琥珀/danger 红）。

---

## 红线与铁律（违一条即打回）

1. **接口/数据流/路由/业务逻辑零改动**：`<script>` 整块禁改（含 data/methods/computed/import）；所有 `v-model/v-if/:disabled/@click/:title` 绑定**原样搬运**到新位置，只许换外层结构与 class 名。
2. DOM 契约已侦查（2026-12-18）：`tests/` 无任何挂载 StrategiesIndex 或断言其选择器/按钮文案的用例（`grep -rln StrategiesIndex tests/` 空）；api 信封 `{items,total}` 的三个外部 spec mock 属 api 模块层，与页面 DOM 无关。template/style 全权重排安全。
3. 颜色只出自 tokens.css；禁硬编码色（色零 grep）；gold 禁作底；成功禁绿；`background: var(--ink)` 仅 `.id-chip` 判例（本页无 id-chip）。
4. 版式骨架：无阴影、直角（半径只用 `--radius-ctl`）、hairline/rule 线语言、mono 用于编号/元信息、宽屏 1600px 居中流式（沿用全局 `.page-container`）。
5. 新 UI 状态：零新增 script state。批量操作条显隐复用现有 `selectedIds.length`（v-if 属模板结构）。
6. 弹窗族（删除/导入/扫描/批量回测/AddPaperModal）与 toast **结构不动**（已是 v2 语法），仅随全局语法受益。
7. 每任务收口：`npx vitest run` 179/21 ±0 + `npm run lint` 绿 + 色零 grep + commit。

## 设计蓝图（用户定调审查面）

```
┌ Z1 档案报头 ─────────────────────────────────────────────┐
│ STRATEGIES · 策略档案            [刷新][导入][扫描收录]   │
│ 策略管理                          ─────────  [新建策略]  │  ← primary 独占右下
│ ⧉ 128 条在册                                        ↑gold folio 大数字
├ Z2 检索条 ───────────────────────────────────────────────┤
│ [全部来源▾][全部可运行性▾] [搜索策略名____________] 共128条│  ← 独立条带，rule 下沿
├ Z3 批量操作条（仅 selectedIds.length>0 时出现，Z2 下方）─┤
│ ▍已选 3 条                 [清空选择]  [批量删除]  [批量回测]│  ← accent-soft 底
├ Z4 排印列表 ─────────────────────────────────────────────┤
│ ☐ │ 名称                    │ 属性       │ 可运行性 │ 更新 │ 操作          │
│ ☐ │ 双均线策略              │ 新建·RQ   │ ●可运行 │ 12-01│查看 回测 模拟 删除│
│   │ （行 hover=surface-2；选中=accent-soft+左内嵌蓝线）  │             │
├ Z5 页码 ─────────────────────────────────────────────────┤
│        ‹ 上一页      第 2 / 13 期 · 共 128 条      下一页 ›│  ← 文字钮，folio 体
└──────────────────────────────────────────────────────────┘
```

关键结构决策（定调争点，用户可一票改）：
- **D1** 8 按钮 header → 三档分层：主操作（新建策略）独占、次操作（刷新/导入/扫描）成组、批量三件（回测/删除/清空）**离开 header**，聚成 Z3 条件条。
- **D2** 表格 7 列 → 6 列：来源+引擎并入「属性」列双徽章；行操作从 4 颗小按钮改**文字链接排**（ink 常态、hover accent、删除 danger），密度立降。
- **D3** 数字排印：总数/页码用 mono folio（总数 gold 大字仅 Z1 一处；pager 数字 ink mono）；「期」代「页」量词（编辑部隐喻）。
- **D4** 镜像行/内置行/等待/警示徽章语法维持 3C 定稿（mono 镜像名+徽章、needs_review 琥珀⚠、unsupported danger）——只挪位置不改语义。
- **D5** 行点击进详情（handleRowClick）、跨页勾选快照、350ms 防抖、fetch 令牌、页码越界回退——全部行为**原样**，本次只动「长得怎样」。

**File Structure:**
- Modify: `frontend/src/pages/StrategiesIndex.vue`（template 重排 + style 分区重写；script 冻结）
- Modify: `docs/superpowers/plans/2026-12-18-meridian-5-sample.md`（本档，执行时勾选）
- 不动：`frontend/src/router/index.js`、`api/strategies.js`、`components/AddPaperModal.vue`、弹窗/toast 样式区

---

### Task 5-1：Z1 档案报头 + Z2 检索条 + Z3 批量操作条

**Files:**
- Modify: `frontend/src/pages/StrategiesIndex.vue`（template :3-69 `page-header` 整块 + style 报头区）

- [x] **Step 1: 替换 page-header 块（template）**

将 `<div class="page-header">…</div>`（原 :4-69）整块替换为三区。所有绑定原样搬运，按钮顺序/类名调整，新增 class 语义化：

```html
      <header class="sec-mast">
        <div class="sec-id">
          <p class="sec-eyebrow">Strategies · 策略档案</p>
          <h2 class="sec-title">策略管理</h2>
          <p class="sec-count"><span class="folio">{{ total }}</span> 条在册<span v-if="loading"> · 刷新中</span></p>
        </div>
        <div class="sec-actions">
          <div class="tool-row">
            <button class="btn btn-secondary btn-quiet" :disabled="loading" @click="fetchList()">
              {{ loading ? '刷新中...' : '刷新' }}
            </button>
            <button class="btn btn-secondary btn-quiet" type="button" @click="openImportDialog">导入</button>
            <button class="btn btn-secondary btn-quiet" type="button" @click="openScanDialog">扫描收录</button>
          </div>
          <button class="btn btn-primary" @click="handleCreateStrategy">新建策略</button>
        </div>
      </header>

      <div class="filter-bar">
        <select v-model="filters.source" class="text-input filter-select"
                title="按来源筛选" @change="handleFilterChange">
          <option value="">全部来源</option>
          <option value="created">新建</option>
          <option value="imported">导入</option>
          <option value="scanned">扫描</option>
        </select>
        <select v-model="filters.classification" class="text-input filter-select"
                title="按可运行性筛选" @change="handleFilterChange">
          <option value="">全部可运行性</option>
          <option value="runnable">可运行</option>
          <option value="needs_review">待复核</option>
          <option value="unsupported">不支持</option>
          <option value="not_strategy">非策略</option>
        </select>
        <div class="search-wrap">
          <input
            v-model.trim="keyword"
            class="text-input"
            type="text"
            placeholder="搜索策略名"
            @keyup.enter="handleFilterChange"
          >
        </div>
        <span class="filter-note">命中 {{ total }} 条</span>
      </div>

      <div v-if="selectedIds.length" class="batch-bar">
        <span class="batch-count">已选 <strong class="folio">{{ selectedIds.length }}</strong> 条</span>
        <div class="batch-actions">
          <button class="btn btn-secondary" type="button"
                  :disabled="!!deletingId"
                  title="清空当前勾选（筛选变化后选中集可能不在本页）"
                  @click="clearSelection">清空选择</button>
          <button class="btn btn-danger" type="button"
                  :disabled="!selectedIds.length || !!deletingId"
                  @click="handleBatchDelete">{{ deletingId === '__batch__' ? '删除中...' : `批量删除（${selectedIds.length}）` }}</button>
          <button class="btn btn-primary" type="button"
                  :disabled="!selectedIds.length || !allSelectedRunnable || !!deletingId"
                  :title="batchStartDisabledReason"
                  @click="openBatchStartDialog">批量回测</button>
        </div>
      </div>
```

要点核对：批量三件的全部 `:disabled/:title/@click` 与原 header 逐字一致；「已选 N 条」meta 从 title-section 删除（Z3 承接）；`<h2>` 唯一性保持（页内仅一个 h2）。

- [x] **Step 2: style 报头/检索/批量区（替换旧 .page-header/.title-section/.actions-section/.meta 规则）**

```css
/* Z1 档案报头：eyebrow→大字→folio 计数，编辑部件语 */
.sec-mast {
  display: flex; justify-content: space-between; align-items: flex-end;
  gap: var(--sp-4); padding-bottom: var(--sp-3);
  border-bottom: 2px solid var(--rule);
}
.sec-eyebrow {
  margin: 0; font-family: monospace; font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
.sec-title { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }
.sec-count { margin: 4px 0 0; font-size: var(--fs-meta); color: var(--ink-2); }
.folio { font-family: monospace; font-size: 18px; font-weight: 700; color: var(--gold); }
.sec-actions { display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-2); }
.tool-row { display: flex; gap: var(--sp-1); }
/* 次操作降档：透明底+hairline，hover 走 accent 语法（与 .btn-secondary 基语法一致，仅默认更静） */
.btn-quiet { background: transparent; border-color: var(--hairline); }
.btn-quiet:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }

/* Z2 检索条 */
.filter-bar {
  display: flex; align-items: center; gap: var(--sp-2);
  padding: var(--sp-2) 0;
}
.filter-select { width: 130px; }
.search-wrap { flex: 1; max-width: 320px; }
.filter-note { margin-left: auto; font-family: monospace; font-size: 11px; color: var(--ink-3); }

/* Z3 批量操作条：accent-soft 底+左内嵌蓝线，选中才出现 */
.batch-bar {
  display: flex; justify-content: space-between; align-items: center;
  padding: var(--sp-2) var(--sp-3); margin-bottom: var(--sp-2);
  background: var(--accent-soft);
  box-shadow: inset 3px 0 0 var(--accent);
}
.batch-count { font-size: 13px; color: var(--ink); }
.batch-count .folio { font-size: 15px; }
.batch-actions { display: flex; gap: var(--sp-1); }
```

- [x] **Step 3: 旧类名清剿**

删除 style 中已无消费的选择器：`.page-header`、`.title-section`、`.actions-section`、`.meta`、`.meta.selected`（先 grep template 确认零引用再删）。

- [x] **Step 4: 验证 + Commit**

```bash
cd frontend && npx vitest run   # 期望 179 passed
npm run lint                     # 期望 No lint errors
grep -n "var(--ink)" src/pages/StrategiesIndex.vue | grep -iE "hover|active|focus|selected" # 期望空
git add src/pages/StrategiesIndex.vue && git commit -m "feat(plan5): 样板页 Z1-Z3——档案报头/检索条/选中式批量操作条，8 钮 header 三档分层"
```

### Task 5-2：Z4 排印列表（6 列重排 + 文字链接操作）+ Z5 页码

**Files:**
- Modify: `frontend/src/pages/StrategiesIndex.vue`（template 表格+pager 块；style 列表区）

- [x] **Step 1: 表头列重组**

thead 换 `<colgroup>` 控宽（删除 th 内联 `style="width:*"`——内联宽度是旧版顽账，顺带清剿），7 列 → 6 列：

```html
          <table class="table">
            <colgroup>
              <col class="col-check"><col class="col-name"><col class="col-attr">
              <col class="col-class"><col class="col-date"><col class="col-ops">
            </colgroup>
            <thead>
              <tr>
                <th>
                  <input class="row-checkbox" type="checkbox"
                    :checked="isAllPageSelected"
                    :indeterminate.prop="isPageSelectionIndeterminate"
                    :disabled="!pageSelectableRows.length || !!deletingId"
                    title="全选本页可操作策略（镜像行除外）"
                    @change="toggleSelectAllOnPage($event)">
                </th>
                <th>名称</th>
                <th>属性</th>
                <th>可运行性</th>
                <th>更新</th>
                <th>操作</th>
              </tr>
            </thead>
```

- [x] **Step 2: 数据行重排**（绑定零改动，来源+引擎合并、按钮→文字链接）

```html
              <tr v-for="row in rows" :key="row.id" class="data-row"
                  :class="{ 'is-selected': isRowSelected(row.id) }" @click="handleRowClick(row)">
                <td class="row-select-cell" @click.stop>
                  <input class="row-checkbox" type="checkbox"
                    :checked="isRowSelected(row.id)"
                    :disabled="isMirrorRow(row) || !!deletingId"
                    :title="isMirrorRow(row) ? '聚宽镜像行不支持批量操作' : '选择策略'"
                    @change="toggleRowSelection(row, $event.target.checked)">
                </td>
                <td class="cell-name mono" :title="isMirrorRow(row) ? row.name : null">
                  <template v-if="isMirrorRow(row)">
                    聚宽镜像（模拟实盘）<span class="mirror-badge">模拟实盘镜像</span>
                  </template>
                  <template v-else>{{ row.name }}</template>
                </td>
                <td class="cell-attr">
                  <span class="source-badge" :class="row.source">{{ sourceLabel(row.source) }}</span>
                  <span class="engine-badge" :class="row.engine">{{ engineLabel(row.engine) }}</span>
                </td>
                <td>
                  <span class="class-badge" :class="row.classification"
                        :title="classificationReasons(row)">{{ classLabel(row.classification) }}</span>
                </td>
                <td class="cell-date">{{ formatMetaDate(row.updated_at || row.created_at) }}</td>
                <td class="row-actions" @click.stop>
                  <template v-if="isMirrorRow(row)">
                    <button class="row-action danger" type="button" :disabled="!!deletingId"
                            title="删除镜像文件并解除登记" @click.stop="handleDelete(row)">
                      {{ deletingId === row.id ? '删除中...' : '删除' }}
                    </button>
                  </template>
                  <template v-else>
                    <button class="row-action" type="button" @click.stop="goView(row)">查看</button>
                    <button v-if="row.classification === 'runnable'" class="row-action" type="button"
                            :disabled="!!runningId || !!deletingId"
                            @click.stop="handleRunSingle(row)">{{ runningId === row.id ? '启动中...' : '回测' }}</button>
                    <button v-if="row.classification === 'runnable'" class="row-action" type="button"
                            @click.stop="openPaperModal(row)">模拟盘</button>
                    <button class="row-action danger" type="button"
                            :disabled="!!deletingId || isBuiltinRow(row)"
                            :title="isBuiltinRow(row) ? '内置示例策略不支持删除' : deleteHint(row)"
                            @click.stop="handleDelete(row)">{{ deletingId === row.id ? '删除中...' : '删除' }}</button>
                  </template>
                </td>
              </tr>
```

同批：`new-row`/空态/错误态行的 `colspan="7"` → `"6"`；操作文案「单策略回测→回测」「加入模拟实盘→模拟盘」（列宽预算，全义无损——定调争点 D2 附属，用户可一票恢复全文案）。

- [x] **Step 3: 列表 CSS 重排**（替换旧 .table/.data-row/.row-actions/btn-mini 相关规则）

```css
.table-scroll { border: 1px solid var(--rule); background: var(--surface); }
.table { width: 100%; border-collapse: collapse; table-layout: fixed; }
.col-check { width: 3.5rem; } .col-name { width: 32%; } .col-attr { width: 13%; }
.col-class { width: 11%; } .col-date { width: 11%; }
.table thead th {
  padding: 8px 10px; text-align: left; vertical-align: middle;
  font-family: monospace; font-size: 10px; font-weight: 400;
  letter-spacing: 0.14em; text-transform: uppercase;
  color: var(--ink-3); border-bottom: 1px solid var(--rule);
}
.table tbody td {
  padding: 10px; vertical-align: middle;
  font-size: 13px; color: var(--ink); border-bottom: 1px solid var(--hairline);
}
.data-row { cursor: pointer; }
.data-row td { box-shadow: inset 3px 0 0 transparent; transition: background-color 0.15s; }
.data-row:hover td { background: var(--surface-2); box-shadow: inset 3px 0 0 var(--rule); }
.data-row.is-selected td { background: var(--accent-soft); box-shadow: inset 3px 0 0 var(--accent); }
.cell-name { font-weight: 600; }
.cell-date, .cell-attr { color: var(--ink-2); }
.cell-attr .source-badge, .cell-attr .engine-badge { margin-right: 4px; }
/* 行操作文字链接排：常态 ink 600、hover accent、danger 位常态 danger 700 */
.row-actions { white-space: nowrap; }
.row-action {
  border: none; background: none; padding: 2px 4px; cursor: pointer;
  font: inherit; font-weight: 600; color: var(--ink);
  border-bottom: 1px solid var(--hairline);
}
.row-action:hover:not(:disabled) { color: var(--accent); border-bottom-color: var(--accent); }
.row-action.danger { color: var(--danger); font-weight: 700; border-bottom-color: transparent; }
.row-action.danger:hover:not(:disabled) { border-bottom-color: var(--danger); }
.row-action:disabled { opacity: 0.45; cursor: not-allowed; }
.row-action + .row-action { margin-left: 10px; }

/* Z5 页码排印：文字钮 + folio 期数 */
.pager { display: flex; justify-content: center; align-items: baseline; gap: var(--sp-4); padding: var(--sp-3) 0 0; }
.pager-meta { font-family: monospace; font-size: 12px; color: var(--ink-2); }
.pager-split { margin: 0 6px; color: var(--ink-3); }
.pager .btn { border: none; background: none; color: var(--ink); font-weight: 600; padding: 2px 6px; }
.pager .btn:hover:not(:disabled) { color: var(--accent); }
.pager .btn:disabled { opacity: 0.45; }
```

- [x] **Step 4: 旧类名/内联宽度清剿 + 徽章区核对**

grep 确认 template 无残留 `style="width` / `btn-mini`；删对应死 CSS；`.mirror-badge/.source-badge/.engine-badge/.class-badge/.new-row` 保持 3C 定稿色（只核对 `.new-row` colspan 已改 6，`td.mono colspan` 拆为 `colspan="2"`×2 保持 6 列合计）。

- [x] **Step 5: 验证 + Commit**

```bash
cd frontend && npx vitest run && npm run lint
grep -nE '#[0-9a-fA-F]{3,8}|style="width' src/pages/StrategiesIndex.vue # 期望空
git add src/pages/StrategiesIndex.vue && git commit -m "feat(plan5): 样板页 Z4-Z5——6 列排印列表/文字链接操作/期数页码，7→6 列+行内密度重排"
```

### Task 5-3：全页自检 + 空态/新建行/错误态扫尾

**Files:**
- Modify: `frontend/src/pages/StrategiesIndex.vue`（扫尾微调）

- [x] **Step 1: 结构自检清单**（逐项 grep/实读打勾）
  - script 块 `git diff` 空（红线 1 机械验证：`git diff <起点>.. -- src/pages/StrategiesIndex.vue` 的 hunk 全落 template/style 区）
  - `h2` 唯一、`aria`/title 全保留、tab 序（checkbox→链接）合理（DOM 顺序即焦点序，无 tabindex 引入）
  - 空态/加载/错误三态文案在 6 列 colspan 下渲染（实读 new-row hint 列合计=6）
  - `background: var(--ink)` 全页零命中；gold 仅 Z1 folio 两处文字；`--overlay` 弹窗遮罩未动
- [x] **Step 2: 双主题心算走查**（day/night 各一遍：hover 态、accent-soft 行、row-action 三态、folio 金字）
- [x] **Step 3: 全门禁 + Commit**

```bash
cd frontend && npx vitest run && npm run lint && npm run build   # build 冒烟编译
git add -A && git commit -m "feat(plan5): 样板页扫尾——空态/新建行 colspan 校正+结构自检清单全过"
```

### Task 5-4：用户浏览器定调门（协调者主持）

- [x] Step 1: 8082 即用户常驻 dev server（worktree frontend，热更即见），已提供定调清单。
- [x] Step 2: **用户定调：看过，通过（D1-D5 全案无改点，2026-12-18）**。
- [x] Step 3: 五区语法登记为「样板语法正典」（实体=`StrategiesIndex.vue` 现状+本档蓝图），计划 5b 开写（`2026-12-18-meridian-5b-rollout.md`）。

---

## Self-Review 结论

- spec §12.1-§12.4 覆盖：结构差异化（D1/D2）、宽屏（page-container 沿用）、双主题（Step 走查+门禁）、语义色（复用 3C 定稿语法零新增色）。
- 无占位符：模板/CSS 全代码已给；绑定逐字搬运清单在 Task 内。
- 风险：`btn-quiet` 新类名全局唯一性已 grep（0 现占用）；`colgroup table-fixed` 下长策略名换行——`.cell-name` 继承 table 默认 wrap，镜像长名有 title 兜底。
