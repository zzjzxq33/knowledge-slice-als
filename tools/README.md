# 知识图谱爬取工具

参考站点（BUPT 自适应学习中心）把图谱数据放在 SVG 元素的 `__data__` 中，
不是接口返回的 JSON，所以无法直接“导出 JSON”。这里的脚本读取页面内部数据，
生成项目可导入的 JSON。

## 方式一：DevTools Console（推荐，最省事）

1. 在浏览器中登录并打开知识图谱页面，等待图渲染完成；
2. 打开 DevTools → Console；
3. 把 [`scrape_knowledge_graph.js`](./scrape_knowledge_graph.js) 的全部内容粘贴进去并回车；
4. 浏览器会下载 `*knowledge-graph.json`；
5. 在项目里进入「课程 → 导入知识图谱」，选择这个文件。

如果要抓「能力图谱 / 问题图谱」，修改脚本开头的：

```js
const GRAPH_TYPE = 'knowledge'; // 改成 'ability' 或 'question'
```

## 方式二：Chrome DevTools Protocol（自动化）

需要浏览器以远程调试端口启动：

```bash
google-chrome --remote-debugging-port=9222 --remote-allow-origins='*'
# 或 chromium / chromium-browser
```

打开并登录知识图谱页面后执行：

```bash
node tools/scrape-knowledge-graph-cdp.mjs --out knowledge-graph.json
# 指定端口/页面/图谱类型
node tools/scrape-knowledge-graph-cdp.mjs --port 9222 --match icourse.bupt.edu.cn --type knowledge
```

脚本通过 CDP 找到匹配页面，在页面上下文执行提取逻辑并写入 JSON。Node.js 需要 22+（内置 fetch / WebSocket）。

## 输出格式

```json
{
  "version": 1,
  "graph": {
    "type": "knowledge",
    "name": "线性代数与几何",
    "source": "icourse.bupt.edu.cn",
    "source_url": "https://..."
  },
  "nodes": [
    {
      "id": "节点UUID",
      "parent_id": "父节点UUID或null",
      "name": "行列式",
      "type": "chapter",
      "level": 2,
      "description": "",
      "sort_order": 0,
      "metadata": { "hasResource": 0, "masteryValue": -1 }
    }
  ],
  "edges": [
    { "source": "节点UUID", "target": "节点UUID", "relation": "related", "weight": 1 }
  ]
}
```

- 父子层级由 `parent_id` 表达，不重复导出父子连线；`edges` 只保留跨层级关联边。
- 当前《线性代数》知识图谱是纯树结构，导出的 `edges` 通常为空。
- `metadata` 保存站点的资源数、掌握度等字段，后续可用于节点详情/掌握度展示。
- 站点改版后若 `g.nodeGroup` / `line.__data__` 结构变化，需要同步调整脚本中的选择器。

> 仅在你拥有访问与使用权限的课程数据上使用；抓取结果属于站点数据，请勿随意公开分发。
