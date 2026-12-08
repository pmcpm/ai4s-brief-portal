import * as echarts from 'echarts/core';
import {
  BarChart,
  HeatmapChart,
  LineChart,
  PieChart,
  ScatterChart,
} from 'echarts/charts';
import {
  GridComponent,
  LegendComponent,
  TooltipComponent,
  VisualMapComponent,
} from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';

echarts.use([
  BarChart,
  LineChart,
  ScatterChart,
  HeatmapChart,
  PieChart,
  TooltipComponent,
  GridComponent,
  LegendComponent,
  VisualMapComponent,
  CanvasRenderer,
]);

export { echarts };

export function getChartPalette(theme: 'light' | 'dark') {
  const isDark = theme === 'dark';
  return {
    isDark,
    colors: isDark
      ? ['#5ba4d4', '#4ab5a8', '#e2a23b', '#9b87f5', '#e07a5f', '#8fa3b8', '#60a5fa', '#34d399', '#ee8bb4', '#d2d954', '#75cced', '#c08cda', '#ffa692', '#a9bb84', '#b3bcec']
      : ['#236e9f', '#2a8c82', '#bb690f', '#6d5bd0', '#b85035', '#52667a', '#3b82f6', '#059669', '#a94370', '#797715', '#167a96', '#6e3a85', '#b75f57', '#586b26', '#425bbb'],
    textPrimary: isDark ? '#e6edf5' : '#183247',
    textSecondary: isDark ? '#a8b7c9' : '#4d6475',
    textMuted: isDark ? '#92a5ba' : '#536e80',
    splitLine: isDark ? 'rgba(148, 163, 184, 0.14)' : 'rgba(100, 116, 139, 0.14)',
    axisLine: isDark ? '#304156' : '#cbd5e1',
    tooltipBg: isDark ? '#16202d' : '#ffffff',
    tooltipBorder: isDark ? '#33465e' : '#cadde9',
    mapEmpty: isDark ? '#1a2534' : '#eef2f6',
    mapBorder: isDark ? '#33465d' : '#c6d3e1',
    mapHover: isDark ? '#2d4c6b' : '#d9eaf6',
    mapGradient: isDark
      ? ['#1d354c', '#255275', '#3272a1', '#4d93c4', '#7cc0eb']
      : ['#e4f0f8', '#b7d7ec', '#7cb3d8', '#3c85b6', '#1c5982'],
  };
}
