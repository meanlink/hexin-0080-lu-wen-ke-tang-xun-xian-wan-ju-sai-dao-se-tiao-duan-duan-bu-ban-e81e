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
