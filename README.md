# 肇兴村村务信息化管理平台

面向村干部的局域网 PC 办公系统。按已确认的村方需求实现村民档案、党员、集体三资、安全生产、消防、低保、医保、证明打印八类业务，并提供历史回溯、操作日志、Excel、周期待办和本地备份。

后端为 Django，页面为服务端模板与本地 CSS/JavaScript，正式数据库为 PostgreSQL 17。所有运行资源本地提供，不使用外部接口、短信、支付、云端字体或 CDN。管理员与超级管理员有相同业务权限，超级管理员额外维护管理员账号。

## 村内部署：推荐Windows原生安装（无需Docker）

只在一台村委会电脑安装Python和PostgreSQL，其余办公电脑仅使用浏览器。维护人员首次配置后，日常双击“启动村务系统.cmd”即可运行；详细步骤见 [Windows部署与备份](docs/Windows部署与备份.md)。Docker保留为可选部署方式，不是村里使用系统的前提。

## 开发机启动

需要 Python 3.13（也可使用3.12）、PostgreSQL 17，或已启动的 Docker Desktop。首次安装依赖需要在有网环境准备；运行不联网。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

编辑 `.env` 中的数据库密码、端口和 `ALLOWED_HOSTS`，然后：

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo --password "请替换为至少10位的初始密码"
.\scripts\start.ps1
```

打开 [http://127.0.0.1:8000](http://127.0.0.1:8000)。演示账号 `secretary`（超级管理员）、`cadre`（管理员）；密码为初始化命令传入的密码，首次登录强制修改。重复初始化不会覆盖账号密码或现有业务数据。正式初始化用 `seed_demo --production-admin --password ...`，仅创建书记账号，再由书记开通干部账号。

本次开发机可直接在本项目目录执行 `scripts/start.ps1`；本地数据库配置已放在不入库的 `.env`。本次演示初始密码及已运行地址见交付消息。测试数据全部为模拟，不能作为实际人员或村级资格认定依据。

不配置 `DB_ENGINE=postgresql` 时可使用 SQLite 快速体验。SQLite 路线不代替 PostgreSQL 的数据库级身份证校验、跨表延迟约束和性能实验；正式验收请使用 PostgreSQL。

## Docker 部署与完全离线

`.env` 设置强数据库密码。默认只绑定本机 `127.0.0.1:8000`。村内访问时，设置 `HOST_BIND=0.0.0.0`，将服务器实际局域网 IP 加入 `ALLOWED_HOSTS`，只在办公区防火墙范围允许端口8000，不映射公网。数据库没有对宿主机公开端口。

```powershell
docker compose up -d --build
docker compose exec web python manage.py seed_demo --password "请替换为至少10位的初始密码"
```

容器内自动迁移、收集资源、启动 Waitress 和周期任务进程。Compose 使用独立桥接网络，只有Web端口映射到办公电脑，数据库不公开端口。全部业务资源来自本地，断开互联网仍可运行。

在有网准备机执行 `scripts/prepare-offline.ps1`，将项目与 `offline/village-images.tar` 一起带入办公区。目标机安装好 Docker 后：

```powershell
docker load -i offline/village-images.tar
docker compose up -d --no-build
```

镜像和依赖安装包不放 Git；真实数据、`.env`、本地密钥、上传文件、备份、虚拟环境也不入库。备份包含完整个人业务数据，只在本地维护范围保管。

## 使用与核验

- 左侧固定显示“Excel 批量导入”和“数据备份与恢复”；村民、家庭、医保列表也提供导入按钮。
- 数据列表每行及详情顶部提供“删除 / 作废”；填写原因后从有效台账移除，历史保留，可从“已删除 / 作废”恢复。
- 新增一户同时创建家庭和户主；家庭成员从户档案继续添加。户主必须是本户正常成员。
- 人口档案变动生成低保/医保/党员待核验事项；原业务状态不自动审批或退出。
- 合同初建生成首期应收，后续期次在“租金应收期次”登记。收款记录同步生成唯一资金流水，作废和恢复同步处理。
- 消防/安全检查发现异常生成隐患。指派整改后，上传类别为“整改后照片”的图片，才可标记已整改，再填写复查结果关闭。
- 核验结果提交后可由任一管理员审核，暂按原文允许提交人审核；退出结论仅形成建议。
- 证明先预览，再确认开具。保存内容和模板版本快照，重打印不会跟随档案/模板变化。打印对话框可以另存为 PDF。
- Excel 按户部分成功，失败户回滚；相同已登记人员重导跳过，冲突不覆盖。医保比对不改写参保状态，并给出未匹配、重复、状态不明等异常。
- 两类角色均可查看日志、导出完整字段和维护基础配置。操作日志只允许追加。

详细业务规则、资料缺口、模型关系和验收映射见 [docs](docs/)。

## 测试与课程实验

```powershell
.\.venv\Scripts\python.exe manage.py test village --noinput
.\.venv\Scripts\python.exe manage.py generate_experiment
.\.venv\Scripts\python.exe manage.py performance_experiment
.\.venv\Scripts\python.exe manage.py transaction_demo
```

实验脚本生成至少1000户、5000人、10000条业务；不会重复生成或删除已有村情。请在**独立演示/实验数据库**执行，不向真实村务库灌入性能数据。性能实验保留真实 `EXPLAIN ANALYZE`、五次执行中位数和结果一致性；本机测试结果不可推定其他硬件性能。

- 建表与约束：`village/migrations/0001_initial.py`、`sql/02_integrity_views.sql`，用 `migrate` 自动按序执行。
- 必做和高级 SQL：`sql/03_business_queries.sql`。
- 实验实际结果：`docs/performance-result.json`、`docs/transaction-result.json`。

## 内网备份与故障恢复

进入“数据备份与恢复”设置另一台办公电脑/NAS共享目录或独立移动硬盘目录。每日备份同时保存本地和独立设备副本，逐文件及整包校验；副本失败会显示在首页并定时重试。也可手动下载到另一台电脑。没有配置独立设备前，界面会明确提示，不能把本机同一硬盘上的副本视为防硬盘损坏保护。



服务的调度进程每60秒检查周期任务，启动时补齐遗漏周期；每日自动备份一次。运行失败写入 `data/scheduler-error.log`。也可以人工执行：

```powershell
.\.venv\Scripts\python.exe manage.py backup_data
.\.venv\Scripts\python.exe manage.py restore_data "data/backups/某个备份.zip" --verify-only
```

PostgreSQL 需要 `pg_dump`、`psql`；Docker镜像已安装。本机如果使用数据库容器，可在 `.env` 配置 `DB_BACKUP_CONTAINER`。备份包含数据库、全部附件、数据库内的模板与业务配置，以及校验清单。新电脑的连接密码与副本目录需重新配置，现有环境密钥不随业务备份传播。

恢复是维护操作，必须先停止业务服务、备份当前数据，明确确认替换后执行：

```powershell
.\.venv\Scripts\python.exe manage.py restore_data "备份.zip" --confirm-replace
```

优先在另一数据库完成恢复演练，再核对统计、历史、证书和附件。不要直接在正使用的真实数据库测试恢复。

## 固定字段、导入及联动

与户主关系9类、政治面貌13类、残疾类别7类、残疾等级4级，民族、文化程度和婚姻状况均使用受控选项；表单、Excel下拉及数据库约束保持一致。旧残疾等级若不规范，保留原值于日志并显示待核实，不推测级别。

导入按身份证去重；文件内完全重复行仅处理一次，内容或户归属冲突的相关户报错并回滚。重导不覆盖现有档案，不自动恢复已删除记录。

政治面貌为中共党员/中共预备党员时自动进入名册，党员类别双向同步；缺少入党日期或支部时提示补充。新村民生成本年度“状态不明”的医保台账；民生标签建立保障台账。有效家庭身份、人口统计、换户后的任务网格，以及删除/恢复后的有效业务列表同步更新。参保状态与正式保障资格继续由干部核验维护。
