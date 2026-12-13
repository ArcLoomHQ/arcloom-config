# arcloom-config

可信 JSON 配方 → 版本和依赖检查 → 有作用域的 Profile → 运行。安装同级目录里的内核和示例领域后，在本仓库运行。

```shell
python -m pip install ../arcloom ../arcloom-shipping ../arcloom-documents ../arcloom-single-tool ../arcloom-context .
python -m arcloom_config examples/shipping.json --save-lock orders.lock.json
python -m arcloom_config examples/shipping.json "Where is ORD-1001?" --lock orders.lock.json
python -m arcloom_config examples/documents.json "Can I return unopened items?"
python -m unittest discover -s tests -v
```

两个离线任务各查一次。锁文件以独占方式创建。将新配方另存并更换 revision，保留旧配方与锁即可回退。锁校验规范化 JSON 的 SHA-256、选中实现、插件 API、工具版本和环境中的 ArcLoom 发行包版本。第三方包可在 requires 字典里按发行名精确指定版本。回退时先恢复对应安装环境。锁不包含密钥、正文或可执行代码，不能替代制品签名。修改环境中的模型或数据版本时请升级 revision。

必填 schema=1、revision、profile。可选 limits 覆盖局部额度。model、loop、strategy、executor、state_store、context_builder、retry_policy、context_policy 选择一个组件。loop 与 strategy 互斥。context 可直接传入上下文管线 JSON。plugins、tools、extensions、finish_checks 为有序数组，省略时继承，提供时整体替换，空数组清空。列表项支持 enabled=false。access 与 tree_limits 对应内核工具权限及跨运行额度。

`with assemble(read(path), expected=read(lock)) as app:` 作用域内使用 `app.profile.build(trace).run(task)`。插件装配在实际运行时执行。检查模式验证选择器、工厂和声明的服务依赖，不启动领域工具。配方可加载已安装 Python 代码，仅接受可信文件。请从环境变量读取凭据。

选择器可为名字或 `{"name":"demo","version":"1","options":{}}`。profile、plugins、strategy 沿用 arcloom.profiles、arcloom.plugins、arcloom.strategies，其余从 arcloom.components.字段名 加载 `Factory(slot, version, create)`。工厂使用关键字选项创建实例，装配中断或退出作用域时逆序关闭。也可在 Python 中用 `registry={("model", "demo"): Factory("model", "1", Echo)}` 注入。完整替换与回退示例见 [测试](tests/test_config.py)。


[完整例子](examples/checked.json) 还需安装 arcloom-json-state、arcloom-retry。调用 `python -m arcloom_config examples/checked.json "Where is ORD-1001?"` 后核对本机 results/state 中的状态快照。已有选择器包括 loop 的 tools、single-tool，finish_checks 的 tracking、citation，executor 的 local 和独立包提供的 process，模型可通过 arcloom-router 选择 chat、routed-chat。可选包随使用端安装。context 选择带分页工具的卸载器时会注册读取工具，权限仍由 access 最终决定。
