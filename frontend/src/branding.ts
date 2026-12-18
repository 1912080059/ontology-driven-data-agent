export const APP_NAME = '本体驱动数据智能体'
export const APP_TAGLINE = 'Ontology-Driven Data Agent'
export const APP_LOGO_TEXT = '本体'
export const ONTOLOGY_FALLBACK_LABEL = '本体未加载'
export const INPUT_PLACEHOLDER = '用自然语言提问，例如：查询张三所在企业的销售订单'

/** 基于演示库（yuyi）核验过的供应链问题，作为首屏示例。 */
export const DEMO_QUESTIONS: string[] = [
  '查询企业列表',
  '查询张三所在企业的销售订单',
  '中国移动的每张销售订单分别买了哪些产品、各多少件？',
  '订单 so001 发货后由哪家承运商企业运输？',
  'FusionServer 2288 的 BOM 用到哪些物料？',
  '富士康作为供应商对应哪些采购订单？',
]

export const FALLBACK_EXAMPLES = DEMO_QUESTIONS

export function buildExamples(objectTypes?: string[]): string[] {
  if (!objectTypes || objectTypes.length === 0) return DEMO_QUESTIONS
  return DEMO_QUESTIONS
}