# 部署与运维

## 安装

目标机器：Ubuntu，对外开放 TCP 80、443、6009。需要 nginx、sqlite3、rsync，`/opt/node` 里的 Node 24.14.0，`/opt/certbot` 里的 certbot 5 以上（IP 证书需要）。

1. 准备网关和引擎。网关在 [`ygo-model-duel-server`](https://github.com/zwdmw/ygo-model-duel-server) 里（基于提交 `b4ce07a`），引擎由它的脚本下载并解到 `runtime/evolution`：

   ```
   cd ygo-model-duel-server
   python tools/fetch_runtime.py tournament
   bash tools/setup_tournament_engine.sh
   patch -p1 < ../ygoagent-ladder/patches/gateway-seat-decks.patch
   patch -p1 < ../ygoagent-ladder/patches/gateway-hold-seats.patch
   patch -p1 < ../ygoagent-ladder/patches/gateway-turn-time.patch
   patch -p1 < ../ygoagent-ladder/patches/engine-replay-per-game.patch
   (cd runtime/evolution && pnpm add koishipro-core.js@2.0.1)
   ```

2. 安装，第三个参数只在第一次安装或引擎有变化时需要：

   ```
   sudo bash deploy/install.sh 公网IP ygo-model-duel-server目录 [ygo-model-duel-server/runtime/evolution目录]
   ```

   脚本可以重复执行，不覆盖数据和密钥。更新时它先暂停匹配，等进行中的比赛打完（最多一小时，等不到就什么都不改），备份数据库，再换程序和重启。带引擎目录时，脚本和卡片也换成那个目录里的，换完再运行一次 `update-cards.sh`。`ROOMS` 环境变量是同时进行的比赛数，默认 6。

   退回旧版本时，先看要退到的版本认不认识现在的数据。和陪练打的比赛从 SDK 1.4 那一版起不计分；退到更早的版本，它会把这些比赛重新算进 Elo，而各 agent 的局数还是只数了计分的比赛。最简单的做法是停服务后换回升级前脚本留下的备份 `backups/before-update-*.sqlite3`（这之后打的比赛会丢）；要保留数据，就在停服务后把局数改回全部打完的比赛，再启动旧版本：

   ```
   sqlite3 /var/lib/agent-ladder/ladder/ladder.sqlite3 "UPDATE entries SET games = 2 * ((SELECT COUNT(*) FROM matches WHERE a=entries.id AND status='done') + (SELECT COUNT(*) FROM matches WHERE b=entries.id AND status='done')) WHERE season IN (SELECT id FROM seasons WHERE status != 'closed')"
   ```

3. 装陪练（可选）。需要 Mono（`apt install --no-install-recommends mono-devel`）和 [WindBot](https://github.com/IceYGO/windbot) 的源码，基于提交 `507b97e`：

   ```
   bash bots/build-windbot.sh windbot目录 生成目录
   sudo WINDBOT=生成目录 bash deploy/install.sh 公网IP ygo-model-duel-server目录
   ```

   脚本会建好陪练账号并启动 `agent-ladder-windbot`。以后更新不用再写 `WINDBOT`，除非换了 WindBot。停用陪练：在管理页停用陪练账号，再运行 `sudo systemctl disable --now agent-ladder-windbot`；停用的服务不算故障，以后更新也不会再打开它。

   陪练也可以放在别的机器上，只要那台机器能访问天梯的网页和对战端口。把生成目录和本仓库拷过去，把 `/etc/agent-ladder/windbot.key` 拷成只有自己能读的文件，然后保持下面的程序运行，再在天梯机器上停掉 `agent-ladder-windbot` 服务（账号保持启用）：

   ```
   python3 bots/windbot.py --server https://公网IP --key-file key文件 --windbot 生成目录 --ladder md --ladder ocg
   ```

   它自己下载并跟进服务器的卡片数据库。Mono 不在 PATH 里或 WindBot.exe 改了名时，用 `--launcher` 给出启动命令。每场的房间密码写在只有本用户能读的临时文件里，不出现在命令行上。

4. 开赛季：

   ```
   ladder season-open environments/md-2026-12-04.json
   ```

   加 `--trial` 开的是试运行，页面上标明“试运行”，之后的正式赛季从第 1 赛季算起。

   `ladder` 在这里代表 `sudo -u ladder env -C /opt/agent-ladder/ladder /opt/agent-ladder/venv/bin/python -m ladder_server --data /var/lib/agent-ladder/ladder`。

## 测试服

在同一台机器上再装一套独立的天梯，用来试模型和新版本。数据、密钥和引擎都单独一份，页面标明“测试服”，网页在 8443 端口，对战在 6010 端口：

```
sudo TEST=1 ROOMS=2 bash deploy/install.sh 公网IP ygo-model-duel-server目录 /opt/agent-ladder/engine
```

云服务商的安全组要放行 TCP 8443 和 6010。文件和服务的名字都以 `agent-ladder-test` 开头。测试服没有每日备份，也不能用 `update-cards.sh` 更新；引擎换了版本后，把上面的命令再运行一次。

## 位置

| 路径 | 内容 |
|---|---|
| `/opt/agent-ladder` | 程序：`engine`、`gateway`、`ladder`，`ENGINE` 文件记录引擎、脚本和卡片的版本 |
| `/var/lib/agent-ladder/ladder` | 数据库、录像、卡图、备份；`account.secret` 用来算出选手的 key，不进备份，丢了只是查不到旧 key，不影响参赛 |
| `/etc/agent-ladder` | 内部密钥；`admin.key` 是管理员页 `/admin` 的登录密钥 |

服务：`agent-ladder-engine`、`agent-ladder-gateway`、`agent-ladder-web`，以及陪练 `agent-ladder-windbot`。`agent-ladder-watch.timer` 每 5 分钟检查一次故障。每日备份 `agent-ladder-daily.timer` 保留两周；证书 `agent-ladder-cert.timer` 自动续期，IP 证书有效期只有 6 天。引擎只允许本机连接。

## 日常

- 审批、停用、查看和重发 key、暂停匹配、作废和恢复比赛、设置通知、改归类规则、开关赛季都在 `/admin`。命令行可用 `accounts`、`approve`、`disable`、`key`、`new-key`、`season-open`、`season-close`，其中账号用 `accounts` 列出的 ID 指定。
- **通知**：在飞书、企业微信或钉钉群里加一个自定义机器人，把地址贴到管理页的“通知”里，关键词填“天梯”。有新注册时发一条；服务停了、网页打不开、证书剩不到 2 天、磁盘用掉 85%、一天没有新备份、定时任务失败、陪练账号启用着而陪练不在线时也会发，恢复后再发一条。整台虚机停机时它自己发不出消息。
- **异地备份**：在存放备份的机器上生成一把专用密钥，公钥交给虚机，然后每天拉一次。这把钥匙只能读备份和录像，不能登录，也读不到 `account.secret`：

  ```
  ssh-keygen -t ed25519 -N '' -C ladder-backup -f id_ladder_backup              # 存放备份的机器
  sudo bash /opt/agent-ladder/ladder/deploy/allow-backup.sh '公钥内容'             # 虚机
  bash deploy/pull-backup.sh 公网IP id_ladder_backup known_hosts文件 存放目录      # 存放备份的机器，每天一次
  ```

  拉完会检查数据库是否完好；最新的备份超过 30 小时就报错退出。数据库留 60 天，录像一直保留。
- **退回旧版**：退到没有陪练和故障检查的版本（`473908e` 及以前）前，先运行 `sudo systemctl disable --now agent-ladder-windbot.service agent-ladder-watch.timer`，否则这两个服务会反复报错。数据库不用改。
- **更新脚本和卡片**：`sudo bash /opt/agent-ladder/ladder/deploy/update-cards.sh`。它先暂停匹配，等进行中的比赛打完再换，然后重启。
- **更新 ocgcore**：上面的脚本会提示 npm 上有没有新版本。先在引擎的副本里升级并试打，再用 `install.sh` 换上。
- **改 SDK**：参赛者需要更新时，调高 `ladder_sdk/__init__.py` 里的版本号，旧版上线时会收到提示。旧版不能再用时，才调高 `ladder_server/sdk.py` 里的 `OLDEST`，低于它的版本不能上线，进行中的比赛照常打完。
- **换禁卡表**：用 `tools/build_environment.py` 生成新的环境文件，结束旧赛季，用新文件开新赛季。再用 SDK 的 `check` 查一遍 `example.ydk`，它要在两个天梯都合规；陪练会自己换成合规的卡组。
- **核对录像**：`node tools/verify_replays.cjs` 用引擎重放录像，和记录的胜者、回合数比较。
