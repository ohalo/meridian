<template>
  <div class="packages-page">
    <div v-if="loading" class="loading-state">加载中...</div>
    <div v-else-if="error" class="error-state">
      <div class="inline-error">{{ error }}</div>
      <button @click="loadPackages" class="btn btn-secondary">重试</button>
    </div>
    <div v-else class="page-container">
      <!-- 档案报头：eyebrow→大字→在册计数 + updated_at 龄期徽（>7d warn / >30d danger） -->
      <header class="page-mast doc-mast">
        <div class="doc-id">
          <p class="sec-eyebrow">Market Data · 数据管理</p>
          <h2 class="doc-title">已安装的 Python 包</h2>
          <p class="doc-meta">
            <span class="folio mono">{{ packages.length }}</span> 个在册
            <span
              v-if="updatedAtInfo"
              class="age"
              :class="updatedAtInfo.level"
              :title="updatedAtInfo.detail"
            >{{ updatedAtInfo.text }}</span>
          </p>
        </div>
        <div class="sec-actions">
          <div class="tool-row">
            <button @click="refreshPackages" class="btn btn-quiet" :disabled="refreshing">
              {{ refreshing ? '刷新中...' : '刷新' }}
            </button>
          </div>
        </div>
      </header>

      <!-- 操作带：检索（即时过滤+命中高亮）/ 排序键 / A-Z·Z-A / 密度 -->
      <div class="toolbar">
        <div class="search-wrap">
          <input
            v-model="searchKeyword"
            type="text"
            placeholder="搜索包名..."
            class="text-input"
          >
        </div>
        <div class="toggle-row">
          <button type="button" class="btn btn-quiet btn-toggle" :class="{ active: sortKey === 'name' }" @click="sortKey = 'name'">包名</button>
          <button type="button" class="btn btn-quiet btn-toggle" :class="{ active: sortKey === 'version' }" @click="sortKey = 'version'">版本</button>
          <button type="button" class="btn btn-quiet btn-toggle mono" @click="toggleSortDir">{{ sortDir === 'az' ? 'A-Z' : 'Z-A' }}</button>
          <button type="button" class="btn btn-quiet btn-toggle" @click="toggleDensity">{{ density === 'comfort' ? '标准' : '紧凑' }}</button>
        </div>
        <span class="filter-note mono">命中 {{ filteredPackages.length }} 条</span>
      </div>

      <div class="page-body">
        <div v-if="!packages.length" class="empty-inline">暂无数据</div>
        <div v-else-if="!packageGroups.length" class="empty-inline">
          {{ searchKeyword ? '未找到匹配的包' : '暂无数据' }}
        </div>
        <!-- 类别分组：名称前缀词表聚类（rq/py/aliyun 族 + 独立名），词表外落「其他」；组头计数 + 可折叠 -->
        <section v-for="group in packageGroups" :key="group.key" class="group">
          <button
            type="button"
            class="group-header"
            :aria-expanded="collapsedGroups[group.key] ? 'false' : 'true'"
            :aria-controls="groupBodyId(group.key)"
            @click="toggleGroup(group.key)"
          >
            <span class="caret">{{ collapsedGroups[group.key] ? '▸' : '▾' }}</span>
            <span class="group-name mono">{{ group.label }}</span>
            <span class="group-count mono">{{ group.items.length }}</span>
          </button>
          <!-- 折叠体保 DOM（v-show 非 v-if）：折叠态下 aria-controls 仍指向实节点，钮不指空 -->
          <div v-show="!collapsedGroups[group.key]" :id="groupBodyId(group.key)" class="pkg-grid" :class="density">
            <div
              v-for="pkg in group.items"
              :key="pkg.name"
              class="pkg-item"
              :title="`${pkg.name} ${pkg.version}`"
            >
              <span class="pkg-name mono">
                <span
                  v-for="(seg, si) in nameSegments(pkg.name)"
                  :key="si"
                  :class="{ hit: seg.hit }"
                >{{ seg.text }}</span>
              </span>
              <span class="pkg-version mono">{{ pkg.version }}</span>
            </div>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<script>
import axiosInstance from '@/utils/axios';

export default {
  name: 'PythonPackages',
  data() {
    return {
      loading: false,
      error: null,
      packages: [],
      searchKeyword: '',
      updatedAt: null,
      refreshing: false,
      sortKey: 'name',
      sortDir: 'az',
      density: 'comfort',
      collapsedGroups: {}
    };
  },
  computed: {
    filteredPackages() {
      if (!this.searchKeyword) {
        return this.packages;
      }
      const keyword = this.searchKeyword.toLowerCase();
      return this.packages.filter(pkg =>
        pkg.name.toLowerCase().includes(keyword)
      );
    },
    // 本地排序（不改 fetch）：name/version × A-Z/Z-A
    sortedPackages() {
      const dir = this.sortDir === 'az' ? 1 : -1;
      return this.filteredPackages.slice().sort((a, b) => {
        if (this.sortKey === 'version') {
          return dir * String(a.version || '').localeCompare(String(b.version || ''), undefined, { numeric: true });
        }
        return dir * String(a.name || '').localeCompare(String(b.name || ''));
      });
    },
    // 前缀词表聚类 → 组（计数降序，「其他」恒垫底）
    packageGroups() {
      const buckets = new Map();
      for (const pkg of this.sortedPackages) {
        const key = this.groupKeyOf(pkg.name);
        if (!buckets.has(key)) buckets.set(key, []);
        buckets.get(key).push(pkg);
      }
      // 只有「真成族」才立组（成员 >= 2）。groupKeyOf 的 solo 名单会让 numpy/pandas/click/
      // attrs/certifi/idna/jinja2… 各带一个同名独苗组头，实测 166 个包被切成几十个单条分区
      // ——比平铺更碎，纯噪音（2026-12-19 截图自查抓获）。孤包一律并入「其他」，
      // 分组只用来凸显真集群（py/rq/aliyun 族）；组内顺序仍随 sortedPackages 全局名序
      const familyKeys = new Set();
      buckets.forEach((items, key) => {
        if (key !== '其他' && items.length >= 2) familyKeys.add(key);
      });
      const groups = [];
      buckets.forEach((items, key) => {
        if (familyKeys.has(key)) groups.push({ key, label: key, items });
      });
      const rest = this.sortedPackages.filter((pkg) => !familyKeys.has(this.groupKeyOf(pkg.name)));
      if (rest.length) groups.push({ key: '其他', label: '其他', items: rest });
      groups.sort((a, b) => {
        if (a.key !== b.key && (a.key === '其他' || b.key === '其他')) {
          return a.key === '其他' ? 1 : -1;
        }
        return b.items.length - a.items.length || String(a.key).localeCompare(String(b.key));
      });
      return groups;
    },
    // updated_at 龄期徽：0 不着色，>7d warn，>30d danger
    updatedAtInfo() {
      if (!this.updatedAt) return null;
      const detail = `更新于 ${this.formatDate(this.updatedAt)}`;
      const days = this.daysSince(this.updatedAt);
      if (days === null) return { text: detail, level: '', detail };
      const level = days > 30 ? 'danger' : days > 7 ? 'warn' : '';
      const text = days <= 0 ? '今日更新' : `更新于 ${days} 天前`;
      return { text, level, detail };
    }
  },
  mounted() {
    this.loadPackages();
  },
  methods: {
    async loadPackages() {
      this.loading = true;
      this.error = null;

      try {
        const response = await axiosInstance.get('/api/packages/list');
        const result = response.data;
        this.packages = result.packages || [];
        this.updatedAt = result.updated_at;
      } catch (err) {
        this.error = err.response ? '加载失败' : '网络错误，请重试';
      } finally {
        this.loading = false;
      }
    },
    async refreshPackages() {
      this.refreshing = true;

      try {
        await axiosInstance.post('/api/packages/refresh');
        await this.loadPackages();
      } catch (err) {
        this.error = err.response ? '刷新失败' : '网络错误，请重试';
      } finally {
        this.refreshing = false;
      }
    },
    formatDate(dateStr) {
      if (!dateStr) return '-';
      const date = new Date(dateStr.endsWith('Z') ? dateStr : dateStr + 'Z');
      const year = date.getFullYear();
      const month = String(date.getMonth() + 1).padStart(2, '0');
      const day = String(date.getDate()).padStart(2, '0');
      const hours = String(date.getHours()).padStart(2, '0');
      const minutes = String(date.getMinutes()).padStart(2, '0');
      return `${year}-${month}-${day} ${hours}:${minutes}`;
    },
    toggleSortDir() {
      this.sortDir = this.sortDir === 'az' ? 'za' : 'az';
    },
    toggleDensity() {
      this.density = this.density === 'comfort' ? 'compact' : 'comfort';
    },
    toggleGroup(key) {
      this.collapsedGroups = { ...this.collapsedGroups, [key]: !this.collapsedGroups[key] };
    },
    // 折叠区 id：与组头 aria-controls 同函数产出，二者永不脱钩（§5.7 台账 b 判例）
    groupBodyId(key) {
      return 'pkg-group-' + key;
    },
    // 聚类词表：独立知名包名精确命中 → 前缀族（rq/py/aliyun）→ 词表外落「其他」
    groupKeyOf(name) {
      const lower = String(name || '').toLowerCase();
      const solo = [
        'numpy', 'pandas', 'scipy', 'matplotlib', 'numba', 'h5py',
        'requests', 'six', 'tornado', 'jinja2', 'tqdm', 'click',
        'attrs', 'urllib3', 'certifi', 'idna', 'python-dateutil'
      ];
      if (solo.includes(lower)) return lower;
      for (const fam of ['rq', 'py', 'aliyun']) {
        if (lower.startsWith(fam)) return fam;
      }
      return '其他';
    },
    // 命中片段分段（模板渲染 span.hit，禁 v-html）
    nameSegments(name) {
      const text = String(name || '');
      const keyword = this.searchKeyword.trim().toLowerCase();
      if (!keyword) return [{ text, hit: false }];
      const lower = text.toLowerCase();
      const segments = [];
      let cursor = 0;
      while (cursor <= text.length) {
        const idx = lower.indexOf(keyword, cursor);
        if (idx === -1) {
          segments.push({ text: text.slice(cursor), hit: false });
          break;
        }
        if (idx > cursor) segments.push({ text: text.slice(cursor, idx), hit: false });
        segments.push({ text: text.slice(idx, idx + keyword.length), hit: true });
        cursor = idx + keyword.length;
      }
      return segments;
    },
    daysSince(dateStr) {
      const raw = String(dateStr);
      const date = new Date(raw.endsWith('Z') ? raw : `${raw}Z`);
      if (Number.isNaN(date.getTime())) return null;
      return Math.floor((Date.now() - date.getTime()) / 86400000);
    }
  }
};
</script>

<style scoped>
.packages-page {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  max-width: var(--page-max);
  margin: 0 auto;
  width: 100%;
}


/* 档案报头（正典转录）：eyebrow→大字→在册计数 + 龄期徽 */
/* .doc-mast 根级六项（display/justify/align/gap/padding/border-bottom）已交还 theme/global.css 的 .page-mast 正典 */
.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: var(--fs-meta); letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
.doc-title { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }
.doc-meta {
  margin: 4px 0 0; font-size: var(--fs-body); color: var(--ink-2);
  display: flex; align-items: baseline; gap: var(--sp-2);
}
.folio { font-size: var(--fs-lead); font-weight: 700; color: var(--gold); font-variant-numeric: tabular-nums; }
/* 龄期徽：纯文字状态（0 不着色；>7d warn；>30d danger），不造方卡 */
.age { font-family: var(--font-mono); font-size: var(--fs-meta); color: var(--ink-3); }
.age.warn { color: var(--warn); font-weight: 700; }
.age.danger { color: var(--danger); font-weight: 700; }
.sec-actions { display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-2); }
.tool-row { display: flex; gap: var(--sp-1); }

/* 操作带：检索 + 排序/密度开关 + 命中计数 */
.toolbar {
  display: flex; align-items: center; gap: var(--sp-2); flex-wrap: wrap;
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--hairline);
}
.search-wrap { flex: 1; max-width: 320px; min-width: 200px; }
.filter-note { margin-left: auto; font-size: var(--fs-meta); color: var(--ink-3); }
.toggle-row { display: flex; gap: var(--sp-1); }

.text-input {
  width: 100%;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 6px 8px;
  font-size: var(--fs-body);
  color: var(--ink);
  background: var(--surface);
  transition: border-color 0.15s ease;
}

.text-input:hover { border-color: var(--ink-3); }
.text-input:focus:not(:focus-visible) { outline: none; border-color: var(--accent); }

.loading-state,
.error-state { padding: var(--sp-5); text-align: center; }
.loading-state { color: var(--ink-2); font-size: var(--fs-body); }

/* 失败语法：700 danger + CSS ✕ 前缀（正典转录） */
.inline-error {
  border: 1px solid var(--hairline);
  color: var(--danger);
  font-weight: 700;
  padding: 8px 12px;
  border-radius: var(--radius-ctl);
  margin-bottom: 12px;
  font-size: var(--fs-body);
}

.inline-error::before { content: '✕ '; }

.page-body {
  padding: var(--sp-3);
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
  overflow: auto;
  flex: 1;
  min-height: 0;
}

/* 组标题：2px solid rule（正典），caret 自绘 mono */
.group-header {
  display: flex; align-items: center; gap: var(--sp-2);
  width: 100%; text-align: left; cursor: pointer;
  background: none; border: none;
  border-top: var(--rule-w) solid var(--rule);
  padding: var(--sp-2) 0;
  color: var(--ink);
}
.group-header:hover .group-name { color: var(--accent); }
.caret { color: var(--ink-3); font-size: var(--fs-meta); width: 12px; }
.group-name { font-size: var(--fs-lead); font-weight: 600; }
.group-count { margin-left: auto; font-size: var(--fs-meta); color: var(--ink-3); font-variant-numeric: tabular-nums; }

/* 多列自适应栅格（auto-fill minmax）+ comfort/compact 密度 */
.pkg-grid { display: grid; gap: 0 var(--sp-4); padding-bottom: var(--sp-2); }
.pkg-grid.comfort { grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); }
.pkg-grid.compact { grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); }

/* 条目＝编辑式行：mono 名左 / tabular 版本右 / hairline 走行（非方卡） */
.pkg-item {
  display: flex; align-items: baseline; justify-content: space-between;
  gap: var(--sp-2); border-bottom: 1px solid var(--hairline); min-width: 0;
}
.pkg-grid.comfort .pkg-item { padding: var(--sp-2) 0; }
.pkg-grid.compact .pkg-item { padding: var(--sp-1) 0; }
.pkg-name {
  font-size: var(--fs-body); font-weight: 500; color: var(--ink);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0;
}
.pkg-version {
  font-size: var(--fs-body); color: var(--ink-2);
  font-variant-numeric: tabular-nums; flex-shrink: 0;
}
.pkg-name .hit { background: var(--accent-soft); color: var(--accent); font-weight: 700; }

.empty-inline { padding: var(--sp-4); text-align: center; color: var(--ink-3); font-size: var(--fs-body); }

.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }

.btn {
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink);
  padding: 6px 12px;
  border-radius: var(--radius-ctl);
  cursor: pointer;
  font-size: var(--fs-body);
  font-weight: 500;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}

.btn:hover:not(:disabled) {
  border-color: var(--ink-3);
  background: var(--surface-2);
}

.btn:active:not(:disabled) {
  background: var(--surface-2);
}

.btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.btn-secondary {
  background: var(--surface);
}

/* 次操作降档：透明底+hairline，hover 走 accent 语法（与 .btn-secondary 基语法一致，仅默认更静） */
.btn-quiet { background: transparent; border-color: var(--hairline); }
.btn-quiet:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }

.btn-toggle { padding: 3px 8px; }
.btn-toggle.active { border-color: var(--accent); color: var(--accent); background: var(--accent-soft); }
</style>
