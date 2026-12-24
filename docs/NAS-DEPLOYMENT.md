# 在飞牛 NAS 上部署 EDM

适用于 0.77.0 公开源码、x86-64 飞牛 NAS 和全新的独立空库。下面的命令在 NAS 终端执行。示例使用 `edm.example.com`、项目名 `edm-sandbox` 和宿主机回环端口 `18080`，请换成自己控制的域名、未占用的项目名和端口。

**已有数据的站点请勿执行首装流程。** 初始化脚本先执行数据库迁移，再检查能否创建首位管理员。即使创建账号被拒，迁移也可能已经执行。公开仓库不含特定站点的升级脚本、初始化防护策略、预置账号、外部存储发现服务和恢复清单。

## 1. 检查主机与隔离条件

在飞牛启用 Docker，使用有权管理该项目的账号检查运行环境。

```sh
uname -m
docker context show
docker version
docker compose version
curl --version
docker compose ls -a
docker volume ls
docker image ls
df -h
```

- 架构应为 `x86_64`。核对 Docker 指向当前 NAS，确认有 `curl`，且 `docker compose up` 支持 `--wait`、`--wait-timeout` 和 `--pull never`。检查项目名、卷名和镜像标签是否已被占用。
- 分开准备源码目录和运行目录。源码目录只放核准的公开项目文件。配置、证书、密码文件和备份留在构建上下文之外。
- 使用独立数据库、网络与空卷，禁止挂载现有业务卷。为镜像构建、文件增长、全量备份和隔离恢复预留空间。首次验证只开放给获准的测试人员。

## 2. 从源码构建镜像

进入包含 [Dockerfile](../Dockerfile) 的源码根目录。构建过程需要访问基础镜像及前端、Python、系统和 .NET 依赖源。每次构建使用新标签，保留已验证镜像。

```sh
docker build --platform linux/amd64 -t edm:0.77.0-check01 .
docker image inspect edm:0.77.0-check01 --format '{{.Id}} {{.Os}}/{{.Architecture}}'
```

记录源码版本、镜像标签和 ID，确认平台为 `linux/amd64`。将 [compose.yaml](../compose.yaml) 和 [deployment/initialize-instance.sh](../deployment/initialize-instance.sh) 放入新运行目录，保留相对路径和脚本的 LF 换行。以下命令均从运行目录执行。

## 3. 配置运行参数与 HTTPS

在运行目录新建仅维护账号可读写的 `.env`，权限设为 `0600`。可参考 [环境变量示例](../.env.example)，先填入以下非敏感配置。

```dotenv
COMPOSE_PROJECT_NAME=edm-sandbox
EDM_IMAGE=edm:0.77.0-check01
EDM_PORT=18080
EDM_ALLOWED_HOSTS=edm.example.com,127.0.0.1
EDM_CSRF_TRUSTED_ORIGINS=https://edm.example.com
EDM_HTTPS=1
EDM_TRUST_PROXY=1
EDM_DEMO_MODE=0
EDM_TRIAL_MODE=0
EDM_ERP_ENABLED=0
```

再用受限编辑器写入两个必填值。为 `POSTGRES_PASSWORD` 和 `CONVERTER_TOKEN` 分别生成不同的随机值。避免把明文放入命令历史、仓库或工单。核对终端环境变量没有覆盖文件中的项目名、镜像和凭据。

以同一 NAS 上运行的 HTTPS 反向代理为例，按 [Nginx 模板](../deployment/nginx-edm.conf.example) 设置以下项目。模板使用 `edm.example.internal` 和端口 `8000`。请同步修改两处 `server_name`、308 跳转地址、证书与私钥路径，并将 `proxy_pass` 改为实际回环地址。检查代理配置通过后再加载。

| 项目 | 核对条件 |
| --- | --- |
| 域名与证书 | 域名解析到代理，证书覆盖实际域名且受客户端信任。通过 HTTPS 标准端口访问。 |
| 上游 | 使用 `http://127.0.0.1:18080`。若代理本身在另一个容器内，须单独配置受限的网络通路，容器回环地址指向它自己。 |
| 代理头 | 传递原始 Host，覆盖 `X-Forwarded-Proto` 为 `https`。仅在可信代理独占上游入口时启用 `EDM_TRUST_PROXY`。 |
| 登录来源 | 填一个与允许主机名匹配的 HTTPS 来源，不带路径、显式端口、通配符或尾斜线。保留 `127.0.0.1` 供容器健康检查。 |
| 上传与超时 | 按模板核对请求体上限、读写超时和缓存设置。不要把数据库、转换服务或 NAS 管理端口开放给业务用户。 |

## 4. 首次建库与启动

先检查解析结果。避免打印完整的 Compose 配置，其中可能包含密码。

```sh
docker compose config --quiet
docker compose config --images
docker compose config --services
docker compose ps -a
```

确认项目下没有旧容器和已有数据卷。运行目录不含构建源码，初始化前须在当前 Docker 引擎中核实第 2 节的镜像标签与 ID。数据库使用 Compose 指定的 PostgreSQL 镜像。若该镜像尚未就绪，执行 `docker compose pull db` 并核对结果。

通过受限渠道准备首位管理员的初始密码文件。文件仅含一行 12 至 128 位强密码，使用 UTF-8，大小不超过 1024 字节。限制其他用户访问，同时确认容器用户 UID 10001 能读取该文件。用实际登录名、显示名称和密码文件绝对路径替换以下占位值。

```sh
sh deployment/initialize-instance.sh \
  '<登录名>' '<显示名称>' '/<受限目录>/<密码文件>'
```

只在脚本明确提示首位管理员创建成功后继续。若报错，先检查数据库、卷归属和密码文件权限，勿重复初始化或删除已有卷。执行最后一条健康检查时，请将示例域名替换为实际域名。

```sh
docker compose up -d --no-build --pull never --wait --wait-timeout 180
docker compose ps
docker compose exec -T web python manage.py check
docker compose exec -T web python manage.py migrate --check
curl -fsS https://edm.example.com/healthz
```

## 5. 验证与交接

1. 检查 `db`、`web`、`worker`、`index-worker`、`engineering-worker`、`converter` 六个服务均健康。确认系统检查通过、无待迁移项，健康响应含 `status=ok`、`database=true`、`maintenance=false`。
2. 从实际 HTTPS 域名登录，检查证书、页面版本和首次改密。改密成功后按安全制度清理初始密码文件。若来源校验失败，回到第 3 节检查域名和代理头，不关闭安全校验。
3. 在管理区维护公司、部门、用户组、岗位和资料授权。仅在隔离环境用非敏感资料验证建档、检入、审核、批准、发布及权限边界。确认生产岗位只能查阅有权访问的当前正式版。
4. 进入「管理 → 备份与恢复 → 立即备份」，选择全量。备份期间会短暂停写。待任务结束后核对编号、时间、文件数和「已校验」状态。按需设置自动计划，保存后检查「下次自动备份」。
5. 在已校验的恢复点执行「恢复演练」。需保留逐项差异时选择「隔离恢复」，核对账号、授权、图纸与附件，不切换当前库。导出完整加密包或全部分卷到独立设备，另行保管应用卷中的 `/data/secret.key`、版本镜像、运行配置、代理与证书恢复材料。

最后检查文件完整性。以下命令仅做核查，请确认返回结果中 `errors` 为空。

```sh
docker compose exec -T web python manage.py verify_integrity
```

记录版本、镜像 ID、检查结果和演练范围。健康检查通过仅说明当前服务可用。正式使用前还须验证目标硬件容量、真实业务流程、CAD 兼容性、独立恢复能力及本环境的升级与回退方案。发生异常时保留卷和日志，先确认数据状态，不使用删除卷的方式排障。

## 6. 公开版的恢复范围

恢复时须关闭试用和演示模式，保留唯一一条成功的首位管理员建库记录（`account.bootstrap`），且不能带有旧站清理标记。请保留生成备份时的镜像和有效密钥。系统逐项核对程序文件，即使版本号相同，重新构建的镜像也可能无法匹配。

禁止用公开版接管其他站点或导入其历史恢复点。外部存储发现与自动复制依赖额外的主机服务，公开仓库不提供该服务。独立设备留存请使用完整加密导出。
