# T9 证据预核验（机器生成，2026-08-17 18:39）

来源：`answers/T9-frontend-extension.md`

引用共 16 条，问题 0 条。全部通过存在性+行号范围检查。

> 注意：本脚本只验证文件存在与行号在范围内，并给出行内容快照；
> **行内容是否支撑论断，仍需主对话人工判断。**

- ✔ [dsh] `apps\web\src\main.ts` 存在（无行号引用）
- ✔ [dsh] `apps\web\src\main.ts`
  L1: /**
  L2: * Web application entry: thin bootstrap over the shell library. Everything —
  L3: * loader holding, module-table seeding, AppRoot gate, plugin assembly — lives
- ✔ [dsh] `apps\web\package.json` 存在（无行号引用）
- ✔ [dsh] `packages\client\README.md` 存在（无行号引用）
- ✔ [dsh] `packages\client\ui-slots\README.md` 存在（无行号引用）
- ✔ [dsh] `packages\client\modules\README.md` 存在（无行号引用）
- ✔ [dsh] `packages\bundle\web-app\cordis.patch.yml` 存在（无行号引用）
- ✔ [dsh] `packages\bundle\web-app\README.md` 存在（无行号引用）
- ✔ [dsh] `docs\cookbook\adding-a-conversation-node.md` 存在（无行号引用）
- ✔ [old] `core/tools/tool_executor.py`
  L41: def _extract_graph_data(data: Any) -> dict | None:
- ✔ [dsh] `packages\client\ui-tool\README.md` 存在（无行号引用）
- ✔ [dsh] `packages\core\session\src\types.ts`
  L414: * `type`. Absent means required: a reader meeting an unrecognized type
  L415: * without this marker MUST refuse to reconstruct the session instead of
  L416: * silently dropping the event, because an unrecognized required event may
- ✔ [old] `frontend\src\components\SkillSteps.tsx` 存在（无行号引用）
- ✔ [dsh] `packages\core\session\src\types.ts`
  L414: * `type`. Absent means required: a reader meeting an unrecognized type
  L415: * without this marker MUST refuse to reconstruct the session instead of
  L416: * silently dropping the event, because an unrecognized required event may
  L85: readonly origin?: 'subagent'
- ✔ [old] `core\tools\tool_executor.py`
  L41: def _extract_graph_data(data: Any) -> dict | None:
  L42: """从 semantic_retrieval 结果中提取前端可渲染的图结构。"""
  L43: if not isinstance(data, dict):
  L142: graph_data = _extract_graph_data(result)
  L143: if graph_data:
  L144: logger.info(
- ✔ [old] `frontend\src\components\GraphPanel.tsx`
  L2: import cytoscape from 'cytoscape'
  L64: 
  L65: const cy = cytoscape({
  L66: container: containerRef.current,
