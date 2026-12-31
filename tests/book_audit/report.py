"""Offline book audit. Read instrumented panel receipts without sending any model requests."""

from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.slicer_cases import slicer_case

REPORT = ROOT / "dist/book-audit"
RUN = REPORT / "runs"
CASE_DIR = ROOT / "protocols/SLICER_CASES/code_templates"
BOOK = json.loads((CASE_DIR / "source-map.json").read_text())
EXTRA = {
    "1.1a": "软件、系统和语言",
    "1.1b": "数据格式与界面",
    "1.2a": "数据获取说明",
    "1.3a": "合成 DICOM 乱序导入",
    "2.4p": "颅骨和血肿联合重建",
    "2.7a": "比例尺",
}
NAMES = {k: v["title"] for k, v in BOOK["cases"].items()} | EXTRA
TEXT = {"1.1a", "1.1b", "1.2a"}
STATUS = {
    "pass": "通过",
    "partial": "部分通过",
    "fail": "未通过",
    "blocked": "缺依赖",
    "pending": "未完成",
    "read": "已答复",
    "unverified": "仅记录",
}


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def save(p, data):
    p.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def esc(value):
    return str(value).replace("|", "／").replace("\n", " ").strip()


def plain(s, n=128):
    return esc(s).replace("`", "'")[:n]


def tool_count(d):
    return sum(not e.get("not_started") for e in d["events"])


def status(d, all_runs):
    if not d.get("completed"):
        return "pending"
    val = d.get("validation", {}).get("verdict", "unverified")
    if d.get("case") in TEXT:
        if d["answer"] and all(
            x["name"]
            in {
                "slicer_case",
                "slicer_manual",
                "load_protocol",
                "load_protocol_resource",
            }
            for x in d["events"]
        ):
            return "read"
    if d.get("case") in {"2.4", "2.4p", "2.6"}:
        targets = set(d.get("ct_masks", {}))
        required = (
            {"skull", "hematoma_candidate"}
            if d["case"] == "2.4p"
            else {"skull"}
            if d["case"] == "2.6"
            else {"hematoma_candidate"}
        )
        if targets != required:
            return "partial" if targets else "fail"
        if d["case"] == "2.4p":
            ref = {}
            for k in ("2.4", "2.6"):
                for name, run in all_runs.items():
                    if (
                        run["case"] == k
                        and run.get("validation", {}).get("verdict") == "pass"
                        and run.get("inputs_unchanged")
                    ):
                        ref.update(run.get("ct_masks", {}))
            val = (
                "pass"
                if d["ct_masks"] == ref
                and d.get("inputs_unchanged")
                and d.get("finish") == "stop"
                else "partial"
            )
    if val == "pass":
        if (
            not d.get("inputs_unchanged", False)
            or d.get("stopped")
            or d.get("test_error")
            or not d.get("answer")
            or d.get("errors")
            or d.get("finish") not in ("stop", "finished", None)
        ):
            return "partial"
    return val


def summarize(name, d, all_runs):
    usage = d.get("usage", [])
    review = d.get("reviews", [])
    ev = d.get("events", [])
    methods = {x.get("callId") for x in review if not x.get("nested")}
    starts = [x for x in ev if not x.get("not_started")]
    receipts = [x for x in starts if x.get("end") is not None]
    bad = [x for x in ev if x.get("failed")]
    v = d.get("validation", {})
    decisions = Counter(x["decision"] for x in review)
    mode = d.get("approval_mode", "legacy")
    a = dict(
        id=name,
        case=d.get("case"),
        version=d.get("version"),
        mode=mode,
        model=d.get("model"),
        automatic_tool_choice=d.get("automatic_tool_choice", False),
        default_approval=d.get("default_approval"),
        verdict=status(d, all_runs),
        check=v.get("verdict"),
        finished=d.get("finish"),
        tools=len(starts),
        failed_tools=len(bad),
        missing_receipts=len(starts) - len(receipts),
        approval_reviews=len(review),
        decisions=dict(decisions),
        review_seconds=round(sum(x["elapsed"] for x in review), 2),
        view_consent=sum(
            x["name"] == "share_slicer_views" for x in d.get("approvals", [])
        ),
        confirmations=sum(
            x["name"] != "share_slicer_views" for x in d.get("approvals", [])
        ),
        missing_reviews=sum(x.get("call_id") not in methods for x in starts)
        if mode == "auto"
        else None,
        elapsed_s=d.get("elapsed_s"),
        manual_wait_s=round(
            sum(x["decision"] - x["t"] for x in d.get("approvals", [])), 1
        ),
        tokens=sum(x.get("totalTokens", 0) for x in usage),
        cached=sum(x.get("cachedTokens", 0) for x in usage),
        review_tokens=sum(
            x.get("totalTokens", 0) for x in usage if x.get("source") == "auto_review"
        ),
        main_calls=sum(x.get("source") != "auto_review" for x in usage),
        repeated_failures=len(bad) - len({x["name"] for x in bad}),
        unchanged=d.get("inputs_unchanged"),
        checks=v.get("checks", []),
        prompt=d["prompt"],
        log=f"runs/{name}/events.json",
        trace=f"runs/{name}/trace.md",
    )
    if mode == "auto":
        a["approval_conflicts"] = [
            e["call_id"]
            for e in starts
            if any(
                r["callId"] == e["call_id"] and r["decision"] in ("deny", "error")
                for r in review
            )
        ]
    return a


def trace(name, d, a):
    path = RUN / name
    lines = [
        f"# {d['case']}　{NAMES.get(d['case'], '')}",
        "",
        f"> {d['prompt']}",
        "",
        f"{d.get('Slicer')} · {d['model']} · {d['version']} · {STATUS[a['verdict']]}　[原始事件](events.json)　[回总表](../../README.md)",
        "",
        f"共执行 {a['tools']} 次工具调用，其中 {a['failed_tools']} 次出现错误。收到 {a['approval_reviews']} 条审批记录，评审耗时合计 {a['review_seconds']} 秒，评审用量 {a['review_tokens']:,} tokens。日志用量合计 {a['tokens']:,} tokens，含缓存。",
        "",
    ]
    if d.get("stopped"):
        lines += ["测试在等待输入或达到调用／时间限制时结束。以下是停止时的状态。", ""]
    if d.get("errors") or d.get("test_error"):
        lines += ["运行或测试异常见原始事件。", ""]
    lines += ["## 结果核对", ""] + ["- " + str(s) for s in a["checks"]]
    if d.get("ct_masks"):
        for k, m in d["ct_masks"].items():
            lines += [
                f"- {k}　{m['voxels']:,} 个体素，{m['layers']} 层，SHA-256 `{m['sha256']}`"
            ]
        if d["case"] == "2.4p":
            lines += [
                "- 联合请求分别与已通过单目标检查的掩膜比较。哈希一致只说明这次处理可复现。"
            ]
    if a["unchanged"] is not None:
        lines += [
            "- 预置体数据和几何读回"
            + ("一致" if a["unchanged"] else "有变化")
            + "。文件导入类案例的预置体数据可以为空。"
        ]
    lines += [
        "",
        "　".join(f"[{p.stem}]({p.name})" for p in sorted(path.glob("*.png"))),
        "",
    ]
    lines += [
        "## 操作时间线",
        "",
        "每个序号对应原始事件数组的一项。耗时按面板收到开始与返回事件的时间差计算。",
        "",
        "| 序号 | 开始秒 | 工具与操作 | 审批与简要理由 | 结果 | 秒 |",
        "|---:|---:|---|---|---|---:|",
    ]
    reviews = {t["callId"]: t for t in d.get("reviews", [])}
    for i, x in enumerate(d["events"], 1):
        rv = reviews.get(x.get("call_id"), {})
        act = x.get("args", {})
        op = (
            act.get("action")
            or act.get("module")
            or act.get("section")
            or act.get("view")
            or ""
        )
        if act.get("module") and act.get("action"):
            op += f" {act['module']}"
        reason = (
            rv.get("decision", "")
            + " "
            + rv.get("risk", "")
            + " "
            + rv.get("reason", "")
        )
        if rv.get("decision") == "ask":
            reason += "（转人工）"
        resp = x.get("result", "")
        if isinstance(resp, dict):
            msg = resp.get("detail") or resp.get("error") or ""
        else:
            msg = resp
        result = (
            "未执行"
            if x.get("not_started")
            else ("缺回执" if "end" not in x else "已返回")
        )
        if x.get("failed"):
            result = "报错　" + plain(
                str(msg).strip().splitlines()[-1] if msg else "见日志"
            )
        lines.append(
            f"|{i}|{x.get('t', '')}|{x['name']} {plain(op, 52)}|{plain(reason, 200)}|{result}|{x.get('seconds', '')}|"
        )
    lines += ["", "## 人工与图像共享确认", ""]
    for x in d.get("approvals", []):
        choice = {True: "同意", False: "拒绝", None: "等待期间状态改变"}.get(
            x.get("allow")
        )
        lines.append(f"- {x['t']} 秒　{x['name']}　{choice}")
    if not d.get("approvals"):
        lines += ["未记录人工确认。"]
    lines += [
        "",
        "## 模型回复原文",
        "",
        "以下文字仅供复核，可能包含错误或未完的说明。",
        "",
        "````text",
        d.get("answer", "").strip() or "没有收到最终文字。",
        "````",
        "",
    ]
    (path / "trace.md").write_text("\n".join(lines), encoding="utf-8")


def catalogue():
    entries = []
    for key, chapter in BOOK["cases"].items():
        for section in [key] + [
            s["title"].split(" ", 1)[0] for s in chapter["subsections"]
        ]:
            data = slicer_case(section=section)
            assert isinstance(data, str) and not data.startswith("[error]"), section
            entries.append(
                dict(section=section, lookup=True, chars=len(data), scenario=key)
            )
    assert len(entries) == 109
    figures = []
    for label, info in BOOK["figures"].items():
        p = CASE_DIR / f"figures/{label}{info['ext']}"
        assert hashlib.sha256(p.read_bytes()).hexdigest() == info["sha256"]
        figures.append(label)
    save(
        REPORT / "references.json",
        dict(sections_and_subsections=entries, verified_figure_ids=figures),
    )


def check_result(a, d):
    tag = a["case"]
    v = d.get("validation", {})
    checks = a.get("checks") or []
    if tag in ("2.4", "2.6", "2.4p") and d.get("ct_masks"):
        return "、".join(
            ("颅骨" if target == "skull" else "血肿候选") + f" {m['voxels']:,} 体素"
            for target, m in d["ct_masks"].items()
        )
    if tag == "3.4":
        cells = [
            g["slice_polydata_cells"]
            for g in v.get("glyphs", [])
            if g["visible"] and g["visibility_2d"]
        ]
        return f"可见图符几何 {sum(cells):,} 个单元，核对图层和方向"
    if tag in ("3.6", "3.7") and v.get("fibers"):
        f = v["fibers"]
        return (
            f"{f.get('lines', 0):,} 条流线，抽查 {f.get('sampled_lines', 0):,} 条"
            + ("。使用几何代理 ROI，解剖区域待核实" if tag == "3.7" else "")
        )
    if a["verdict"] != "pass" and checks:
        return plain(
            next(
                (l for l in checks if l.startswith(("失败", "未通过", "待核实"))),
                checks[-1],
            ),
            84,
        )
    return {
        "1.1": "四视图保持，Red 前进 3 层，放大 1.5 倍",
        "1.2": "公开 MRHead 节点、体素尺寸与数量。使用预填的独立样例缓存",
        "1.3": "NRRD 与 NIfTI 导入，MRB 压缩包结构及数据文件",
        "1.3a": "合成 16 层，核对乱序文件的体素顺序与间距",
        "2.1": "三维可见、主动裁剪 ROI 及原始 CT 保留",
        "2.2": "临时挂载官方 Swiss 扩展和配套图谱，核对同空间灰度体和掩膜",
        "2.3": "去骨教学替代体，核对可见体绘制和输入灰度",
        "2.5": "三处游离支撑条、主体保留率与副本独立性",
        "2.7": "已知 50 mm，核对端点、Line 长度、可见状态与回复",
        "2.7a": "读回切片或三维视图的比例尺状态",
        "3.1": "公开 DWI 的梯度、体素和单文件 NRRD",
        "3.2": "掩膜网格与标签、低 b 值基线独立计算",
        "3.3": "WLS 张量对称性、掩膜内外与基线",
        "3.5": "按特征值重算 FA 和 MD，核对实际图层、坐标和点测值",
        "4.1": "工作副本的刚性映射、检查点和半透明叠加",
        "4.2": "刚性、重采样网格、原始体素与父变换",
        "4.3": "成对拟合点与独立检查点，原始标记完整",
        "4.4": "独立中线点的残差、工作副本与原始标记保留",
        "1.1a": "概念问答，未执行安装和全局语言切换",
        "1.1b": "格式及界面问答，个别表述过于绝对，需复核",
        "1.2a": "数据获取问答，未连接医院 PACS 或访问真实病人资料",
    }.get(tag, "查看明细")


def render():
    catalogue()
    data = {p.parent.name: load(p) for p in sorted(RUN.glob("*/events.json"))}
    all_rows = {name: summarize(name, d, data) for name, d in data.items()}
    for name, d in data.items():
        trace(name, d, all_rows[name])
    selected = {}
    for tag in NAMES:
        candidates = [x for x in all_rows.values() if x["case"] == tag]
        if not candidates:
            continue
        best = max(candidates, key=lambda r: data[r["id"]].get("started_utc", ""))
        selected[tag] = best
    main = [selected[k] for k in BOOK["cases"] if k in selected]
    tally = Counter(r["verdict"] for r in main)
    summary = {
        key: sum((r.get(key) or 0) for r in selected.values())
        for key in (
            "tools",
            "failed_tools",
            "approval_reviews",
            "missing_reviews",
            "tokens",
            "cached",
            "review_tokens",
            "main_calls",
            "confirmations",
            "view_consent",
        )
    }
    summary["review_seconds"] = round(
        sum(r["review_seconds"] for r in selected.values()), 2
    )
    summary["decisions"] = dict(
        sum((Counter(r["decisions"]) for r in selected.values()), Counter())
    )
    summary["approvals_conflicts"] = sum(
        len(r.get("approval_conflicts", [])) for r in selected.values()
    )
    summary["versions"] = dict(Counter(r["version"] for r in selected.values()))
    summary["verdicts"] = dict(tally)
    save(
        REPORT / "summary.json",
        dict(
            primary_count=len(main),
            totals=summary,
            selected=selected,
            runs=list(all_rows.values()),
        ),
    )
    columns = [
        "case",
        "id",
        "version",
        "model",
        "mode",
        "verdict",
        "finished",
        "tools",
        "failed_tools",
        "missing_receipts",
        "approval_reviews",
        "confirmations",
        "view_consent",
        "missing_reviews",
        "review_seconds",
        "elapsed_s",
        "manual_wait_s",
        "tokens",
        "cached",
        "review_tokens",
        "main_calls",
        "unchanged",
        "log",
        "trace",
        "prompt",
    ]
    with (REPORT / "runs.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(all_rows.values())

    listing = [
        "# 历次运行",
        "",
        "[测试总表](README.md)　[可筛选数据](runs.csv)",
        "",
        "“工具错误”包括后续已经纠正的调用失败。旧版与重跑结果分别保留，最新一列按启动时间选取。",
        "",
        "| 记录 | 版本 | 最新 | 验收 | 工具 | 工具错误 | 审批 | 评审 tokens | 总 tokens | 结束原因 |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for r in sorted(
        all_rows.values(),
        key=lambda x: (x["case"], data[x["id"]].get("started_utc", "")),
    ):
        listing.append(
            f"|[{r['id']}]({r['trace']})|{r['version'].split('.')[-1]}|{'✓' if r == selected[r['case']] else ''}|{STATUS[r['verdict']]}|{r['tools']}|{r['failed_tools']}|{r['approval_reviews']}|{r['review_tokens']:,}|{r['tokens']:,}|{r.get('finished') or '无正常结束回执'}|"
        )
    (REPORT / "history.md").write_text("\n".join(listing) + "\n")
    lines = [
        "# SlicerAgent 教材案例实测",
        "",
        "3D Slicer 5.12.3 · DeepSeek Flash · 本机插件 · 公开或合成数据",
        "",
        f"21 节主任务中，**{tally['pass']} 节通过**，{tally['partial']} 节部分通过，{tally['fail']} 节未通过，{tally['blocked']} 节缺少条件。另列 6 个补充请求。按各任务最后一次运行统计，之前的失败与修复全部保留。各版本滚动验证，表中版本尾号标明实际测试版本。",
        "",
        f"[历次记录，共 {len(data)} 次](history.md)　[CSV](runs.csv)　[结构化汇总](summary.json)　[原书核对](source.json)　[章节和图像校验](references.json)　[样例来源](samples.json)",
        "",
        "[输入框截图](runs/2.4p-v14/composer.png)　[默认审批](runs/2.4p-v14/approval-mode.png)　[面板联测](evidence/panel-smoke.txt)　[单元测试](evidence/unittests.txt)",
        "",
        "21 节各选一个代表任务。4 章、21 节和 88 小节已核对目录并测试读取，30 幅引用图已核对哈希。小节中的概念、材料、模块和操作步骤共同组成一个案例。未逐个执行所有章节中的备选算法、下载安装、医院数据导出及人工标注操作。",
        "",
        "主表来自安装版对话面板。模型决定工具和参数，测试程序负责准备输入、对本批公开视图授权、记录调用，以及独立读取输出。人工审批的范围和决定见每条记录。自动审批并不保证无人值守。技术检查不代表诊断或解剖准确性。",
        "",
    ]
    for title, items in [
        ("主任务", main),
        ("补充请求", [selected[k] for k in EXTRA if k in selected]),
    ]:
        lines += [
            "## " + title,
            "",
            "| 教材节与记录 | 验收 | 版本尾号 | 工具 / 报错 | 人工审批 | 检查内容 |",
            "|---|---|---:|---:|---:|---|",
        ]
        for a in items:
            name = a["id"]
            lines.append(
                f"|[{a['case']}　{NAMES[a['case']]}]({a['trace']})|{STATUS[a['verdict']]}|{a['version'].split('.')[-1]}|{a['tools']} / {a['failed_tools']}|{a['confirmations']}|{check_result(a, data[name])}|"
            )
        lines += [""]
    lines += [
        "## 审批与用量",
        "",
        f"主表与补充请求共 {len(selected)} 次对话，执行 {summary['tools']} 次工具调用，收到 {summary['approval_reviews']} 次独立评审。按工具 ID 匹配，缺少先行评审记录的已执行调用为 {summary['missing_reviews']}，被拒绝或审批异常后仍开始执行的调用为 {summary['approvals_conflicts']}。",
        "",
        f"其中 {summary['decisions'].get('allow', 0)} 次自动放行，{summary['decisions'].get('ask', 0)} 次要求人工决定，{summary['decisions'].get('deny', 0)} 次拒绝，{summary['decisions'].get('error', 0)} 次评审异常。另有 {summary['view_consent']} 次图像共享授权。每个案例均为新对话。",
        "",
        f"模型返回的用量共 {summary['tokens']:,} tokens，包含命中缓存的 {summary['cached']:,} tokens。风险评审占 {summary['review_tokens']:,} tokens，约 {100 * summary['review_tokens'] / max(1, summary['tokens']):.1f}%。评审耗时累计 {summary['review_seconds']:.1f} 秒，按请求累计，包含并行测试。未根据日志推算实际账单。",
        "",
        "## 发现与修复",
        "",
        "- 面板移除了 Computer Use 和 Code + Shell 选项。视觉能力可用时，模型按需组合视图、原生模块、Slicer Python 与 Shell。切换审批方式只对之后的请求生效，发图仍单独确认。面板联测使用本地模拟服务。",
        "- 早期 DWI 请求曾错误查找上级目录，.11 的自动审批拒绝了越界操作。将当前场景的规则提前后，.12 生成了有二值数据的灰度节点，无法按标签图验收。增加[标签类型的正反例校验](evidence/mask-types.json)后，.13 重新通过原指令，低 b 值基线平均绝对误差为零。",
        "- 4.1 曾在同名点残差已接近零时为追求图像指标额外平移了 1 mm。增加最终点位误差复核与回退提示后，.11 的构造检查点均方根误差低于 0.0001 mm。该结果仅适用于这组受控点位。",
        "- .13 中 Volumes 触发过一次不必要的人工询问，.14 已区分 CT 专用视图操作和通用模块运行。另对 Python 执行后无法编码的返回值单独报错，提示仅重新读取场景复核，避免重复修改。",
        "- 单目标重建曾多建一层。更新目标选择说明，分别比较体素数、三维表面及单目标和联合请求的掩膜哈希。",
        "- BRAINSFit 曾自动把变换挂到 T1 原图上。请求独立输出体时恢复原父变换，另核对体素、网格、采样与刚性。Slicer 前端的租约由 20 秒增加到 120 秒，减少同步 CLI 阻塞心跳导致的断连。更长阻塞仍可能超时。",
        "- 体绘制、张量图符和测量曾因猜测接口而反复失败。补充实际 Slicer 版本的用法并增加 [显示接口读回](evidence/view-helpers.json)。核对最终可见性、几何和物理量，不能仅凭图片判断。",
        "- .8 及更早版本曾错误放行工作区外目录列举。MRHead 测试中部分 Documents 和应用目录名称进入模型上下文。已从导出和相应的本地测试日志移除目录输出，已发送的内容无法撤回。新增工作区范围检查后，[离线重放](evidence/path-replay.json) 保留原工具参数并模拟评审同意，全部要求人工确认，未执行命令。该检查无法对任意代码提供系统级隔离。",
        "- 旧测试中发生过等待批准时状态改变、运行上限中断、同一轮内多次接口报错。打开历次记录可区分重试后成功、输入变化、截断与未完成。时间线不包含模型私有推理。",
        "",
        "## 仍需优化",
        "",
        "3.4 通过了可见图符和几何检查，局部清晰度没有得到确认。这次模型多次调整显示、截图和放大，共执行 68 次工具调用。应优先优化这个案例，以可见图符数量和一次局部截图作复核，减少反复调参。3.7 的早期输入触发了询问，最后一次明确要求用已有测试 ROI，无法据此验证从零绘制解剖 ROI 的能力。工具报错次数包含模型自行修正的参数及返回值错误，最终验收通过也可能经历多次重试。",
        "",
        "## 独立对照与验证边界",
        "",
        "[第二章场景对照](evidence/anatomy/control-results.json)　[临时 Swiss 图谱](evidence/anatomy/2.2-isolated-official-control.json)　[扩散对照](evidence/diffusion/control.json)　[配准对照](evidence/registration/control-summary.json)",
        "",
        "2.2 需兼容的 SwissSkullStripper 及配套图谱，本次仅临时挂入隔离进程。2.3 使用去骨教学替代体。颅骨和血肿测试使用用户确认公开的 hymCT，血肿是算法候选，无专家标注。3.7 使用几何代理 ROI，检查播种与流线相交，无法证明解剖定位。第 4 章部分初始姿态和独立检查点为受控构造。",
        "",
        "NRRD、NIfTI、DWI 与真实 Slicer 图层、CLI、分割、模型和变换均按各自任务读回。记录中的成功只针对这次测试输入和验收指标。",
    ]
    (REPORT / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(len(data), summary)
    print(
        "review",
        [
            (k, r["id"], r["verdict"])
            for k, r in selected.items()
            if r["verdict"] not in ("pass", "read")
        ],
    )


if __name__ == "__main__":
    render()
