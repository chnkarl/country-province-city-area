# country-province-city-area

中国行政区划省、市、县三级数据集（JSON），以及一套可随时重新生成该数据集的抓取工具（ZCode skill）。

数据来源于民政部"行政区划代码发布平台"：https://dmfw.mca.gov.cn/XzqhVersionPublish.html

## 数据文件

[`china_admin_divisions_2025.json`](china_admin_divisions_2025.json) —— 抓取自平台当前发布版本 `Xzqh20251231`（2025 年 12 月 31 日版），抓取日期 2026-12-23。

| 层级 | 数量 |
|---|---|
| 省级 | 34（含港澳台） |
| 地级 | 333 |
| 县级 | 2845 |
| 合计 | 3212 |

### JSON 结构

顶层为元信息 + `data` 三级嵌套数组，代码统一为 6 位标准区划码：

```json
{
  "source": "https://dmfw.mca.gov.cn/XzqhVersionPublish.html",
  "sourceVersion": "Xzqh20251231",
  "capturedAt": "2026-12-23",
  "counts": { "provinceLevel": 34, "cityLevel": 333, "countyLevel": 2845, "total": 3212 },
  "data": [
    {
      "code": "130000", "name": "河北省", "level": 1, "type": "省",
      "children": [
        {
          "code": "130100", "name": "石家庄市", "level": 2, "type": "地级市",
          "children": [ { "code": "130102", "name": "长安区", "level": 3, "type": "市辖区", "children": [] } ]
        }
      ]
    }
  ]
}
```

### 字段说明

| 字段 | 说明 |
|---|---|
| `code` | 6 位标准行政区划代码；台湾省在源平台标注"资料暂缺"，故为 `null` |
| `name` | 规范名称，与源平台一致 |
| `level` | 层级：1 省级、2 地级、3 县级（直辖市的区在源平台即记为 level 3） |
| `type` | 行政区类型（直辖市/省/自治区/特别行政区/地级市/市辖区等，源数据缺失时无此字段） |
| `children` | 下级行政区数组，无下级时为 `[]` |

### 数据口径（与源平台一致）

- **直辖市**（北京/天津/上海/重庆）无地级层，区县直接挂在省级下；
- **不设县级行政区的市**（东莞市、中山市、儋州市、嘉峪关市）无第三级子节点；
- **省直辖县级**（河南济源，湖北仙桃/潜江/天门/神农架，海南 15 个县市，新疆兵团 12 市）直接挂在省级下；
- **香港、澳门**特别行政区无下级数据；**台湾省**代码在源平台标注"资料暂缺"。

### 数据质量

数据经两条独立途径交叉验证：树形接口（`xzqh/getList`，整树一次获取）与逐级接口（`xzqh/getCodeList`，按页面真实交互逐省逐市抓取）结果完全一致；另校验了代码唯一性（3211 个非空码全部唯一、均为 6 位数字）、父子代码前缀包含关系，并抽查了特殊条目（济源市、兵团新设市等）。

## 重新生成数据

平台发布新版本后，运行打包脚本即可重新抓取（纯 Python 标准库，无需安装依赖；版本表名自动从页面提取）：

```bash
python skills/china-admin-divisions/scripts/fetch_xzqh.py --out 行政区划.json

# 常用选项
#   --tree-only   跳过逐级交叉校验，仅 1 次请求（快速）
#   --flat        额外输出扁平结构（每条含 parentCode）
```

### 常见变体

- **扁平结构**：`[{code, name, level, parentCode, type?}, ...]`，省级 `parentCode` 为 `null`；
- **12 位统计用码**：6 位标准码右补 6 个 `0`（如 `110101` → `110101000000`）；
- **乡镇/街道（第 4 级，全量约 4.2 万条）**：同一接口可继续下钻，但本仓库脚本未覆盖该层级。

## 作为 ZCode Skill 使用

`skills/china-admin-divisions/` 是一个标准的 ZCode skill（含 `SKILL.md` 与抓取脚本）。将其复制到项目的 `.agents/skills/` 或 `~/.agents/skills/` 目录即可；之后在对话中提到"行政区划代码""省市区数据""民政部区划平台"等需求时会自动触发，由模型按 SKILL.md 中的接口知识与校验清单完成抓取。

## 目录结构

```
country-province-city-area/
├── README.md
├── china_admin_divisions_2025.json          # 数据文件（2025 年 12 月 31 日版）
└── skills/
    └── china-admin-divisions/
        ├── SKILL.md                          # skill 说明：触发场景、接口知识、校验清单
        └── scripts/
            └── fetch_xzqh.py                 # 抓取 + 交叉校验 + JSON 生成脚本
```

## 说明

- 区划代码以民政部发布为准，本仓库数据仅供开发参考；正式业务请以民政部最新公告为准。
- 抓取脚本仅请求公开数据页面，请求间隔 0.1 秒，请勿高频调用。
