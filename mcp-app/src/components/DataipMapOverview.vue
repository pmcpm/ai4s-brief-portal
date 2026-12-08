<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue';
import { interpolateLab } from 'd3-interpolate';
import { select } from 'd3-selection';
import { zoom, zoomIdentity, type ZoomBehavior } from 'd3-zoom';
import type { DataipOverviewPayload, ProvinceOverview } from '@/lib/types';
import { hostState } from '@/lib/mcpBridge';
import {
  CODE_TO_GB,
  MAP_VIEWBOX,
  getPrecomputedChinaMap,
} from '@/lib/chinaOfficialMap';

const props = defineProps<{
  overview: DataipOverviewPayload;
  compact?: boolean;
}>();

const emit = defineEmits<{
  (e: 'drill-province', code: string): void;
}>();

const scaleMode = ref<'power' | 'log'>('power');
const sortBy = ref<'record_count' | 'earliest_publish_date'>('record_count');

const mapGeo = getPrecomputedChinaMap();
const leaderLabels = mapGeo.labels.filter((label) => label.leaderFrom && label.leaderTo);
const mapId = useId();
const hatchId = `${mapId}-hatch`;
const mainClipId = `${mapId}-main-clip`;
const insetClipId = `${mapId}-inset-clip`;
const svgRef = ref<SVGSVGElement | null>(null);
const stageRef = ref<HTMLDivElement | null>(null);

const zoomLayer = ref<SVGGElement | null>(null);
const tooltipRef = ref<HTMLDivElement | null>(null);
const zoomK = ref(1);
let zoomBehavior: ZoomBehavior<SVGSVGElement, unknown> | null = null;
let zoomFrame = 0;
let tooltipFrame = 0;
let zooming = false;
let pointer: { x: number; y: number } | null = null;

const hoveredKey = ref<string | null>(null);
const tooltip = ref<{
  title: string;
  count: number | null;
  share: string;
  span: string;
  note: string;
} | null>(null);

const provinces = computed(() => props.overview?.provinces || []);
const totalRecords = computed(() => Math.max(1, props.overview?.total_records || 0));

const zjCount = computed(() => provinces.value.find((p) => p.code === 'zhejiang')?.record_count || 0);
const zjShare = computed(() => ((zjCount.value / totalRecords.value) * 100).toFixed(1));

const earliestRow = computed(() =>
  [...provinces.value].sort((a, b) =>
    (a.earliest_publish_date || '9999').localeCompare(b.earliest_publish_date || '9999'),
  )[0],
);

const latestDate = computed(
  () => [...provinces.value].map((p) => p.latest_publish_date || '').sort().reverse()[0] || '-',
);

const sortedProvinces = computed<ProvinceOverview[]>(() => {
  const list = [...provinces.value];
  if (sortBy.value === 'record_count') {
    return list.sort((a, b) => b.record_count - a.record_count);
  }
  return list.sort((a, b) =>
    (a.earliest_publish_date || '9999').localeCompare(b.earliest_publish_date || '9999'),
  );
});

const provinceByGb = computed(() => {
  const byGb = new Map<string, ProvinceOverview>();
  const byName = new Map<string, ProvinceOverview>();
  for (const p of provinces.value) {
    if (p.code === 'shenzhen') continue;
    const gb = CODE_TO_GB[p.code];
    if (gb) byGb.set(gb, p);
    byName.set(p.name, p);
  }
  // Fallback name match for any future provinces added to DB
  for (const poly of mapGeo.mainPolygons) {
    if (!byGb.has(poly.gb)) {
      const m = byName.get(poly.name);
      if (m) byGb.set(poly.gb, m);
    }
  }
  return byGb;
});

const shenzhenRow = computed(() => provinces.value.find((p) => p.code === 'shenzhen') || null);

const maxProvinceCount = computed(() => {
  let max = 1;
  for (const p of provinceByGb.value.values()) {
    if (p.record_count > max) max = p.record_count;
  }
  return max;
});

const isDark = computed(() => hostState.theme === 'dark');

const themeColors = computed(() => {
  if (isDark.value) {
    return {
      canvasBg: '#0b121b',
      low: '#1e4260',
      high: '#6ec0f2',
      unaccessedBg: '#203042',
      unaccessedLine: '#38516b',
      provinceStroke: '#0b121b',
      hoverStroke: '#f8fafc',
      boundary: '#7e9bb6',
      boundaryMuted: '#536f88',
      insetBg: '#0e1724',
      insetBorder: '#354b63',
      labelDefault: '#e2ecf6',
      labelOnDark: '#09131d',
      labelHalo: '#0e1724',
      leader: '#8ba4bc',
      szAccent: '#e2a23b',
      szBg: '#1a2535',
      szBorder: '#e2a23b',
      szText: '#f5cf86',
    };
  }
  return {
    canvasBg: '#ffffff',
    low: '#d0e7f7',
    high: '#195680',
    unaccessedBg: '#e4ebf2',
    unaccessedLine: '#becbd9',
    provinceStroke: '#ffffff',
    hoverStroke: '#14202e',
    boundary: '#4d677d',
    boundaryMuted: '#889eb2',
    insetBg: '#ffffff',
    insetBorder: '#becddc',
    labelDefault: '#1a2c3d',
    labelOnDark: '#ffffff',
    labelHalo: '#ffffff',
    leader: '#647b8e',
    szAccent: '#c27803',
    szBg: '#fffaf0',
    szBorder: '#d99326',
    szText: '#925700',
  };
});

function colorIntensity(value: number): number {
  const max = maxProvinceCount.value;
  if (value <= 0 || max <= 0) return 0;
  if (scaleMode.value === 'log') {
    const num = Math.log10(Math.max(1, value));
    const den = Math.log10(Math.max(10, max));
    return Math.min(1, Math.max(0.08, num / den));
  }
  // Perceptual power-law curve (inspired by thematic cartography): preserves
  // Zhejiang's leading contrast while keeping mid-tier provinces cleanly readable
  return Math.min(1, 0.08 + 0.92 * Math.pow(value / max, 0.45));
}

const mapFills = computed(() => {
  const interpolate = interpolateLab(themeColors.value.low, themeColors.value.high);
  return new Map(Array.from(provinceByGb.value, ([gb, row]) => {
    const intensity = colorIntensity(row.record_count);
    return [gb, { fill: interpolate(intensity), highContrast: intensity >= 0.56 }];
  }));
});

const legendGradient = computed(() => {
  const interp = interpolateLab(themeColors.value.low, themeColors.value.high);
  const stops: string[] = [];
  for (let i = 0; i <= 20; i++) {
    const pct = i / 20;
    const t = scaleMode.value === 'log' ? 0.08 + 0.92 * pct : 0.08 + 0.92 * Math.pow(pct, 0.45);
    stops.push(`${interp(t)} ${i * 5}%`);
  }
  return `linear-gradient(to right, ${stops.join(', ')})`;
});

// Dynamic inverse-scale metrics so strokes & typography stay crisp during zoom
const strokeScale = computed(() => 1 / Math.sqrt(zoomK.value));
const labelFontSize = computed(() => Number((12.8 / Math.pow(zoomK.value, 0.72)).toFixed(2)));
const szRadius = computed(() => Number((5.2 / Math.pow(zoomK.value, 0.65)).toFixed(2)));

onMounted(() => {
  if (!svgRef.value) return;
  const behavior = zoom<SVGSVGElement, unknown>()
    .scaleExtent([1, 8])
    .translateExtent([
      [-120, -80],
      [MAP_VIEWBOX.width + 120, MAP_VIEWBOX.height + 80],
    ])
    .on('start', () => {
      zooming = true;
      onLeaveHover();
    })
    .on('zoom', ({ transform }) => {
      window.cancelAnimationFrame(zoomFrame);
      zoomFrame = window.requestAnimationFrame(() => {
        zoomLayer.value?.setAttribute('transform', transform.toString());
        zoomK.value = transform.k;
      });
    })
    .on('end', () => {
      zooming = false;
    });
  zoomBehavior = behavior;
  select(svgRef.value).call(behavior);
});

onBeforeUnmount(() => {
  window.cancelAnimationFrame(zoomFrame);
  window.cancelAnimationFrame(tooltipFrame);
  if (svgRef.value) {
    select(svgRef.value).on('.zoom', null);
  }
});

function zoomIn(): void {
  if (!svgRef.value || !zoomBehavior) return;
  zoomBehavior.scaleBy(select(svgRef.value), 1.45);
}

function zoomOut(): void {
  if (!svgRef.value || !zoomBehavior) return;
  zoomBehavior.scaleBy(select(svgRef.value), 1 / 1.45);
}

function resetZoom(): void {
  if (!svgRef.value || !zoomBehavior) return;
  zoomBehavior.transform(select(svgRef.value), zoomIdentity);
}

function positionTooltip(): void {
  tooltipFrame = 0;
  const tip = tooltipRef.value;
  const stage = stageRef.value;
  if (!tip || !stage || !pointer || !tooltip.value) return;

  const rect = stage.getBoundingClientRect();
  const x = pointer.x - rect.left;
  const y = pointer.y - rect.top;
  const width = tip.offsetWidth;
  const height = tip.offsetHeight;
  const left = x + 14 + width <= stage.clientWidth ? x + 14 : x - width - 12;
  const top = y + 12 + height <= stage.clientHeight ? y + 12 : y - height - 10;
  tip.style.transform = `translate3d(${Math.max(8, left)}px, ${Math.max(8, top)}px, 0)`;
  tip.style.visibility = 'visible';
}

function onMapPointerMove(event: PointerEvent): void {
  if (zooming || event.buttons || event.pointerType === 'touch') return;
  const feature = (event.target as Element).closest<SVGElement>('[data-map-key]');
  const key = feature?.dataset.mapKey;
  if (!key) {
    if (tooltip.value) onLeaveHover();
    return;
  }

  pointer = { x: event.clientX, y: event.clientY };
  if (hoveredKey.value !== key || !tooltip.value) {
    hoveredKey.value = key;
    const row = key === 'shenzhen' ? shenzhenRow.value : provinceByGb.value.get(key);
    tooltip.value = {
      title: row?.name || feature.dataset.mapName || '',
      count: row?.record_count ?? null,
      share: row ? ((row.record_count / totalRecords.value) * 100).toFixed(1) + '%' : '',
      span: row?.earliest_publish_date ? `${row.earliest_publish_date} ~ ${row.latest_publish_date || '-'}` : '',
      note: key === 'shenzhen' ? '深圳市级平台单列统计' : row?.note || '',
    };
    if (tooltipRef.value) tooltipRef.value.style.visibility = 'hidden';
    void nextTick(() => {
      if (tooltip.value && !tooltipFrame) tooltipFrame = window.requestAnimationFrame(positionTooltip);
    });
  } else if (!tooltipFrame) {
    tooltipFrame = window.requestAnimationFrame(positionTooltip);
  }
}

function onLeaveHover(): void {
  window.cancelAnimationFrame(tooltipFrame);
  tooltipFrame = 0;
  pointer = null;
  hoveredKey.value = null;
  tooltip.value = null;
}

function onClickProvince(gb: string): void {
  const row = provinceByGb.value.get(gb);
  if (row) emit('drill-province', row.code);
}

function onClickShenzhen(): void {
  if (shenzhenRow.value) emit('drill-province', 'shenzhen');
}

function keyForProvinceCode(code: string): string {
  return code === 'shenzhen' ? 'shenzhen' : CODE_TO_GB[code] || '';
}
</script>

<template>
  <div>
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">已接入省市平台</div>
        <div class="kpi-value">{{ overview.total_provinces }}</div>
        <div class="kpi-note">含广东省省级与深圳市市级平台</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">累计数据知识产权</div>
        <div class="kpi-value">{{ overview.total_records.toLocaleString() }}</div>
        <div class="kpi-note">浙江省占比 {{ zjShare }}%（{{ zjCount.toLocaleString() }} 条）</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">最早公开登记</div>
        <div class="kpi-value" style="font-size: 17px">{{ earliestRow?.earliest_publish_date || '-' }}</div>
        <div class="kpi-note">{{ earliestRow?.name || '-' }}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">最新同步覆盖至</div>
        <div class="kpi-value" style="font-size: 17px">{{ latestDate }}</div>
        <div class="kpi-note">安徽已融合发证日期，上海仅近期公示</div>
      </div>
    </div>

    <div class="map-overview-grid">
      <div class="card aligned-card">
        <div class="card-header aligned-header">
          <div class="header-copy">
            <h3 class="card-title">数据知识产权登记空间分布图</h3>
            <p class="card-subtitle">支持滚轮缩放与拖拽，点击下钻明细</p>
          </div>
          <div class="seg-group no-shrink">
            <button class="seg-btn" :class="{ active: scaleMode === 'power' }" @click="scaleMode = 'power'">
              标准色阶
            </button>
            <button class="seg-btn" :class="{ active: scaleMode === 'log' }" @click="scaleMode = 'log'">
              对数色阶
            </button>
          </div>
        </div>

        <div
          ref="stageRef"
          class="map-stage"
          :class="{ compact: !!compact }"
          :style="{ background: themeColors.canvasBg }"
        >
          <!-- Floating zoom controls (anchored top-left, never obstructing inset or legend) -->
          <div class="map-zoom-controls" aria-label="地图缩放控制">
            <button type="button" class="zoom-btn" title="放大" @click="zoomIn">+</button>
            <button type="button" class="zoom-btn" title="缩小" @click="zoomOut">−</button>
            <button type="button" class="zoom-btn zoom-reset" title="复位视图" @click="resetZoom">
              {{ zoomK > 1.04 ? `${zoomK.toFixed(1)}×` : '复位' }}
            </button>
          </div>

          <svg
            ref="svgRef"
            class="china-svg"
            :viewBox="`0 0 ${MAP_VIEWBOX.width} ${MAP_VIEWBOX.height}`"
            preserveAspectRatio="xMidYMid meet"
            role="img"
            @pointermove="onMapPointerMove"
            @pointerleave="onLeaveHover"
            aria-label="数据知识产权登记空间分布图"
          >
            <defs>
              <pattern
                :id="hatchId"
                patternUnits="userSpaceOnUse"
                width="6.5"
                height="6.5"
                patternTransform="rotate(40)"
              >
                <rect width="6.5" height="6.5" :fill="themeColors.unaccessedBg" />
                <line x1="0" y1="0" x2="0" y2="6.5" :stroke="themeColors.unaccessedLine" stroke-width="1.6" />
              </pattern>

              <clipPath :id="mainClipId">
                <rect
                  :x="MAP_VIEWBOX.mainClip.x"
                  :y="MAP_VIEWBOX.mainClip.y"
                  :width="MAP_VIEWBOX.mainClip.width"
                  :height="MAP_VIEWBOX.mainClip.height"
                />
              </clipPath>

              <clipPath :id="insetClipId">
                <rect x="0" y="0" :width="MAP_VIEWBOX.inset.width" :height="MAP_VIEWBOX.inset.height" />
              </clipPath>
            </defs>

            <!-- Zoomable & pannable main map viewport -->
            <g :clip-path="`url(#${mainClipId})`">
              <g ref="zoomLayer">
                <!-- 34 official provincial polygons -->
                <path
                  v-for="poly in mapGeo.mainPolygons"
                  :key="poly.gb"
                  :d="poly.d"
                  :fill="mapFills.get(poly.gb)?.fill || `url(#${hatchId})`"
                  :stroke="hoveredKey === poly.gb ? themeColors.hoverStroke : themeColors.provinceStroke"
                  :stroke-width="(hoveredKey === poly.gb ? 2.2 : 1.05) * strokeScale"
                  stroke-linejoin="round"
                  :class="{ 'is-clickable': provinceByGb.has(poly.gb) }"
                  :data-map-key="poly.gb"
                  :data-map-name="poly.name"
                  @click="onClickProvince(poly.gb)"
                />

                <!-- Official national borders, coastlines & boundary lines -->
                <path
                  v-for="bnd in mapGeo.mainBoundaries"
                  :key="`main-bnd-${bnd.gb}`"
                  :d="bnd.d"
                  fill="none"
                  :stroke="bnd.muted ? themeColors.boundaryMuted : themeColors.boundary"
                  :stroke-width="1.35 * strokeScale"
                  :stroke-dasharray="bnd.dashed ? `${4 * strokeScale} ${3 * strokeScale}` : undefined"
                  stroke-linejoin="round"
                  pointer-events="none"
                />

                <!-- Leader lines for compact coastal/SAR labels -->
                <line
                  v-for="lbl in leaderLabels"
                  :key="`ldr-${lbl.gb}`"
                  :x1="lbl.leaderFrom![0]"
                  :y1="lbl.leaderFrom![1]"
                  :x2="lbl.leaderTo![0]"
                  :y2="lbl.leaderTo![1]"
                  :stroke="themeColors.leader"
                  :stroke-width="0.85 * strokeScale"
                  pointer-events="none"
                />

                <!-- Province short labels -->
                <text
                  v-for="lbl in mapGeo.labels"
                  :key="`lbl-${lbl.gb}`"
                  :x="lbl.x"
                  :y="lbl.y"
                  text-anchor="middle"
                  dominant-baseline="central"
                  :font-size="labelFontSize"
                  :font-weight="provinceByGb.has(lbl.gb) ? 600 : 400"
                  :fill="mapFills.get(lbl.gb)?.highContrast ? themeColors.labelOnDark : themeColors.labelDefault"
                  :stroke="mapFills.get(lbl.gb)?.highContrast ? 'none' : themeColors.labelHalo"
                  :stroke-width="2.4 * strokeScale"
                  stroke-linejoin="round"
                  paint-order="stroke"
                  :opacity="provinceByGb.has(lbl.gb) ? 1 : 0.72"
                  :class="{ 'is-clickable': provinceByGb.has(lbl.gb) }"
                  :data-map-key="lbl.gb"
                  :data-map-name="lbl.name"
                  @click="onClickProvince(lbl.gb)"
                >
                  {{ lbl.shortName }}
                </text>

                <!-- Shenzhen dedicated marker & callout (广东省深圳市) -->
                <g
                  v-if="shenzhenRow"
                  class="is-clickable"
                  data-map-key="shenzhen"
                  @click="onClickShenzhen"
                >
                  <line
                    :x1="mapGeo.shenzhen.point[0]"
                    :y1="mapGeo.shenzhen.point[1]"
                    :x2="mapGeo.shenzhen.label[0] - 18 / Math.pow(zoomK, 0.72)"
                    :y2="mapGeo.shenzhen.label[1]"
                    :stroke="themeColors.szAccent"
                    :stroke-width="1.25 * strokeScale"
                  />
                  <circle
                    :cx="mapGeo.shenzhen.point[0]"
                    :cy="mapGeo.shenzhen.point[1]"
                    :r="hoveredKey === 'shenzhen' ? szRadius * 1.35 : szRadius"
                    :fill="themeColors.szAccent"
                    :stroke="themeColors.provinceStroke"
                    :stroke-width="1.6 * strokeScale"
                  />
                  <text
                    :x="mapGeo.shenzhen.label[0]"
                    :y="mapGeo.shenzhen.label[1]"
                    text-anchor="middle"
                    dominant-baseline="central"
                    :font-size="labelFontSize"
                    font-weight="650"
                    :fill="themeColors.szText"
                    :stroke="themeColors.labelHalo"
                    :stroke-width="3 * strokeScale"
                    stroke-linejoin="round"
                    paint-order="stroke"
                  >
                    深圳市
                  </text>
                </g>
              </g>
            </g>

            <!-- Fixed bottom-right inset -->
            <g :transform="`translate(${MAP_VIEWBOX.inset.x}, ${MAP_VIEWBOX.inset.y})`">
              <rect
                x="0"
                y="0"
                :width="MAP_VIEWBOX.inset.width"
                :height="MAP_VIEWBOX.inset.height"
                rx="2"
                :fill="themeColors.insetBg"
                :stroke="themeColors.insetBorder"
                stroke-width="1"
              />
              <g :clip-path="`url(#${insetClipId})`">
                <path
                  v-for="poly in mapGeo.insetPolygons"
                  :key="`inset-${poly.gb}`"
                  :d="poly.d"
                  :fill="mapFills.get(poly.gb)?.fill || `url(#${hatchId})`"
                  :stroke="hoveredKey === poly.gb ? themeColors.hoverStroke : themeColors.provinceStroke"
                  :stroke-width="hoveredKey === poly.gb ? 1.3 : 0.6"
                  stroke-linejoin="round"
                  :class="{ 'is-clickable': provinceByGb.has(poly.gb) }"
                  :data-map-key="poly.gb"
                  :data-map-name="poly.name"
                  @click="onClickProvince(poly.gb)"
                />
                <path
                  v-for="bnd in mapGeo.insetBoundaries"
                  :key="`inset-bnd-${bnd.gb}`"
                  :d="bnd.d"
                  fill="none"
                  :stroke="bnd.muted ? themeColors.boundaryMuted : themeColors.boundary"
                  stroke-width="0.7"
                  :stroke-dasharray="bnd.dashed ? '3 2.2' : undefined"
                  stroke-linejoin="round"
                  pointer-events="none"
                />
              </g>
            </g>

          </svg>

          <div class="map-legend">
            <div class="legend-scale">
              <strong>{{ scaleMode === 'log' ? '登记总量（对数）' : '登记总量（条）' }}</strong>
              <span class="legend-ramp" :style="{ backgroundImage: legendGradient }" />
              <span class="legend-range"><span>低</span><span>{{ maxProvinceCount.toLocaleString() }}</span></span>
            </div>
            <div class="legend-key">
              <span
                class="legend-hatch"
                :style="{
                  background: `repeating-linear-gradient(130deg, ${themeColors.unaccessedBg} 0 4px, ${themeColors.unaccessedLine} 4px 6px)`,
                }"
              />
              暂未接入
            </div>
            <div v-if="shenzhenRow" class="legend-key">
              <span class="legend-dot" :style="{ backgroundColor: themeColors.szAccent }" />
              深圳市平台
            </div>
          </div>

          <div v-if="tooltip" ref="tooltipRef" class="map-tooltip">
            <div class="map-tip-title">{{ tooltip.title }}</div>
            <template v-if="tooltip.count !== null">
              <div class="map-tip-row">
                登记总量：<strong class="num">{{ tooltip.count.toLocaleString() }}</strong> 条（占比 {{ tooltip.share }}）
              </div>
              <div v-if="tooltip.span" class="map-tip-sub">时间跨度：{{ tooltip.span }}</div>
              <div v-if="tooltip.note" class="map-tip-note">注：{{ tooltip.note }}</div>
              <div class="map-tip-action">点击下钻查看该地记录 →</div>
            </template>
            <div v-else class="map-tip-sub">暂未接入公开平台数据</div>
          </div>
        </div>
      </div>

      <div class="card aligned-card">
        <div class="card-header aligned-header">
          <div class="header-copy">
            <h3 class="card-title">各地区登记量一览</h3>
            <p class="card-subtitle">悬停联动地图，点击行下钻明细</p>
          </div>
          <div class="seg-group no-shrink">
            <button class="seg-btn" :class="{ active: sortBy === 'record_count' }" @click="sortBy = 'record_count'">
              按总量
            </button>
            <button
              class="seg-btn"
              :class="{ active: sortBy === 'earliest_publish_date' }"
              @click="sortBy = 'earliest_publish_date'"
            >
              按首登日
            </button>
          </div>
        </div>
        <div class="table-wrap aligned-table-wrap" :class="{ compact: !!compact }">
          <table class="data-table">
            <thead>
              <tr>
                <th>省市</th>
                <th class="text-right">记录数</th>
                <th class="text-right">占比</th>
                <th>首登 ~ 最新</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="p in sortedProvinces"
                :key="p.code"
                class="clickable"
                :class="{ 'row-linked': hoveredKey && hoveredKey === keyForProvinceCode(p.code) }"
                @mouseenter="hoveredKey = keyForProvinceCode(p.code)"
                @mouseleave="hoveredKey = null"
                @click="emit('drill-province', p.code)"
              >
                <td>
                  <div style="font-weight: 500">{{ p.name }}</div>
                  <span v-if="p.code === 'anhui'" class="badge badge-accent" style="margin-top: 2px">已融合发证日期</span>
                  <span v-else-if="p.code === 'shanghai'" class="badge badge-warn" style="margin-top: 2px">仅近期公示</span>
                </td>
                <td class="text-right num" style="font-weight: 600">{{ p.record_count.toLocaleString() }}</td>
                <td class="text-right num" style="color: var(--fg-secondary)">
                  {{ ((p.record_count / totalRecords) * 100).toFixed(1) }}%
                </td>
                <td class="mono" style="font-size: 11px; color: var(--fg-secondary); white-space: nowrap">
                  {{ p.earliest_publish_date || '-' }}<br />{{ p.latest_publish_date || '-' }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.map-overview-grid {
  --map-panel-height: 484px;
  --map-panel-height-compact: 372px;
  display: grid;
  grid-template-columns: minmax(0, 1.38fr) minmax(300px, 1fr);
  gap: 12px;
  align-items: stretch;
}

@media (max-width: 860px) {
  .map-overview-grid {
    --map-panel-height: 410px;
    grid-template-columns: 1fr;
  }
}

.aligned-card {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.aligned-header {
  display: flex;
  flex-wrap: nowrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  min-height: 40px;
  flex-shrink: 0;
}

.header-copy {
  min-width: 0;
}

.header-copy .card-title,
.header-copy .card-subtitle {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.no-shrink {
  flex-shrink: 0;
  white-space: nowrap;
}

.map-stage {
  position: relative;
  width: 100%;
  height: var(--map-panel-height);
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  overflow: hidden;
  border-radius: 6px;
  border: 1px solid var(--line-primary);
  user-select: none;
}

.map-stage.compact {
  height: var(--map-panel-height-compact);
}

.aligned-table-wrap {
  height: var(--map-panel-height);
  flex: 1 1 auto;
  overflow-y: auto;
}

.aligned-table-wrap.compact {
  height: var(--map-panel-height-compact);
}

.china-svg {
  display: block;
  width: 100%;
  flex: 1;
  min-height: 0;
  cursor: grab;
  touch-action: none;
}

.china-svg:active {
  cursor: grabbing;
}

.china-svg .is-clickable {
  cursor: pointer;
}

.map-zoom-controls {
  position: absolute;
  top: 10px;
  left: 10px;
  z-index: 4;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 2px;
  background: var(--bg-surface);
  border: 1px solid var(--line-primary);
  border-radius: 6px;
  box-shadow: var(--shadow-sm);
}

.zoom-btn {
  border: none;
  background: transparent;
  color: var(--fg-primary);
  font-size: 13px;
  font-weight: 600;
  min-width: 26px;
  height: 24px;
  padding: 0 6px;
  border-radius: 4px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: background 0.14s ease, color 0.14s ease;
}

.zoom-btn:hover {
  background: var(--bg-hover);
  color: var(--accent);
}

.zoom-reset {
  font-size: 11px;
  font-weight: 500;
  padding: 0 8px;
  color: var(--fg-secondary);
  border-left: 1px solid var(--line-primary);
  border-radius: 0 4px 4px 0;
}

.map-legend {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 16px;
  padding: 9px 12px;
  border-top: 1px solid var(--line-primary);
  color: var(--fg-secondary);
  font-size: 13px;
  line-height: 1.35;
}

.legend-scale {
  display: grid;
  gap: 4px;
  width: clamp(130px, 36%, 220px);
}

.legend-ramp {
  height: 13px;
  border-radius: 3px;
}

.legend-range,
.legend-key {
  display: flex;
  align-items: center;
  gap: 6px;
}

.legend-range {
  justify-content: space-between;
  font-size: 12px;
}

.legend-key {
  white-space: nowrap;
}

.legend-hatch {
  width: 22px;
  height: 14px;
  border: 1px solid var(--line-strong);
  border-radius: 3px;
}

.legend-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
}

.map-tooltip {
  position: absolute;
  top: 0;
  left: 0;
  visibility: hidden;
  will-change: transform;
  z-index: 10;
  pointer-events: none;
  width: max-content;
  max-width: min(240px, calc(100% - 16px));
  padding: 8px 11px;
  border-radius: 6px;
  background: #fff;
  border: 1px solid #c6d7e4;
  box-shadow: var(--shadow-md);
  font-size: 12px;
  line-height: 1.55;
  color: #183247;
}

.map-tip-title {
  font-weight: 650;
  margin-bottom: 2px;
}

.map-tip-row {
  color: #183247;
}

.map-tip-sub {
  font-size: 11px;
  color: #4d6475;
}

.map-tip-note {
  font-size: 11px;
  color: #8a5100;
  margin-top: 2px;
}

.map-tip-action {
  font-size: 11px;
  color: #236e9f;
  margin-top: 3px;
}

tr.row-linked td {
  background: var(--accent-soft);
}
</style>
