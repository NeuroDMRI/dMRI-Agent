# SlicerAgent 教材回归测试

这套脚本用于在 macOS 上复核安装版 SlicerAgent。每节对应一个主要任务，另有补充请求。输入原文在 `prompts.json`，每次实际发送的文字、版本及运行条件在对应的 `events.json`。

## 查看已有证据

从仓库根目录执行 `.venv/bin/python -B tests/book_audit/report.py`，可离线重建 `dist/book-audit/README.md`、历次运行清单、逐次时间线、CSV 和汇总 JSON。原始事件需保留在 `dist/book-audit/runs/<id>/events.json`。程序同时检查 SLICER_CASES 中的目录、各节文字与插图。各任务按启动时间取最近一次，包含失败、部分完成和中断。每节的检查方法在对应的 Python 文件中。

## 在安装版重复运行

这会调用当前配置的 Flash 服务并消耗用量。仅用于已授权共享的公开或合成教学材料。脚本对独立测试窗口的图像共享及限定的查询自动确认。请勿在含患者数据的场景中复用。每批使用不同的本地工作目录和状态目录，但 Slicer Python 和 Shell 仍有当前账户权限。

1. 本机需有 `/Applications/Slicer.app`、已注册的 SlicerAgent、配置好的 Flash 和所需模块。扩散任务使用 SlicerDMRI。样例清单见 `dist/book-audit/samples.json`。文件应预先准备在 `.cache/book-audit/fixtures`，扩散参考输出在同级 `diffusion` 目录。联合重建从本机公开的 `~/Documents/Slicer Sample Data/hymCT.mrb` 提取体数据。测试数据、应用设置和密钥均不包含在安装包中。
2. 在 `.cache/book-audit/` 新建一份未使用过的批次文件，例如 `repeat01.json`，写入 `[{"case":"3.2","id":"3.2-repeat01","max_calls":45}]`。批次名仅用英文字母和数字，记录 ID 也需唯一。用 `.venv/bin/python -B tests/book_audit/start.py repeat01` 启动。单个批次依次运行，前一任务结束时读取结果，再准备下一任务。
3. 当出现 `repeat01.pending` 时，检查其中的完整参数和当前任务。将 `yes` 或 `no`、一个空格和该条请求的 hash 写入 `repeat01.decision`。过期或不匹配的决定无效。若任务需要新信息，测试会停下并保留请求。修改输入后作为新记录运行。
4. 离线生成报告。交付前应另外核对命令的路径、日志和截图。自动替换的敏感字段不能保证完成医学数据脱敏。

## 本地对照

- `PYTHONPATH=. .venv/bin/python -B tests/book_audit/mask_probe.py` 通过已安装的 SlicerDMRI 实测标签输出类型。测试既有不匹配的节点、错误的新建类型、正确的新建类型及自动推断。
- `/Applications/Slicer.app/Contents/MacOS/Slicer --testing --no-splash --python-script "$PWD/tests/book_audit/display_probe.py"` 验证体绘制、图符、扩散切片导航和操作限制。
- `.venv/bin/python -B tests/panel_smoke.py` 与加上 `--hybrid` 的第二次运行使用本地模型替身，验证面板和工具组合。真实 Flash 测试另见安装版记录。
