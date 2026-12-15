# arcloom-config

将带版本的 JSON 配方装配成 Profile。通过 Python SDK 和本机 Studio 选择已登记的 Harness，评测候选，按锁发布或回退。

**Python 3.9+** · [版本 0.1.5](pyproject.toml) · [源码](src/) · [ArcLoom 内核](https://github.com/ArcLoomHQ/arcloom) · [Apache-2.0](LICENSE)

## 安装

需要 ArcLoom 0.1.15 及以上的 0.1 系列。在 [ArcLoomHQ](https://github.com/ArcLoomHQ) 下检出以下依赖仓库，与本仓库放在同一级目录。安装命令包含下方示例和测试所需的本地组件。

[arcloom](https://github.com/ArcLoomHQ/arcloom)、[arcloom-shipping](https://github.com/ArcLoomHQ/arcloom-shipping)、[arcloom-single-tool](https://github.com/ArcLoomHQ/arcloom-single-tool)、[arcloom-documents](https://github.com/ArcLoomHQ/arcloom-documents)、[arcloom-context](https://github.com/ArcLoomHQ/arcloom-context)、[arcloom-json-state](https://github.com/ArcLoomHQ/arcloom-json-state)、[arcloom-retry](https://github.com/ArcLoomHQ/arcloom-retry)

激活虚拟环境，在本仓库根目录执行。

```shell
python -m pip install ../arcloom ../arcloom-shipping ../arcloom-single-tool ../arcloom-documents ../arcloom-context ../arcloom-json-state ../arcloom-retry .
```

## 快速开始

选择已安装的物流场景，核对实际查单次数。将以下代码保存到临时目录下的 `demo.py`，用当前环境执行 `python demo.py`。

```python
from arcloom.contracts import Task
from arcloom_config import assemble

recipe = {"schema": 1, "revision": "v1", "profile": "shipping"}
with assemble(recipe) as app:
    result = app.profile.build().run(Task("q", "Where is ORD-1001?"))
    print(app.lock["revision"], result.status, result.tool_calls)
```

预期输出

```text
v1 completed 1
```

## 使用说明

`Rollout` 位于 arcloom_config.rollout。install 先完成候选验证，再切换新请求。正在使用的 lease 仍持有旧版，最后一个使用者退出后才关闭资源。传入旧配方及其锁可回退。close(timeout) 停止接收新请求并等待已有租约，超时返回 False。阻塞清理回调仍需自行限制耗时。

### 开发者自查

编辑器可关联 [schema.json](schema.json) 进行初步检查。扩展包通过 `arcloom_config.contracts.verify(recipe, task, check)` 在相同锁下执行两次，验证运行编号、完整事件序列与业务断言。只对可重复的测试环境运行。Prompt 将可信策略、场景说明与原任务指令分层保存，digest 可纳入实验版本，不改变用户问题。

### 升级配置锁

`python -m arcloom_config examples/shipping.json --preview` 只查看元数据，不创建插件或请求模型。`overlay(base, override)` 按顺序合并额度等映射，选择器和数组整体替换。`assemble(..., allowed={"arcloom-shipping"})` 可限制已声明入口的发行包来源，显式 registry 由调用方信任。生产环境须另外限制依赖安装与执行权限。指纹追踪选中的包与无条件依赖，额外依赖用 requires 显式指定。旧锁在审核环境变化后另存新版，勿覆盖历史锁。

以下命令分别用于保存锁、按锁运行和切换场景。

```shell
python -m arcloom_config examples/shipping.json --save-lock orders.lock.json
python -m arcloom_config examples/shipping.json "Where is ORD-1001?" --lock orders.lock.json
python -m arcloom_config examples/documents.json "Can I return unopened items?"
```

两个离线任务各查一次。锁文件以独占方式创建。将新配方另存并更换 revision，保留旧配方与锁即可回退。锁校验规范化 JSON 的 SHA-256、选中实现、插件 API、工具版本和环境中的 ArcLoom 发行包版本。第三方包可在 requires 字典里按发行名精确指定版本。回退时先恢复对应安装环境。锁不包含密钥、正文或可执行代码，不能替代制品签名。修改环境中的模型或数据版本时请升级 revision。

必填 schema=1、revision、profile。可选 limits 覆盖局部额度。model、loop、strategy、executor、state_store、context_builder、retry_policy、context_policy 选择一个组件。loop 与 strategy 互斥。context 可直接传入上下文管线 JSON。plugins、tools、extensions、finish_checks 为有序数组，省略时继承，提供时整体替换，空数组清空。列表项支持 enabled=false。access 与 tree_limits 对应内核工具权限及跨运行额度。

`with assemble(read(path), expected=read(lock)) as app:` 作用域内使用 `app.profile.build(trace).run(task)`。插件装配在实际运行时执行。检查模式验证选择器、工厂和声明的服务依赖，不启动领域工具。配方可加载已安装 Python 代码，仅接受可信文件。请从环境变量读取凭据。

选择器可为名字或 `{"name":"demo","version":"1","options":{}}`。profile、plugins、strategy 沿用 arcloom.profiles、arcloom.plugins、arcloom.strategies，其余从 arcloom.components.字段名 加载 `Factory(slot, version, create)`。工厂使用关键字选项创建实例，装配中断或退出作用域时逆序关闭。也可在 Python 中用 `registry={("model", "demo"): Factory("model", "1", Echo)}` 注入。完整替换与回退示例见 [测试](tests/test_config.py)。

[完整例子](examples/checked.json) 还需安装 arcloom-json-state、arcloom-retry。调用 `python -m arcloom_config examples/checked.json "Where is ORD-1001?"` 后核对本机 results/state 中的状态快照。已有选择器包括 loop 的 tools、single-tool，finish_checks 的 tracking、citation，executor 的 local 和独立包提供的 process，模型可通过 arcloom-router 选择 chat、routed-chat。可选包随使用端安装。context 选择带分页工具的卸载器时会注册读取工具，权限仍由 access 最终决定。

### 继承、输入和发布审核

用 `read_recipe(path, {"limits": {"steps": 2}})` 读取配方。`extends` 指向同一入口目录树内的父 JSON，最多 32 层。沿父文件、当前文件、运行参数依次合并。预算、依赖、上下文和输入映射按键覆盖，列表及组件选择器整体替换。循环和越界路径在创建组件前被拒绝。CLI 同样走这个入口，锁文件仍用 `read_lock`。

`"inputs": {"prompt": "prompt.md", "skill": "skills/demo/SKILL.md"}` 中的路径相对入口目录。每次装配重新读取原始字节计算摘要，锁只显示标签和指纹。只登记可信的只读输入。要锁定外部服务版本，另在模型配置中声明版本。`preview(recipe)["evidence"]` 记录选中组件与宿主的安装内容摘要、版本、许可。经独立审核后把批准表作为 `approved=` 参数交给 `assemble`，配合 `allowed=` 限定入口包名，传 `expected=` 核对完整锁。不得直接把运行时刚生成的表用作批准依据。校验针对安装目录，不能替代下载时的签名验证。旧锁应在旧版本保留，升级后审查差异再生成新锁。

### 第三方工具插件自测

`arcloom_config.contracts.check_tool_plugin(plugin, call, accepts, released=..., providers=...)` 在独立测试数据上装配一个只读工具插件。传入依赖提供者元组、核对观察值的函数及检查所有资源已释放的函数。它验证缺失依赖、后继装配异常、拒绝访问、两次顺序执行及两个同时存活的运行。[完整样例](tests/test_tool_contract.py)。测试会执行工具四次，须使用隔离的只读样例。

### 从只读插件起步

`from arcloom_config.scaffold import build_plugin` 后调用 `build_plugin(parent, "demo-notes")`，生成带 Apache-2.0 许可、入口、安装说明和并发契约测试的独立项目。`parent` 是已存在的开发目录。同名项目存在时拒绝写入。安装后从包目录外运行测试，才会验证安装的入口。模板不会创建远程仓库或上传发行包。

### 0.1.5 · 同一份定义用于配置、SDK 和本机 Studio

原有 `schema=1` 配方继续可用。新版本修正了用 `strategy` 替换旧循环时丢弃策略的问题。升级后应重新审查并生成锁。下面的 [Catalog](src/arcloom_config/catalog.py) 把可以交给业务人员的有限选择与开发者维护的配方分开。

```python
import json
from arcloom.contracts import Task
from arcloom_config.catalog import Catalog, Choice, Preset, Setting

retry = Setting("retry", "临时故障", (
    Choice("off", "直接失败", {}),
    Choice("once", "允许重试一次", {"retry_policy": "transient"}),
))
base = {"schema": 1, "revision": "orders-1", "profile": "shipping"}
catalog = Catalog([Preset("desk", "1", "查单", base, (retry,))])
doc = catalog.select("desk", "1", retry="once")
loaded = catalog.loads(json.dumps(doc))
lock = catalog.lock(loaded)
result = catalog.run(loaded, Task("a", "Where is ORD-1001?"), expected=lock)
print(result.status, result.tool_calls, lock["definition"] == doc)
```

```text
completed 1 True
```

- 每个 `Preset` 按名称和版本唯一登记。每个 `Setting` 的第一项是默认选项。受信的 `Choice.patch` 只能设置组件，不能从页面传入授权、预算、文件路径或导入路径。不同设置不得争用同一位置。提交的定义必须包含全部选择。候选可切换到目录里的其他方案，所以一个工作区只登记允许该人群试用的方案。
- `registry=` 可传入现有的 Profile 或工厂。受管驱动在可信代码中用 `Managed` 绑定后再登记。`defaults=` 接受 `arcloom.host.Defaults`。发行包限制沿用 `allowed=` 和 `approved=`。依赖外部包的本地工厂需要在配方的 `requires` 中列出依赖版本。修改调用方持有的实现、权限规则或判分条件时，分别更新实现版本、策略修订和评测修订。
- `catalog.preview(doc)` 只查声明与安装信息。`catalog.open(doc, expected=lock)` 在 `with` 范围内提供 `Assembly`，退出时关闭资源。锁包括定义、登记摘要、原装配锁和实际宿主指纹。`catalog.run` 可传递 `control`、`trace` 和检查点选项。锁由可信端保管。摘要用于比对内容，不能证明签名或授权。

### 运行订单工作区

先按本页安装同级依赖，再安装 [arcloom-evals 0.1.3](https://github.com/ArcLoomHQ/arcloom-evals/tree/cc62579cfd9bff4d30f7361d9dbb5403e4232bc0)。它只供这个示例使用，内核和配置包都不导入评测器。下文假设评测仓库与本包位于同一级目录。演示不使用密钥或付费接口。

```shell
python -m pip install ../arcloom-evals
python examples/verify_desk.py
```

```text
validation 1 3 3
pinned 2 0 2
held-out 0 1
restored 3 stale rejected
```

在三个终端分别运行一行，共用一份本地数据库。`--open` 自动打开对应的私有链接。保留终端，结束时按 Ctrl+C。

```shell
python examples/harness_desk.py --db results/orders.sqlite --role builder --open
python examples/harness_desk.py --db results/orders.sqlite --role publisher --open
python examples/harness_desk.py --db results/orders.sqlite --role user --open
```

1. 搭建者选择“证据查单”和“允许重试一次”。试跑草稿，再提交评测。也可执行“搜索候选”，在应用预设的两个组合中比较。基线通过 1/3，两个候选分别通过 2/3、3/3。这里故意设置了超时和未经查证就作答的模型。
2. 审批者刷新，核对得分与配置后发布。使用者提交 `Where is ORD-1001?`。新版本仍只查一次，模型请求从 2 次变为 0 次。审批者可按历史记录回退，旧提案不会重新获得批准。
3. 搭建者导出 JSON。用导出的路径替换下一段的 `examples/verified.json`，也可以先用仓库的同一份示例。先保存锁，再按锁复跑。已有文件不会被覆盖。

```shell
python examples/run_definition.py examples/verified.json "Where is ORD-1001?" --save-lock results/orders.lock.json
python examples/run_definition.py examples/verified.json "Where is ORD-1001?" --lock results/orders.lock.json
```

两个命令都输出 `completed 0 1 Order ORD-1001 is in transit.`。只修改选择后使用旧锁，会触发 `Harness lock mismatch`。

### 在自己的产品里接入

[订单应用](examples/harness_desk.py) 演示如何创建 [Releases](src/arcloom_config/releases.py)。先给出本机 SQLite 路径、可信目录、`policy` 版本、评测函数和可选的优化器白名单。`start` 只初始化空库。`run` 每次取当前锁，`lease(release=...)` 可由可信宿主为原任务指定历史代次。每个请求单独装配与释放资源。旧包不在当前环境时应在保留的版本环境中恢复。

`propose` 和 `optimize` 只保存验证集判定。`Comparison` 的通过数必须严格提升，且不得有退化。`publish` 读取已保存的证据，`restore` 复核历史锁。二者都需要宿主的 `approve(receipt)` 对本次凭据明确返回 `True`，并在事务内确认父代次没有变化。审批回调应立即返回，不要在回调内重新写入同一数据库。示例把审批按钮交给单独的发布进程。模拟审批和定稿后才使用的留出题见[验收脚本](examples/verify_desk.py)。

[Studio](src/arcloom_config/studio.py) 只监听 `127.0.0.1`。每个进程启动时固定角色，启动链接包含会话凭据。请勿分享链接。使用者只能运行发布版，搭建者可试跑和提案，审批者可发布和回退。`trial_control` 缺省关闭试跑。接入真实业务前，应使用独立的只读环境、可信身份和资源授权，保护数据库和安装目录。能启动本机审批进程的人能自行选择角色。当前示例不提供企业登录、分布式仲裁、任意代码隔离或副作用补偿。

## 测试与验证

在仓库根目录运行[测试用例](tests/)。

```shell
python -m unittest discover -s tests -v
```

上面的快速示例和回归测试不需要远程模型凭据。提交问题时请附上 Python 版本、最小输入和预期结果，并删去本地凭据与用户数据。

## 许可证

本项目采用 [Apache License 2.0](LICENSE)，SPDX 标识为 `Apache-2.0`。
