"""Generate an installable, local example plugin without executing any downloaded code."""

from importlib.metadata import distribution
from pathlib import Path
import re


def build_plugin(parent, name):
    """Create a new Apache-2.0 plugin project. Refuse existing paths and invalid names."""
    if not isinstance(name, str) or not re.fullmatch("[a-z][a-z0-9]{1,30}(-[a-z0-9]+)*", name):
        raise ValueError("Use a lowercase, hyphen-separated name")
    module = "arcloom_" + name.replace("-", "_")
    template = Path(__file__).resolve().parents[2] / "LICENSE"
    if not template.is_file():
        package = distribution("arcloom-config")
        template = next(item.locate() for item in package.files or ()
                        if str(item).replace(chr(92), "/").endswith(".dist-info/licenses/LICENSE"))
    license_text = template.read_text(encoding="utf8")
    if "Apache License" not in license_text or "Version 2.0" not in license_text:
        raise ValueError("Missing Apache-2.0 template")
    project = Path(parent) / ("arcloom-" + name)
    project.mkdir()
    (project / "LICENSE").write_text(license_text, encoding="utf8")
    (project / "pyproject.toml").write_text(f"""[build-system]
requires = ["setuptools>=77.0.3"]
build-backend = "setuptools.build_meta"

[project]
name = "arcloom-{name}"
version = "0.1.0"
requires-python = ">=3.9"
readme = "README.md"
license = "Apache-2.0"
license-files = ["LICENSE"]
dependencies = ["arcloom>=0.1.11,<0.2"]

[project.entry-points."arcloom.plugins"]
{name} = "{module}:plugin"

[tool.setuptools]
py-modules = ["{module}"]
""", encoding="utf8")
    (project / (module + ".py")).write_text(f'''from arcloom import Plugin
from arcloom.contracts import Tool, ToolSpec


def lookup(arguments, invocation):
    return {{"example": True}}


def install(ctx):
    ctx.add_tool(Tool(ToolSpec("{module}", "Read a sample", ()), "1", lookup, effect="read"))


plugin = Plugin("{name}", "1", install)
''', encoding="utf8")
    (project / "test_plugin.py").write_text(f'''import unittest
from arcloom.contracts import ToolCall
from arcloom_config.contracts import check_tool_plugin


class PluginContract(unittest.TestCase):
    def test_installed_entry(self):
        check_tool_plugin("{name}", ToolCall("{module}", {{}}),
                          lambda obs: obs.result == {{"example": True}}, released=lambda: True)
''', encoding="utf8")
    (project / "README.md").write_text(f"""# arcloom-{name}

Python 3.9+ · 版本 0.1.0 · [{module}.py]({module}.py) 提供只读示例工具。

## 安装

在同级目录放置 arcloom 和 arcloom-config，然后在本目录执行 `python -m pip install ../arcloom ../arcloom-config .`。

## 快速开始

```python
from {module} import lookup
print(lookup({{}}, None)["example"])
```

预期输出为 `True`。

## 使用说明

将 `"{name}"` 放入 Profile 的 plugins 元组，由宿主按名称装载。

## 测试与验证

安装后执行 `python -m unittest -v test_plugin`，预期一项通过。

## 许可证

[Apache-2.0](LICENSE)
""", encoding="utf8")
    return project
