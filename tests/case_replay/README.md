# 重跑说明

本目录收录这次实测使用的脚本。脚本使用 SlicerAgent 项目的模块、模型配置和本地已缓存的公开测试 CT。

## 在线回归

在项目根目录运行下列命令。输出路径必须是新目录。命令会使用 SlicerAgent 已配置的 DeepSeek 官方账户，产生 API 调用费用。测试会创建一个独立的 Slicer 实例和临时病例库，仅在该测试场景中自动批准病例读写。省略 --live 只生成本地基线。

    .venv/bin/python -B tests/case_replay/live_cases.py --live --out /private/tmp/slicer-case-replay-072

## 独立打开复核

这部分不调用模型。从在线测试输出目录读取 saved2.json 的 history 字段，按 version 将 cases/<revision>/scene.mrb 文件分别复制为临时目录下的 V1.mrb 和 V2.mrb，并将输出目录中的 ready.json 复制到该目录。设置 CASE_TEST_RUN 为该目录的绝对路径，CASE_TEST_ROOT 为 SlicerAgent 源码根目录，SLICER_AGENT_CASES_DIR 为测试目录下的空病例库路径。将 CHECK_VERSION 分别设为 1 和 2，每次启动新的测试实例运行下列命令。

    /Applications/Slicer.app/Contents/MacOS/Slicer --testing --ignore-slicerrc --disable-settings --no-splash --python-script "$PWD/tests/case_replay/verify_fresh.py"

还原测试只在内存中修改分割。原始病例及模型密钥不在脚本中。
