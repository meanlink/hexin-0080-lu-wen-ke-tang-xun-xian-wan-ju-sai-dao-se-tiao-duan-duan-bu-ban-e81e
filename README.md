# 路纹 · 课堂循线玩具赛道色条断段补版

柳云创客教室印小型循线玩具的离线赛道示意。纸面断段和浅色有时混判，补上邻格可能接错方向。教案规定中间折返点，过去仅检查终点能否走通也会漏掉必经段。路纹记录已印格的投影统计、模板节点和修复条，给班长一张能按原规定走完全程的交接单。数据与路线均为模拟教学示例。

```sh
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:18509/health
docker compose exec -T backend python -m scripts.seed_demo
```

网关 18509、API 19509、数据库 18009。查看 `/openapi.json`。admin、operator、viewer 的演示密码为账号加 `-hexin-demo`。使用 POST `/auth/login` 取得 JWT。操作员登记印版投影与补条，管理员独立交接，旁观者查询。

1. 08:40 查 `/track-editions/LINE-F4`，必经点为 TURN，直通备边从 JUNCTION 到 FINISH。
2. 用 `POST /track-sheets` 开 `CLASS-S1` 并录四格扫描。
3. 向 `/track-sheets/CLASS-S1/inspect` 送检，查看疑似断格 T-B 的预测。备边虽连通终点，无法满足必经 TURN。
4. 09:00 向 `/patches` 登记重印色条。补错 T-D 或反向连接终点拒绝。
5. 补格在原两节点之间，最大残断 0.45 mm，计算返回 START、JUNCTION、TURN、FINISH。
6. 管理员在 `/issue` 签发新样。保留旧断段概率和补片。

每格的断段长度、浅面积、对比度、边跳数经标准化，用 Elastic Net 逻辑回归拟合模拟断段。决策阈值 0.6。图遍历检查必经点前后连通，补片自身不得有大于 0.8 mm 的缺口。服务为 Nginx、FastAPI、worker、PostgreSQL、Redis，迁移状态见 SQL 与 `backend/domain`。可单启 db、redis 后在 backend 运行 `uvicorn main:app`、`python -m core.queue_worker`。MIT License。

## 班级按桌登记、同纸备条与领条回执（题面扩展）

在原 `LINE-F4` 送检流程之上新增“班—桌—版—条”台账（迁移 `backend/migrations/050_school_strips.sql`）：

- `paper_types` 纸种（如 `PAPER-LIGHT` 浅纹纸）；`peel_samples` 同时保存往届同纸揭纸样本与本班揭纸实耗（相同读数可对应不同断格真值）。
- `track_classes` 班（同种纸可连用 20 个班）；`track_desks` 按桌登记，每班 12 桌、每桌一张四格版（`plate_code` 关联 `track_sheets`），并记录上课要跑的路段（`route_kind=main/branch/mixed`、`route_tiles`）与等车人数 `waiting_count`（支线场景的 6 人即此列）。
- `strip_items` 补条库存，每条有唯一原条号 `strip_ref`；`strip_claims` 领条申请以 `receipt` 回执为幂等键；`strip_shortages` 为缺条台账（一桌记缺一条）。

主要接口（除登录/查询外，写操作需 `operator` 或 `admin`；查询任意登录角色）：

```sh
# 纸种与往届同纸揭纸样本
POST /paper-types                 {code,name}
POST /paper-types/{code}/peel-samples {samples:[{tile,longest_gap,light_fraction,contrast,edge_hops,broken}]}
GET  /paper-types/{code}/strip-accuracy   # 20 个同纸班的班均预计/实耗与 within_one

# 开班并按桌一次登记四格扫描、路段、等车人数（也可先 POST /track-classes 再逐桌 POST /track-classes/{code}/desks）
POST /track-classes               {code,paper_code,desk_count:12}
POST /track-classes/{code}/desks  {desk_code,plate_code,waiting_count,route_kind,route_tiles,scans:[四格]}
# 兼容原流程：POST /track-sheets 的 body 可带 class_code/desk_code/paper_code/waiting_count/route_kind

# 12 桌一次性同步送检（模型只拟合一次并在进程内缓存），随后按班或按印版号查齐备料数
POST /track-classes/{code}/inspect
GET  /track-classes/{code}/results          # 各桌 material_count/needed_strips/expected_strips 等
GET  /track-sheets/{plate_code}/materials   # 按印版号查单桌备料数（GET /track-sheets/{code} 也含 materials）
POST /track-classes/{code}/peel            # 揭纸落账 {items:[{plate_code|desk_code,tile,broken}]}

# 最后一条的稀缺分配：必经折返点(TURN 主路段)桌优先，其次等车人数多者；原子领取
POST /track-classes/{code}/allocate-strips  {idempotency_key?,demands?}

# 补条库存与领条（并发安全 + 回执幂等）
POST /strip-stock                 {quantity} 或 {strip_refs:[...]}
GET  /strip-stock
POST /strip-claims                {receipt,class_code,desk_code,sheet_code,tile,waiting_count,critical}
GET  /strip-claims/{receipt}      # 回执丢失重试：同一 receipt 永远返回原 strip_ref，库存不重复扣
GET  /strip-shortages
```

并发与口径保证：

- 领条在单事务内用 `SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1` 锁定唯一可用条；两桌并发时恰有一桌 `outcome=granted` 并拿到原条号，另一桌 `outcome=shortage` 且写入一条 `strip_shortages`；相同 `receipt` 的顺序或并发重试都回放原申请与原条号，`strip_items` 只扣一次。
- 批量分配的优先级为 `critical`（补该格后必经路径 `START-JUNCTION-TURN-FINISH` 可通，即 T-B 类主路段）优先，再按 `waiting_count` 降序；跑支线 T-D、等 6 人的桌在最后一条场景记缺条。
- 班均预计用条取送检断格口径（`avg_predicted`，阈值 0.6 的 `broken` 计数，一格一条），并另给概率期望口径 `avg_expected/avg_forecast` 与同纸经验率 `avg_empirical`，适配浅纹纸同读数碰撞；`/strip-accuracy` 的 `within_one` 判定班均预计与班均揭纸实耗相差不超过 1 条。预计为需求侧口径，缺货未领的条仍计入预计用量（`usage_including_shortages = granted + shortage`）。
- 本机实测（arm64、PostgreSQL 15、Redis 7、同版本依赖）：12 桌 48 格同步送检 + 结果与 12 个印版号查询约 0.29 s；原有异步 12 张版经 worker 全部落齐约 0.55 s，均低于 2 s。
