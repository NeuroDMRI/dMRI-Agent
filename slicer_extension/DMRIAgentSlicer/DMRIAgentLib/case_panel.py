"""Native, on-demand Cases section. No model, workspace or scene observer required."""

from __future__ import annotations

from datetime import datetime
import traceback

import ctk
import qt
import slicer

from . import case_scene
from .case_preview import preview
from .window_chrome import STYLE, icon, label as _text


KINDS = {
    "image": (
        "Volume",
        "三维影像",
        "Slices with physical spacing and orientation.",
        "保留切片间距与方向的影像。",
    ),
    "labels": ("Label map", "标签图", "Voxel values identify regions.", "用像素值区分区域。"),
    "dwi": ("Diffusion MRI", "扩散影像", "Diffusion-weighted image series.", "包含多个扩散方向的影像。"),
    "seg": ("Segmentation", "分割结果", "Regions for Segment Editor.", "可在分割编辑器中继续修改。"),
    "mesh": ("Model", "三维模型", "Surface or mesh, without source slices.", "三维网格，不含原始影像。"),
    "fibers": ("Fiber bundle", "纤维束", "Tractography streamlines.", "纤维追踪生成的轨迹。"),
    "marks": (
        "Markups",
        "标记与测量",
        "Control points, lines or other annotations.",
        "控制点、测量线或其他标记。",
    ),
    "table": ("Table", "数据表", "Column names are shown below.", "下方显示表格列名。"),
    "transform": ("Transform", "空间变换", "Places other data in the scene.", "决定关联数据在场景中的位置。"),
    "sequence": ("Sequence", "序列", "Ordered data nodes.", "按顺序组织的多组数据。"),
    "other": ("Data", "其他数据", "Slicer data type shown below.", "下方显示 Slicer 数据类型。"),
}
def _button(label, callback, primary=False):
    button = qt.QPushButton(label)
    button.setAutoDefault(False)
    button.setProperty("primary", primary)
    if not primary:
        button.setObjectName("secondaryButton")
    button.connect("clicked(bool)", lambda *_: callback())
    return button


def _combo():
    widget = qt.QComboBox()
    widget.setSizeAdjustPolicy(qt.QComboBox.AdjustToMinimumContentsLengthWithIcon)
    widget.setMinimumContentsLength(8)
    widget.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Fixed)
    return widget


class CasesPanel:
    def __init__(self, owner):
        self.owner = owner
        self.widget = ctk.ctkCollapsibleButton()
        self.widget.setObjectName("AgentCases")
        self.widget.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Fixed)
        self.widget.setStyleSheet("""
        ctkCollapsibleButton#AgentCases {background:#161e2b; color:#e2e8f0; border:none; border-radius:6px;}
        ctkCollapsibleButton#AgentCases:hover {background:#1c2738;}
        """)
        self.window = None
        self.widget.collapsed = True
        self.widget.connect("contentsCollapsed(bool)", self._fold)

    def translate(self, zh):
        self.zh = zh
        self.widget.setText("病例库" if zh else "Cases")
        self.widget.setToolTip(
            "保存当前结果或查看历史病例" if zh else "Save results or browse previous cases"
        )

    def _fold(self, collapsed):
        self.owner._chat_fit_timer.start()
        if collapsed or self.window:
            return
        try:
            self.window = CasesWindow(self.zh)
            self.window.dialog.connect("finished(int)", self._closed)
            self.window.dialog.open()
        except Exception as exc:
            self._closed()
            traceback.print_exc()
            qt.QMessageBox.warning(slicer.util.mainWindow(), self.widget.text, str(exc))

    def _closed(self, *_):
        if self.window:
            self.window.dialog.deleteLater()
        self.window = None
        self.widget.collapsed = True


class CasesWindow:
    """Two pages in one modal. Switching tabs keeps unsaved selections and annotations."""

    def __init__(self, zh):
        self.zh = zh
        self.dialog = qt.QDialog(slicer.util.mainWindow())
        self.dialog.setStyleSheet(STYLE)
        self.dialog.setWindowTitle("病例库" if zh else "Cases")
        self.dialog.resize(974, 626)
        frame = qt.QVBoxLayout(self.dialog)
        frame.setContentsMargins(0, 17, 0, 0)
        self.tabs = qt.QTabWidget()
        frame.addWidget(self.tabs)
        self.pages = {}
        for title in ("保存病例", "历史病例") if zh else ("Save results", "History"):
            self.tabs.addTab(qt.QWidget(), title)
        self.tabs.connect("currentChanged(int)", self._show_page)
        self._show_page(0)
        if not self.pages[0].items:
            self.tabs.currentIndex = 1

    def _show_page(self, index):
        if index not in self.pages:
            self.pages[index] = CasesPage(self.zh, index == 1, self.dialog, self.tabs.widget(index))


class RevisionList:
    """A visible list with the same index semantics as the save destination menu."""
    def __init__(self, layout, changed):
        self.view = qt.QListWidget()
        self.view.setObjectName("CaseRevisions")
        self.view.setSpacing(2)
        self.view.setHorizontalScrollBarPolicy(qt.Qt.ScrollBarAlwaysOff)
        self.view.setTextElideMode(qt.Qt.ElideRight)
        self.view.connect("currentRowChanged(int)", changed)
        layout.addWidget(self.view, 1)

    @property
    def currentIndex(self):
        return self.view.currentRow

    def setCurrentIndex(self, value):
        self.view.setCurrentRow(value)

    currentIndex = currentIndex.setter(setCurrentIndex)

    def clear(self):
        self.view.clear()

    def add(self, rec, stamp, description):
        item = qt.QListWidgetItem()
        item.setText(f"v{rec['version']}   {rec['title']}\n{stamp}   ·   {rec['case_id'][:6].upper()}")
        item.setToolTip(description)
        self.view.addItem(item)


class CasesPage:
    def __init__(self, zh, history, dlg, page):
        self.zh, self.history = zh, history
        self.t = t = lambda cn, en: cn if zh else en
        self.store = case_scene.library()
        self.dialog = dlg
        outer = qt.QHBoxLayout(page)
        outer.setContentsMargins(20, 16, 20, 18)
        outer.setSpacing(20)
        if history:
            left = qt.QVBoxLayout()
            left.setSpacing(10)
            side = qt.QWidget()
            side.setFixedWidth(226)
            side.setLayout(left)
            left.setContentsMargins(0,0,0,0)
            outer.addWidget(side)
            self.query = qt.QLineEdit()
            self.query.placeholderText = t("搜索名称、编号或备注", "Search cases or notes")
            self.query.setClearButtonEnabled(True)
            self.query.connect("textChanged(QString)", lambda *_: self.refresh())
            left.addWidget(self.query)
            self.target = RevisionList(left, self._select)
            self.total = _text("", "hint")
            left.addWidget(self.total)
        else:
            self.target = _combo()
            self.target.connect("currentIndexChanged(int)", self._select)
        main = qt.QVBoxLayout()
        outer.addLayout(main, 1)
        main.setSpacing(11)
        self.title = qt.QLineEdit()
        self.title.maxLength = 100
        self.title.placeholderText = t("输入编号或名称", "Case code or name")
        self.note = qt.QLineEdit()
        self.note.maxLength = 500
        self.note.placeholderText = t("选填", "Optional")
        header = qt.QGridLayout()
        header.setHorizontalSpacing(12)
        header.setVerticalSpacing(5)
        main.addLayout(header)
        fields = [(t("病例名称","Name"),self.title), (t("备注","Notes"), self.note)]
        if not history:
            fields.insert(0, (t("保存至","Save to"), self.target))
        for column, (name, field) in enumerate(fields):
            title = _text(name, "section")
            title.setBuddy(field)
            header.addWidget(title, 0, column)
            header.addWidget(field, 1, column)
            header.setColumnStretch(column, 4 if field is self.note else 3)
        self.full = qt.QRadioButton(t("完整场景", "Entire scene"))
        self.full.checked = True
        self.parts = qt.QRadioButton(t("手动挑选", "Choose data"))
        self.all = qt.QCheckBox(t("全选", "Select all"))
        if self.history:
            self.parts.hide()
            self.full.hide()
        options = qt.QHBoxLayout()
        main.addLayout(options)
        if history:
            options.addWidget(_text(t("场景内容","Contents"), "section"))
        options.addWidget(self.full)
        options.addWidget(self.parts)
        self.scope = _text("", "hint")
        options.addWidget(self.scope)
        options.addStretch()
        options.addWidget(self.all)
        body = qt.QHBoxLayout()
        container = qt.QFrame()
        container.setObjectName("group")
        body.setContentsMargins(9, 6, 9, 6)
        body.setSpacing(0)
        container.setLayout(body)
        main.addWidget(container, 1)
        self.tree = qt.QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setIconSize(qt.QSize(17,17))
        self.tree.setTextElideMode(qt.Qt.ElideMiddle)
        self.tree.setFrameShape(qt.QFrame.NoFrame)
        self.tree.setAlternatingRowColors(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels([t("名称", "Name") if history else t("场景内容", "Scene contents"), t("类型", "Type")])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, qt.QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, qt.QHeaderView.ResizeToContents)
        body.addWidget(self.tree, 3)
        rule = qt.QFrame()
        rule.setObjectName("rule")
        rule.setFixedWidth(1)
        body.addWidget(rule)
        sidebar = qt.QWidget()
        sidebar.setMinimumWidth(230)
        detail = qt.QVBoxLayout(sidebar)
        detail.setContentsMargins(16, 10, 8, 8)
        detail.setSpacing(7)
        self.kind = _text("", "section")
        self.desc = _text("", "hint")
        self.image = qt.QLabel()
        self.image.setAlignment(qt.Qt.AlignCenter)
        self.image.setFixedHeight(130)
        self.image.setToolTip(
            t(
                "局部缩略图仅用于辨认数据，各预览的比例和方向可不同。",
                "Identification only. Scale and orientation may differ.",
            )
        )
        self.alias = qt.QLineEdit()
        self.alias.maxLength = 100
        self.alias.placeholderText = t("可选，保留原名", "Optional, keeps original name")
        for w in (
            self.image,
            self.kind,
            self.desc,
            _text(t("病例库显示名", "Display name"), "hint"),
            self.alias,
        ):
            detail.addWidget(w)
        detail.addStretch()
        body.addWidget(sidebar, 2)
        self.hint = _text("", "hint")
        self.problem = _text("", "issue")
        self.problem.hide()
        main.addWidget(self.hint)
        main.addWidget(self.problem)
        actions = qt.QHBoxLayout()
        main.addLayout(actions)
        self.edit = _button(t("保存说明", "Save details"), self._edit)
        self.edit.visible = history
        actions.addWidget(self.edit)
        self.export = _button(t("另存 MRB…", "Save MRB as…"), self._export)
        actions.addWidget(self.export)
        actions.addStretch()
        actions.addWidget(_button(t("关闭", "Close") if history else t("取消", "Cancel"), dlg.reject))
        self.apply = _button("", self._commit, True)
        actions.addWidget(self.apply)
        self.records, self.rows, self.items = [], [], []
        self.record = self.active = self.scene = None
        self.busy = True
        self.full.connect("toggled(bool)", self._draw)
        self.tree.connect("currentItemChanged(QTreeWidgetItem*,QTreeWidgetItem*)", self._focus)
        self.tree.connect("itemChanged(QTreeWidgetItem*,int)", self._summary)
        self.alias.connect("textEdited(QString)", self._alias)
        self.title.connect("textChanged(QString)", self._summary)
        self.all.connect("clicked(bool)", self._toggle)
        self.refresh()

    def refresh(self, selected=None):
        self.busy = True
        self.target.clear()
        self.records = []
        if not self.history:
            self.target.addItem(self.t("新建病例", "New case"))
            self.records.append(None)
            snapshot = case_scene.catalog()
            self.scene, self.items = snapshot["scene"], snapshot["items"]
        seen = set()
        position = 0
        for rec in self.store.history(query=self.query.text if self.history else ""):
            if not self.history and rec["case_id"] in seen:
                continue
            seen.add(rec["case_id"])
            date = datetime.fromisoformat(rec["created"]).astimezone().strftime("%Y-%m-%d %H:%M")
            desc = f"{rec['title']}   ·   v{rec['version']}   ·   {date}   ·   {rec['case_id'][:6]}"
            if rec["revision"] == selected:
                position = len(self.records)
            if self.history:
                self.target.add(rec, date[5:], desc)
            else:
                self.target.addItem(desc)
            self.records.append(rec)
        if self.history:
            n = len(self.records)
            self.total.text = self.t(f"{n} 个版本", f"{n} revisions")
        self.target.setCurrentIndex(position)
        self.busy = False
        self._select(position)

    def _select(self, index):
        if self.busy or index < 0:
            return
        self.busy = True
        self.problem.hide()
        self.record = rec = self.records[index] if self.records else None
        if self.history:
            if rec:
                self.record = rec = self.store.get(rec["revision"])
            self.items = rec["items"] if rec else []
        self.title.text = rec["title"] if rec else ""
        self.note.text = rec["note"] if rec else ""
        self.title.enabled = self.note.enabled = bool(rec) if self.history else not rec
        self.busy = False
        self._draw()

    def _name(self, item):
        data = item["detail"]
        if item["label"]:
            return item["label"]
        if item["kind"] == "seg" and data:
            return data
        return item["name"]

    def _type(self, item):
        return KINDS[item["kind"]][1 if self.zh else 0]

    def _draw(self, *_):
        if self.busy:
            return
        self.busy = True
        self.tree.clear()
        self.active = None
        self.rows = []
        for item in self.items:
            row = qt.QTreeWidgetItem(self.tree)
            row.setIcon(0, icon(item["kind"], "#347cc3"))
            row.setText(0, self._row_text(item))
            row.setText(1, self._type(item))
            row.setToolTip(0, f"{item['name']}  ·  {item['id']}")
            row.setFlags(qt.Qt.ItemIsEnabled | qt.Qt.ItemIsSelectable)
            if not self.history and not self.full.checked:
                row.setFlags(row.flags() | qt.Qt.ItemIsUserCheckable)
                row.setCheckState(0, qt.Qt.Checked if item.get("checked") else qt.Qt.Unchecked)
            self.rows.append(row)
        self.busy = False
        if self.rows:
            focus = next((i for i, r in enumerate(self.items) if r["kind"] == "image"), 0)
            self.tree.setCurrentItem(self.rows[focus])
        else:
            self._focus(None)
        self._summary()

    def _row_text(self, item):
        label = self._name(item)
        return label

    def _focus(self, row, *_):
        if self.busy:
            return
        self.busy = True
        i = self.tree.indexOfTopLevelItem(row) if row else -1
        self.active = item = self.items[i] if i >= 0 else None
        self.alias.enabled = bool(item)
        self.alias.text = item["label"] if item else ""
        self.image.hide()
        if not item:
            self.kind.text = (
                self.t("未找到病例", "No matches") if self.history and self.query.text else
                self.t("暂无保存记录", "No saved cases") if self.history else self.t("暂无数据", "No data")
            )
            self.desc.text = ""
            self.busy = False
            return
        self.kind.text = self._type(item) + "   ·   " + item["name"][:64]
        detail = item["detail"]
        if item["kind"] == "mesh" and detail:
            detail += self.t(" 个网格单元", " cells")
        if item["kind"] == "fibers" and detail:
            detail += self.t(" 条轨迹", " streamlines")
        desc = KINDS[item["kind"]][3 if self.zh else 2]
        parts = [desc, detail[:170]]
        for k, title in (
            ("parent", self.t("空间变换", "Transform")),
            ("reference", self.t("参考数据", "Source")),
        ):
            if item[k]:
                if self.history and k == "reference" and not any(r["id"] == item[k] for r in self.items):
                    parts.append(self.t("该版本未包含参考数据。", "Reference data was omitted."))
                    continue
                name = next((r["name"] for r in self.items if r["id"] == item[k]), item[k])
                parts.append(f"{title} · {name}")
        self.desc.text = "\n".join(p for p in parts if p)
        if self.history:
            content = self.store.preview(self.record, i)
        else:
            content = preview(slicer.mrmlScene.GetNodeByID(item["id"]))
        if content:
            pixmap = qt.QPixmap()
            if pixmap.loadFromData(qt.QByteArray(content), "PNG"):
                self.image.setPixmap(
                    pixmap.scaled(220, 130, qt.Qt.KeepAspectRatio, qt.Qt.SmoothTransformation)
                )
                self.image.show()
        self.busy = False

    def _alias(self, value):
        if self.busy or not self.active:
            return
        self.active["label"] = value.strip()
        self.tree.currentItem().setText(0, self._row_text(self.active))

    def _toggle(self, checked):
        self.busy = True
        for row in self.rows:
            row.setCheckState(0, qt.Qt.Checked if checked else qt.Qt.Unchecked)
        self.busy = False
        self._summary()

    def _summary(self, *_):
        if self.busy:
            return
        self.problem.hide()
        t = self.t
        self.ids = []
        self.all.visible = not self.history and not self.full.checked
        self.edit.enabled = bool(self.record and self.title.text.strip())
        self.export.visible = bool(self.history and self.record and self.record["kind"] != "items")
        if self.history:
            self.apply.text = t("加载病例", "Load case")
            self.apply.enabled = bool(self.record)
            scope = {
                "scene": t("完整场景", "Entire scene"),
                "selection": t("手动挑选", "Selected data"),
                "items": t("旧版数据", "Legacy data"),
            }
            self.scope.text = ""
            self.hint.text = ""
            if self.record:
                kind = self.record["kind"]
                self.scope.text = scope[kind] + ("  ·  MRB" if kind != "items" else "")
                if kind != "scene":
                    self.scope.text += t(f"  ·  {len(self.items)} 项", f"  ·  {len(self.items)} items")
                self.hint.text = t(
                    "一次加载这个版本的全部内容，保留当前场景中已有的数据。",
                    "Load this entire revision as a copy, keeping the current scene.",
                )
            return
        self.apply.text = t("保存病例", "Save case")
        self.scope.text = t("保存为一个 MRB 文件", "One MRB file")
        self.apply.enabled = bool(self.title.text.strip() and self.items)
        if self.full.checked:
            line = t(
                "将保存整个场景，包括隐藏数据。请核对有无其他病例。",
                "Includes hidden data. Check for unrelated cases before saving.",
            )
        else:
            for row, item in zip(self.rows, self.items):
                item["checked"] = row.checkState(0) == qt.Qt.Checked
                if item["checked"]:
                    self.ids.append(item["id"])
            self.all.checked = bool(self.items and len(self.ids) == len(self.items))
            self.apply.enabled = bool(self.apply.enabled and self.ids)
            line = t(f"已选 {len(self.ids)} 项", f"{len(self.ids)} selected")
            try:
                group = case_scene.selection(self.items, self.ids) if self.ids else []
                parents = [r["name"] for r in group if r["id"] not in self.ids]
                if parents:
                    line += t("　自动包含空间变换 ", "   Includes transforms ") + ", ".join(parents)
                missing = {r["reference"] for r in group} - {r["id"] for r in group} - {None}
                if missing:
                    names = [r["name"] for r in self.items if r["id"] in missing]
                    line += t("　未选参考数据 ", "   Reference omitted ") + ", ".join(names)
            except ValueError as exc:
                line = str(exc)
                self.apply.enabled = False
        if self.record:
            line += t(
                f"　另存为第 {self.record['version'] + 1} 版", f"   Append as v{self.record['version'] + 1}"
            )
        self.hint.text = line

    def _failed(self, exc):
        errors = {
            "Scene changed. Refresh before saving.": "当前结果有变化。请关闭病例库并重新打开，再核对选项。",
            "Saved files missing or changed": "保存的数据缺失或已改变，未加载。请核对备份。",
            "Cannot copy the selected data": "无法将所选数据复制到独立场景。请检查所选项目。",
            "Cannot save the selected data": "Slicer 无法将所选数据保存为 MRB，请检查所选项目。",
            "Invalid scene archive": "场景文件校验失败，未保存。",
            "Incomplete scene archive": "场景中缺少要保存的数据，未写入病例库。",
            "Cannot load this scene": "无法加载此场景，请检查 Slicer 是否已安装所需扩展。",
            "Choose a new MRB outside the library": "请在病例库目录以外选择新的 MRB 文件。",
            "Could not save the scene": "无法保存完整场景，请检查数据和磁盘空间。",
            "Could not restore the original node type": "加载后的数据类型不符，本次导入已停止。",
            "Invalid or overlong text": "名称或备注中有无效字符，或内容过长。",
        }
        self.problem.text = errors.get(str(exc), str(exc)) if self.zh else str(exc)
        self.problem.show()

    def _export_path(self, name):
        return qt.QFileDialog.getSaveFileName(
            self.dialog, self.t("另存病例", "Save case as"), name, "Slicer MRB (*.mrb)"
        )

    def _export(self):
        if not self.record:
            return
        name = f"case-{self.record['case_id'][:8]}-v{self.record['version']}.mrb"
        destination = self._export_path(name)
        if not destination:
            return
        if not destination.lower().endswith(".mrb"):
            destination += ".mrb"
        self.problem.hide()
        qt.QApplication.setOverrideCursor(qt.Qt.WaitCursor)
        try:
            self.store.export_mrb(self.record["revision"], destination)
            self.hint.text = self.t("已另存为一个 MRB 文件", "Saved one MRB file")
        except FileExistsError:
            self.problem.text = self.t("文件已存在，请换一个文件名。", "Choose a new filename.")
            self.problem.show()
        except Exception as exc:
            self._failed(exc)
        finally:
            qt.QApplication.restoreOverrideCursor()

    def _edit(self):
        if not self.record:
            return
        try:
            new = self.store.edit(
                self.record["revision"],
                self.title.text,
                self.note.text,
                {r["id"]: r["label"] for r in self.items},
            )
            self.query.blockSignals(True)
            self.query.clear()
            self.query.blockSignals(False)
            self.refresh(new["revision"])
            self.hint.text = self.t("已更新说明", "Details updated")
        except Exception as exc:
            self._failed(exc)

    def _commit(self):
        if not self.apply.enabled:
            return
        self.apply.enabled = False
        qt.QApplication.setOverrideCursor(qt.Qt.WaitCursor)
        try:
            if self.history:
                case_scene.load(self.record["revision"])
            else:
                full = self.full.checked
                selected = self.items if full else [r for r in self.items if r["id"] in self.ids]
                case_scene.save(
                    scene=self.scene,
                    kind="scene" if full else "selection",
                    title="" if self.record else self.title.text,
                    note="" if self.record else self.note.text,
                    case_id=self.record["case_id"] if self.record else None,
                    ids=None if full else self.ids,
                    labels={r["id"]: r["label"] for r in selected},
                )
            status = (
                self.t("已加载病例副本", "Imported a copy")
                if self.history
                else self.t("已将病例保存为一个 MRB 文件", "Saved one MRB to Cases")
            )
            self.dialog.accept()
            slicer.util.showStatusMessage(status, 4000)
        except Exception as exc:
            self.apply.enabled = True
            self._failed(exc)
        finally:
            qt.QApplication.restoreOverrideCursor()
