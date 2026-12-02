/*
 * 知识图谱爬取脚本（DevTools Console 版）
 *
 * 用法：
 *   1. 在浏览器中打开知识图谱页面，等待图渲染完成；
 *   2. 打开 DevTools -> Console，把本文件全部内容粘贴进去并回车；
 *   3. 浏览器会下载 knowledge-graph-*.json，可在本项目的「课程 -> 导入知识图谱」中使用。
 *
 * 说明：
 *   - 脚本读取当前页 SVG 节点/连线上的 __data__（站点前端内部数据），不依赖“导出 JPEG”。
 *   - 只抓取当前显示的图谱 Tab。抓取「能力图谱 / 问题图谱」时，把下方 GRAPH_TYPE 改成
 *     'ability' 或 'question' 后重新运行。
 *   - 父子层级通过 parent_id 表达；跨层级连线导出为 relation: "related"。
 *     当前线性代数知识图谱是纯树结构，所以 edges 通常为空。
 */
(() => {
  const GRAPH_TYPE = 'knowledge'; // knowledge | ability | question

  const nodeGroups = Array.from(document.querySelectorAll('g.nodeGroup'));
  if (!nodeGroups.length) {
    console.error('[知识图谱] 未找到 g.nodeGroup 节点，请确认页面加载完成且当前在知识图谱页面。');
    return null;
  }

  // 布局树中记录了兄弟节点顺序，用它生成 sort_order
  const order = new Map();
  const rootLayout = nodeGroups.map((g) => g.__data__).find((d) => d && d.depth === 0);
  const walkLayout = (item, index) => {
    if (!item || !item.data || !item.data.id) return;
    order.set(String(item.data.id), index);
    (item.children || []).forEach((child, i) => walkLayout(child, i));
  };
  if (rootLayout) walkLayout(rootLayout, 0);

  let fallbackOrder = 0;
  const nodesMap = new Map();
  nodeGroups.forEach((g) => {
    const data = g.__data__?.data;
    if (!data || !data.id || nodesMap.has(String(data.id))) return;
    const props = data.properties || {};
    const name = String(props.name || data.name || '').trim();
    if (!name) return;
    const level = data.level != null ? Number(data.level) : null;
    const type =
      level === 1 ? 'course' : level === 2 ? 'chapter' : level === 3 ? 'section' : 'knowledge_point';
    const id = String(data.id);
    nodesMap.set(id, {
      id,
      parent_id:
        data.parentId && String(data.parentId) !== '0' ? String(data.parentId) : null,
      name,
      type,
      level,
      description: props.remark || '',
      sort_order: order.has(id) ? order.get(id) : fallbackOrder++,
      metadata: {
        hasResource: props.hasResource ?? null,
        masteryValue: props.masteryValue ?? null,
        cj: props.cj ?? null,
        label: data.label ?? null,
        source_type: data.type ?? null,
        mastery: data.mastery ?? null,
      },
    });
  });

  if (!nodesMap.size) {
    console.error('[知识图谱] 解析到 0 个节点，站点结构可能已变化。');
    return null;
  }

  // 父子层级已经由 parent_id 表达，这里只保留跨层级/关联边
  const edgesMap = new Map();
  document.querySelectorAll('line').forEach((line) => {
    const d = line.__data__;
    const source = d?.source?.data;
    const target = d?.target?.data;
    if (!source?.id || !target?.id) return;
    if (String(target.parentId) === String(source.id)) return;
    if (!nodesMap.has(String(source.id)) || !nodesMap.has(String(target.id))) return;
    const key = `${source.id}->${target.id}`;
    if (!edgesMap.has(key)) {
      edgesMap.set(key, {
        source: String(source.id),
        target: String(target.id),
        relation: 'related',
        weight: 1,
      });
    }
  });

  const nodes = Array.from(nodesMap.values());
  const root = nodes.find((n) => !n.parent_id);
  const payload = {
    version: 1,
    graph: {
      type: GRAPH_TYPE,
      name: root?.name || document.title || '知识图谱',
      source: location.hostname,
      source_url: location.href,
    },
    nodes,
    edges: Array.from(edgesMap.values()),
  };

  window.__LAST_SCRAPED_GRAPH__ = payload;

  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  const safeName = (payload.graph.name || 'knowledge-graph')
    .replace(/[\\/:*?"<>|\s]+/g, '_')
    .slice(0, 60);
  anchor.href = url;
  anchor.download = `${safeName}-${GRAPH_TYPE}-graph.json`;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);

  console.log(
    `[知识图谱] 已导出 ${nodes.length} 个节点、${payload.edges.length} 条关联边 -> ${anchor.download}`
  );
  return payload;
})();
