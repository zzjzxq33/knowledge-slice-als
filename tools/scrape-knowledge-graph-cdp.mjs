#!/usr/bin/env node
/*
 * 知识图谱爬取脚本（Chrome DevTools Protocol 版）
 *
 * 前置条件：
 *   1. Chrome / Chromium 以远程调试端口启动，例如：
 *      google-chrome --remote-debugging-port=9222 --remote-allow-origins='*'
 *      （需先登录知识图谱站点，并打开图谱页面）
 *   2. Node.js >= 22（使用内置 fetch / WebSocket）
 *
 * 用法：
 *   node tools/scrape-knowledge-graph-cdp.mjs --out knowledge-graph.json
 *   node tools/scrape-knowledge-graph-cdp.mjs --port 9222 --type knowledge --match icourse.bupt.edu.cn
 */
import fs from 'node:fs'

const args = process.argv.slice(2)
const getArg = (name, fallback) => {
  const i = args.indexOf(name)
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback
}

const host = getArg('--host', '127.0.0.1')
const port = getArg('--port', '9222')
const match = getArg('--match', 'icourse.bupt.edu.cn')
const graphType = getArg('--type', 'knowledge')
const outFile = getArg('--out', 'knowledge-graph.json')

function extractGraph(type) {
  const nodeGroups = Array.from(document.querySelectorAll('g.nodeGroup'))
  if (!nodeGroups.length) {
    throw new Error('未找到 g.nodeGroup，请确认页面已加载且在知识图谱页面')
  }
  const order = new Map()
  const rootLayout = nodeGroups.map((g) => g.__data__).find((d) => d && d.depth === 0)
  const walkLayout = (item, index) => {
    if (!item || !item.data || !item.data.id) return
    order.set(String(item.data.id), index)
    ;(item.children || []).forEach((child, i) => walkLayout(child, i))
  }
  if (rootLayout) walkLayout(rootLayout, 0)

  let fallbackOrder = 0
  const nodesMap = new Map()
  nodeGroups.forEach((g) => {
    const data = g.__data__?.data
    if (!data || !data.id || nodesMap.has(String(data.id))) return
    const props = data.properties || {}
    const name = String(props.name || data.name || '').trim()
    if (!name) return
    const level = data.level != null ? Number(data.level) : null
    const nodeType =
      level === 1 ? 'course' : level === 2 ? 'chapter' : level === 3 ? 'section' : 'knowledge_point'
    const id = String(data.id)
    nodesMap.set(id, {
      id,
      parent_id: data.parentId && String(data.parentId) !== '0' ? String(data.parentId) : null,
      name,
      type: nodeType,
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
    })
  })
  if (!nodesMap.size) throw new Error('解析到 0 个节点，站点结构可能已变化')

  const edgesMap = new Map()
  document.querySelectorAll('line').forEach((line) => {
    const d = line.__data__
    const source = d?.source?.data
    const target = d?.target?.data
    if (!source?.id || !target?.id) return
    if (String(target.parentId) === String(source.id)) return
    if (!nodesMap.has(String(source.id)) || !nodesMap.has(String(target.id))) return
    const key = `${source.id}->${target.id}`
    if (!edgesMap.has(key)) {
      edgesMap.set(key, {
        source: String(source.id),
        target: String(target.id),
        relation: 'related',
        weight: 1,
      })
    }
  })

  const nodes = Array.from(nodesMap.values())
  const root = nodes.find((n) => !n.parent_id)
  return {
    version: 1,
    graph: {
      type,
      name: root?.name || document.title || '知识图谱',
      source: location.hostname,
      source_url: location.href,
    },
    nodes,
    edges: Array.from(edgesMap.values()),
  }
}

async function main() {
  let targets
  try {
    const response = await fetch(`http://${host}:${port}/json`, {
      headers: { Accept: 'application/json' },
    })
    if (!response.ok) {
      throw new Error(
        `DevTools HTTP 接口返回 ${response.status}。该浏览器可能禁用了 /json，` +
          '请改用 tools/scrape_knowledge_graph.js（DevTools Console 版）'
      )
    }
    const text = await response.text()
    try {
      targets = JSON.parse(text)
    } catch {
      throw new Error(
        'DevTools /json 返回非 JSON。请改用 DevTools Console 版脚本，或使用标准 Chrome 远程调试端口。'
      )
    }
  } catch (error) {
    throw new Error(
      `无法连接 Chrome DevTools（${host}:${port}）。请用 --remote-debugging-port=${port} 启动浏览器。\n${error.message}`
    )
  }

  const target = targets.find((t) => t.type === 'page' && t.url.includes(match))
  if (!target) {
    const pages = targets.filter((t) => t.type === 'page').map((t) => t.url)
    throw new Error(`未找到匹配 ${match} 的页面。当前页面：\n${pages.join('\n')}`)
  }

  const ws = new WebSocket(target.webSocketDebuggerUrl)
  await new Promise((resolve, reject) => {
    ws.onopen = resolve
    ws.onerror = () => reject(new Error('DevTools WebSocket 连接失败'))
  })

  let messageId = 0
  const pending = new Map()
  ws.onmessage = (event) => {
    const message = JSON.parse(event.data)
    if (message.id && pending.has(message.id)) {
      const { resolve, reject } = pending.get(message.id)
      pending.delete(message.id)
      if (message.error) reject(new Error(JSON.stringify(message.error)))
      else resolve(message.result)
    }
  }
  const send = (method, params) =>
    new Promise((resolve, reject) => {
      const id = ++messageId
      pending.set(id, { resolve, reject })
      ws.send(JSON.stringify({ id, method, params }))
    })

  try {
    const expression = `(${extractGraph.toString()})(${JSON.stringify(graphType)})`
    const response = await send('Runtime.evaluate', {
      expression,
      returnByValue: true,
      awaitPromise: true,
    })
    if (response.exceptionDetails) {
      const detail = response.exceptionDetails
      throw new Error(detail.exception?.description || detail.text || '页面脚本执行失败')
    }
    const payload = response.result?.value
    if (!payload || !Array.isArray(payload.nodes)) {
      throw new Error('页面返回的数据格式不正确')
    }
    fs.writeFileSync(outFile, JSON.stringify(payload, null, 2), 'utf8')
    console.log(
      `[知识图谱] ${target.url}\n已写入 ${outFile}：${payload.nodes.length} 个节点、${payload.edges.length} 条关联边`
    )
  } finally {
    ws.close()
  }
}

main().catch((error) => {
  console.error('[知识图谱] 抓取失败：', error.message)
  process.exitCode = 1
})
