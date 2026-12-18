/** Trace、消息性能详情与执行步骤共用的耗时显示规则。 */
export function formatDuration(ms: number | undefined): string {
  const value = ms ?? 0
  return value >= 1000 ? `${(value / 1000).toFixed(1)}s` : `${value}ms`
}