# 03 手写训练数据（2 个文件，不可再生，须逐字写出）

把下方 2 个代码块分别**原样完整**写入对应路径（UTF-8 编码，每行一条 JSON，行尾 LF）。
这两份是人工手写的高质量样本（口语/隐式/条件问法 + 拒识 + 角色易混），**无法由脚本重新生成**，重构时严禁增删改任何一行。

## 文件 1/2：`finetune/data/raw_samples.jsonl`（148 行）

```jsonl
{"question": "查询所有销售订单对应的客户企业名称", "entities": ["企业", "销售订单"], "pair_id": "pair::企业--销售订单", "style": "formal", "source": "claude_direct"}
{"question": "列出每笔销售订单是由哪家企业下单的", "entities": ["企业", "销售订单"], "pair_id": "pair::企业--销售订单", "style": "formal", "source": "claude_direct"}
{"question": "帮我看看这些单子都是哪些公司下的", "entities": ["企业", "销售订单"], "pair_id": "pair::企业--销售订单", "style": "colloquial", "source": "claude_direct"}
{"question": "最近的订单都是谁家买的啊", "entities": ["企业", "销售订单"], "pair_id": "pair::企业--销售订单", "style": "colloquial", "source": "claude_direct"}
{"question": "每个客户各自下了多少销售订单", "entities": ["企业", "销售订单"], "pair_id": "pair::企业--销售订单", "style": "synonym", "source": "claude_direct"}
{"question": "统计一下各买家的订单数量", "entities": ["企业", "销售订单"], "pair_id": "pair::企业--销售订单", "style": "synonym", "source": "claude_direct"}
{"question": "都有谁在我们这里下过单", "entities": ["企业", "销售订单"], "pair_id": "pair::企业--销售订单", "style": "implicit", "source": "claude_direct"}
{"question": "订单金额超过50万的都是哪些客户企业", "entities": ["企业", "销售订单"], "pair_id": "pair::企业--销售订单", "style": "conditional", "source": "claude_direct"}
{"question": "查一下今年上半年下单的企业都有哪些", "entities": ["企业", "销售订单"], "pair_id": "pair::企业--销售订单", "style": "conditional", "source": "claude_direct"}
{"question": "查询各采购订单对应的供应商企业", "entities": ["企业", "采购订单"], "pair_id": "pair::企业--采购订单", "style": "formal", "source": "claude_direct"}
{"question": "列出所有采购订单及其供货企业名称", "entities": ["企业", "采购订单"], "pair_id": "pair::企业--采购订单", "style": "formal", "source": "claude_direct"}
{"question": "这些采购单都是从哪些公司买的", "entities": ["企业", "采购订单"], "pair_id": "pair::企业--采购订单", "style": "colloquial", "source": "claude_direct"}
{"question": "帮我查下我们都在跟哪些供应商采购", "entities": ["企业", "采购订单"], "pair_id": "pair::企业--采购订单", "style": "synonym", "source": "claude_direct"}
{"question": "每家供货商手上有多少采购单", "entities": ["企业", "采购订单"], "pair_id": "pair::企业--采购订单", "style": "synonym", "source": "claude_direct"}
{"question": "我们都从谁那里进货", "entities": ["企业", "采购订单"], "pair_id": "pair::企业--采购订单", "style": "implicit", "source": "claude_direct"}
{"question": "采购金额排前十的订单分别是哪些企业供货的", "entities": ["企业", "采购订单"], "pair_id": "pair::企业--采购订单", "style": "conditional", "source": "claude_direct"}
{"question": "查询状态为已完成的采购订单对应的供应商", "entities": ["企业", "采购订单"], "pair_id": "pair::企业--采购订单", "style": "conditional", "source": "claude_direct"}
{"question": "本季度新增采购订单涉及哪些供应商企业", "entities": ["企业", "采购订单"], "pair_id": "pair::企业--采购订单", "style": "conditional", "source": "claude_direct"}
{"question": "查询每个产品是由哪家企业经营的", "entities": ["企业", "产品"], "pair_id": "pair::企业--产品", "style": "formal", "source": "claude_direct"}
{"question": "列出各企业经营的产品清单", "entities": ["企业", "产品"], "pair_id": "pair::企业--产品", "style": "formal", "source": "claude_direct"}
{"question": "这些产品都是哪些公司做的", "entities": ["企业", "产品"], "pair_id": "pair::企业--产品", "style": "colloquial", "source": "claude_direct"}
{"question": "帮我看看每家厂商都卖什么货", "entities": ["企业", "产品"], "pair_id": "pair::企业--产品", "style": "synonym", "source": "claude_direct"}
{"question": "各厂家的商品目录给我拉一份", "entities": ["企业", "产品"], "pair_id": "pair::企业--产品", "style": "synonym", "source": "claude_direct"}
{"question": "华为都在经营哪些货品", "entities": ["企业", "产品"], "pair_id": "pair::企业--产品", "style": "implicit", "source": "claude_direct"}
{"question": "经营产品数量最多的前五家企业是哪些", "entities": ["企业", "产品"], "pair_id": "pair::企业--产品", "style": "conditional", "source": "claude_direct"}
{"question": "查询单价高于1000元的产品分别属于哪些企业", "entities": ["企业", "产品"], "pair_id": "pair::企业--产品", "style": "conditional", "source": "claude_direct"}
{"question": "查询各企业的法人代表信息", "entities": ["企业", "法人"], "pair_id": "pair::企业--法人", "style": "formal", "source": "claude_direct"}
{"question": "列出所有企业及其法定代表人姓名", "entities": ["企业", "法人"], "pair_id": "pair::企业--法人", "style": "formal", "source": "claude_direct"}
{"question": "这几家公司的法人都是谁", "entities": ["企业", "法人"], "pair_id": "pair::企业--法人", "style": "colloquial", "source": "claude_direct"}
{"question": "帮我查下每家公司的老板是谁", "entities": ["企业", "法人"], "pair_id": "pair::企业--法人", "style": "synonym", "source": "claude_direct"}
{"question": "谁是这些公司的法定代表", "entities": ["企业", "法人"], "pair_id": "pair::企业--法人", "style": "synonym", "source": "claude_direct"}
{"question": "张伟名下有哪些公司", "entities": ["企业", "法人"], "pair_id": "pair::企业--法人", "style": "implicit", "source": "claude_direct"}
{"question": "注册资本超过1亿的企业法人代表是谁", "entities": ["企业", "法人"], "pair_id": "pair::企业--法人", "style": "conditional", "source": "claude_direct"}
{"question": "同一个法人代表了多家企业的情况有哪些", "entities": ["企业", "法人"], "pair_id": "pair::企业--法人", "style": "conditional", "source": "claude_direct"}
{"question": "查询每笔销售订单包含的订单行明细", "entities": ["销售订单", "销售订单行"], "pair_id": "pair::销售订单--销售订单行", "style": "formal", "source": "claude_direct"}
{"question": "列出销售订单及其对应的所有订单行", "entities": ["销售订单", "销售订单行"], "pair_id": "pair::销售订单--销售订单行", "style": "formal", "source": "claude_direct"}
{"question": "这张单子里面都有哪几行明细", "entities": ["销售订单", "销售订单行"], "pair_id": "pair::销售订单--销售订单行", "style": "colloquial", "source": "claude_direct"}
{"question": "每个销售单拆开看都有哪些条目", "entities": ["销售订单", "销售订单行"], "pair_id": "pair::销售订单--销售订单行", "style": "synonym", "source": "claude_direct"}
{"question": "订单的行项目明细帮我列一下", "entities": ["销售订单", "销售订单行"], "pair_id": "pair::销售订单--销售订单行", "style": "synonym", "source": "claude_direct"}
{"question": "明细行数超过10条的销售订单有哪些", "entities": ["销售订单", "销售订单行"], "pair_id": "pair::销售订单--销售订单行", "style": "conditional", "source": "claude_direct"}
{"question": "查询行金额合计与订单总额不一致的销售订单", "entities": ["销售订单", "销售订单行"], "pair_id": "pair::销售订单--销售订单行", "style": "conditional", "source": "claude_direct"}
{"question": "查询每个销售订单行销售的产品信息", "entities": ["产品", "销售订单行"], "pair_id": "pair::产品--销售订单行", "style": "formal", "source": "claude_direct"}
{"question": "列出各订单行对应的产品名称和数量", "entities": ["产品", "销售订单行"], "pair_id": "pair::产品--销售订单行", "style": "formal", "source": "claude_direct"}
{"question": "这些订单行卖的都是啥产品", "entities": ["产品", "销售订单行"], "pair_id": "pair::产品--销售订单行", "style": "colloquial", "source": "claude_direct"}
{"question": "每种商品出现在哪些销售明细里", "entities": ["产品", "销售订单行"], "pair_id": "pair::产品--销售订单行", "style": "synonym", "source": "claude_direct"}
{"question": "卖得最多的货是什么", "entities": ["产品", "销售订单行"], "pair_id": "pair::产品--销售订单行", "style": "implicit", "source": "claude_direct"}
{"question": "销量排名前十的产品都有哪些", "entities": ["产品", "销售订单行"], "pair_id": "pair::产品--销售订单行", "style": "conditional", "source": "claude_direct"}
{"question": "查询单行数量大于100件的订单行涉及的产品", "entities": ["产品", "销售订单行"], "pair_id": "pair::产品--销售订单行", "style": "conditional", "source": "claude_direct"}
{"question": "查询各发货单对应的销售订单行", "entities": ["发货单", "销售订单行"], "pair_id": "pair::发货单--销售订单行", "style": "formal", "source": "claude_direct"}
{"question": "列出发货单与销售订单行的对应关系", "entities": ["发货单", "销售订单行"], "pair_id": "pair::发货单--销售订单行", "style": "formal", "source": "claude_direct"}
{"question": "这批发货都对应哪些订单行", "entities": ["发货单", "销售订单行"], "pair_id": "pair::发货单--销售订单行", "style": "colloquial", "source": "claude_direct"}
{"question": "每个出货单发的是哪些明细行的货", "entities": ["发货单", "销售订单行"], "pair_id": "pair::发货单--销售订单行", "style": "synonym", "source": "claude_direct"}
{"question": "还有哪些订单行没有安排发货", "entities": ["发货单", "销售订单行"], "pair_id": "pair::发货单--销售订单行", "style": "conditional", "source": "claude_direct"}
{"question": "查询本周发货的订单行明细", "entities": ["发货单", "销售订单行"], "pair_id": "pair::发货单--销售订单行", "style": "conditional", "source": "claude_direct"}
{"question": "查询各收货单对应的采购订单行", "entities": ["收货单", "采购订单行"], "pair_id": "pair::收货单--采购订单行", "style": "formal", "source": "claude_direct"}
{"question": "列出收货记录与采购明细行的关联", "entities": ["收货单", "采购订单行"], "pair_id": "pair::收货单--采购订单行", "style": "formal", "source": "claude_direct"}
{"question": "这批到货对应的是哪几行采购单", "entities": ["收货单", "采购订单行"], "pair_id": "pair::收货单--采购订单行", "style": "colloquial", "source": "claude_direct"}
{"question": "每张入库收货单收的是哪些采购条目", "entities": ["收货单", "采购订单行"], "pair_id": "pair::收货单--采购订单行", "style": "synonym", "source": "claude_direct"}
{"question": "哪些采购行的货还没收到", "entities": ["收货单", "采购订单行"], "pair_id": "pair::收货单--采购订单行", "style": "conditional", "source": "claude_direct"}
{"question": "查询上个月完成收货的采购订单行", "entities": ["收货单", "采购订单行"], "pair_id": "pair::收货单--采购订单行", "style": "conditional", "source": "claude_direct"}
{"question": "查询各生产工单的质量检验结果", "entities": ["生产工单", "质量检验"], "pair_id": "pair::生产工单--质量检验", "style": "formal", "source": "claude_direct"}
{"question": "列出每个生产工单关联的质检记录", "entities": ["生产工单", "质量检验"], "pair_id": "pair::生产工单--质量检验", "style": "formal", "source": "claude_direct"}
{"question": "这些工单的质检都过了吗", "entities": ["生产工单", "质量检验"], "pair_id": "pair::生产工单--质量检验", "style": "colloquial", "source": "claude_direct"}
{"question": "每张工单的检测报告帮我调出来", "entities": ["生产工单", "质量检验"], "pair_id": "pair::生产工单--质量检验", "style": "synonym", "source": "claude_direct"}
{"question": "质检不合格的生产工单有哪些", "entities": ["生产工单", "质量检验"], "pair_id": "pair::生产工单--质量检验", "style": "conditional", "source": "claude_direct"}
{"question": "查询合格率低于95%的工单质检情况", "entities": ["生产工单", "质量检验"], "pair_id": "pair::生产工单--质量检验", "style": "conditional", "source": "claude_direct"}
{"question": "查询BOM明细中引用的产品物料信息", "entities": ["BOM明细", "产品"], "pair_id": "pair::BOM明细--产品", "style": "formal", "source": "claude_direct"}
{"question": "列出各BOM明细行引用的物料产品", "entities": ["BOM明细", "产品"], "pair_id": "pair::BOM明细--产品", "style": "formal", "source": "claude_direct"}
{"question": "这些BOM行用的都是什么料", "entities": ["BOM明细", "产品"], "pair_id": "pair::BOM明细--产品", "style": "colloquial", "source": "claude_direct"}
{"question": "物料清单明细里每条用到的元件是什么", "entities": ["BOM明细", "产品"], "pair_id": "pair::BOM明细--产品", "style": "synonym", "source": "claude_direct"}
{"question": "哪个物料被最多BOM明细引用", "entities": ["BOM明细", "产品"], "pair_id": "pair::BOM明细--产品", "style": "conditional", "source": "claude_direct"}
{"question": "查询用量大于5的BOM明细对应的产品", "entities": ["BOM明细", "产品"], "pair_id": "pair::BOM明细--产品", "style": "conditional", "source": "claude_direct"}
{"question": "查询各产业下的企业分布情况", "entities": ["产业", "企业"], "pair_id": "pair::产业--企业", "style": "formal", "source": "claude_direct"}
{"question": "列出每个行业内的企业名单", "entities": ["产业", "企业"], "pair_id": "pair::产业--企业", "style": "formal", "source": "claude_direct"}
{"question": "半导体这个行业里都有哪些公司", "entities": ["产业", "企业"], "pair_id": "pair::产业--企业", "style": "colloquial", "source": "claude_direct"}
{"question": "各赛道上的玩家企业都有谁", "entities": ["产业", "企业"], "pair_id": "pair::产业--企业", "style": "synonym", "source": "claude_direct"}
{"question": "新能源领域聚集了哪些厂商", "entities": ["产业", "企业"], "pair_id": "pair::产业--企业", "style": "synonym", "source": "claude_direct"}
{"question": "企业数量最多的产业是哪个", "entities": ["产业", "企业"], "pair_id": "pair::产业--企业", "style": "conditional", "source": "claude_direct"}
{"question": "查询每个产品的销售预测数据", "entities": ["产品", "销售预测"], "pair_id": "pair::产品--销售预测", "style": "formal", "source": "claude_direct"}
{"question": "列出各产品对应的销售预测记录", "entities": ["产品", "销售预测"], "pair_id": "pair::产品--销售预测", "style": "formal", "source": "claude_direct"}
{"question": "这些货预计能卖多少", "entities": ["产品", "销售预测"], "pair_id": "pair::产品--销售预测", "style": "colloquial", "source": "claude_direct"}
{"question": "每个商品下个季度的预估销量是多少", "entities": ["产品", "销售预测"], "pair_id": "pair::产品--销售预测", "style": "synonym", "source": "claude_direct"}
{"question": "预测销量最高的产品是哪个", "entities": ["产品", "销售预测"], "pair_id": "pair::产品--销售预测", "style": "conditional", "source": "claude_direct"}
{"question": "查询预测偏差超过20%的产品预测记录", "entities": ["产品", "销售预测"], "pair_id": "pair::产品--销售预测", "style": "conditional", "source": "claude_direct"}
{"question": "查询产品和物料需求的对应关系", "entities": ["产品", "物料需求"], "pair_id": "pair::产品--物料需求", "style": "formal", "source": "claude_direct"}
{"question": "列出每个产品产生的物料需求明细", "entities": ["产品", "物料需求"], "pair_id": "pair::产品--物料需求", "style": "formal", "source": "claude_direct"}
{"question": "这些产品都需要备哪些料", "entities": ["产品", "物料需求"], "pair_id": "pair::产品--物料需求", "style": "colloquial", "source": "claude_direct"}
{"question": "每种货品的用料需求是什么", "entities": ["产品", "物料需求"], "pair_id": "pair::产品--物料需求", "style": "synonym", "source": "claude_direct"}
{"question": "需求数量最大的物料需求对应哪个产品", "entities": ["产品", "物料需求"], "pair_id": "pair::产品--物料需求", "style": "conditional", "source": "claude_direct"}
{"question": "查询生产工单与销售订单行的触发关系", "entities": ["生产工单", "销售订单行"], "pair_id": "pair::生产工单--销售订单行", "style": "formal", "source": "claude_direct"}
{"question": "列出由销售订单行触发的生产工单", "entities": ["生产工单", "销售订单行"], "pair_id": "pair::生产工单--销售订单行", "style": "formal", "source": "claude_direct"}
{"question": "这些工单是哪些订单行带出来的", "entities": ["生产工单", "销售订单行"], "pair_id": "pair::生产工单--销售订单行", "style": "colloquial", "source": "claude_direct"}
{"question": "按单生产的工单对应哪些销售明细", "entities": ["生产工单", "销售订单行"], "pair_id": "pair::生产工单--销售订单行", "style": "synonym", "source": "claude_direct"}
{"question": "还没排产的订单行有哪些", "entities": ["生产工单", "销售订单行"], "pair_id": "pair::生产工单--销售订单行", "style": "conditional", "source": "claude_direct"}
{"question": "查询所有企业的基本信息", "entities": ["企业"], "pair_id": "single::企业", "style": "formal", "source": "claude_direct"}
{"question": "列出系统里全部公司清单", "entities": ["企业"], "pair_id": "single::企业", "style": "synonym", "source": "claude_direct"}
{"question": "有多少家厂商", "entities": ["企业"], "pair_id": "single::企业", "style": "synonym", "source": "claude_direct"}
{"question": "把所有公司的名字和地址拉出来看看", "entities": ["企业"], "pair_id": "single::企业", "style": "colloquial", "source": "claude_direct"}
{"question": "注册资本最高的十家企业是哪些", "entities": ["企业"], "pair_id": "single::企业", "style": "conditional", "source": "claude_direct"}
{"question": "查询成立时间在2020年以后的企业", "entities": ["企业"], "pair_id": "single::企业", "style": "conditional", "source": "claude_direct"}
{"question": "查询全部产品信息", "entities": ["产品"], "pair_id": "single::产品", "style": "formal", "source": "claude_direct"}
{"question": "系统里一共有哪些商品", "entities": ["产品"], "pair_id": "single::产品", "style": "synonym", "source": "claude_direct"}
{"question": "把货品目录列一下", "entities": ["产品"], "pair_id": "single::产品", "style": "colloquial", "source": "claude_direct"}
{"question": "单价最贵的产品是什么", "entities": ["产品"], "pair_id": "single::产品", "style": "conditional", "source": "claude_direct"}
{"question": "查询库存低于安全线的产品", "entities": ["产品"], "pair_id": "single::产品", "style": "conditional", "source": "claude_direct"}
{"question": "产品都分哪几个类别", "entities": ["产品"], "pair_id": "single::产品", "style": "colloquial", "source": "claude_direct"}
{"question": "查询所有销售订单记录", "entities": ["销售订单"], "pair_id": "single::销售订单", "style": "formal", "source": "claude_direct"}
{"question": "最近的单子有多少", "entities": ["销售订单"], "pair_id": "single::销售订单", "style": "colloquial", "source": "claude_direct"}
{"question": "把订单列表拉出来", "entities": ["销售订单"], "pair_id": "single::销售订单", "style": "synonym", "source": "claude_direct"}
{"question": "本月销售订单总金额是多少", "entities": ["销售订单"], "pair_id": "single::销售订单", "style": "conditional", "source": "claude_direct"}
{"question": "状态为待发货的销售订单有几笔", "entities": ["销售订单"], "pair_id": "single::销售订单", "style": "conditional", "source": "claude_direct"}
{"question": "查询全部生产工单", "entities": ["生产工单"], "pair_id": "single::生产工单", "style": "formal", "source": "claude_direct"}
{"question": "现在车间里有多少张工单在跑", "entities": ["生产工单"], "pair_id": "single::生产工单", "style": "colloquial", "source": "claude_direct"}
{"question": "生产任务单的完成情况怎么样", "entities": ["生产工单"], "pair_id": "single::生产工单", "style": "synonym", "source": "claude_direct"}
{"question": "延期的生产工单有哪些", "entities": ["生产工单"], "pair_id": "single::生产工单", "style": "conditional", "source": "claude_direct"}
{"question": "查询所有质量检验记录", "entities": ["质量检验"], "pair_id": "single::质量检验", "style": "formal", "source": "claude_direct"}
{"question": "最近的质检结果咋样", "entities": ["质量检验"], "pair_id": "single::质量检验", "style": "colloquial", "source": "claude_direct"}
{"question": "把品检报告都列出来", "entities": ["质量检验"], "pair_id": "single::质量检验", "style": "synonym", "source": "claude_direct"}
{"question": "本周不合格的检验记录有几条", "entities": ["质量检验"], "pair_id": "single::质量检验", "style": "conditional", "source": "claude_direct"}
{"question": "查询各物流公司的运输时效", "entities": [], "pair_id": "reject::物流公司", "style": "reject", "source": "claude_direct"}
{"question": "帮我看看仓库的库位利用率", "entities": [], "pair_id": "reject::仓库", "style": "reject", "source": "claude_direct"}
{"question": "司机的排班表在哪里能查到", "entities": [], "pair_id": "reject::司机", "style": "reject", "source": "claude_direct"}
{"question": "最近美元汇率波动对我们有什么影响", "entities": [], "pair_id": "reject::汇率", "style": "reject", "source": "claude_direct"}
{"question": "查询上个月的报关单记录", "entities": [], "pair_id": "reject::报关单", "style": "reject", "source": "claude_direct"}
{"question": "员工的考勤记录帮我导出来", "entities": [], "pair_id": "reject::员工考勤", "style": "reject", "source": "claude_direct"}
{"question": "运输路线的油耗统计怎么查", "entities": [], "pair_id": "reject::运输路线", "style": "reject", "source": "claude_direct"}
{"question": "各门店的客流量数据有吗", "entities": [], "pair_id": "reject::门店", "style": "reject", "source": "claude_direct"}
{"question": "查一下设备的维修保养记录", "entities": [], "pair_id": "reject::设备维修", "style": "reject", "source": "claude_direct"}
{"question": "供应商的信用评级报告在哪", "entities": [], "pair_id": "reject::信用评级", "style": "reject", "source": "claude_direct"}
{"question": "帮我查询快递单号的物流轨迹", "entities": [], "pair_id": "reject::快递物流", "style": "reject", "source": "claude_direct"}
{"question": "本月的水电费账单是多少", "entities": [], "pair_id": "reject::水电费", "style": "reject", "source": "claude_direct"}
{"question": "查询保险理赔的进度", "entities": [], "pair_id": "reject::保险理赔", "style": "reject", "source": "claude_direct"}
{"question": "招聘岗位的面试安排看一下", "entities": [], "pair_id": "reject::招聘", "style": "reject", "source": "claude_direct"}
{"question": "公司股价今天涨了没", "entities": [], "pair_id": "reject::股价", "style": "reject", "source": "claude_direct"}
{"question": "查询各客户的销售订单情况", "entities": ["企业", "销售订单"], "pair_id": "hard::企业--销售订单", "style": "role:客户", "source": "claude_direct"}
{"question": "大客户们最近下单频率怎么样", "entities": ["企业", "销售订单"], "pair_id": "hard::企业--销售订单", "style": "role:客户", "source": "claude_direct"}
{"question": "买方企业和订单的对应关系列一下", "entities": ["企业", "销售订单"], "pair_id": "hard::企业--销售订单", "style": "role:买方", "source": "claude_direct"}
{"question": "查询各供应商的采购订单执行情况", "entities": ["企业", "采购订单"], "pair_id": "hard::企业--采购订单", "style": "role:供应商", "source": "claude_direct"}
{"question": "供货商的交付订单有多少延期的", "entities": ["企业", "采购订单"], "pair_id": "hard::企业--采购订单", "style": "role:供货商", "source": "claude_direct"}
{"question": "卖方企业对应的采购单都完成了吗", "entities": ["企业", "采购订单"], "pair_id": "hard::企业--采购订单", "style": "role:卖方", "source": "claude_direct"}
{"question": "各生产商都在做哪些产品", "entities": ["企业", "产品"], "pair_id": "hard::企业--产品", "style": "role:生产商", "source": "claude_direct"}
{"question": "制造商的产品线情况帮我查查", "entities": ["企业", "产品"], "pair_id": "hard::企业--产品", "style": "role:制造商", "source": "claude_direct"}
{"question": "查询各厂商经营的产品明细", "entities": ["企业", "产品"], "pair_id": "hard::企业--产品", "style": "role:厂商", "source": "claude_direct"}
{"question": "客户企业的发货情况如何", "entities": ["企业", "发货单"], "pair_id": "hard::企业--发货单", "style": "role:客户", "source": "claude_direct"}
{"question": "查询各买家的收货明细行", "entities": ["企业", "销售订单行"], "pair_id": "hard::企业--销售订单行", "style": "role:买家", "source": "claude_direct"}
{"question": "供应商供的货对应哪些采购明细", "entities": ["企业", "采购订单行"], "pair_id": "hard::企业--采购订单行", "style": "role:供应商", "source": "claude_direct"}
{"question": "查询合作方企业的法人信息", "entities": ["企业", "法人"], "pair_id": "hard::企业--法人", "style": "role:合作方", "source": "claude_direct"}
{"question": "甲方公司下的单子有哪些", "entities": ["企业", "销售订单"], "pair_id": "hard::企业--销售订单", "style": "role:甲方", "source": "claude_direct"}
```

## 文件 2/2：`finetune/data/raw_samples_batch02.jsonl`（156 行）

```jsonl
{"question": "查询每张销售订单购买的产品明细", "entities": ["产品", "销售订单"], "pair_id": "pair::产品--销售订单", "style": "formal", "source": "claude_direct"}
{"question": "列出各销售订单涉及的产品清单", "entities": ["产品", "销售订单"], "pair_id": "pair::产品--销售订单", "style": "formal", "source": "claude_direct"}
{"question": "这张单子买的都是啥货", "entities": ["产品", "销售订单"], "pair_id": "pair::产品--销售订单", "style": "colloquial", "source": "claude_direct"}
{"question": "每个订单里都下了哪些商品", "entities": ["产品", "销售订单"], "pair_id": "pair::产品--销售订单", "style": "synonym", "source": "claude_direct"}
{"question": "哪个产品被下单的次数最多", "entities": ["产品", "销售订单"], "pair_id": "pair::产品--销售订单", "style": "implicit", "source": "claude_direct"}
{"question": "包含手机类产品的销售订单有哪些", "entities": ["产品", "销售订单"], "pair_id": "pair::产品--销售订单", "style": "conditional", "source": "claude_direct"}
{"question": "查询金额前十的订单分别买了什么产品", "entities": ["产品", "销售订单"], "pair_id": "pair::产品--销售订单", "style": "conditional", "source": "claude_direct"}
{"question": "查询各采购订单采购的产品信息", "entities": ["产品", "采购订单"], "pair_id": "pair::产品--采购订单", "style": "formal", "source": "claude_direct"}
{"question": "列出每张采购单对应的物料产品", "entities": ["产品", "采购订单"], "pair_id": "pair::产品--采购订单", "style": "formal", "source": "claude_direct"}
{"question": "这些采购单都进的什么货", "entities": ["产品", "采购订单"], "pair_id": "pair::产品--采购订单", "style": "colloquial", "source": "claude_direct"}
{"question": "每种物料都在哪些采购单里出现过", "entities": ["产品", "采购订单"], "pair_id": "pair::产品--采购订单", "style": "synonym", "source": "claude_direct"}
{"question": "采购最频繁的物料是什么", "entities": ["产品", "采购订单"], "pair_id": "pair::产品--采购订单", "style": "implicit", "source": "claude_direct"}
{"question": "查询采购了芯片的订单有哪些", "entities": ["产品", "采购订单"], "pair_id": "pair::产品--采购订单", "style": "conditional", "source": "claude_direct"}
{"question": "查询各销售订单的发货情况", "entities": ["发货单", "销售订单"], "pair_id": "pair::发货单--销售订单", "style": "formal", "source": "claude_direct"}
{"question": "列出销售订单及其对应的发货单", "entities": ["发货单", "销售订单"], "pair_id": "pair::发货单--销售订单", "style": "formal", "source": "claude_direct"}
{"question": "我的订单发货了没", "entities": ["发货单", "销售订单"], "pair_id": "pair::发货单--销售订单", "style": "colloquial", "source": "claude_direct"}
{"question": "每张单子的出货记录查一下", "entities": ["发货单", "销售订单"], "pair_id": "pair::发货单--销售订单", "style": "synonym", "source": "claude_direct"}
{"question": "下单超过一周还没发货的订单有哪些", "entities": ["发货单", "销售订单"], "pair_id": "pair::发货单--销售订单", "style": "conditional", "source": "claude_direct"}
{"question": "查询分多次发货的销售订单", "entities": ["发货单", "销售订单"], "pair_id": "pair::发货单--销售订单", "style": "conditional", "source": "claude_direct"}
{"question": "查询各采购订单的收货情况", "entities": ["收货单", "采购订单"], "pair_id": "pair::收货单--采购订单", "style": "formal", "source": "claude_direct"}
{"question": "列出采购订单与收货单的对应关系", "entities": ["收货单", "采购订单"], "pair_id": "pair::收货单--采购订单", "style": "formal", "source": "claude_direct"}
{"question": "上次订的货到了吗", "entities": ["收货单", "采购订单"], "pair_id": "pair::收货单--采购订单", "style": "colloquial", "source": "claude_direct"}
{"question": "每张采购单的到货记录帮我查查", "entities": ["收货单", "采购订单"], "pair_id": "pair::收货单--采购订单", "style": "synonym", "source": "claude_direct"}
{"question": "已经全部收货完成的采购订单有几张", "entities": ["收货单", "采购订单"], "pair_id": "pair::收货单--采购订单", "style": "conditional", "source": "claude_direct"}
{"question": "查询收货延迟超过三天的采购订单", "entities": ["收货单", "采购订单"], "pair_id": "pair::收货单--采购订单", "style": "conditional", "source": "claude_direct"}
{"question": "查询各物料清单包含的产品物料", "entities": ["产品", "物料清单"], "pair_id": "pair::产品--物料清单", "style": "formal", "source": "claude_direct"}
{"question": "列出每个BOM用到的物料产品", "entities": ["产品", "物料清单"], "pair_id": "pair::产品--物料清单", "style": "formal", "source": "claude_direct"}
{"question": "这个BOM里都用了哪些料", "entities": ["产品", "物料清单"], "pair_id": "pair::产品--物料清单", "style": "colloquial", "source": "claude_direct"}
{"question": "每张配方单里的组成物料是什么", "entities": ["产品", "物料清单"], "pair_id": "pair::产品--物料清单", "style": "synonym", "source": "claude_direct"}
{"question": "哪个物料被最多BOM使用", "entities": ["产品", "物料清单"], "pair_id": "pair::产品--物料清单", "style": "implicit", "source": "claude_direct"}
{"question": "查询包含稀有金属物料的物料清单", "entities": ["产品", "物料清单"], "pair_id": "pair::产品--物料清单", "style": "conditional", "source": "claude_direct"}
{"question": "查询各生产工单生产的产品", "entities": ["产品", "生产工单"], "pair_id": "pair::产品--生产工单", "style": "formal", "source": "claude_direct"}
{"question": "列出每张工单对应的生产产品", "entities": ["产品", "生产工单"], "pair_id": "pair::产品--生产工单", "style": "formal", "source": "claude_direct"}
{"question": "车间现在都在做什么货", "entities": ["产品", "生产工单"], "pair_id": "pair::产品--生产工单", "style": "colloquial", "source": "claude_direct"}
{"question": "每个品类的在产工单有多少", "entities": ["产品", "生产工单"], "pair_id": "pair::产品--生产工单", "style": "synonym", "source": "claude_direct"}
{"question": "生产批次最多的产品是哪个", "entities": ["产品", "生产工单"], "pair_id": "pair::产品--生产工单", "style": "implicit", "source": "claude_direct"}
{"question": "查询本月开工生产的产品有哪些", "entities": ["产品", "生产工单"], "pair_id": "pair::产品--生产工单", "style": "conditional", "source": "claude_direct"}
{"question": "查询各企业客户的发货单记录", "entities": ["企业", "发货单"], "pair_id": "pair::企业--发货单", "style": "formal", "source": "claude_direct"}
{"question": "列出每家企业对应的发货情况", "entities": ["企业", "发货单"], "pair_id": "pair::企业--发货单", "style": "formal", "source": "claude_direct"}
{"question": "给这几家公司的货都发出去了吗", "entities": ["企业", "发货单"], "pair_id": "pair::企业--发货单", "style": "colloquial", "source": "claude_direct"}
{"question": "每家公司收到过几次出货", "entities": ["企业", "发货单"], "pair_id": "pair::企业--发货单", "style": "synonym", "source": "claude_direct"}
{"question": "发货次数最多的企业是哪家", "entities": ["企业", "发货单"], "pair_id": "pair::企业--发货单", "style": "conditional", "source": "claude_direct"}
{"question": "查询各生产工单执行的工序步骤", "entities": ["工序", "生产工单"], "pair_id": "pair::工序--生产工单", "style": "formal", "source": "claude_direct"}
{"question": "列出每张工单涉及的加工工序", "entities": ["工序", "生产工单"], "pair_id": "pair::工序--生产工单", "style": "formal", "source": "claude_direct"}
{"question": "这张工单要过哪几道工序", "entities": ["工序", "生产工单"], "pair_id": "pair::工序--生产工单", "style": "colloquial", "source": "claude_direct"}
{"question": "每个工单的加工步骤有几步", "entities": ["工序", "生产工单"], "pair_id": "pair::工序--生产工单", "style": "synonym", "source": "claude_direct"}
{"question": "查询包含焊接工序的生产工单", "entities": ["工序", "生产工单"], "pair_id": "pair::工序--生产工单", "style": "conditional", "source": "claude_direct"}
{"question": "查询各生产工单使用的物料清单", "entities": ["物料清单", "生产工单"], "pair_id": "pair::物料清单--生产工单", "style": "formal", "source": "claude_direct"}
{"question": "每张工单是按哪套BOM来生产的", "entities": ["物料清单", "生产工单"], "pair_id": "pair::物料清单--生产工单", "style": "colloquial", "source": "claude_direct"}
{"question": "列出工单和配方清单的对应关系", "entities": ["物料清单", "生产工单"], "pair_id": "pair::物料清单--生产工单", "style": "synonym", "source": "claude_direct"}
{"question": "使用最频繁的物料清单对应哪些工单", "entities": ["物料清单", "生产工单"], "pair_id": "pair::物料清单--生产工单", "style": "conditional", "source": "claude_direct"}
{"question": "查询销售预测与生产计划的匹配情况", "entities": ["生产计划", "销售预测"], "pair_id": "pair::生产计划--销售预测", "style": "formal", "source": "claude_direct"}
{"question": "列出各销售预测对应的生产计划安排", "entities": ["生产计划", "销售预测"], "pair_id": "pair::生产计划--销售预测", "style": "formal", "source": "claude_direct"}
{"question": "预测的量和排产的量对得上吗", "entities": ["生产计划", "销售预测"], "pair_id": "pair::生产计划--销售预测", "style": "colloquial", "source": "claude_direct"}
{"question": "预估销量和生产安排的差距有多大", "entities": ["生产计划", "销售预测"], "pair_id": "pair::生产计划--销售预测", "style": "synonym", "source": "claude_direct"}
{"question": "查询预测量高于排产量的情况", "entities": ["生产计划", "销售预测"], "pair_id": "pair::生产计划--销售预测", "style": "conditional", "source": "claude_direct"}
{"question": "查询各产业相关的产业链事件", "entities": ["产业", "产业链事件"], "pair_id": "pair::产业--产业链事件", "style": "formal", "source": "claude_direct"}
{"question": "列出每个行业发生的产业链事件", "entities": ["产业", "产业链事件"], "pair_id": "pair::产业--产业链事件", "style": "formal", "source": "claude_direct"}
{"question": "半导体行业最近出了什么事", "entities": ["产业", "产业链事件"], "pair_id": "pair::产业--产业链事件", "style": "colloquial", "source": "claude_direct"}
{"question": "各赛道上的供应链事件动态有哪些", "entities": ["产业", "产业链事件"], "pair_id": "pair::产业--产业链事件", "style": "synonym", "source": "claude_direct"}
{"question": "事件数量最多的产业是哪个", "entities": ["产业", "产业链事件"], "pair_id": "pair::产业--产业链事件", "style": "conditional", "source": "claude_direct"}
{"question": "查询各企业发生的公司事件", "entities": ["企业", "公司事件"], "pair_id": "pair::企业--公司事件", "style": "formal", "source": "claude_direct"}
{"question": "列出每家企业关联的公司事件记录", "entities": ["企业", "公司事件"], "pair_id": "pair::企业--公司事件", "style": "formal", "source": "claude_direct"}
{"question": "这家公司最近有什么动态", "entities": ["企业", "公司事件"], "pair_id": "pair::企业--公司事件", "style": "colloquial", "source": "claude_direct"}
{"question": "各公司的大事记帮我整理一下", "entities": ["企业", "公司事件"], "pair_id": "pair::企业--公司事件", "style": "synonym", "source": "claude_direct"}
{"question": "负面事件最多的企业是哪家", "entities": ["企业", "公司事件"], "pair_id": "pair::企业--公司事件", "style": "conditional", "source": "claude_direct"}
{"question": "查询各产业链事件的发展趋势", "entities": ["产业链事件", "趋势"], "pair_id": "pair::产业链事件--趋势", "style": "formal", "source": "claude_direct"}
{"question": "列出产业链事件关联的趋势信息", "entities": ["产业链事件", "趋势"], "pair_id": "pair::产业链事件--趋势", "style": "formal", "source": "claude_direct"}
{"question": "这些事件后续会怎么发展", "entities": ["产业链事件", "趋势"], "pair_id": "pair::产业链事件--趋势", "style": "colloquial", "source": "claude_direct"}
{"question": "各事件的走势判断是什么", "entities": ["产业链事件", "趋势"], "pair_id": "pair::产业链事件--趋势", "style": "synonym", "source": "claude_direct"}
{"question": "查询各产业链事件影响的指标", "entities": ["产业链事件", "指标"], "pair_id": "pair::产业链事件--指标", "style": "formal", "source": "claude_direct"}
{"question": "这个事件波及了哪些指标", "entities": ["产业链事件", "指标"], "pair_id": "pair::产业链事件--指标", "style": "colloquial", "source": "claude_direct"}
{"question": "事件对哪些数据指标有影响", "entities": ["产业链事件", "指标"], "pair_id": "pair::产业链事件--指标", "style": "synonym", "source": "claude_direct"}
{"question": "查询各生产工单产生的在制品", "entities": ["在制品", "生产工单"], "pair_id": "pair::在制品--生产工单", "style": "formal", "source": "claude_direct"}
{"question": "列出每张工单当前的在制品情况", "entities": ["在制品", "生产工单"], "pair_id": "pair::在制品--生产工单", "style": "formal", "source": "claude_direct"}
{"question": "现在线上还压着多少半成品", "entities": ["在制品", "生产工单"], "pair_id": "pair::在制品--生产工单", "style": "colloquial", "source": "claude_direct"}
{"question": "各工单的在产数量是多少", "entities": ["在制品", "生产工单"], "pair_id": "pair::在制品--生产工单", "style": "synonym", "source": "claude_direct"}
{"question": "在制品积压最多的工单是哪张", "entities": ["在制品", "生产工单"], "pair_id": "pair::在制品--生产工单", "style": "conditional", "source": "claude_direct"}
{"question": "查询各生产工单的产成品入库记录", "entities": ["产成品入库", "生产工单"], "pair_id": "pair::产成品入库--生产工单", "style": "formal", "source": "claude_direct"}
{"question": "列出工单对应的成品入库明细", "entities": ["产成品入库", "生产工单"], "pair_id": "pair::产成品入库--生产工单", "style": "formal", "source": "claude_direct"}
{"question": "这批工单的货入库了没", "entities": ["产成品入库", "生产工单"], "pair_id": "pair::产成品入库--生产工单", "style": "colloquial", "source": "claude_direct"}
{"question": "每张工单完工入库了多少", "entities": ["产成品入库", "生产工单"], "pair_id": "pair::产成品入库--生产工单", "style": "synonym", "source": "claude_direct"}
{"question": "查询完工但还没入库的生产工单", "entities": ["产成品入库", "生产工单"], "pair_id": "pair::产成品入库--生产工单", "style": "conditional", "source": "claude_direct"}
{"question": "查询各工作中心执行的工序", "entities": ["工作中心", "工序"], "pair_id": "pair::工作中心--工序", "style": "formal", "source": "claude_direct"}
{"question": "每个车间工位都负责哪些工序", "entities": ["工作中心", "工序"], "pair_id": "pair::工作中心--工序", "style": "colloquial", "source": "claude_direct"}
{"question": "各加工中心承担的工艺步骤有哪些", "entities": ["工作中心", "工序"], "pair_id": "pair::工作中心--工序", "style": "synonym", "source": "claude_direct"}
{"question": "负载最高的工作中心在执行哪些工序", "entities": ["工作中心", "工序"], "pair_id": "pair::工作中心--工序", "style": "conditional", "source": "claude_direct"}
{"question": "查询各工艺路线包含的工序明细", "entities": ["工序", "工艺路线"], "pair_id": "pair::工序--工艺路线", "style": "formal", "source": "claude_direct"}
{"question": "这条工艺路线一共分几道工序", "entities": ["工序", "工艺路线"], "pair_id": "pair::工序--工艺路线", "style": "colloquial", "source": "claude_direct"}
{"question": "每套工艺流程的步骤明细列一下", "entities": ["工序", "工艺路线"], "pair_id": "pair::工序--工艺路线", "style": "synonym", "source": "claude_direct"}
{"question": "工序数量最多的工艺路线是哪条", "entities": ["工序", "工艺路线"], "pair_id": "pair::工序--工艺路线", "style": "conditional", "source": "claude_direct"}
{"question": "查询客户名单", "entities": ["企业"], "pair_id": "hard::企业", "style": "role:客户", "source": "claude_direct"}
{"question": "把供应商列表拉出来", "entities": ["企业"], "pair_id": "hard::企业", "style": "role:供应商", "source": "claude_direct"}
{"question": "查询所有合作厂商", "entities": ["企业"], "pair_id": "hard::企业", "style": "role:厂商", "source": "claude_direct"}
{"question": "有多少家供货商", "entities": ["企业"], "pair_id": "hard::企业", "style": "role:供货商", "source": "claude_direct"}
{"question": "客户的基本资料都有什么", "entities": ["企业"], "pair_id": "hard::企业", "style": "role:客户", "source": "claude_direct"}
{"question": "查询所有制造商信息", "entities": ["企业"], "pair_id": "hard::企业", "style": "role:制造商", "source": "claude_direct"}
{"question": "合作伙伴的名录给我一份", "entities": ["企业"], "pair_id": "hard::企业", "style": "role:合作伙伴", "source": "claude_direct"}
{"question": "查询各客户购买的产品", "entities": ["产品", "企业"], "pair_id": "hard::企业--产品", "style": "role:客户", "source": "claude_direct"}
{"question": "每个供应商供应什么产品", "entities": ["产品", "企业"], "pair_id": "hard::企业--产品", "style": "role:供应商", "source": "claude_direct"}
{"question": "各买家采购的商品种类有哪些", "entities": ["产品", "企业"], "pair_id": "hard::企业--产品", "style": "role:买家", "source": "claude_direct"}
{"question": "客户下的单子发货了吗", "entities": ["发货单", "企业"], "pair_id": "hard::企业--发货单", "style": "role:客户", "source": "claude_direct"}
{"question": "查询各供应商的收货单记录", "entities": ["收货单", "企业"], "pair_id": "hard::企业--收货单", "style": "role:供应商", "source": "claude_direct"}
{"question": "从哪些卖家那里收过货", "entities": ["收货单", "企业"], "pair_id": "hard::企业--收货单", "style": "role:卖家", "source": "claude_direct"}
{"question": "各客户的订单行明细帮我查一下", "entities": ["企业", "销售订单行"], "pair_id": "hard::企业--销售订单行", "style": "role:客户", "source": "claude_direct"}
{"question": "供货商对应的采购明细行有哪些", "entities": ["企业", "采购订单行"], "pair_id": "hard::企业--采购订单行", "style": "role:供货商", "source": "claude_direct"}
{"question": "查询各厂家的法人代表", "entities": ["企业", "法人"], "pair_id": "hard::企业--法人", "style": "role:厂家", "source": "claude_direct"}
{"question": "客户公司的老板都是谁", "entities": ["企业", "法人"], "pair_id": "hard::企业--法人", "style": "role:客户", "source": "claude_direct"}
{"question": "各客户所在的行业分布", "entities": ["产业", "企业"], "pair_id": "hard::产业--企业", "style": "role:客户", "source": "claude_direct"}
{"question": "供应商都分布在哪些产业", "entities": ["产业", "企业"], "pair_id": "hard::产业--企业", "style": "role:供应商", "source": "claude_direct"}
{"question": "乙方公司的供货订单执行情况", "entities": ["企业", "采购订单"], "pair_id": "hard::企业--采购订单", "style": "role:乙方", "source": "claude_direct"}
{"question": "查询各经销商的下单记录", "entities": ["企业", "销售订单"], "pair_id": "hard::企业--销售订单", "style": "role:经销商", "source": "claude_direct"}
{"question": "代理商们这个月拿了多少货", "entities": ["企业", "销售订单"], "pair_id": "hard::企业--销售订单", "style": "role:代理商", "source": "claude_direct"}
{"question": "查询各品牌方经营的产品", "entities": ["产品", "企业"], "pair_id": "hard::企业--产品", "style": "role:品牌方", "source": "claude_direct"}
{"question": "上游企业的供货情况怎么样", "entities": ["企业", "采购订单"], "pair_id": "hard::企业--采购订单", "style": "role:上游", "source": "claude_direct"}
{"question": "下游客户的提货订单有多少", "entities": ["企业", "销售订单"], "pair_id": "hard::企业--销售订单", "style": "role:下游", "source": "claude_direct"}
{"question": "查询仓库的库位分配情况", "entities": [], "pair_id": "reject::库位", "style": "reject", "source": "claude_direct"}
{"question": "帮我看下车辆调度安排", "entities": [], "pair_id": "reject::车辆调度", "style": "reject", "source": "claude_direct"}
{"question": "员工工资表在哪里查", "entities": [], "pair_id": "reject::工资", "style": "reject", "source": "claude_direct"}
{"question": "本月的差旅报销单有多少", "entities": [], "pair_id": "reject::报销", "style": "reject", "source": "claude_direct"}
{"question": "查询公司的财务报表数据", "entities": [], "pair_id": "reject::财务报表", "style": "reject", "source": "claude_direct"}
{"question": "今年的部门预算执行情况", "entities": [], "pair_id": "reject::预算", "style": "reject", "source": "claude_direct"}
{"question": "增值税发票开了几张", "entities": [], "pair_id": "reject::发票", "style": "reject", "source": "claude_direct"}
{"question": "查一下税务申报的截止日期", "entities": [], "pair_id": "reject::税务", "style": "reject", "source": "claude_direct"}
{"question": "会议室下午三点还有空的吗", "entities": [], "pair_id": "reject::会议室", "style": "reject", "source": "claude_direct"}
{"question": "门禁卡权限怎么开通", "entities": [], "pair_id": "reject::门禁", "style": "reject", "source": "claude_direct"}
{"question": "服务器的运行状态正常吗", "entities": [], "pair_id": "reject::服务器", "style": "reject", "source": "claude_direct"}
{"question": "网络故障的报修工单查一下", "entities": [], "pair_id": "reject::IT工单", "style": "reject", "source": "claude_direct"}
{"question": "打印机的耗材还有库存吗", "entities": [], "pair_id": "reject::打印机耗材", "style": "reject", "source": "claude_direct"}
{"question": "食堂这周的菜单是什么", "entities": [], "pair_id": "reject::食堂", "style": "reject", "source": "claude_direct"}
{"question": "班车的发车时刻表看一下", "entities": [], "pair_id": "reject::班车", "style": "reject", "source": "claude_direct"}
{"question": "年会的节目单出来了吗", "entities": [], "pair_id": "reject::年会", "style": "reject", "source": "claude_direct"}
{"question": "查询办公用品的领用记录", "entities": [], "pair_id": "reject::办公用品", "style": "reject", "source": "claude_direct"}
{"question": "客服工单的响应时长统计", "entities": [], "pair_id": "reject::客服工单", "style": "reject", "source": "claude_direct"}
{"question": "售后维修的进度到哪一步了", "entities": [], "pair_id": "reject::售后维修", "style": "reject", "source": "claude_direct"}
{"question": "查询退货单的处理状态", "entities": [], "pair_id": "reject::退货单", "style": "reject", "source": "claude_direct"}
{"question": "运费对账单这个月核对了吗", "entities": [], "pair_id": "reject::运费", "style": "reject", "source": "claude_direct"}
{"question": "集装箱的舱位预订情况", "entities": [], "pair_id": "reject::舱位", "style": "reject", "source": "claude_direct"}
{"question": "海关的查验通知有更新吗", "entities": [], "pair_id": "reject::海关", "style": "reject", "source": "claude_direct"}
{"question": "查询原油期货今天的价格", "entities": [], "pair_id": "reject::期货", "style": "reject", "source": "claude_direct"}
{"question": "明天的天气适合户外作业吗", "entities": [], "pair_id": "reject::天气", "style": "reject", "source": "claude_direct"}
{"question": "帮我订一张明天去上海的机票", "entities": [], "pair_id": "reject::机票", "style": "reject", "source": "claude_direct"}
{"question": "新员工的入职培训安排好了吗", "entities": [], "pair_id": "reject::培训", "style": "reject", "source": "claude_direct"}
{"question": "实验室的检测设备校准记录", "entities": [], "pair_id": "reject::设备校准", "style": "reject", "source": "claude_direct"}
{"question": "查询专利申请的受理进度", "entities": [], "pair_id": "reject::专利", "style": "reject", "source": "claude_direct"}
{"question": "商标续展什么时候到期", "entities": [], "pair_id": "reject::商标", "style": "reject", "source": "claude_direct"}
{"question": "合同的电子签章流程怎么走", "entities": [], "pair_id": "reject::合同签章", "style": "reject", "source": "claude_direct"}
{"question": "法务的合规审查意见出了吗", "entities": [], "pair_id": "reject::合规审查", "style": "reject", "source": "claude_direct"}
{"question": "市场投放的广告效果数据", "entities": [], "pair_id": "reject::广告", "style": "reject", "source": "claude_direct"}
{"question": "公众号上周的阅读量是多少", "entities": [], "pair_id": "reject::公众号", "style": "reject", "source": "claude_direct"}
{"question": "竞品的价格监控报告在哪", "entities": [], "pair_id": "reject::竞品监控", "style": "reject", "source": "claude_direct"}
{"question": "帮我写一份周报模板", "entities": [], "pair_id": "reject::周报", "style": "reject", "source": "claude_direct"}
{"question": "今天有什么新闻热点", "entities": [], "pair_id": "reject::新闻热点", "style": "reject", "source": "claude_direct"}
{"question": "推荐几家附近的餐厅", "entities": [], "pair_id": "reject::餐厅", "style": "reject", "source": "claude_direct"}
{"question": "查询碳排放配额的使用情况", "entities": [], "pair_id": "reject::碳排放", "style": "reject", "source": "claude_direct"}
{"question": "环保验收的整改清单有哪些", "entities": [], "pair_id": "reject::环保验收", "style": "reject", "source": "claude_direct"}
```
