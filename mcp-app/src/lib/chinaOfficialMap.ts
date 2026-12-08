import { geoArea, geoConicConformal, geoMercator, geoPath } from 'd3-geo';
import rawGeo from '@/assets/chinaProvinces.json';

export interface ProvinceGeoMeta {
  gb: string;
  name: string;
  shortName: string;
  center: [number, number];
  labelCoord: [number, number];
  leader?: boolean;
}

export interface RenderedPolygon {
  gb: string;
  name: string;
  shortName: string;
  d: string;
}

export interface RenderedBoundary {
  gb: string;
  d: string;
  dashed: boolean;
  muted: boolean;
}

export interface RenderedLabel {
  gb: string;
  name: string;
  shortName: string;
  x: number;
  y: number;
  leaderFrom?: [number, number];
  leaderTo?: [number, number];
}

export const MAP_VIEWBOX = {
  width: 1000,
  height: 740,
  mainClip: { x: 8, y: 8, width: 984, height: 650 },
  inset: { x: 818, y: 504, width: 162, height: 222 },
} as const;

export const PROVINCE_META: ProvinceGeoMeta[] = [
  { gb: '156110000', name: '北京市', shortName: '北京', center: [116.718, 39.904], labelCoord: [116.4, 40.5] },
  { gb: '156120000', name: '天津市', shortName: '天津', center: [117.194, 39.083], labelCoord: [118.9, 39.2], leader: true },
  { gb: '156130000', name: '河北省', shortName: '河北', center: [114.509, 38.042], labelCoord: [115.5, 38.1] },
  { gb: '156140000', name: '山西省', shortName: '山西', center: [112.544, 37.870], labelCoord: [112.2, 37.5] },
  { gb: '156150000', name: '内蒙古自治区', shortName: '内蒙古', center: [111.743, 40.840], labelCoord: [113.5, 44.0] },
  { gb: '156210000', name: '辽宁省', shortName: '辽宁', center: [123.426, 41.803], labelCoord: [123.0, 41.2] },
  { gb: '156220000', name: '吉林省', shortName: '吉林', center: [125.317, 43.814], labelCoord: [126.1, 43.4] },
  { gb: '156230000', name: '黑龙江省', shortName: '黑龙江', center: [126.529, 45.801], labelCoord: [128.2, 47.7] },
  { gb: '156310000', name: '上海市', shortName: '上海', center: [121.470, 31.233], labelCoord: [124.2, 31.1], leader: true },
  { gb: '156320000', name: '江苏省', shortName: '江苏', center: [118.791, 32.061], labelCoord: [119.3, 33.2] },
  { gb: '156330000', name: '浙江省', shortName: '浙江', center: [120.204, 30.248], labelCoord: [120.5, 29.1] },
  { gb: '156340000', name: '安徽省', shortName: '安徽', center: [117.222, 31.822], labelCoord: [117.0, 31.8] },
  { gb: '156350000', name: '福建省', shortName: '福建', center: [119.292, 26.077], labelCoord: [118.0, 26.1] },
  { gb: '156360000', name: '江西省', shortName: '江西', center: [115.853, 28.686], labelCoord: [115.4, 27.4] },
  { gb: '156370000', name: '山东省', shortName: '山东', center: [116.989, 36.665], labelCoord: [118.0, 36.7] },
  { gb: '156410000', name: '河南省', shortName: '河南', center: [113.619, 34.748], labelCoord: [113.5, 34.2] },
  { gb: '156420000', name: '湖北省', shortName: '湖北', center: [114.300, 30.595], labelCoord: [112.3, 30.9] },
  { gb: '156430000', name: '湖南省', shortName: '湖南', center: [112.933, 28.231], labelCoord: [111.6, 27.4] },
  { gb: '156440000', name: '广东省', shortName: '广东', center: [113.260, 23.131], labelCoord: [113.2, 24.0] },
  { gb: '156450000', name: '广西壮族自治区', shortName: '广西', center: [108.363, 22.819], labelCoord: [108.4, 23.6] },
  { gb: '156460000', name: '海南省', shortName: '海南', center: [110.324, 20.033], labelCoord: [109.7, 19.2] },
  { gb: '156500000', name: '重庆市', shortName: '重庆', center: [106.547, 29.568], labelCoord: [107.5, 29.3] },
  { gb: '156510000', name: '四川省', shortName: '四川', center: [104.064, 30.575], labelCoord: [102.8, 30.4] },
  { gb: '156520000', name: '贵州省', shortName: '贵州', center: [106.627, 26.651], labelCoord: [106.5, 26.8] },
  { gb: '156530000', name: '云南省', shortName: '云南', center: [102.721, 25.041], labelCoord: [101.7, 24.7] },
  { gb: '156540000', name: '西藏自治区', shortName: '西藏', center: [91.113, 29.647], labelCoord: [88.6, 31.5] },
  { gb: '156610000', name: '陕西省', shortName: '陕西', center: [108.939, 34.266], labelCoord: [108.8, 35.7] },
  { gb: '156620000', name: '甘肃省', shortName: '甘肃', center: [103.832, 36.062], labelCoord: [103.1, 37.3] },
  { gb: '156630000', name: '青海省', shortName: '青海', center: [101.776, 36.617], labelCoord: [96.0, 35.3] },
  { gb: '156640000', name: '宁夏回族自治区', shortName: '宁夏', center: [106.228, 38.486], labelCoord: [106.0, 37.7] },
  { gb: '156650000', name: '新疆维吾尔自治区', shortName: '新疆', center: [87.614, 43.825], labelCoord: [84.6, 42.5] },
  { gb: '156710000', name: '台湾省', shortName: '台湾', center: [121.564, 25.038], labelCoord: [123.3, 23.8], leader: true },
  { gb: '156810000', name: '香港特别行政区', shortName: '香港', center: [114.167, 22.272], labelCoord: [116.5, 21.5], leader: true },
  { gb: '156820000', name: '澳门特别行政区', shortName: '澳门', center: [113.538, 22.190], labelCoord: [113.2, 20.5], leader: true },
];

export const CODE_TO_GB: Record<string, string> = {
  beijing: '156110000',
  tianjin: '156120000',
  hebei: '156130000',
  shanxi: '156140000',
  neimenggu: '156150000',
  liaoning: '156210000',
  jilin: '156220000',
  heilongjiang: '156230000',
  shanghai: '156310000',
  jiangsu: '156320000',
  zhejiang: '156330000',
  anhui: '156340000',
  fujian: '156350000',
  jiangxi: '156360000',
  shandong: '156370000',
  henan: '156410000',
  hubei: '156420000',
  hunan: '156430000',
  guangdong: '156440000',
  guangxi: '156450000',
  hainan: '156460000',
  chongqing: '156500000',
  sichuan: '156510000',
  guizhou: '156520000',
  yunnan: '156530000',
  xizang: '156540000',
  shaanxi: '156610000',
  gansu: '156620000',
  qinghai: '156630000',
  ningxia: '156640000',
  xinjiang: '156650000',
  taiwan: '156710000',
  hongkong: '156810000',
  macau: '156820000',
};

const metaByGb = new Map<string, ProvinceGeoMeta>(PROVINCE_META.map((m) => [m.gb, m]));

export interface PrecomputedChinaMap {
  mainPolygons: RenderedPolygon[];
  mainBoundaries: RenderedBoundary[];
  insetPolygons: RenderedPolygon[];
  insetBoundaries: RenderedBoundary[];
  labels: RenderedLabel[];
  shenzhen: {
    point: [number, number];
    label: [number, number];
  };
}

let cachedMap: PrecomputedChinaMap | null = null;

function cloneAndFixWinding(geo: any): any {
  const cloned = JSON.parse(JSON.stringify(geo));
  for (const f of cloned.features || []) {
    if (f?.geometry?.type === 'MultiPolygon') {
      for (const poly of f.geometry.coordinates) {
        if (geoArea({ type: 'Polygon', coordinates: poly } as any) > 2 * Math.PI) {
          for (const ring of poly) {
            ring.reverse();
          }
        }
      }
    }
  }
  return cloned;
}

export function getPrecomputedChinaMap(): PrecomputedChinaMap {
  if (cachedMap) return cachedMap;

  const fixedGeo = cloneAndFixWinding(rawGeo);
  const features: any[] = fixedGeo.features || [];
  const polygons = features.filter((f) => Number(String(f.properties?.gb || '').slice(3, 5)) < 90);
  const boundaries = features.filter((f) => Number(String(f.properties?.gb || '').slice(3, 5)) >= 90);

  // Fit main Lambert Conformal Conic projection to continental China + Hainan (lat >= 18)
  const northPoints: [number, number][] = [];
  for (const f of polygons) {
    for (const poly of f.geometry.coordinates) {
      for (const ring of poly) {
        for (const pt of ring) {
          if (pt[1] >= 18) northPoints.push([pt[0], pt[1]]);
        }
      }
    }
  }

  const mainProj = geoConicConformal()
    .parallels([25, 47])
    .rotate([-105, 0])
    .center([0, 36])
    .fitExtent(
      [
        [22, 16],
        [954, 636],
      ],
      { type: 'MultiPoint', coordinates: northPoints } as any,
    );
  const mainPath = geoPath(mainProj).digits(3);

  // Mercator inset for the southern part of the map
  const insetProj = geoMercator()
    .center([115, 14])
    .fitExtent(
      [
        [7, 5],
        [MAP_VIEWBOX.inset.width - 7, MAP_VIEWBOX.inset.height - 6],
      ],
      {
        type: 'MultiPoint',
        coordinates: [
          [105, 2],
          [125, 26],
        ],
      } as any,
    );
  const insetPath = geoPath(insetProj).digits(3);

  const mainPolygons: RenderedPolygon[] = polygons.map((f) => {
    const gb = String(f.properties?.gb || '');
    const meta = metaByGb.get(gb);
    return {
      gb,
      name: meta?.name || String(f.properties?.name || ''),
      shortName: meta?.shortName || String(f.properties?.name || ''),
      d: mainPath(f) || '',
    };
  });

  const insetPolygons: RenderedPolygon[] = polygons.map((f) => {
    const gb = String(f.properties?.gb || '');
    const meta = metaByGb.get(gb);
    return {
      gb,
      name: meta?.name || String(f.properties?.name || ''),
      shortName: meta?.shortName || String(f.properties?.name || ''),
      d: insetPath(f) || '',
    };
  });

  const makeBoundary = (f: any, pathGen: ReturnType<typeof geoPath>): RenderedBoundary => {
    const gb = String(f.properties?.gb || '');
    return {
      gb,
      d: pathGen(f) || '',
      dashed: gb === '156970000' || gb === '156980000',
      muted: gb === '156970000',
    };
  };

  const mainBoundaries = boundaries.map((f) => makeBoundary(f, mainPath));
  const insetBoundaries = boundaries.map((f) => makeBoundary(f, insetPath));

  const labels: RenderedLabel[] = [];
  for (const m of PROVINCE_META) {
    const pos = mainProj(m.labelCoord);
    const actual = mainProj(m.center);
    if (!pos) continue;
    const item: RenderedLabel = {
      gb: m.gb,
      name: m.name,
      shortName: m.shortName,
      x: Number(pos[0].toFixed(1)),
      y: Number(pos[1].toFixed(1)),
    };
    if (m.leader && actual) {
      item.leaderFrom = [Number(actual[0].toFixed(1)), Number(actual[1].toFixed(1))];
      // End leader slightly short of the label center for crisp readability
      const dx = pos[0] - actual[0];
      const dy = pos[1] - actual[1];
      const dist = Math.hypot(dx, dy) || 1;
      const trim = Math.min(14, dist * 0.35);
      item.leaderTo = [
        Number((pos[0] - (dx / dist) * trim).toFixed(1)),
        Number((pos[1] - (dy / dist) * trim).toFixed(1)),
      ];
    }
    labels.push(item);
  }

  const szPoint = mainProj([114.06, 22.54]) || [685, 595];
  const szLabel = mainProj([117.1, 23.0]) || [szPoint[0] + 42, szPoint[1] - 8];

  cachedMap = {
    mainPolygons,
    mainBoundaries,
    insetPolygons,
    insetBoundaries,
    labels,
    shenzhen: {
      point: [Number(szPoint[0].toFixed(1)), Number(szPoint[1].toFixed(1))],
      label: [Number(szLabel[0].toFixed(1)), Number(szLabel[1].toFixed(1))],
    },
  };
  return cachedMap;
}
