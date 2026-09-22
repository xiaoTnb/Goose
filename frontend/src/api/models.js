// 模型配置接口 — M9。admin 专属：切换生成/判官节点的千问模型，运行期生效。
import { get, put, post } from './rest.js'

// 可选模型白名单（千问系列），返回 { options: [...] }
export const fetchModelOptions = () => get('/api/admin/settings/models-options')

// 读某域各节点生效模型 + 来源，返回 { domain, nodes: [{node, model_name, temperature, source}] }
export const fetchModels = (domain) => get(`/api/admin/settings/models/${domain}`)

// 批量保存（先做连通性测试，失败不落库）。settings: [{domain, node, model_name, temperature}]
export const saveModels = (domain, settings) =>
  put('/api/admin/settings/models', { domain, settings })

// 单测模型连通性（不写库），返回 { ok }
export const testModel = (modelName) => post('/api/admin/settings/models/test', { model_name: modelName })
