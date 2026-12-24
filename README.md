# EDM · 工程图纸与文档管理

EDM 是面向研发、文控和生产岗位的中文 Web 应用。设计人员在同一份档案中检入图纸、保留修订历史，审核与批准绑定送审时的文件快照。文控发布后，生产人员只能查阅获授权的当前正式版。

**源码版本 0.77.0**　·　[飞牛 NAS 部署指南](docs/NAS-DEPLOYMENT.md)　·　[容器配置](compose.yaml)　·　[依赖清单](requirements.lock)

## 使用手册

| 文档 | 在线阅读 | 下载 PDF | 下载离线 HTML |
| --- | --- | --- | --- |
| EDM 操作手册 | [阅读 PDF](manual/EDM-User-Guide.pdf) | [下载 PDF](https://github.com/littlebigpanda/edm/raw/refs/heads/main/manual/EDM-User-Guide.pdf) | [下载离线 HTML](https://github.com/littlebigpanda/edm/raw/refs/heads/main/manual/EDM-User-Guide.html) |
| 飞牛 NAS 部署说明 | [阅读 PDF](manual/EDM-fnOS-Deployment.pdf) · [查看安装步骤](docs/NAS-DEPLOYMENT.md) | [下载 PDF](https://github.com/littlebigpanda/edm/raw/refs/heads/main/manual/EDM-fnOS-Deployment.pdf) | [下载离线 HTML](https://github.com/littlebigpanda/edm/raw/refs/heads/main/manual/EDM-fnOS-Deployment.html) |

**飞牛 NAS 部署说明仅适用于全新独立空站。** 已有数据的站点请勿执行首次初始化。

操作手册的两种格式共用 62 个操作主题和 22 幅图解。PDF 共 64 页，可点击目录跳转。将 [HTML 文件](manual/EDM-User-Guide.html) 保存到电脑后用浏览器打开，按 `/` 搜索岗位、操作或页码，按 `Esc` 清空搜索。手机上点「目录与搜索」。图解已嵌入文件，可离线阅读。

| 想完成的操作 | 手册页码 |
| --- | --- |
| 首次登录、公司与用户、分组授权 | 3–8 |
| 查阅正式图、建档检入、企业图框与成套识别 | 9–27 |
| 审批发布、签收换发、工程协作与常见问题 | 28–38 |
| DWG 拆图、合订 PDF 拆页、CAD 版本对比 | 39–54 |
| 备份、恢复演练、附件修复与失败重试 | 55–64 |

## 从一张图纸开始

1. **建立档案**　选择资料区、图号和分类，登记旧图号，上传原件和配套文件。图框识别提供候选值，建档前应逐项核实。
2. **检出与检入**　检出后在桌面 CAD 软件编辑，检入生成新迭代。同名文件不会覆盖历史原件。
3. **审核与发布**　送审时固定附件和属性，依次审核、批准，再由文控发布。新修订仍在审批时，生产继续使用上一份有效正式版。
4. **分发与追溯**　按接收人签收、回收与换发受控副本。发生问题时记录图面位置、处理意见与确认结果。

## 主要功能

| 模块 | 可完成的工作 |
| --- | --- |
| 图纸文档库 | 组合检索、正文索引、版本对比、附件复用、批量入库和迁移预演 |
| 图框与套图 | 标题栏核对、模板复核、检查漏页与重号、合订 PDF 拆页、独立二维 DWG 拆图 |
| 浏览与核对 | 查看 PDF、常见 STEP 模型和受支持的 DWG/DXF 矢量预览 |
| 工程协作 | 审批、期限提醒、图纸问题、工程变更、固定版本的物料与 BOM 关联 |
| 系统管理 | 按岗位、用户组和资料区授权，查询审计，管理全量与文件增量备份、隔离恢复和失败重试 |

## 在 NAS 上部署

目标平台为 Linux x86-64。使用 Docker Compose、PostgreSQL 17、Python 3.12 和 Django，前端由 Vue 3 与 TypeScript 构建。反向代理负责 HTTPS。构建时会下载镜像和依赖，业务系统无需在线加载前端资源。

```sh
git clone https://github.com/littlebigpanda/edm.git
cd edm
```

请先阅读[独立空站安装步骤](docs/NAS-DEPLOYMENT.md)，核对项目名、空卷、镜像标签、域名和证书。运行目录与构建目录分开，使用独立的数据库密码、转换服务令牌和首位管理员密码。仓库没有预置登录账号。

**已有数据的站点不要执行首次初始化。** 升级前应核实本站版本、配置与恢复点，在隔离环境验证候选和回退方案。请勿将私密配置、业务原件、备份包、密钥或操作日志提交到 Git。

## 源码导航

| 路径 | 内容 |
| --- | --- |
| [edm/core](edm/core) | 文档、用户、授权、审批、图框识别、备份与审计 |
| [edm/engineering](edm/engineering) | 物料、BOM、工程变更与分发 |
| [edm/manufacturing](edm/manufacturing) | 制造配置、领用与返工流程 |
| [web/src](web/src) | 中文界面、阅读器与管理页面 |
| [scripts](scripts) | 前端构建、格式转换、索引辅助、备份和恢复工具 |
| [deployment](deployment) | 空库初始化、代理模板、DWG 工具和可选 CAD 节点配置 |
| [Dockerfile](Dockerfile) | 多阶段构建与运行环境 |

## 适用范围

- 图纸预览和自动识别用于辅助核对。制造尺寸、字体线型、外部参照与装配依赖仍需通过原生 CAD 和受控资料核实。
- 制造流程需按实际制度验证。ERP 对接默认关闭。商业 CAD 节点须自行具备相应软件、环境和授权。
- 公开版不含业务数据、历史账号、站点专用升级工具、外部存储发现服务或内部运维记录。恢复需使用配套的应用版本、有效密钥与独立目标环境。
- 字体来源与许可见 [Noto Sans SC](edm/core/fonts/SOURCE.json) 和 [OFL](edm/core/fonts/OFL.txt)。DWG 解析依赖见 [ACadSharp 许可](deployment/dwg/ACadSharp-LICENSE.txt)。
